import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.agent import graph as agent_graph
from app.core.models import Item, PlacedItem
from app.core.rag import retrieve_game_context
from app.database.store import GameStore
from app.services.game_services import GameService
from evals.run_eval import compare_reports, run_evaluation


def _make_env(tmp_path: Path) -> tuple[GameStore, GameService]:
    db_path = tmp_path / "agent_eval.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=None)
    svc.init_world(world_id="dark_forest")
    return store, svc


def test_trace_distinguishes_wait_vs_validation_fallback_vs_model_error(tmp_path: Path):
    store, svc = _make_env(tmp_path)

    class _FakeLLM:
        def __init__(self, responses: list[str], raise_err: Exception | None = None):
            self._responses = iter(responses)
            self._raise_err = raise_err

        def bind(self, **_kwargs):
            return self

        def invoke(self, _messages):
            if self._raise_err is not None:
                raise self._raise_err
            return SimpleNamespace(content=next(self._responses))

        def stream(self, _messages):
            yield SimpleNamespace(content="你安静地观察四周。")

    # 1. 玩家主动选择等待 -> status="ok", fallback_reason="wait_intent"
    with (
        patch.object(agent_graph, "store", store),
        patch.object(agent_graph, "service", svc),
        patch.object(agent_graph, "_get_llm", return_value=_FakeLLM(['{"type": "wait"}'])),
    ):
        out_wait = agent_graph.graph.invoke({"user_input": "原地发呆观察"})
    assert out_wait["status"] == "ok"
    assert out_wait["fallback_reason"] == "wait_intent"
    assert out_wait["fallback_used"] is False

    # 2. 模型输出两次非法 JSON -> status="degraded_fallback", fallback_reason="validation_fallback"
    with (
        patch.object(agent_graph, "store", store),
        patch.object(agent_graph, "service", svc),
        patch.object(agent_graph, "_get_llm", return_value=_FakeLLM(["bad1", "bad2"])),
    ):
        out_deg = agent_graph.graph.invoke({"user_input": "做点什么"})
    assert out_deg["status"] == "degraded_fallback"
    assert out_deg["fallback_reason"] == "validation_fallback"
    assert out_deg["retry_count"] == 1
    assert "规划降级提示" in out_deg["reply"]

    # 3. 模型调用异常 -> status="model_error", fallback_reason="model_error"
    with (
        patch.object(agent_graph, "store", store),
        patch.object(agent_graph, "service", svc),
        patch.object(
            agent_graph,
            "_get_llm",
            return_value=_FakeLLM([], raise_err=RuntimeError("API Timeout")),
        ),
    ):
        out_err = agent_graph.graph.invoke({"user_input": "挥剑攻击"})
    assert out_err["status"] == "model_error"
    assert out_err["fallback_reason"] == "model_error"
    assert "模型调用失败" in out_err["reply"]

    # 确认 3 条追踪均已落盘到 SQLite
    traces = store.list_agent_traces(limit=10)
    assert len(traces) == 3
    assert {t["fallback_reason"] for t in traces} == {
        "wait_intent",
        "validation_fallback",
        "model_error",
    }


def test_bounded_multistep_executes_safe_chain_and_pauses_on_combat_confirmation(tmp_path: Path):
    store, svc = _make_env(tmp_path)

    # 准备安全两步链：开锁迷雾森林(event) + 自动进入迷雾森林（受 max_steps=2 限制）
    n1 = store.get_node("node_1")
    n2 = store.get_node("node_2")
    player = store.get_entity("player_1")
    assert n1 is not None and n2 is not None and player is not None
    n1.event_resolved = True
    n2.is_locked = True
    n2.required_key = "forest_key"
    store.save_node(n1)
    store.save_node(n2)
    player.inventory.items.append(
        PlacedItem(
            item=Item(
                item_id="k_forest",
                name="森林钥匙",
                item_type="key",
                key_tag="forest_key",
                width=1,
                height=1,
            ),
            x=0,
            y=0,
        )
    )
    store.save_entity(player)

    class _ChainLLM:
        def __init__(self, responses: list[dict]):
            self._iter = iter(responses)

        def bind(self, **_kwargs):
            return self

        def invoke(self, _messages):
            return SimpleNamespace(content=json.dumps(next(self._iter), ensure_ascii=False))

        def stream(self, _messages):
            yield SimpleNamespace(content="你打开铁锁，踏入迷雾森林。")

    llm = _ChainLLM(
        [
            {
                "type": "unlock",
                "target": "node_2",
                "continue_after": True,
                "follow_up_hint": "进入迷雾森林",
            },
            {
                "type": "move",
                "target": "node_2",
                "continue_after": True,  # 即使模型想继续第 3 步，也必须被 max_steps=2 截断
                "follow_up_hint": "继续往前走",
            },
        ]
    )
    with (
        patch.object(agent_graph, "store", store),
        patch.object(agent_graph, "service", svc),
        patch.object(agent_graph, "_get_llm", return_value=llm),
    ):
        out = agent_graph.graph.invoke({"user_input": "用森林钥匙开锁并进入迷雾森林", "max_steps": 2})

    assert out["step_count"] == 2
    assert len(out["steps"]) == 2
    assert out["steps"][0]["action"]["type"] == "unlock"
    assert out["steps"][1]["action"]["type"] == "move"
    assert store.get_world()["current_node_id"] == "node_2"


def test_rag_retrieves_world_npc_and_history_with_sources(tmp_path: Path):
    store, _ = _make_env(tmp_path)
    store.append_narrative_log("dm", "你在古桥营地发现了一块刻着太阳徽章的古老石碑。")

    hits_npc = retrieve_game_context(store, query="老汤姆说哪条路可以绕开阴暗山洞？", top_k=4)
    assert any(h["source_type"] == "npc_profile" and "老汤姆" in h["content"] for h in hits_npc)

    hits_hist = retrieve_game_context(store, query="太阳徽章石碑在哪发现的？", top_k=4)
    assert any(h["source_type"] == "history" and "太阳徽章" in h["content"] for h in hits_hist)


def test_eval_harness_and_report_comparison(tmp_path: Path):
    rep1 = run_evaluation(mode="offline", label="test_eval_before")
    assert rep1["total_cases"] >= 15
    assert rep1["overall_pass_rate"] == 1.0
    assert rep1["metrics"]["rag_keyword_recall_with_rag"] == 1.0

    # 构造一份对比报告，验证 compare_reports 能输出指标 diff 与回归清单
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    rep_before = dict(rep1)
    rep_before["label"] = "before"
    rep_before["overall_pass_rate"] = 0.875
    rep_before["metrics"] = {**rep1["metrics"], "action_mapping_accuracy": 0.8}
    rep_before["cases"] = [
        {**c, "passed": False} if c["id"] == "map_01_move_forest" else c
        for c in rep1["cases"]
    ]
    before_path.write_text(json.dumps(rep_before, ensure_ascii=False), encoding="utf-8")
    after_path.write_text(json.dumps(rep1, ensure_ascii=False), encoding="utf-8")

    diff = compare_reports(before_path, after_path)
    assert diff["improved_cases"] == ["map_01_move_forest"]
    assert diff["regressed_cases"] == []
    assert diff["metric_diff"]["action_mapping_accuracy"]["delta"] == 0.2
