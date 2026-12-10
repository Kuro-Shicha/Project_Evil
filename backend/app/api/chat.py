import json
from collections.abc import Iterator

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import generate_action_suggestions, graph, service, store


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ActionRequest(BaseModel):
    user_input: str = Field(..., min_length=1, description="玩家自由输入的动作文本")


class SuggestionRequest(BaseModel):
    recent_narrative: str = Field(default="", description="最近一段 DM 叙事文本")


def _stream_turn(user_input: str) -> Iterator[dict[str, str]]:
    """驱动 LangGraph 并通过 SSE 依次推送判定结果、属性变化、流式剧情与最新快照（持久化剧情记录，done 不阻塞于建议生成）"""
    narrative_parts: list[str] = []
    turn_rolls: list[dict] = []
    turn_changes: list[dict] = []
    rule_error: str | None = None

    try:
        store.append_narrative_log("player", user_input)
        for chunk in graph.stream({"user_input": user_input}, stream_mode="custom"):
            if not isinstance(chunk, dict):
                continue
            msg_type = chunk.get("type")
            if msg_type == "turn_result":
                turn_rolls = chunk.get("rolls", [])
                turn_changes = chunk.get("state_changes", [])
                raw_res = chunk.get("result")
                if isinstance(raw_res, dict) and isinstance(raw_res.get("error"), str):
                    rule_error = raw_res["error"]
                yield {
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
            elif msg_type == "narrative_delta":
                delta = chunk.get("delta", "")
                narrative_parts.append(delta)
                yield {
                    "event": "narrative_delta",
                    "data": json.dumps({"delta": delta}, ensure_ascii=False),
                }
            elif msg_type == "agent_trace":
                yield {
                    "event": "agent_trace",
                    "data": json.dumps(chunk.get("trace") or {}, ensure_ascii=False),
                }

        full_narrative = "".join(narrative_parts).strip()
        if full_narrative or turn_rolls or turn_changes or rule_error:
            store.append_narrative_log(
                "dm",
                full_narrative,
                rolls=turn_rolls,
                state_changes=turn_changes,
                rule_error=rule_error,
            )

        snapshot = service.get_snapshot()
        yield {
            "event": "snapshot",
            "data": json.dumps(snapshot, ensure_ascii=False),
        }

        # 立即推送 done 事件，避免阻塞等待额外的行动建议 LLM 调用（前端收到 done 后异步拉取建议）
        yield {
            "event": "done",
            "data": json.dumps(
                {"status": "completed", "version": snapshot["world"]["version"]},
                ensure_ascii=False,
            ),
        }
    except Exception as e:
        yield {
            "event": "error",
            "data": json.dumps({"message": str(e)}, ensure_ascii=False),
        }


@router.post("/action")
def submit_action(req: ActionRequest):
    """提交玩家自由动作，返回 SSE 实时事件流"""
    return EventSourceResponse(_stream_turn(req.user_input))


@router.post("/suggestions")
def get_dynamic_suggestions(req: SuggestionRequest):
    """根据当前世界快照与上下文，由 LLM 动态生成行动灵感"""
    snapshot = service.get_snapshot()
    try:
        suggestions = generate_action_suggestions(snapshot, req.recent_narrative)
        return {"suggestions": suggestions}
    except Exception:
        return {"suggestions": []}
