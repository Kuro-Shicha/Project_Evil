import asyncio
import json
import logging
import os
import time
from typing import Any, Literal, TypedDict
import uuid

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableLambda
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from app.agent.prompts import NARRATOR_PROMPT, PLANNER_PROMPT, SUGGESTION_PROMPT
from app.core.diff import diff_snapshots, extract_rolls
from app.core.llm_utils import extract_text_content, strip_code_fence
from app.core.rag import extract_and_store_turn_facts, retrieve_game_context
from app.database.store import ConcurrencyError
from app.runtime import (
    ensure_initialized as _runtime_ensure_initialized,
    get_active_model_info as _get_active_model_info,
    get_active_narrator_prompt,
    get_llm as _get_llm,
    service,
    store,
)


def ensure_initialized() -> None:
    """兼容入口：委托 runtime.ensure_initialized 并透传模块级 store/service（便于单测 patch）"""
    _runtime_ensure_initialized(target_store=store, target_service=service)

logger = logging.getLogger(__name__)

# 有边界多步决策硬上限（默认 2 步，绝对不超过 3 步，严禁无限循环）
MAX_AGENT_STEPS = max(1, min(3, int(os.getenv("AGENT_MAX_STEPS", "2"))))


class SuccessEffectSpec(BaseModel):
    target: Literal["enemy", "self"] = "self"
    target_id: str | None = None
    name: str = ""
    attr: str = ""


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
    "town": "营火节点",
    "shop": "行商节点",
    "treasure": "遗物宝箱",
    "event": "奇遇节点",
    "combat": "战斗节点",
}

EVENT_TYPE_LABEL = {
    "combat": "战斗事件",
    "encounter": "遭遇事件",
    "rest": "营火整备",
    "shop": "行商交易",
    "treasure": "遗物宝箱",
}

# 各角色输出上限：留足空间兼容思考/推理模型（如 DeepSeek-R1 / Qwen3 / Gemini 思考模式），避免思考耗尽 token 导致 content 为空
PLANNER_MAX_TOKENS = 1600
SUGGESTION_MAX_TOKENS = 600
NARRATOR_MAX_TOKENS = 1200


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


def _emit_stream(payload: dict) -> None:
    """向 LangGraph custom 流推送数据（供 FastAPI SSE 实时转发；invoke 模式下自动忽略）"""
    try:
        get_stream_writer()(payload)
    except Exception:
        pass


def _parse_json(raw: str) -> Any:
    """清理模型偶发输出的 <think> 思考块、```json 围栏与前后杂文并解析"""
    cleaned = strip_code_fence(raw)
    if not cleaned:
        raise ValueError("LLM 返回空内容（可能因思考/推理 token 耗尽或接口返回空字符串）")
    return json.loads(cleaned)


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


def _build_suggestion_messages(snapshot: dict, recent_narrative: str = "") -> list[Any]:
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
    return [
        SystemMessage(content=SUGGESTION_PROMPT),
        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
    ]


def _parse_suggestion_list(raw_content: Any) -> list[str]:
    parsed = _parse_json(extract_text_content(raw_content))
    if isinstance(parsed, list):
        return [str(x).strip() for x in parsed if str(x).strip()][:4]
    return []


def generate_action_suggestions(snapshot: dict, recent_narrative: str = "") -> list[str]:
    """根据当前世界上下文与最新叙事，由 LLM 动态生成 3 条行动灵感（同步版本）"""
    llm = _get_llm()
    messages = _build_suggestion_messages(snapshot, recent_narrative)
    resp = llm.bind(max_tokens=SUGGESTION_MAX_TOKENS).invoke(messages)
    return _parse_suggestion_list(resp.content)


async def agenerate_action_suggestions(snapshot: dict, recent_narrative: str = "") -> list[str]:
    """根据当前世界上下文与最新叙事，由 LLM 异步生成 3 条行动灵感（非阻塞协程版本）"""
    llm = _get_llm()
    messages = _build_suggestion_messages(snapshot, recent_narrative)
    resp = await asyncio.wait_for(
        llm.bind(max_tokens=SUGGESTION_MAX_TOKENS).ainvoke(messages),
        timeout=30.0,
    )
    return _parse_suggestion_list(resp.content)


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
    """回合起始节点：初始化追踪上下文，并针对世界观、已探索 NPC 资料、世界书与历史剧情执行防剧透 Hybrid RAG 检索"""
    t0 = time.perf_counter()
    trace_id = state.get("trace_id") or f"tr_{uuid.uuid4().hex[:10]}"
    user_input = state.get("user_input", "").strip()
    snapshot = service.get_snapshot()
    cur_node = snapshot.get("current_node") or {}
    cur_node_id = str(cur_node.get("node_id") or "")
    npc_names = " ".join(
        str(n.get("name") or "") for n in (snapshot.get("node_npcs") or []) if n.get("name")
    )
    query_parts = [user_input, str(cur_node.get("node_name") or ""), npc_names]
    # 当玩家输入较短（可能含代词指代）时，拼接最近一条 DM 叙事末尾辅助语义召回
    if len(user_input) <= 12:
        recent = _get_recent_history(limit=2)
        if recent:
            query_parts.append(recent[-1]["text"][-80:])
    rag_query = " ".join(p for p in query_parts if p).strip()
    rag_hits = retrieve_game_context(
        store,
        query=rag_query,
        world_meta=snapshot.get("world_meta") or {},
        top_k=4,
        scope="player",
        current_node_id=cur_node_id,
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


def _prepare_plan_context(state: GameState) -> tuple[dict, list, list, list, int, dict, list[Any]]:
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
    return snapshot, prior_steps, plan_attempts, validation_errors, retry_count, timings, messages


def _build_repair_messages(messages: list[Any], first_err: Exception, raw_output: str) -> list[Any]:
    return [
        *messages,
        HumanMessage(
            content=(
                f"你上一次输出不合法（错误：{first_err}，原输出：{raw_output[:200]}）。"
                '请严格只返回一个合法 JSON 对象，不要包含任何多余文字或代码块；若无法确定则返回 {"type": "wait"}。'
            )
        ),
    ]


def plan_node(state: GameState) -> dict:
    """由 LLM 把玩家的自由输入映射为确定性原子动作（同步版本，供单测与离线评估使用）"""
    t0 = time.perf_counter()
    snapshot, prior_steps, plan_attempts, validation_errors, retry_count, timings, messages = (
        _prepare_plan_context(state)
    )

    action: dict[str, Any] = {"type": "wait"}
    raw_output = ""
    fallback_used = False
    fallback_reason: str | None = None
    status = state.get("status") or "ok"
    model_error_message: str | None = None

    first_finish_reason = None
    try:
        llm = _get_llm()
        resp = llm.bind(max_tokens=PLANNER_MAX_TOKENS).invoke(messages)
        first_finish_reason = (getattr(resp, "response_metadata", None) or {}).get("finish_reason")
        raw_output = extract_text_content(resp.content)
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
        logger.warning(
            "plan_node 首次输出解析失败，尝试自动修复重试: %s (finish_reason=%s, raw=%r)",
            first_err,
            first_finish_reason,
            raw_output[:120],
        )
        repair_raw = ""
        repair_finish_reason = None
        try:
            repair_resp = llm.bind(max_tokens=PLANNER_MAX_TOKENS).invoke(
                _build_repair_messages(messages, first_err, raw_output)
            )
            repair_finish_reason = (getattr(repair_resp, "response_metadata", None) or {}).get("finish_reason")
            repair_raw = extract_text_content(repair_resp.content)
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
                    "raw_output": repair_raw[:400],
                    "error": err2,
                    "fallback": "wait",
                    "ok": False,
                }
            )
            logger.warning(
                "plan_node 重试校验仍失败，安全降级为 wait 动作: %s (finish_reason=%s, raw=%r)",
                second_err,
                repair_finish_reason,
                repair_raw[:120],
            )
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


async def aplan_node(state: GameState) -> dict:
    """由 LLM 异步规划动作（原生 ainvoke 协程版本，供 SSE astream 使用）"""
    t0 = time.perf_counter()
    snapshot, prior_steps, plan_attempts, validation_errors, retry_count, timings, messages = (
        _prepare_plan_context(state)
    )

    action: dict[str, Any] = {"type": "wait"}
    raw_output = ""
    fallback_used = False
    fallback_reason: str | None = None
    status = state.get("status") or "ok"
    model_error_message: str | None = None

    first_finish_reason = None
    try:
        llm = _get_llm()
        resp = await llm.bind(max_tokens=PLANNER_MAX_TOKENS).ainvoke(messages)
        first_finish_reason = (getattr(resp, "response_metadata", None) or {}).get("finish_reason")
        raw_output = extract_text_content(resp.content)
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
        logger.warning(
            "aplan_node 首次输出解析失败，尝试自动修复重试: %s (finish_reason=%s, raw=%r)",
            first_err,
            first_finish_reason,
            raw_output[:120],
        )
        repair_raw = ""
        repair_finish_reason = None
        try:
            repair_resp = await llm.bind(max_tokens=PLANNER_MAX_TOKENS).ainvoke(
                _build_repair_messages(messages, first_err, raw_output)
            )
            repair_finish_reason = (getattr(repair_resp, "response_metadata", None) or {}).get("finish_reason")
            repair_raw = extract_text_content(repair_resp.content)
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
                    "raw_output": repair_raw[:400],
                    "error": err2,
                    "fallback": "wait",
                    "ok": False,
                }
            )
            logger.warning(
                "aplan_node 重试校验仍失败，安全降级为 wait 动作: %s (finish_reason=%s, raw=%r)",
                second_err,
                repair_finish_reason,
                repair_raw[:120],
            )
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
        logger.error("aplan_node 调用 LLM 异常: %s", llm_err)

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
    if atype == "attack":
        return f"造成伤害 {result.get('damage', 0)}，MP 消耗 {result.get('mp_cost', 0)}"
    if atype == "cast_skill":
        if result.get("defender_name"):
            return f"释放【{result.get('skill_name', '技能')}】造成伤害 {result.get('damage', 0)}，MP 消耗 {result.get('mp_cost', 0)}"
        eff_name = (result.get("applied_effect") or {}).get("name")
        extra = f"，获得「{eff_name}」" if eff_name else ""
        return f"释放【{result.get('skill_name', '技能')}】(HP+{result.get('healed_hp', 0)}{extra}，MP 消耗 {result.get('mp_cost', 0)})"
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
    - 严格受 max_steps 上限约束（默认 2 步）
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
        or isinstance((snapshot.get("scenario") or {}).get("pending_event"), dict)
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


def _prepare_narrate_inputs(state: GameState) -> tuple[dict, str, str | None, list[Any] | None]:
    snapshot = state["snapshot"]
    header = _format_status_header(snapshot)

    if state.get("fallback_reason") == "model_error":
        err_story = (
            f"【模型调用失败】{state.get('model_error_message') or '无法连接大语言模型'}。"
            "本次未执行任何游戏动作，请检查模型配置或稍后重试。"
        )
        return snapshot, header, err_story, None

    if state.get("fallback_reason") == "validation_fallback":
        degraded_story = (
            "【规划降级提示】模型未能输出合法动作指令，系统已安全降级为原地观察（未消耗状态），"
            "请换一种更明确的说法重试。"
        )
        return snapshot, header, degraded_story, None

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
    messages = [
        SystemMessage(content=dynamic_system_prompt),
        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
    ]
    return snapshot, header, None, messages


def _finalize_narrate(
    state: GameState,
    snapshot: dict,
    header: str,
    story: str,
    t0: float,
    *,
    extract_facts: bool = True,
) -> dict:
    if extract_facts:
        try:
            extract_and_store_turn_facts(
                store,
                action=state.get("action"),
                result=state.get("result"),
                snapshot=snapshot,
                story=story,
            )
        except Exception as mem_err:
            logger.warning("提炼 memory_facts 失败（已忽略）: %s", mem_err)

    trace = _build_and_persist_trace(state, int((time.perf_counter() - t0) * 1000))
    _emit_stream({"type": "agent_trace", "trace": trace})
    return {"reply": f"{header}\n---\n{story}", "trace": trace}


def narrate_node(state: GameState) -> dict:
    """由 LLM 结合世界观 + RAG 检索资料 + 真实裁决结果流式生成叙事（同步版本）"""
    t0 = time.perf_counter()
    snapshot, header, short_circuit_story, messages = _prepare_narrate_inputs(state)
    if short_circuit_story is not None or messages is None:
        story = short_circuit_story or ""
        _emit_stream({"type": "narrative_delta", "delta": story})
        return _finalize_narrate(state, snapshot, header, story, t0, extract_facts=False)

    chunks: list[str] = []
    try:
        llm = _get_llm()
        for chunk in llm.bind(max_tokens=NARRATOR_MAX_TOKENS).stream(messages):
            delta = extract_text_content(chunk.content)
            if delta:
                chunks.append(delta)
                _emit_stream({"type": "narrative_delta", "delta": delta})
        story = "".join(chunks).strip()
    except Exception as narr_err:
        logger.error("narrate_node 调用 LLM 失败: %s", narr_err)
        step_summaries = "；".join(s.get("summary", "") for s in (state.get("steps") or []) if s.get("summary"))
        story = f"【叙事模型调用失败，但规则结算已完成】{step_summaries or '本回合动作已落库'}（错误：{narr_err}）。"
        _emit_stream({"type": "narrative_delta", "delta": story})

    return _finalize_narrate(state, snapshot, header, story, t0)


async def anarrate_node(state: GameState) -> dict:
    """由 LLM 异步流式生成叙事（原生 astream 协程版本，支持断连取消与非阻塞 SSE 推送）"""
    t0 = time.perf_counter()
    snapshot, header, short_circuit_story, messages = _prepare_narrate_inputs(state)
    if short_circuit_story is not None or messages is None:
        story = short_circuit_story or ""
        _emit_stream({"type": "narrative_delta", "delta": story})
        return _finalize_narrate(state, snapshot, header, story, t0, extract_facts=False)

    chunks: list[str] = []
    try:
        llm = _get_llm()
        async for chunk in llm.bind(max_tokens=NARRATOR_MAX_TOKENS).astream(messages):
            delta = extract_text_content(chunk.content)
            if delta:
                chunks.append(delta)
                _emit_stream({"type": "narrative_delta", "delta": delta})
        story = "".join(chunks).strip()
    except Exception as narr_err:
        logger.error("anarrate_node 调用 LLM 失败: %s", narr_err)
        step_summaries = "；".join(s.get("summary", "") for s in (state.get("steps") or []) if s.get("summary"))
        story = f"【叙事模型调用失败，但规则结算已完成】{step_summaries or '本回合动作已落库'}（错误：{narr_err}）。"
        _emit_stream({"type": "narrative_delta", "delta": story})

    return _finalize_narrate(state, snapshot, header, story, t0)


builder = StateGraph(GameState)
builder.add_node("retrieve_rag", retrieve_rag_node)
builder.add_node("plan", RunnableLambda(plan_node, afunc=aplan_node))
builder.add_node("execute", execute_node)
builder.add_node("evaluate_next", evaluate_next_node)
builder.add_node("narrate", RunnableLambda(narrate_node, afunc=anarrate_node))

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
