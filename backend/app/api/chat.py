import json
from collections.abc import Iterator

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agent.simple_graph import generate_action_suggestions, graph, service


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ActionRequest(BaseModel):
    user_input: str = Field(..., min_length=1, description="玩家自由输入的动作文本")


class SuggestionRequest(BaseModel):
    recent_narrative: str = Field(default="", description="最近一段 DM 叙事文本")


def _stream_turn(user_input: str) -> Iterator[dict[str, str]]:
    """驱动 LangGraph 并通过 SSE 依次推送判定结果、属性变化、流式剧情、最新快照与动态行动灵感"""
    narrative_parts: list[str] = []
    try:
        for chunk in graph.stream({"user_input": user_input}, stream_mode="custom"):
            if not isinstance(chunk, dict):
                continue
            msg_type = chunk.get("type")
            if msg_type == "turn_result":
                yield {
                    "event": "turn_result",
                    "data": json.dumps(
                        {
                            "action": chunk.get("action"),
                            "rolls": chunk.get("rolls", []),
                            "state_changes": chunk.get("state_changes", []),
                            "result": chunk.get("result"),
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

        snapshot = service.get_snapshot()
        yield {
            "event": "snapshot",
            "data": json.dumps(snapshot, ensure_ascii=False),
        }

        # 根据最新上下文与刚刚生成的剧情，动态生成下一回合行动灵感
        try:
            suggestions = generate_action_suggestions(
                snapshot, recent_narrative="".join(narrative_parts)
            )
            yield {
                "event": "suggestions",
                "data": json.dumps({"suggestions": suggestions}, ensure_ascii=False),
            }
        except Exception:
            pass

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
