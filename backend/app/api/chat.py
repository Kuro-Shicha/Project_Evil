import json
from collections.abc import Iterator

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agent.simple_graph import graph, service


router = APIRouter(prefix="/api/chat", tags=["chat"])


class ActionRequest(BaseModel):
    user_input: str = Field(..., min_length=1, description="玩家自由输入的动作文本")


def _stream_turn(user_input: str) -> Iterator[dict[str, str]]:
    """驱动 LangGraph 并通过 SSE 依次推送判定结果、属性变化、流式剧情与最新快照"""
    try:
        for chunk in graph.stream({"user_input": user_input}, stream_mode="custom"):
            if not isinstance(chunk, dict):
                continue
            msg_type = chunk.get("type")
            if msg_type == "turn_result":
                # 推送统一解耦后的判定过程(rolls) + 属性变化(state_changes)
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
                # 推送打字机流式叙事片段
                yield {
                    "event": "narrative_delta",
                    "data": json.dumps({"delta": chunk.get("delta", "")}, ensure_ascii=False),
                }

        snapshot = service.get_snapshot()
        yield {
            "event": "snapshot",
            "data": json.dumps(snapshot, ensure_ascii=False),
        }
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
