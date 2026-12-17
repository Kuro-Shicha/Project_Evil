from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.agent import graph
from app.api import chat as chat_api
from app.database.store import GameStore
from app.services.game_services import GameService


def _make_env(tmp_path: Path) -> tuple[GameStore, GameService]:
    db_path = tmp_path / "ai_test.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=None)
    svc.init_world(world_id="dark_forest")
    return store, svc


def test_narrative_logs_persist_and_reset(tmp_path: Path):
    store, _ = _make_env(tmp_path)

    store.append_narrative_log("player", "环顾四周")
    store.append_narrative_log("dm", "火炉噼啪作响。", rolls=[{"base_roll": 12}])
    store.append_narrative_log("player", "和酒馆老板聊聊")
    store.append_narrative_log("dm", "老汤姆压低声音指向北边。")

    full = store.list_narrative_logs(limit=10)
    assert len(full) == 4
    assert full[0]["role"] == "player"
    assert full[1]["rolls"] == [{"base_roll": 12}]

    recent = store.list_narrative_logs(limit=2, recent_only=True)
    assert [r["text"] for r in recent] == ["和酒馆老板聊聊", "老汤姆压低声音指向北边。"]

    store.reset()
    assert store.list_narrative_logs() == []


def test_plan_node_retries_invalid_json_and_falls_back_to_wait(tmp_path: Path):
    store, svc = _make_env(tmp_path)

    class _FakeLLMRepair:
        def __init__(self, responses: list[str]):
            self._responses = iter(responses)

        def bind(self, **_kwargs):
            return self

        def invoke(self, _messages):
            return SimpleNamespace(content=next(self._responses))

    # 1. 首次输出非法 JSON，重试返回合法动作
    llm_ok = _FakeLLMRepair(["not valid json", '{"type": "rest"}'])
    with (
        patch.object(graph, "store", store),
        patch.object(graph, "service", svc),
        patch.object(graph, "_get_llm", return_value=llm_ok),
    ):
        out = graph.plan_node({"user_input": "休息一下"})
    assert out["action"] == {"type": "rest"}

    # 2. 两次均非法（或不支持的动作类型）时安全降级为 wait，绝不崩溃
    llm_bad = _FakeLLMRepair(["{bad", '{"type": "fly_to_moon"}'])
    with (
        patch.object(graph, "store", store),
        patch.object(graph, "service", svc),
        patch.object(graph, "_get_llm", return_value=llm_bad),
    ):
        out2 = graph.plan_node({"user_input": "随便看看"})
    assert out2["action"] == {"type": "wait"}


def test_compact_snapshot_omits_all_nodes(tmp_path: Path):
    _, svc = _make_env(tmp_path)
    snap = svc.get_snapshot()
    assert "all_nodes" in snap

    compact = graph._compact_snapshot_for_narrator(snap)
    assert "all_nodes" not in compact
    assert compact["current_node"]["node_id"] == "node_1"
    assert compact["player"]["name"] == "无名旅者"
    assert compact["game_status"] == "playing"


def test_stream_turn_persists_history_and_does_not_block_done_on_suggestions(tmp_path: Path):
    store, svc = _make_env(tmp_path)

    def _fake_stream(_inputs, stream_mode="custom"):
        yield {
            "type": "turn_result",
            "action": {"type": "wait"},
            "rolls": [],
            "state_changes": [],
            "result": {"action": "wait"},
        }
        yield {"type": "narrative_delta", "delta": "壁炉火光摇曳。"}

    with (
        patch.object(chat_api, "store", store),
        patch.object(chat_api, "service", svc),
        patch.object(chat_api.graph, "stream", side_effect=_fake_stream),
        patch.object(chat_api, "generate_action_suggestions") as mock_sugg,
    ):
        events = list(chat_api._stream_turn("发呆"))

    event_names = [e["event"] for e in events]
    assert event_names == ["turn_result", "narrative_delta", "snapshot", "done"]
    mock_sugg.assert_not_called()

    logs = store.list_narrative_logs()
    assert len(logs) == 2
    assert logs[0]["role"] == "player" and logs[0]["text"] == "发呆"
    assert logs[1]["role"] == "dm" and logs[1]["text"] == "壁炉火光摇曳。"


def test_stream_turn_compact_log_streams_ai_and_persists_minimal_combat_record(tmp_path: Path):
    store, svc = _make_env(tmp_path)

    def _fake_combat_stream(_inputs, stream_mode="custom"):
        yield {
            "type": "turn_result",
            "action": {"type": "attack", "attr_name": "strength"},
            "rolls": [{"attr_name": "strength", "base_roll": 18, "final_value": 23, "outcome": "success"}],
            "state_changes": [{"scope": "entity", "entity_id": "enemy_goblin", "entity_name": "哥布林", "field": "hp", "before": 30, "after": 12, "delta": -18}],
            "result": {
                "defender_id": "enemy_goblin",
                "defender_name": "哥布林",
                "attr_name": "strength",
                "player_acted": True,
                "damage": 18,
                "attack_result": {"outcome": "success"},
                "defender_is_alive": True,
                "enemy_turns": [{"attacker_name": "哥布林", "damage": 7}],
            },
        }
        yield {"type": "narrative_delta", "delta": "你挥剑劈开哥布林的盾牌，它踉跄反击。"}

    with (
        patch.object(chat_api, "store", store),
        patch.object(chat_api, "service", svc),
        patch.object(chat_api.graph, "stream", side_effect=_fake_combat_stream),
    ):
        events = list(chat_api._stream_turn("绕后劈砍哥布林", compact_log=True))

    event_names = [e["event"] for e in events]
    assert event_names == ["turn_result", "narrative_delta", "combat_log", "snapshot", "done"]

    logs = store.list_narrative_logs()
    assert len(logs) == 1
    assert logs[0]["role"] == "combat"
    assert "力量攻击「哥布林」成功 -18HP" in logs[0]["text"]
    assert "哥布林 -7HP" in logs[0]["text"]


def test_llm_utils_parses_think_tags_prose_and_content_blocks():
    import pytest
    from app.core.llm_utils import extract_text_content, parse_llm_json, strip_code_fence

    assert extract_text_content([{"type": "reasoning", "text": "hmm"}, {"type": "text", "text": '{"type":"rest"}'}]) == '{"type":"rest"}'
    assert parse_llm_json('<think>先思考一下当前节点</think>\n{"type": "rest"}') == {"type": "rest"}
    assert parse_llm_json('好的，动作如下：\n```json\n{"type": "wait"}\n```') == {"type": "wait"}
    assert parse_llm_json('分析完毕，返回结果：{"type": "move", "target_node_id": "n2"} 祝好运') == {
        "type": "move",
        "target_node_id": "n2",
    }
    assert strip_code_fence("   ") == ""
    with pytest.raises(ValueError):
        parse_llm_json("")


def test_plan_node_accepts_think_wrapped_and_content_block_responses(tmp_path: Path):
    from types import SimpleNamespace
    from app.agent import graph as graph_mod

    store, svc = _make_env(tmp_path)
    snapshot = svc.get_snapshot()

    class _FakeBoundLLM:
        def __init__(self, content):
            self._content = content

        def invoke(self, _messages):
            return SimpleNamespace(content=self._content, response_metadata={"finish_reason": "stop"})

    class _FakeLLM:
        def __init__(self, content):
            self._content = content

        def bind(self, **_kwargs):
            return _FakeBoundLLM(self._content)

    state = {
        "user_input": "原地休息一下",
        "active_input": "原地休息一下",
        "snapshot": snapshot,
        "rag_hits": [],
        "steps": [],
        "plan_attempts": [],
        "validation_errors": [],
        "retry_count": 0,
        "timings_ms": {},
    }

    with (
        patch.object(graph_mod, "store", store),
        patch.object(graph_mod, "service", svc),
        patch.object(graph_mod, "_get_llm", return_value=_FakeLLM('<think>玩家要休息</think>{"type": "rest"}')),
    ):
        out = graph_mod.plan_node(state)

    assert out["action"] == {"type": "rest"}
    assert out["fallback_used"] is False
    assert out["retry_count"] == 0

    with (
        patch.object(graph_mod, "store", store),
        patch.object(graph_mod, "service", svc),
        patch.object(
            graph_mod,
            "_get_llm",
            return_value=_FakeLLM([{"type": "text", "text": '结果：{"type": "wait"}'}]),
        ),
    ):
        out2 = graph_mod.plan_node(state)

    assert out2["action"] == {"type": "wait"}
    assert out2["fallback_used"] is False


def test_async_graph_astream_and_suggestions_use_ainvoke_and_astream(tmp_path: Path):
    """验证异步 SSE 流（_astream_turn + graph.astream）与异步行动建议原生走 ainvoke / astream"""
    import asyncio
    from types import SimpleNamespace
    from app.agent import graph as graph_mod

    store, svc = _make_env(tmp_path)
    ainvoke_calls = 0
    astream_calls = 0

    class _AsyncFakeLLM:
        def bind(self, **_kwargs):
            return self

        async def ainvoke(self, messages):
            nonlocal ainvoke_calls
            ainvoke_calls += 1
            sys_text = str(messages[0].content)
            if "行动灵感" in sys_text or "建议" in sys_text:
                return SimpleNamespace(content='["检查壁炉", "与店主交谈", "清点背包"]')
            return SimpleNamespace(content='{"type": "wait"}', response_metadata={"finish_reason": "stop"})

        async def astream(self, _messages):
            nonlocal astream_calls
            astream_calls += 1
            for piece in ["油灯微晃，", "酒馆内一片静谧。"]:
                yield SimpleNamespace(content=piece)

    async def _run():
        events = []
        async for evt in chat_api._astream_turn("原地观察四周"):
            events.append(evt)
        sugg = await graph_mod.agenerate_action_suggestions(svc.get_snapshot(), "油灯微晃。")
        return events, sugg

    with (
        patch.object(graph_mod, "store", store),
        patch.object(graph_mod, "service", svc),
        patch.object(chat_api, "store", store),
        patch.object(chat_api, "service", svc),
        patch.object(graph_mod, "_get_llm", return_value=_AsyncFakeLLM()),
    ):
        events, sugg = asyncio.run(_run())

    event_names = [e["event"] for e in events]
    assert "turn_result" in event_names
    assert "narrative_delta" in event_names
    assert event_names[-2:] == ["snapshot", "done"]
    assert ainvoke_calls == 2  # 1 次 aplan_node + 1 次 agenerate_action_suggestions
    assert astream_calls == 1  # 1 次 anarrate_node
    assert sugg == ["检查壁炉", "与店主交谈", "清点背包"]


def test_neighbor_node_content_prefetch_hits_cache_on_move(tmp_path: Path):
    """验证相邻未访问节点后台预渲染命中后，move_to 直接复用渲染结果、零重复调 LLM"""
    import time

    store, svc = _make_env(tmp_path)
    svc.llm_provider = lambda: object()

    render_calls = 0

    def _fake_render(*, node, **_kwargs):
        nonlocal render_calls
        render_calls += 1
        time.sleep(0.12)
        return {
            "node_name": f"预渲染·{node.node_id}",
            "node_description": "预渲染生成的潮湿林间小径。",
            "event_title": "林间微风",
            "event_description": "一阵微风吹过枯叶。",
        }

    svc._render_node_via_llm_safe = _fake_render  # type: ignore[method-assign]

    snap = svc.get_snapshot()
    cur_node = store.get_node(snap["current_node"]["node_id"])
    assert cur_node is not None and cur_node.neighbor_nodes
    cur_node.event_resolved = True
    if cur_node.active_event is not None:
        cur_node.active_event.resolved = True
    store.save_node(cur_node)
    target_id = cur_node.neighbor_nodes[0]
    target_node = store.get_node(target_id)
    assert target_node is not None
    target_node.visited = False
    target_node.content_generated = False
    target_node.active_event = None
    target_node.event_resolved = False
    target_node.is_locked = False
    store.save_node(target_node)

    world = store.get_world()
    assert world is not None
    svc.prefetch_neighbor_nodes(
        world_meta=world["meta"],
        current_node=cur_node,
        neighbor_nodes=[target_node],
        all_entities={e.entity_id: e for e in store.list_entities()},
        genre="暗黑奇幻",
    )
    time.sleep(0.2)
    assert render_calls == 1

    t0 = time.monotonic()
    res = svc.move_to(target_id)
    elapsed = time.monotonic() - t0

    assert res["current_node"]["node_name"] == f"预渲染·{target_id}"
    assert res["current_node"]["description"] == "预渲染生成的潮湿林间小径。"
    # 命中缓存，移动本身不应重复调用目标节点的渲染（可能触发下一跳邻居预渲染，故只校验耗时极短）
    assert elapsed < 0.08


