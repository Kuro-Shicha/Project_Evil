import asyncio
import json
from collections.abc import AsyncIterator, Iterator

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import (
    agenerate_action_suggestions,
    generate_action_suggestions,
    graph,
)
from app.runtime import service, store
from app.services.combat_log import build_minimal_combat_log


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ActionRequest(BaseModel):
    user_input: str = Field(..., min_length=1, description="玩家自由输入的动作文本")
    compact_log: bool = Field(
        default=False,
        description="战斗界面模式：完整流式输出 AI 叙事，但在主对话框仅持久化最简一行战斗记录",
    )


class SuggestionRequest(BaseModel):
    recent_narrative: str = Field(default="", description="最近一段 DM 叙事文本")


def _build_compact_combat_summary(
    user_input: str,
    action: dict | None,
    result: dict | None,
    state_changes: list[dict],
    rule_error: str | None,
) -> str:
    """将战斗中的任意 AI 回合（攻击/技能/道具/自由检定/喊话等）压缩为最简一行记录"""
    if rule_error:
        return f"{user_input[:24]} · 无效（{rule_error}）"

    action_type = str((action or {}).get("type") or "")
    if isinstance(result, dict):
        if action_type == "attack" or "defender_id" in result and "skill_id" not in result:
            return build_minimal_combat_log("attack", result)
        if action_type == "cast_skill" or "skill_id" in result:
            return build_minimal_combat_log("cast_skill", result)
        if action_type == "use_item" or "item_id" in result:
            return build_minimal_combat_log("use_item", result)

    # 其他自由战斗动作（如属性检定、交涉、等待等）
    deltas: list[str] = []
    for ch in state_changes:
        field = ch.get("field")
        delta = ch.get("delta")
        name = ch.get("entity_name") or ""
        if field in ("hp", "mp") and isinstance(delta, (int, float)) and delta != 0:
            sign = "+" if delta > 0 else ""
            deltas.append(f"{name}{field.upper()}{sign}{int(delta)}")
    tail = f" · {'、'.join(deltas[:4])}" if deltas else ""
    short_input = user_input.strip()
    if len(short_input) > 28:
        short_input = short_input[:28] + "…"
    return f"{short_input}{tail}"


def _handle_graph_chunk(
    chunk: dict,
    *,
    user_input: str,
    compact_log: bool,
    narrative_parts: list[str],
    state_acc: dict,
) -> dict[str, str] | None:
    msg_type = chunk.get("type")
    if msg_type == "turn_result":
        turn_rolls = chunk.get("rolls", [])
        turn_changes = chunk.get("state_changes", [])
        state_acc["turn_rolls"] = turn_rolls
        state_acc["turn_changes"] = turn_changes
        step_action = chunk.get("action") if isinstance(chunk.get("action"), dict) else None
        raw_res = chunk.get("result")
        step_res = raw_res if isinstance(raw_res, dict) else None
        step_err = step_res.get("error") if (step_res and isinstance(step_res.get("error"), str)) else None
        if step_err:
            state_acc["rule_error"] = step_err
        if compact_log:
            state_acc["step_summaries"].append(
                _build_compact_combat_summary(
                    user_input=user_input,
                    action=step_action,
                    result=step_res,
                    state_changes=turn_changes,
                    rule_error=step_err,
                )
            )
        return {
            "event": "turn_result",
            "data": json.dumps(
                {
                    "action": chunk.get("action"),
                    "rolls": turn_rolls,
                    "state_changes": turn_changes,
                    "result": raw_res,
                    "rag_hits": chunk.get("rag_hits", []),
                    "status": chunk.get("status", "ok"),
                    "fallback_reason": chunk.get("fallback_reason"),
                    "step_count": chunk.get("step_count", 1),
                },
                ensure_ascii=False,
            ),
        }
    if msg_type == "narrative_delta":
        delta = chunk.get("delta", "")
        narrative_parts.append(delta)
        return {
            "event": "narrative_delta",
            "data": json.dumps({"delta": delta}, ensure_ascii=False),
        }
    if msg_type == "agent_trace":
        return {
            "event": "agent_trace",
            "data": json.dumps(chunk.get("trace") or {}, ensure_ascii=False),
        }
    return None


def _build_tail_events(
    *,
    user_input: str,
    compact_log: bool,
    narrative_parts: list[str],
    state_acc: dict,
) -> list[dict[str, str]]:
    tail: list[dict[str, str]] = []
    full_narrative = "".join(narrative_parts).strip()
    turn_rolls = state_acc["turn_rolls"]
    turn_changes = state_acc["turn_changes"]
    step_summaries = state_acc["step_summaries"]
    rule_error = state_acc["rule_error"]

    if compact_log:
        summary = " → ".join(s for s in step_summaries if s) or user_input[:28]
        combat_log = store.append_narrative_log(
            "combat",
            summary,
            rolls=turn_rolls,
            state_changes=turn_changes,
            rule_error=rule_error if not step_summaries else None,
        )
        tail.append(
            {
                "event": "combat_log",
                "data": json.dumps(combat_log, ensure_ascii=False),
            }
        )
    elif full_narrative or turn_rolls or turn_changes or rule_error:
        store.append_narrative_log(
            "dm",
            full_narrative,
            rolls=turn_rolls,
            state_changes=turn_changes,
            rule_error=rule_error,
        )

    snapshot = service.get_snapshot()
    tail.append(
        {
            "event": "snapshot",
            "data": json.dumps(snapshot, ensure_ascii=False),
        }
    )
    tail.append(
        {
            "event": "done",
            "data": json.dumps(
                {"status": "completed", "version": snapshot["world"]["version"]},
                ensure_ascii=False,
            ),
        }
    )
    return tail


def _stream_turn(user_input: str, compact_log: bool = False) -> Iterator[dict[str, str]]:
    """同步版 SSE 事件流生成器（保留供离线单测直接调用）"""
    narrative_parts: list[str] = []
    state_acc: dict = {
        "turn_rolls": [],
        "turn_changes": [],
        "step_summaries": [],
        "rule_error": None,
    }
    try:
        if not compact_log:
            store.append_narrative_log("player", user_input)
        for chunk in graph.stream({"user_input": user_input}, stream_mode="custom"):
            if not isinstance(chunk, dict):
                continue
            evt = _handle_graph_chunk(
                chunk,
                user_input=user_input,
                compact_log=compact_log,
                narrative_parts=narrative_parts,
                state_acc=state_acc,
            )
            if evt is not None:
                yield evt

        for tail_evt in _build_tail_events(
            user_input=user_input,
            compact_log=compact_log,
            narrative_parts=narrative_parts,
            state_acc=state_acc,
        ):
            yield tail_evt
    except Exception as e:
        yield {
            "event": "error",
            "data": json.dumps({"message": str(e)}, ensure_ascii=False),
        }


async def _astream_turn(user_input: str, compact_log: bool = False) -> AsyncIterator[dict[str, str]]:
    """异步协程版 SSE 事件流：原生驱动 graph.astream，支持非阻塞并发与客户端断连自动取消"""
    narrative_parts: list[str] = []
    state_acc: dict = {
        "turn_rolls": [],
        "turn_changes": [],
        "step_summaries": [],
        "rule_error": None,
    }
    try:
        if not compact_log:
            store.append_narrative_log("player", user_input)
        async for chunk in graph.astream({"user_input": user_input}, stream_mode="custom"):
            if not isinstance(chunk, dict):
                continue
            evt = _handle_graph_chunk(
                chunk,
                user_input=user_input,
                compact_log=compact_log,
                narrative_parts=narrative_parts,
                state_acc=state_acc,
            )
            if evt is not None:
                yield evt

        for tail_evt in _build_tail_events(
            user_input=user_input,
            compact_log=compact_log,
            narrative_parts=narrative_parts,
            state_acc=state_acc,
        ):
            yield tail_evt
    except asyncio.CancelledError:
        raise
    except Exception as e:
        yield {
            "event": "error",
            "data": json.dumps({"message": str(e)}, ensure_ascii=False),
        }


@router.post("/action")
async def submit_action(req: ActionRequest):
    """提交玩家自由动作，返回异步 SSE 实时事件流"""
    return EventSourceResponse(_astream_turn(req.user_input, compact_log=req.compact_log))


@router.post("/suggestions")
async def get_dynamic_suggestions(req: SuggestionRequest):
    """根据当前世界快照与上下文，由 LLM 异步动态生成行动灵感"""
    snapshot = service.get_snapshot()
    try:
        suggestions = await agenerate_action_suggestions(snapshot, req.recent_narrative)
        return {"suggestions": suggestions}
    except Exception:
        return {"suggestions": []}
