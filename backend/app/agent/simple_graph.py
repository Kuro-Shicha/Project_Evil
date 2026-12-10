import json
import os
from pathlib import Path
from typing import Any, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.core.diff import diff_snapshots, extract_rolls
from app.database.store import GameStore
from app.services.game_services import GameService

# 加载 backend/.env
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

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
请根据【当前节点、当前触发的随机事件(active_event)、是否已结束(event_resolved)、相邻节点、存活敌人】和【玩家自由输入】，把玩家的行动映射到以下 5 种原子动作之一，并输出严格 JSON（不要加 markdown 代码块）：

规则说明：节点类型只影响随机事件生成概率，当前可执行什么动作完全取决于 current_node.active_event（事件类型：combat / encounter / rest）与 event_resolved 状态：
1. 移动场景（仅当 event_resolved 为 true 时才能离开当前节点；target 必须严格取自 neighbors 中的 node_id，未探索节点可能名为“未知区域 1A”等）：
   {"type": "move", "target": "目标node_id"}
2. 战斗攻击（仅当 active_event.event_type 为 "combat"、event_resolved 为 false 且有存活敌人时）：
   {"type": "attack", "target": "敌人entity_id", "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance"}
   （如挥剑砍选 strength，绕后偷袭选 dexterity，火球/法术选 intelligence，威慑选 will）
3. 自由属性检定（在未结束的 encounter / rest / combat 事件中尝试任意非直接砍杀的行动，如破解机关、撬锁、搜寻、交涉、潜行、试探等）：
   {"type": "attribute_check", "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance", "risk_level": "low|medium|high", "intent_summary": "一句话概括玩家行动"}
4. 休整恢复（仅当 active_event.event_type 为 "rest"、event_resolved 为 false 且玩家表示休息/治疗/恢复/整备时）：
   {"type": "rest"}
5. 纯观察/发呆/闲聊（无需检定、不改变状态）：
   {"type": "wait"}

严禁编造任何骰点或伤害数值。只返回合法 JSON。
"""

NARRATOR_PROMPT = """你是 TRPG 主持人，负责根据【真实执行结果】与【当前节点状态】用中文写出本回合发生的事实。

写作要求（严格遵守）：
1. 忠实反映真实骰点、伤害、血量和生死结果，绝不篡改数值；若动作被规则拦截，直接说明原因。
2. 只写具体动作、物理细节和环境反馈（声音、触感、动作结果），用短句，控制在 50~110 字。
3. 禁用以下 AI 套话与腔调：
   - 禁止“仿佛”“宛如”“似乎在诉说”“空气凝固”“寒意顺着脊背”“命运”“未知的挑战”等浮夸修辞；
   - 禁止“不仅……而且……”“然而”“与此同时”“值得注意的是”等论文/翻译腔连接词；
   - 禁止在结尾向玩家反问（如“你接下来打算怎么办？”）、禁止总结升华、禁止列选项。
4. 交代完本回合的直接后果就干脆结束。
5.在叙事中，绝对不要出现“敏捷检定94，大失败。生命52→37”这样的数值描述，数值只在 rolls 中体现，叙事中只写动作结果和环境反馈。
"""

SUGGESTION_PROMPT = """根据【当前世界观、节点状态、当前随机事件(active_event)、是否允许移动(can_move)、相邻节点、存活敌人、背包物品与最近叙事】，给出 3 条不同思路的玩家参考行动。

规则：
1. can_move 为 false 时，说明当前节点的随机事件尚未结束，3 条必须都针对解决当前随机事件（combat 针对战斗，rest 可休整或探索，encounter 针对化解当前遭遇），禁止建议离开当前节点。
2. can_move 为 true 时，说明当前节点的随机事件已结束且不会重复触发，3 条应以“前往不同相邻节点”为主。
3. 每条 6~16 个字，口语、直接写具体动作（如“撬开铁箱”“绕到背后砍一刀”“原地休整恢复”“前往迷雾森林”），禁止“我试图谨慎地……”这类翻译腔。
4. 只输出严格 JSON 字符串数组，不要加 markdown 代码块。
"""


class GameState(TypedDict, total=False):
    user_input: str             # 玩家自由输入的任何文本
    snapshot: dict              # 当前世界快照（含节点类型、描述、邻居、敌人、玩家状态）
    action: dict                # LLM 解析出的原子动作
    result: dict | None         # GameService 执行后的真实确定性结果
    rolls: list[dict]           # 解耦收集的判定过程与结果明细（供前端渲染 🎲 卡片）
    state_changes: list[dict]   # 前后快照自动 diff 出的属性/血量/状态变化列表
    reply: str                  # 最终输出给玩家的 DM 叙事


# 全局持久化和服务对象（落盘到 backend/data/game.db，重启与 F5 刷新不丢档）
BACKEND_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BACKEND_DIR / "data" / "game.db"
store = GameStore(f"sqlite:///{DB_PATH.as_posix()}")


def _get_llm() -> ChatOpenAI:
    """动态读取当前激活的 LLM 配置（前端热切换后立即生效，无需重启后端）"""
    active = store.get_active_llm_config()
    if active is not None and active.get("api_key", "").strip():
        return ChatOpenAI(
            api_key=active["api_key"],
            base_url=active["base_url"],
            model=active["model"],
            temperature=float(active.get("temperature", 0.7)),
        )

    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未检测到可用 LLM 配置，请在主界面的「LLM 模型配置」中添加并激活一个模型")
    return ChatOpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        temperature=0.7,
    )


service = GameService(store, llm_provider=_get_llm)
try:
    if store.get_world() is None:
        service.init_demo_world()
except Exception:
    # 兼容旧版表结构升级（如新增 meta 列）
    store.reset()
    service.init_demo_world()

# 首次启动自动种子化一条默认人物卡（若人物卡库为空）
if not store.list_character_profiles():
    store.save_character_profile(
        {
            "profile_id": "char_default_allen",
            "name": "艾伦",
            "bio": "曾在灰雾边陲服役的流浪剑士，擅长正面交锋与野外求生。",
            "allocation": {
                "strength": 15,
                "dexterity": 15,
                "intelligence": 10,
                "fortune": 10,
                "will": 5,
                "tolerance": 5,
            },
            "attributes": {
                "strength": 45,
                "dexterity": 45,
                "intelligence": 40,
                "fortune": 40,
                "will": 35,
                "tolerance": 35,
            },
            "max_hp": 95,
            "max_mp": 40,
        }
    )

# 首次启动自动从 .env 同步一条默认 LLM 配置到 SQLite（若配置库为空）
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


def plan_node(state: GameState) -> dict:
    """由 LLM 把玩家的自由输入映射为确定性原子动作"""
    user_input = state.get("user_input", "").strip()
    snapshot = service.get_snapshot()

    llm = _get_llm()
    payload = {
        "current_node": snapshot["current_node"],
        "neighbors": snapshot["neighbors"],
        "node_enemies": snapshot["node_enemies"],
        "user_input": user_input,
    }
    resp = llm.invoke(
        [
            SystemMessage(content=PLANNER_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
    )
    action = _parse_json(str(resp.content))
    return {"action": action, "snapshot": snapshot}


def execute_node(state: GameState) -> dict:
    """调用 GameService 执行确定性裁决，严格校验动作类型，并自动产出统一的 rolls 与 state_changes"""
    action = state.get("action")
    if not isinstance(action, dict):
        action = {"type": "invalid"}
    action_type = action.get("type")
    before = service.get_snapshot()
    result = None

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
        elif action_type == "attribute_check":
            result = service.attribute_check(
                attr_name=str(action.get("attr_name", "fortune")),
                risk_level=str(action.get("risk_level", "medium")),
                intent_summary=str(action.get("intent_summary", state.get("user_input", ""))),
            )
        elif action_type == "rest":
            result = service.town_rest("player_1")
        elif action_type == "wait":
            result = {"action": "wait"}
        else:
            raise ValueError(f"无法识别的动作类型: {action_type!r}，仅支持 move / attack / attribute_check / rest / wait")
    except ValueError as e:
        after = service.get_snapshot()
        err_result = {"error": str(e)}
        _emit_stream(
            {
                "type": "turn_result",
                "action": action,
                "rolls": [],
                "state_changes": [],
                "result": err_result,
            }
        )
        return {
            "result": err_result,
            "rolls": [],
            "state_changes": [],
            "snapshot": after,
        }

    after = service.get_snapshot()
    rolls = extract_rolls(result)
    changes = diff_snapshots(before, after)
    _emit_stream(
        {
            "type": "turn_result",
            "action": action,
            "rolls": rolls,
            "state_changes": changes,
            "result": result,
        }
    )
    return {
        "result": result,
        "rolls": rolls,
        "state_changes": changes,
        "snapshot": after,
    }


def get_active_narrator_prompt() -> str:
    """读取用户自定义的 DM 叙事提示词（未设置时返回系统默认提示词）"""
    custom = store.get_setting("narrator_prompt")
    if custom and custom.strip():
        return custom.strip()
    return NARRATOR_PROMPT


def narrate_node(state: GameState) -> dict:
    """由 LLM 结合当前剧本背景 + 状态栏 + 真实裁决结果流式生成叙事"""
    header = _format_status_header(state["snapshot"])
    llm = _get_llm()
    world_meta = state["snapshot"].get("world_meta") or {}
    base_narrator_prompt = get_active_narrator_prompt()
    dynamic_system_prompt = (
        f"{base_narrator_prompt}\n\n"
        f"【当前世界观背景】({world_meta.get('genre', '暗黑奇幻')} · {world_meta.get('title', '')})\n"
        f"{world_meta.get('background_prompt', '')}\n"
        f"【本局游戏目标】{world_meta.get('goal', '')}\n"
        f"【节点事件说明】若本回合 result 中包含 triggered_event，请顺带交代玩家抵达新节点后触发的该随机事件；若 result 中包含 enemy_turns，请如实写出敌方先手或反击造成的伤害；若遭遇事件检定失败且 event_resolved 为 false，请说明障碍尚未解除、仍需继续应对；若 event_resolved 为 true，可明确已扫清障碍可以离开。"
    )
    payload = {
        "user_input": state.get("user_input"),
        "action": state.get("action"),
        "result": state.get("result"),
        "rolls": state.get("rolls", []),
        "state_changes": state.get("state_changes", []),
        "snapshot": state.get("snapshot"),
    }
    chunks: list[str] = []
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
    return {"reply": f"{header}\n---\n{story}"}


builder = StateGraph(GameState)
builder.add_node("plan", plan_node)
builder.add_node("execute", execute_node)
builder.add_node("narrate", narrate_node)

builder.add_edge(START, "plan")
builder.add_edge("plan", "execute")
builder.add_edge("execute", "narrate")
builder.add_edge("narrate", END)

graph = builder.compile()

