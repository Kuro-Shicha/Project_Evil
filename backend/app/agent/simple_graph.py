import json
import os
from pathlib import Path
from typing import TypedDict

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

PLANNER_PROMPT = """你是一个 TRPG 规则路由助手（DM 裁判）。
请根据【当前节点类型、场景描述、相邻节点、存活敌人】和【玩家自由输入】，把玩家的创意行动映射到以下 5 种原子动作之一，并输出严格 JSON（不要加 markdown 代码块）：

1. 移动场景：{"type": "move", "target": "目标node_id"}
2. 战斗攻击（仅当前节点为 combat 且有存活敌人时）：
   {"type": "attack", "target": "敌人entity_id", "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance"}
   （如挥剑砍选 strength，绕后偷袭选 dexterity，火球/法术选 intelligence，威慑选 will）
3. 自由属性检定（玩家在事件/城镇/战斗中尝试任意非直接砍杀的创意行动，如爬树、烧藤蔓、撬锁、潜行、交涉、翻找线索等）：
   {"type": "attribute_check", "attr_name": "strength|dexterity|intelligence|fortune|will|tolerance", "risk_level": "low|medium|high", "intent_summary": "一句话概括玩家行动"}
4. 城镇休整（仅当前节点为 town 且玩家表示休息/治疗/恢复）：
   {"type": "rest"}
5. 纯观察/发呆/闲聊（无需检定、不改变状态）：
   {"type": "wait"}

严禁编造任何骰点或伤害数值。只返回合法 JSON。
"""

NARRATOR_PROMPT = """你是一位暗黑奇幻风格的 TRPG 地下城主（DM）。
要求：
1. 严格依据系统给出的【真实执行结果】与【当前节点状态】进行 60~130 字的中文叙事。
2. 绝不篡改骰点、伤害、血量或生死状态；若动作被规则拦截，如实向玩家说明原因。
3. 让玩家能清晰感受到当前节点的类型氛围（城镇安全区 / 开放式事件困境 / 紧张的战斗遭遇），不要强行给出死板菜单，鼓励玩家自由发挥。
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
service = GameService(store)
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


def _parse_json(raw: str) -> dict:
    """清理模型偶发输出的 ```json 代码块围栏并解析"""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    return json.loads(text)


def _format_status_header(snapshot: dict) -> str:
    node = snapshot["current_node"]
    player = snapshot["player"]
    node_label = NODE_TYPE_LABEL.get(node["node_type"], node["node_type"])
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
        f"{enemy_str}\n"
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
    """调用 GameService 执行确定性裁决，并自动产出统一的 rolls 与 state_changes"""
    action = state.get("action") or {"type": "wait"}
    action_type = action.get("type", "wait")
    before = service.get_snapshot()
    result = None

    try:
        if action_type == "move":
            result = service.move_to(action["target"])
        elif action_type == "attack":
            result = service.attack(
                "player_1",
                action.get("target", "enemy_1"),
                attr_name=action.get("attr_name", "strength"),
            )
        elif action_type == "attribute_check":
            result = service.attribute_check(
                attr_name=action.get("attr_name", "fortune"),
                risk_level=action.get("risk_level", "medium"),
                intent_summary=action.get("intent_summary", state.get("user_input", "")),
            )
        elif action_type == "rest":
            result = service.town_rest("player_1")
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


def narrate_node(state: GameState) -> dict:
    """由 LLM 结合当前剧本背景 + 状态栏 + 真实裁决结果流式生成叙事"""
    header = _format_status_header(state["snapshot"])
    llm = _get_llm()
    world_meta = state["snapshot"].get("world_meta") or {}
    dynamic_system_prompt = (
        f"{NARRATOR_PROMPT}\n\n"
        f"【当前世界观背景】({world_meta.get('genre', '暗黑奇幻')} · {world_meta.get('title', '')})\n"
        f"{world_meta.get('background_prompt', '')}\n"
        f"【本局游戏目标】{world_meta.get('goal', '')}"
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


if __name__ == "__main__":
    print("=== AI-TRPG 自由探索终端（输入 quit 退出）===")
    print(_format_status_header(service.get_snapshot()))
    print(service.get_snapshot()["current_node"]["description"])
    while True:
        cmd = input("\n你想做什么？> ").strip()
        if cmd.lower() in ("quit", "exit", "q"):
            break
        if not cmd:
            continue
        out = graph.invoke({"user_input": cmd})
        print("\n" + out["reply"])
