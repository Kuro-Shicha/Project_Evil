import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Literal, TypedDict
import uuid

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from app.core.diff import diff_snapshots, extract_rolls
from app.core.models import Attributes, calculate_derived_vitals
from app.core.rag import retrieve_game_context
from app.database.store import ConcurrencyError, GameStore
from app.services.game_services import GameService

logger = logging.getLogger(__name__)

# 加载 backend/.env
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# 有边界多步决策硬上限（默认 2 步，绝对不超过 3 步，严禁无限循环）
MAX_AGENT_STEPS = max(1, min(3, int(os.getenv("AGENT_MAX_STEPS", "2"))))


class SuccessEffectSpec(BaseModel):
    target: Literal["enemy", "self"] = "self"
    target_id: str | None = None
    name: str = ""
    attr: str = ""
    polarity: Literal["debuff", "buff"] = "buff"


class PlannedAction(BaseModel):
    """LLM 动作规划输出的强类型校验 Schema（支持有边界多步继续标记）"""

    type: Literal[
        "move",
        "attack",
        "cast_skill",
        "attribute_check",
        "rest",
        "use_item",
        "unlock",
        "talk_npc",
        "wait",
    ]
    target: str | None = None
    skill_id: str | None = None
    attr_name: str | None = None
    intent_summary: str | None = None
    success_effect: SuccessEffectSpec | None = None
    item_id: str | None = None
    npc_id: str | None = None
    topic: str | None = None
    continue_after: bool = False
    follow_up_hint: str | None = None


NODE_TYPE_LABEL = {
    "town": "城镇节点",
    "event": "事件节点",
    "combat": "战斗节点",
}

EVENT_TYPE_LABEL = {
    "combat": "战斗事件",
    "encounter": "遭遇事件",
    "rest": "休整事件",
}

PLANNER_PROMPT = """你是一个 TRPG 规则路由助手（DM 裁判）。
请根据【当前节点、当前触发的随机事件(active_event)、是否已结束(event_resolved)、相邻节点、存活敌人、节点NPC、玩家背包道具、MP与已习得技能(player_skills)、已完成步骤(prior_steps)与检索资料(rag_hits)】和【玩家自由输入】，把玩家当前这一步的行动映射到以下 9 种原子动作之一，并输出严格 JSON（不要加 markdown 代码块）：

规则说明：节点类型只影响随机事件生成概率，当前可执行什么动作完全取决于 current_node.active_event（事件类型：combat / encounter / rest）与 event_resolved 状态：
1. 移动场景（仅当 event_resolved 为 true 时才能离开当前节点；target 必须严格取自 neighbors 中的 node_id）：
   {"type": "move", "target": "目标node_id"}
2. 普通攻击（仅当 active_event.event_type 为 "combat"、event_resolved 为 false 且有存活敌人时；仅允许 strength / dexterity / intelligence，其中 intelligence 法术攻击消耗 10 MP，严禁使用 fortune 或 tolerance 攻击）：
   {"type": "attack", "target": "敌人entity_id", "attr_name": "strength|dexterity|intelligence"}
3. 释放魔力技能（仅允许使用 player_skills 中角色已习得的技能；self 技能战斗内外皆可用，enemy 技能需在战斗中指定存活敌人 target；skill_id 必须严格取自 player_skills 中的 skill_id 或技能名）：
   {"type": "cast_skill", "skill_id": "已习得技能的skill_id或名称", "target": "可选敌人entity_id"}
4. 自由属性检定（在未结束的 encounter / rest / combat 事件中尝试任意非直接砍杀的行动，如扫描弱点、致盲、威慑、鼓舞、潜行、破解机关、交涉等；风险等级由后端规则引擎根据节点难度自动裁定，你无需也禁止指定 risk_level）：
   {"type": "attribute_check", "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance", "intent_summary": "一句话概括玩家行动", "success_effect": {"target": "enemy|self", "target_id": "可选敌人entity_id", "name": "2~6字状态名", "attr": "受影响的6维属性名", "polarity": "debuff|buff"}}
5. 休整恢复（仅当 active_event.event_type 为 "rest"、event_resolved 为 false 且玩家表示休息/治疗/恢复/整备时）：
   {"type": "rest"}
6. 使用背包道具（当玩家明确要使用背包中的药水/消耗品/钥匙时，item_id 优先取自 player_inventory 中的 item_id 或精确名称）：
   {"type": "use_item", "item_id": "道具item_id或名称"}
7. 开锁（当玩家试图开启上锁的门/区域/宝箱时；是否有钥匙由后端严格校验）：
   {"type": "unlock", "target": "可选目标node_id"}
8. 与 NPC 对话（当玩家与当前节点的 NPC 交谈、打听情报时，npc_id 取自 node_npcs 中的 npc_id 或名称）：
   {"type": "talk_npc", "npc_id": "NPC的npc_id或名称", "topic": "玩家想问的话题"}
9. 纯观察/发呆/闲聊（无需检定、不改变状态）：
   {"type": "wait"}

多步复合指令说明：
- 仅当玩家一句话明确包含两个连续动作（如“用钥匙开锁并进入迷雾森林”“先喝治疗药水再攻击哥布林”）且当前是第 1 步时，可在 JSON 中附加 `"continue_after": true, "follow_up_hint": "下一步简短动作"`；
- 单一动作务必保持 `"continue_after": false`（或省略），严禁无故多步。

严禁编造任何骰点或伤害数值。只返回合法 JSON。
"""

NARRATOR_PROMPT = """你是 TRPG 主持人，负责根据【真实执行结果】、【当前节点状态】与【检索到的设定/NPC/历史资料(rag_hits)】用中文写出本回合发生的事实。

写作要求（严格遵守）：
1. 忠实反映真实骰点、伤害、血量和生死结果，绝不篡改数值；若动作被规则拦截，直接说明原因；严格遵守 rag_hits 中的世界观、NPC 身份与已发生的历史事实，不得编造矛盾设定。
2. 只写具体动作、物理细节和环境反馈（声音、触感、动作结果），用短句，控制在 50~120 字。
3. 禁用以下 AI 套话与腔调：
   - 禁止“仿佛”“宛如”“似乎在诉说”“空气凝固”“寒意顺着脊背”“命运”“未知的挑战”等浮夸修辞；
   - 禁止“不仅……而且……”“然而”“与此同时”“值得注意的是”等论文/翻译腔连接词；
   - 禁止在结尾向玩家反问（如“你接下来打算怎么办？”）、禁止总结升华、禁止列选项。
4. 交代完本回合的直接后果就干脆结束。
5. 在叙事中，绝对不要出现“敏捷检定94，大失败。生命52→37”这样的数值描述，数值只在 rolls 中体现，叙事中只写动作结果和环境反馈。
"""

SUGGESTION_PROMPT = """根据【当前世界观、节点状态、当前随机事件(active_event)、是否允许移动(can_move)、相邻节点、存活敌人、背包物品与最近叙事】，给出 3 条不同思路的玩家参考行动。

规则：
1. can_move 为 false 时，说明当前节点的随机事件尚未结束，3 条必须都针对解决当前随机事件（combat 针对战斗，rest 可休整或探索，encounter 针对化解当前遭遇），禁止建议离开当前节点。
2. can_move 为 true 时，说明当前节点的随机事件已结束且不会重复触发，3 条应以“前往不同相邻节点”为主。
3. 每条 6~16 个字，口语、直接写具体动作（如“撬开铁箱”“绕到背后砍一刀”“原地休整恢复”“前往迷雾森林”），禁止“我试图谨慎地……”这类翻译腔。
4. 只输出严格 JSON 字符串数组，不要加 markdown 代码块。
"""


class GameState(TypedDict, total=False):
    trace_id: str
    turn_started_at: float
    user_input: str
    active_input: str
    max_steps: int
    step_count: int
    snapshot: dict
    action: dict
    result: dict | None
    rolls: list[dict]
    state_changes: list[dict]
    steps: list[dict]
    rag_hits: list[dict]
    plan_attempts: list[dict]
    validation_errors: list[str]
    retry_count: int
    fallback_used: bool
    fallback_reason: str | None  # "wait_intent" | "validation_fallback" | "model_error" | None
    status: str  # "ok" | "rule_rejected" | "degraded_fallback" | "model_error"
    model_error_message: str | None
    pending_confirmation: dict | None
    next_route: str  # "plan" | "narrate"
    timings_ms: dict[str, int]
    reply: str
    trace: dict


# 全局持久化和服务对象（通过 GAME_DB_PATH 配置落盘路径，默认 backend/data/game.db）
BACKEND_DIR = Path(__file__).resolve().parents[2]
_raw_db_path = os.getenv("GAME_DB_PATH", "data/game.db").strip() or "data/game.db"
_resolved_db = Path(_raw_db_path)
DB_PATH = _resolved_db if _resolved_db.is_absolute() else (BACKEND_DIR / _resolved_db)
store = GameStore(f"sqlite:///{DB_PATH.as_posix()}")


def _get_active_model_info() -> dict[str, str]:
    active = store.get_active_llm_config()
    if active is not None and active.get("api_key", "").strip():
        return {
            "name": str(active.get("name", "")),
            "model": str(active.get("model", "")),
            "base_url": str(active.get("base_url", "")),
        }
    return {
        "name": "env",
        "model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
        "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    }


def _get_llm() -> ChatOpenAI:
    """动态读取当前激活的 LLM 配置（带显式超时与重试，前端热切换后立即生效）"""
    timeout = float(os.getenv("LLM_TIMEOUT", "30"))
    max_retries = int(os.getenv("LLM_MAX_RETRIES", "2"))

    active = store.get_active_llm_config()
    if active is not None and active.get("api_key", "").strip():
        return ChatOpenAI(
            api_key=active["api_key"],
            base_url=active["base_url"],
            model=active["model"],
            temperature=float(active.get("temperature", 0.7)),
            timeout=timeout,
            max_retries=max_retries,
        )

    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未检测到可用 LLM 配置，请在主界面的「LLM 模型配置」中添加并激活一个模型")
    return ChatOpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        temperature=0.7,
        timeout=timeout,
        max_retries=max_retries,
    )


service = GameService(store, llm_provider=_get_llm)


def ensure_initialized() -> None:
    """应用启动时安全初始化默认存档与种子数据：绝不在异常时静默清空现有存档"""
    world = store.get_world()
    if world is None:
        logger.info("未检测到现有存档，初始化默认世界剧本")
        service.init_demo_world()

    if not store.list_character_profiles():
        _default_alloc = {
            "strength": 15,
            "dexterity": 15,
            "intelligence": 10,
            "fortune": 10,
            "will": 5,
            "tolerance": 5,
        }
        _default_attrs = Attributes.from_player_allocation(**_default_alloc)
        _default_hp, _default_mp = calculate_derived_vitals(_default_attrs)
        _starter = service._safe_generate_skill(
            context="角色「艾伦」的初始招牌技能。简介：曾在灰雾边陲服役的流浪剑士，擅长正面交锋与野外求生。",
            preferred_attr="strength",
        )
        store.save_character_profile(
            {
                "profile_id": "char_default_allen",
                "name": "艾伦",
                "bio": "曾在灰雾边陲服役的流浪剑士，擅长正面交锋与野外求生。",
                "allocation": _default_alloc,
                "attributes": _default_attrs.model_dump(),
                "max_hp": _default_hp,
                "max_mp": _default_mp,
                "starter_skill": _starter.model_dump(mode="json"),
            }
        )

    if not store.list_llm_configs():
        env_key = os.getenv("LLM_API_KEY", "").strip()
        if env_key:
            store.save_llm_config(
                {
                    "config_id": "llm_env_default",
                    "name": "默认配置 (.env)",
                    "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
                    "model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
                    "api_key": env_key,
                    "temperature": float(os.getenv("LLM_TEMPERATURE", "0.7")),
                    "is_active": True,
                }
            )


def _emit_stream(payload: dict) -> None:
    """向 LangGraph custom 流推送数据（供 FastAPI SSE 实时转发；invoke 模式下自动忽略）"""
    try:
        get_stream_writer()(payload)
    except Exception:
        pass


def _parse_json(raw: str) -> Any:
    """清理模型偶发输出的 ```json 代码块围栏并解析"""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    return json.loads(text)


def _validate_planned_action(raw: str) -> dict[str, Any]:
    """解析并用 Pydantic 校验 LLM 规划出的动作字典"""
    parsed = _parse_json(raw)
    if not isinstance(parsed, dict):
        raise ValueError("动作规划输出必须是 JSON 对象")
    validated = PlannedAction.model_validate(parsed)
    data = validated.model_dump(exclude_none=True, exclude_defaults=True)
    data["type"] = validated.type
    return data


def _get_recent_history(limit: int = 6) -> list[dict[str, str]]:
    """读取最近若干轮剧情对话，作为 DM 与规划器的短期记忆"""
    logs = store.list_narrative_logs(limit=limit, recent_only=True)
    return [
        {"role": item["role"], "text": str(item.get("text", ""))[:260]}
        for item in logs
        if item.get("text")
    ]


def _compact_snapshot_for_narrator(snapshot: dict[str, Any]) -> dict[str, Any]:
    """精简传给叙事 LLM 的快照（去除 all_nodes 等冗余字段，节省大量 Token）"""
    player = snapshot.get("player") or {}
    return {
        "game_status": snapshot.get("game_status", "playing"),
        "current_node": snapshot.get("current_node"),
        "can_move": snapshot.get("can_move", True),
        "move_lock_reason": snapshot.get("move_lock_reason"),
        "neighbors": [
            {
                "node_id": n.get("node_id"),
                "node_name": n.get("node_name"),
                "node_type": n.get("node_type"),
                "is_locked": n.get("is_locked", False),
            }
            for n in (snapshot.get("neighbors") or [])
        ],
        "node_enemies": [
            {
                "entity_id": e.get("entity_id"),
                "name": e.get("name"),
                "hp": e.get("hp"),
                "max_hp": e.get("max_hp"),
                "is_alive": e.get("is_alive"),
                "status_effects": e.get("status_effects", []),
            }
            for e in (snapshot.get("node_enemies") or [])
        ],
        "node_npcs": snapshot.get("node_npcs", []),
        "player": {
            "name": player.get("name"),
            "hp": player.get("hp"),
            "max_hp": player.get("max_hp"),
            "mp": player.get("mp"),
            "max_mp": player.get("max_mp"),
            "is_alive": player.get("is_alive"),
            "status_effects": player.get("status_effects", []),
            "extra_dice": player.get("extra_dice", []),
        },
    }


def generate_action_suggestions(snapshot: dict, recent_narrative: str = "") -> list[str]:
    """根据当前世界上下文与最新叙事，由 LLM 动态生成 3 条行动灵感"""
    llm = _get_llm()
    player = snapshot.get("player") or {}
    inv_items = [
        p["item"]["name"]
        for p in ((player.get("inventory") or {}).get("items") or [])
    ]
    payload = {
        "world_meta": snapshot.get("world_meta"),
        "current_node": snapshot.get("current_node"),
        "can_move": snapshot.get("can_move", True),
        "move_lock_reason": snapshot.get("move_lock_reason"),
        "neighbors": snapshot.get("neighbors", []),
        "alive_enemies": [
            {"name": e["name"], "hp": e["hp"], "max_hp": e["max_hp"]}
            for e in (snapshot.get("node_enemies") or [])
            if e.get("is_alive")
        ],
        "player_hp": f"{player.get('hp', 0)}/{player.get('max_hp', 0)}",
        "inventory_items": inv_items,
        "recent_narrative": recent_narrative[-300:] if recent_narrative else "",
    }
    resp = llm.invoke(
        [
            SystemMessage(content=SUGGESTION_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
    )
    parsed = _parse_json(str(resp.content))
    if isinstance(parsed, list):
        return [str(x).strip() for x in parsed if str(x).strip()][:4]
    return []


def _format_status_header(snapshot: dict) -> str:
    node = snapshot["current_node"]
    player = snapshot["player"]
    node_label = NODE_TYPE_LABEL.get(node["node_type"], node["node_type"])
    evt = node.get("active_event")
    evt_str = ""
    if evt:
        evt_label = EVENT_TYPE_LABEL.get(evt.get("event_type", ""), evt.get("event_type", ""))
        evt_status = "已结束" if node.get("event_resolved") else "进行中"
        evt_str = f" | 随机事件: {evt.get('title', '')}({evt_label}·{evt_status})"
    neighbors_str = " / ".join(
        f"{n['node_name']}({NODE_TYPE_LABEL.get(n['node_type'], n['node_type'])})"
        for n in snapshot["neighbors"]
    )
    enemies = snapshot.get("node_enemies") or []
    enemy_str = ""
    if enemies:
        alive_str = ", ".join(
            f"{e['name']}({'HP ' + str(e['hp']) + '/' + str(e['max_hp']) if e['is_alive'] else '已死亡'})"
            for e in enemies
        )
        enemy_str = f" | 遭遇敌人: {alive_str}"
    return (
        f"【{node['node_name']} · {node_label}】"
        f" 玩家HP:{player['hp']}/{player['max_hp']} 额外骰:{player['extra_dice']}"
        f"{evt_str}{enemy_str}\n"
        f"相邻区域: {neighbors_str}"
    )


def retrieve_rag_node(state: GameState) -> dict:
    """回合起始节点：初始化追踪上下文，并针对世界观、NPC 资料与历史剧情执行 RAG 检索"""
    t0 = time.perf_counter()
    trace_id = state.get("trace_id") or f"tr_{uuid.uuid4().hex[:10]}"
    user_input = state.get("user_input", "").strip()
    snapshot = service.get_snapshot()
    cur_node = snapshot.get("current_node") or {}
    rag_query = f"{user_input} {cur_node.get('node_name', '')}".strip()
    rag_hits = retrieve_game_context(
        store,
        query=rag_query,
        world_meta=snapshot.get("world_meta") or {},
        top_k=4,
    )
    rag_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "trace_id": trace_id,
        "turn_started_at": state.get("turn_started_at") or time.perf_counter(),
        "active_input": user_input,
        "max_steps": min(3, max(1, int(state.get("max_steps") or MAX_AGENT_STEPS))),
        "step_count": 0,
        "snapshot": snapshot,
        "rag_hits": rag_hits,
        "rolls": [],
        "state_changes": [],
        "steps": [],
        "plan_attempts": [],
        "validation_errors": [],
        "retry_count": 0,
        "fallback_used": False,
        "fallback_reason": None,
        "status": "ok",
        "model_error_message": None,
        "pending_confirmation": None,
        "timings_ms": {"rag_ms": rag_ms, "plan_ms": 0, "execute_ms": 0, "narrate_ms": 0},
    }


def plan_node(state: GameState) -> dict:
    """由 LLM 把玩家的自由输入映射为确定性原子动作（带完整追踪、校验重试、降级与模型失败区分）"""
    t0 = time.perf_counter()
    user_input = (state.get("active_input") or state.get("user_input") or "").strip()
    snapshot = service.get_snapshot()
    prior_steps = list(state.get("steps") or [])
    rag_hits = list(state.get("rag_hits") or [])
    plan_attempts = list(state.get("plan_attempts") or [])
    validation_errors = list(state.get("validation_errors") or [])
    retry_count = int(state.get("retry_count") or 0)
    timings = dict(state.get("timings_ms") or {"rag_ms": 0, "plan_ms": 0, "execute_ms": 0, "narrate_ms": 0})

    player = snapshot.get("player") or {}
    inv_items = [
        {
            "item_id": p["item"]["item_id"],
            "name": p["item"]["name"],
            "item_type": p["item"].get("item_type", "gear"),
            "description": p["item"].get("description", ""),
            "heal_hp": p["item"].get("heal_hp", 0),
            "heal_mp": p["item"].get("heal_mp", 0),
            "key_tag": p["item"].get("key_tag"),
        }
        for p in ((player.get("inventory") or {}).get("items") or [])
    ]
    payload = {
        "current_node": snapshot["current_node"],
        "neighbors": snapshot["neighbors"],
        "node_enemies": snapshot["node_enemies"],
        "node_npcs": snapshot.get("node_npcs", []),
        "player_mp": player.get("mp", 0),
        "player_skills": player.get("skills", []),
        "player_inventory": inv_items,
        "prior_steps": [
            {"action": s.get("action"), "ok": s.get("ok"), "summary": s.get("summary")}
            for s in prior_steps
        ],
        "rag_hits": [
            {"source": h["source_label"], "content": h["content"][:140]}
            for h in rag_hits[:3]
        ],
        "recent_history": _get_recent_history(limit=4),
        "user_input": user_input,
    }
    messages = [
        SystemMessage(content=PLANNER_PROMPT),
        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
    ]

    action: dict[str, Any] = {"type": "wait"}
    raw_output = ""
    fallback_used = False
    fallback_reason: str | None = None
    status = state.get("status") or "ok"
    model_error_message: str | None = None

    try:
        llm = _get_llm()
        resp = llm.invoke(messages)
        raw_output = str(resp.content)
        action = _validate_planned_action(raw_output)
        if action.get("type") == "wait":
            fallback_reason = "wait_intent"
        plan_attempts.append(
            {
                "step": len(prior_steps) + 1,
                "attempt": 1,
                "raw_output": raw_output[:400],
                "parsed_action": action,
                "ok": True,
            }
        )
    except (json.JSONDecodeError, ValidationError, ValueError) as first_err:
        err_msg = str(first_err)
        validation_errors.append(err_msg)
        retry_count += 1
        plan_attempts.append(
            {
                "step": len(prior_steps) + 1,
                "attempt": 1,
                "raw_output": raw_output[:400],
                "error": err_msg,
                "ok": False,
            }
        )
        logger.warning("plan_node 首次输出解析失败，尝试自动修复重试: %s", first_err)
        try:
            repair_resp = llm.invoke(
                [
                    *messages,
                    HumanMessage(
                        content=(
                            f"你上一次输出不合法（错误：{first_err}，原输出：{raw_output[:200]}）。"
                            '请严格只返回一个合法 JSON 对象，不要包含任何多余文字或代码块；若无法确定则返回 {"type": "wait"}。'
                        )
                    ),
                ]
            )
            repair_raw = str(repair_resp.content)
            action = _validate_planned_action(repair_raw)
            if action.get("type") == "wait":
                fallback_reason = "wait_intent"
            plan_attempts.append(
                {
                    "step": len(prior_steps) + 1,
                    "attempt": 2,
                    "raw_output": repair_raw[:400],
                    "parsed_action": action,
                    "ok": True,
                }
            )
        except (json.JSONDecodeError, ValidationError, ValueError) as second_err:
            err2 = str(second_err)
            validation_errors.append(err2)
            fallback_used = True
            fallback_reason = "validation_fallback"
            status = "degraded_fallback"
            action = {"type": "wait"}
            plan_attempts.append(
                {
                    "step": len(prior_steps) + 1,
                    "attempt": 2,
                    "error": err2,
                    "fallback": "wait",
                    "ok": False,
                }
            )
            logger.warning("plan_node 重试校验仍失败，安全降级为 wait 动作: %s", second_err)
        except Exception as llm_retry_err:
            err2 = str(llm_retry_err)
            fallback_used = True
            fallback_reason = "model_error"
            status = "model_error"
            model_error_message = f"模型调用失败：{err2}"
            action = {"type": "wait"}
            plan_attempts.append(
                {
                    "step": len(prior_steps) + 1,
                    "attempt": 2,
                    "error": err2,
                    "ok": False,
                }
            )
    except Exception as llm_err:
        err_msg = str(llm_err)
        fallback_used = True
        fallback_reason = "model_error"
        status = "model_error"
        model_error_message = f"模型调用失败：{err_msg}"
        action = {"type": "wait"}
        plan_attempts.append(
            {
                "step": len(prior_steps) + 1,
                "attempt": 1,
                "error": err_msg,
                "ok": False,
            }
        )
        logger.error("plan_node 调用 LLM 异常: %s", llm_err)

    timings["plan_ms"] = int(timings.get("plan_ms", 0)) + int((time.perf_counter() - t0) * 1000)
    return {
        "action": action,
        "snapshot": snapshot,
        "plan_attempts": plan_attempts,
        "validation_errors": validation_errors,
        "retry_count": retry_count,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "status": status,
        "model_error_message": model_error_message,
        "timings_ms": timings,
    }


def _summarize_step_result(action: dict[str, Any], result: dict[str, Any] | None) -> str:
    if not result:
        return "无返回"
    if "error" in result:
        return f"规则拦截：{result['error']}"
    atype = action.get("type")
    if atype == "move":
        node_name = (result.get("current_node") or {}).get("node_name", "")
        return f"移动到【{node_name}】"
    if atype == "unlock":
        return f"使用「{result.get('used_key_name', '')}」解锁【{result.get('target_node_name', '')}】"
    if atype == "use_item":
        return f"使用【{result.get('item_name', '')}】(HP+{result.get('healed_hp', 0)}, MP+{result.get('healed_mp', 0)})"
    if atype in ("attack", "cast_skill"):
        return f"造成伤害 {result.get('damage', 0)}，MP 消耗 {result.get('mp_cost', 0)}"
    if atype == "talk_npc":
        return f"与【{result.get('npc_name', '')}】对话"
    if atype == "rest":
        return f"休整恢复(HP+{result.get('healed_hp', 0)}, MP+{result.get('healed_mp', 0)})"
    if atype == "attribute_check":
        outcome = (result.get("roll_result") or {}).get("outcome", "")
        return f"{result.get('attr_name', '')}检定：{outcome}"
    return str(atype)


def execute_node(state: GameState) -> dict:
    """调用 GameService 执行确定性裁决，记录单步耗时并累计多步 rolls 与 state_changes"""
    t0 = time.perf_counter()
    action = state.get("action")
    if not isinstance(action, dict):
        action = {"type": "invalid"}
    action_type = action.get("type")
    before = service.get_snapshot()
    timings = dict(state.get("timings_ms") or {"rag_ms": 0, "plan_ms": 0, "execute_ms": 0, "narrate_ms": 0})
    all_rolls = list(state.get("rolls") or [])
    all_changes = list(state.get("state_changes") or [])
    steps = list(state.get("steps") or [])
    step_count = int(state.get("step_count") or 0) + 1
    status = state.get("status") or "ok"

    # 若规划器因模型异常失败，绝不假装执行 wait，直接透出模型失败反馈
    if state.get("fallback_reason") == "model_error":
        err_msg = state.get("model_error_message") or "模型调用失败，请稍后重试"
        err_result = {"error": err_msg, "failure_kind": "model_error"}
        steps.append(
            {
                "step_index": step_count,
                "action": action,
                "ok": False,
                "summary": err_msg,
                "duration_ms": 0,
            }
        )
        _emit_stream(
            {
                "type": "turn_result",
                "action": action,
                "rolls": all_rolls,
                "state_changes": all_changes,
                "result": err_result,
                "rag_hits": state.get("rag_hits", []),
                "status": "model_error",
                "fallback_reason": "model_error",
            }
        )
        return {
            "step_count": step_count,
            "result": err_result,
            "rolls": all_rolls,
            "state_changes": all_changes,
            "steps": steps,
            "snapshot": before,
            "status": "model_error",
            "timings_ms": timings,
        }

    result: dict[str, Any] | None = None
    step_ok = True
    try:
        if action_type == "move":
            target = action.get("target")
            if not target or not isinstance(target, str):
                raise ValueError("移动动作缺少有效的目标节点 ID")
            result = service.move_to(target)
        elif action_type == "attack":
            target = action.get("target")
            if not target or not isinstance(target, str):
                raise ValueError("攻击动作缺少有效的目标敌人 ID")
            result = service.attack(
                "player_1",
                target,
                attr_name=str(action.get("attr_name", "strength")),
            )
        elif action_type == "cast_skill":
            skill_ref = str(action.get("skill_id") or "").strip()
            if not skill_ref:
                raise ValueError("释放技能动作缺少有效的 skill_id")
            raw_target = action.get("target")
            result = service.cast_skill(
                skill_ref=skill_ref,
                target_id=str(raw_target) if isinstance(raw_target, str) and raw_target.strip() else None,
            )
        elif action_type == "attribute_check":
            raw_eff = action.get("success_effect")
            result = service.attribute_check(
                attr_name=str(action.get("attr_name", "fortune")),
                intent_summary=str(action.get("intent_summary", state.get("user_input", ""))),
                success_effect=raw_eff if isinstance(raw_eff, dict) else None,
            )
        elif action_type == "rest":
            result = service.town_rest("player_1")
        elif action_type == "use_item":
            item_ref = str(action.get("item_id") or action.get("target") or "").strip()
            if not item_ref:
                raise ValueError("使用道具动作缺少有效的道具名称或 ID")
            result = service.use_item(item_ref)
        elif action_type == "unlock":
            raw_target = action.get("target")
            result = service.unlock_target(
                target_node_id=str(raw_target) if isinstance(raw_target, str) and raw_target.strip() else None
            )
        elif action_type == "talk_npc":
            npc_ref = str(action.get("npc_id") or action.get("target") or "").strip()
            result = service.talk_npc(
                npc_ref=npc_ref,
                topic=str(action.get("topic") or state.get("user_input", "")),
            )
        elif action_type == "wait":
            result = {
                "action": "wait",
                "wait_reason": state.get("fallback_reason") or "wait_intent",
            }
        else:
            raise ValueError(
                f"无法识别的动作类型: {action_type!r}，仅支持 move / attack / cast_skill / attribute_check / rest / use_item / unlock / talk_npc / wait"
            )
    except (ValueError, ConcurrencyError) as e:
        step_ok = False
        status = "rule_rejected" if status == "ok" else status
        result = {"error": str(e)}

    after = service.get_snapshot()
    exec_ms = int((time.perf_counter() - t0) * 1000)
    timings["execute_ms"] = int(timings.get("execute_ms", 0)) + exec_ms

    step_rolls = extract_rolls(result) if step_ok else []
    step_changes = diff_snapshots(before, after) if step_ok else []
    all_rolls.extend(step_rolls)
    all_changes.extend(step_changes)
    steps.append(
        {
            "step_index": step_count,
            "action": action,
            "ok": step_ok,
            "summary": _summarize_step_result(action, result),
            "duration_ms": exec_ms,
        }
    )

    _emit_stream(
        {
            "type": "turn_result",
            "action": action,
            "rolls": all_rolls,
            "state_changes": all_changes,
            "result": result,
            "rag_hits": state.get("rag_hits", []),
            "status": status,
            "fallback_reason": state.get("fallback_reason"),
            "step_count": step_count,
        }
    )
    return {
        "step_count": step_count,
        "result": result,
        "rolls": all_rolls,
        "state_changes": all_changes,
        "steps": steps,
        "snapshot": after,
        "status": status,
        "timings_ms": timings,
    }


def evaluate_next_node(state: GameState) -> dict:
    """
    有边界多步决策评估节点：
    - 严格受 max_steps 上限约束（默认 2 步，绝不无限循环）
    - 若动作失败、未请求继续、或游戏结束，直接进入叙事
    - 若下一步涉及高危战斗/首领节点或玩家低血量风险，暂停自动续步并生成玩家确认点
    """
    step_count = int(state.get("step_count") or 1)
    max_steps = int(state.get("max_steps") or MAX_AGENT_STEPS)
    action = state.get("action") or {}
    result = state.get("result") or {}
    snapshot = state.get("snapshot") or {}

    if (
        step_count >= max_steps
        or state.get("status") in ("model_error", "degraded_fallback", "rule_rejected")
        or "error" in result
        or snapshot.get("game_status") in ("victory", "defeat")
        or not action.get("continue_after")
    ):
        return {"next_route": "narrate"}

    follow_up = str(action.get("follow_up_hint") or "").strip()
    if not follow_up:
        return {"next_route": "narrate"}

    player = snapshot.get("player") or {}
    hp = int(player.get("hp") or 0)
    max_hp = max(1, int(player.get("max_hp") or 1))
    low_hp = hp / max_hp < 0.35

    # 检查下一步是否涉及高危战斗节点/首领节点，若是则停在玩家确认点
    risky_neighbor = None
    for nb in snapshot.get("neighbors") or []:
        nb_name = str(nb.get("node_name") or "")
        nb_id = str(nb.get("node_id") or "")
        if (nb_name and nb_name in follow_up) or (nb_id and nb_id in follow_up):
            if nb.get("is_boss_node") or nb.get("node_type") == "combat":
                risky_neighbor = nb
                break

    if risky_neighbor is not None or low_hp:
        reason = (
            f"目标【{risky_neighbor['node_name']}】为高危战斗/首领区域"
            if risky_neighbor is not None
            else f"当前生命值偏低（{hp}/{max_hp}）"
        )
        confirmation = {
            "prompt": f"已完成前置动作，但{reason}，是否继续执行「{follow_up}」？",
            "suggested_input": follow_up,
        }
        return {
            "next_route": "narrate",
            "pending_confirmation": confirmation,
        }

    # 安全续步：将下一步意图交给 plan_node 基于最新快照重新规划
    return {
        "next_route": "plan",
        "active_input": follow_up,
    }


def _route_after_evaluate(state: GameState) -> Literal["plan", "narrate"]:
    return "plan" if state.get("next_route") == "plan" else "narrate"


def get_active_narrator_prompt() -> str:
    """读取用户自定义的 DM 叙事提示词（未设置时返回系统默认提示词）"""
    custom = store.get_setting("narrator_prompt")
    if custom and custom.strip():
        return custom.strip()
    return NARRATOR_PROMPT


def _build_and_persist_trace(state: GameState, narrate_ms: int) -> dict[str, Any]:
    timings = dict(state.get("timings_ms") or {})
    timings["narrate_ms"] = narrate_ms
    started = state.get("turn_started_at")
    total_ms = (
        int((time.perf_counter() - started) * 1000)
        if isinstance(started, (int, float))
        else sum(int(v) for v in timings.values())
    )
    trace = {
        "trace_id": state.get("trace_id") or f"tr_{uuid.uuid4().hex[:10]}",
        "user_input": state.get("user_input", ""),
        "status": state.get("status", "ok"),
        "fallback_used": bool(state.get("fallback_used", False)),
        "fallback_reason": state.get("fallback_reason"),
        "retry_count": int(state.get("retry_count") or 0),
        "validation_errors": list(state.get("validation_errors") or []),
        "step_count": int(state.get("step_count") or 0),
        "max_steps": int(state.get("max_steps") or MAX_AGENT_STEPS),
        "steps": list(state.get("steps") or []),
        "plan_attempts": list(state.get("plan_attempts") or []),
        "rag_hits": list(state.get("rag_hits") or []),
        "pending_confirmation": state.get("pending_confirmation"),
        "timings_ms": timings,
        "total_ms": total_ms,
        "model_info": _get_active_model_info(),
    }
    try:
        store.save_agent_trace(trace)
    except Exception as exc:
        logger.warning("保存 agent_trace 失败: %s", exc)
    return trace


def narrate_node(state: GameState) -> dict:
    """由 LLM 结合世界观 + RAG 检索资料 + 真实裁决结果流式生成叙事，并落盘 Agent 追踪"""
    t0 = time.perf_counter()
    snapshot = state["snapshot"]
    header = _format_status_header(snapshot)

    # 若规划器阶段模型调用失败，直接向玩家明确反馈，不掩盖为“角色等待”
    if state.get("fallback_reason") == "model_error":
        err_story = (
            f"【模型调用失败】{state.get('model_error_message') or '无法连接大语言模型'}。"
            "本次未执行任何游戏动作，请检查模型配置或稍后重试。"
        )
        _emit_stream({"type": "narrative_delta", "delta": err_story})
        trace = _build_and_persist_trace(state, int((time.perf_counter() - t0) * 1000))
        _emit_stream({"type": "agent_trace", "trace": trace})
        return {"reply": f"{header}\n---\n{err_story}", "trace": trace}

    if state.get("fallback_reason") == "validation_fallback":
        degraded_story = (
            "【规划降级提示】模型未能输出合法动作指令，系统已安全降级为原地观察（未消耗状态），"
            "请换一种更明确的说法重试。"
        )
        _emit_stream({"type": "narrative_delta", "delta": degraded_story})
        trace = _build_and_persist_trace(state, int((time.perf_counter() - t0) * 1000))
        _emit_stream({"type": "agent_trace", "trace": trace})
        return {"reply": f"{header}\n---\n{degraded_story}", "trace": trace}

    world_meta = snapshot.get("world_meta") or {}
    base_narrator_prompt = get_active_narrator_prompt()
    dynamic_system_prompt = (
        f"{base_narrator_prompt}\n\n"
        f"【当前世界观背景】({world_meta.get('genre', '暗黑奇幻')} · {world_meta.get('title', '')})\n"
        f"{world_meta.get('background_prompt', '')}\n"
        f"【本局游戏目标】{world_meta.get('goal', '')}\n"
        f"【节点事件说明】若本回合 result 中包含 triggered_event，请顺带交代玩家抵达新节点后触发的该随机事件；若 result 中包含 applied_effect，请明确写出成功施加的状态效果（如破甲、致盲、动摇等）；若 result 中包含 enemy_turns，请如实写出每个敌人采取的具体招式（action_label）及其造成的伤害、回血或异常状态；若 action 为 cast_skill，请写出消耗魔力施放技能的画面与效果；若 result 中包含 learned_skill 或 pending_skill，请顺带写出玩家从刚才的经历中领悟了该新技能；若 steps 包含多步动作，请连贯叙述每一步结果；若 result 中包含 victory 为 true，请以简洁有力的终局收束交代玩家击败首领、完成本局目标；若 action 为 talk_npc，请严格依据 result 与 rag_hits 中的 NPC 档案回应玩家。"
    )
    payload = {
        "user_input": state.get("user_input"),
        "action": state.get("action"),
        "steps": state.get("steps", []),
        "result": state.get("result"),
        "rolls": state.get("rolls", []),
        "state_changes": state.get("state_changes", []),
        "rag_hits": state.get("rag_hits", []),
        "recent_history": _get_recent_history(limit=6),
        "pending_confirmation": state.get("pending_confirmation"),
        "snapshot": _compact_snapshot_for_narrator(snapshot),
    }

    chunks: list[str] = []
    try:
        llm = _get_llm()
        for chunk in llm.stream(
            [
                SystemMessage(content=dynamic_system_prompt),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
        ):
            delta = str(chunk.content or "")
            if delta:
                chunks.append(delta)
                _emit_stream({"type": "narrative_delta", "delta": delta})
        story = "".join(chunks).strip()
    except Exception as narr_err:
        logger.error("narrate_node 调用 LLM 失败: %s", narr_err)
        step_summaries = "；".join(s.get("summary", "") for s in (state.get("steps") or []) if s.get("summary"))
        story = f"【叙事模型调用失败，但规则结算已完成】{step_summaries or '本回合动作已落库'}（错误：{narr_err}）。"
        _emit_stream({"type": "narrative_delta", "delta": story})

    trace = _build_and_persist_trace(state, int((time.perf_counter() - t0) * 1000))
    _emit_stream({"type": "agent_trace", "trace": trace})
    return {"reply": f"{header}\n---\n{story}", "trace": trace}


builder = StateGraph(GameState)
builder.add_node("retrieve_rag", retrieve_rag_node)
builder.add_node("plan", plan_node)
builder.add_node("execute", execute_node)
builder.add_node("evaluate_next", evaluate_next_node)
builder.add_node("narrate", narrate_node)

builder.add_edge(START, "retrieve_rag")
builder.add_edge("retrieve_rag", "plan")
builder.add_edge("plan", "execute")
builder.add_edge("execute", "evaluate_next")
builder.add_conditional_edges(
    "evaluate_next",
    _route_after_evaluate,
    {"plan": "plan", "narrate": "narrate"},
)
builder.add_edge("narrate", END)

graph = builder.compile()
