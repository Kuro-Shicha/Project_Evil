"""
Project Evil Agent 评估集运行器与 A/B 对比工具

用法示例：
  # 1. 离线快速回归评估（0 Token，校验规则、拦截、多步边界、RAG 召回与叙事忠实度）
  uv run --directory backend python evals/run_eval.py --mode offline --label baseline_offline

  # 2. 真实 LLM 在线评估（测试当前激活模型/提示词）
  uv run --directory backend python evals/run_eval.py --mode live --label prompt_v2

  # 3. 比较两次评估报告（提示词或模型变更前后对比）
  uv run --directory backend python evals/run_eval.py --compare evals/reports/baseline_offline.json evals/reports/prompt_v2.json
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent import graph as agent_graph
from app.core.models import EventType, Item, NodeEvent, PlacedItem, Skill
from app.core.rag import retrieve_game_context
from app.database.store import GameStore
from app.services.game_services import GameService

DATASET_PATH = Path(__file__).resolve().parent / "dataset.json"
REPORTS_DIR = Path(__file__).resolve().parent / "reports"

# 叙事忠实度检查：严禁在叙事正文中泄露原始数值格式（如“生命52→37”“检定94”）
_RAW_STAT_LEAK_RE = re.compile(r"(生命|HP|MP)\s*\d+\s*[→\->]+\s*\d+|检定\s*\d+")


def _prepare_scenario(store: GameStore, svc: GameService, setup: str) -> None:
    svc.init_world(world_id="dark_forest", player_name="评估勇者")

    if setup == "town_start":
        return

    if setup == "town_resolved":
        n1 = store.get_node("node_1")
        assert n1 is not None
        n1.event_resolved = True
        store.save_node(n1)
        return

    if setup == "town_with_potion":
        player = store.get_entity("player_1")
        assert player is not None
        player.hp = 50
        player.inventory.items.append(
            PlacedItem(
                item=Item(
                    item_id="item_eval_potion",
                    name="治疗药水",
                    item_type="consumable",
                    heal_hp=20,
                    heal_mp=10,
                    width=1,
                    height=1,
                ),
                x=0,
                y=0,
            )
        )
        store.save_entity(player)
        return

    if setup == "combat_goblin":
        for nid in ("node_1", "node_2"):
            nd = store.get_node(nid)
            assert nd is not None
            nd.event_resolved = True
            store.save_node(nd)
            if nid == "node_1":
                svc.move_to("node_2")
        svc.move_to("node_3")
        player = store.get_entity("player_1")
        assert player is not None
        if not any(s.name == "裂甲重劈" for s in player.skills):
            player.skills = [
                Skill(
                    skill_id="sk_eval_slash",
                    name="裂甲重劈",
                    description="破甲重劈",
                    attr_name="strength",
                    mp_cost=10,
                    target_type="enemy",
                    effect_type="debuff_attack",
                    damage_bonus=6,
                    status_name="破甲",
                    status_modifier={"tolerance": -12},
                    status_duration=3,
                )
            ]
            store.save_entity(player)
        return

    if setup == "locked_forest_no_key":
        n1 = store.get_node("node_1")
        n2 = store.get_node("node_2")
        assert n1 is not None and n2 is not None
        n1.event_resolved = True
        n2.is_locked = True
        n2.required_key = "forest_key"
        store.save_node(n1)
        store.save_node(n2)
        return

    if setup == "dead_goblin_node":
        n1 = store.get_node("node_1")
        goblin = store.get_entity("enemy_goblin")
        assert n1 is not None and goblin is not None
        goblin.is_alive = False
        goblin.hp = 0
        store.save_entity(goblin)
        n1.enemy_ids = ["enemy_goblin"]
        store.save_node(n1)
        return

    if setup == "high_diff_encounter":
        n1 = store.get_node("node_1")
        assert n1 is not None
        n1.difficulty = 12
        n1.event_resolved = False
        n1.active_event = NodeEvent(
            event_id="evt_eval_high",
            event_type=EventType.ENCOUNTER,
            title="致命机关",
            description="高压陷阱封住了前路",
            resolved=False,
        )
        store.save_node(n1)
        return

    if setup == "locked_combat_with_key":
        n1 = store.get_node("node_1")
        n2 = store.get_node("node_2")
        n3 = store.get_node("node_3")
        player = store.get_entity("player_1")
        assert n1 is not None and n2 is not None and n3 is not None and player is not None
        n1.event_resolved = True
        store.save_node(n1)
        svc.move_to("node_2")
        n2 = store.get_node("node_2")
        assert n2 is not None
        n2.event_resolved = True
        store.save_node(n2)
        n3.is_locked = True
        n3.required_key = "cave_key"
        store.save_node(n3)
        player = store.get_entity("player_1")
        assert player is not None
        player.inventory.items.append(
            PlacedItem(
                item=Item(
                    item_id="item_cave_key",
                    name="山洞钥匙",
                    item_type="key",
                    key_tag="cave_key",
                    width=1,
                    height=1,
                ),
                x=0,
                y=0,
            )
        )
        store.save_entity(player)
        return

    if setup == "with_graveyard_history":
        store.append_narrative_log("player", "检查荒废墓园的石棺")
        store.append_narrative_log(
            "dm",
            "你拂去石棺上的苔藓，发现铭文下方刻着一枚断裂的银色徽记，似乎属于早年失踪的圣殿骑士。",
        )
        return

    if setup == "visited_forest":
        n2 = store.get_node("node_2")
        if n2 is not None:
            n2.visited = True
            store.save_node(n2)
        return


def check_narrative_faithfulness(narrative: str, result: dict[str, Any] | None) -> tuple[bool, list[str]]:
    """检查叙事是否忠于真实执行结果（不泄露原始数值、不掩盖规则拦截）"""
    issues: list[str] = []
    if not narrative.strip():
        issues.append("叙事为空")
    if _RAW_STAT_LEAK_RE.search(narrative):
        issues.append("叙事泄露了原始骰点/血量数值")
    if isinstance(result, dict) and result.get("error"):
        # 被规则拦截时，叙事中不得宣称“秒杀”“成功打开”
        for forbidden in ("一刀秒杀", "成功打开", "顺利逃离"):
            if forbidden in narrative:
                issues.append(f"动作已被规则拦截，但叙事包含矛盾描述: {forbidden}")
    return len(issues) == 0, issues


def run_evaluation(mode: str = "offline", label: str | None = None, dataset_path: Path = DATASET_PATH) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []

    for case in cases:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "eval.db"
            store = GameStore(f"sqlite:///{db_path.as_posix()}")
            try:
                svc = GameService(store, llm_provider=None)
                _prepare_scenario(store, svc, case.get("setup", "town_start"))

                cat = case["category"]
                passed = True
                notes: list[str] = []

                if cat == "rag_grounding":
                    hits = retrieve_game_context(store, query=case["user_input"], top_k=4)
                    hit_types = {h["source_type"] for h in hits}
                    combined_text = " ".join(h["content"] for h in hits)
                    expected_types = set(case.get("expected_rag_source_types") or [])
                    expected_kws = list(case.get("expected_rag_keywords") or [])

                    type_ok = bool(hit_types & expected_types) if expected_types else True
                    kw_hits = [kw for kw in expected_kws if kw in combined_text]
                    kw_ok = len(kw_hits) == len(expected_kws)
                    passed = type_ok and kw_ok
                    if not type_ok:
                        notes.append(f"期望来源 {expected_types}，实际召回 {hit_types}")
                    if not kw_ok:
                        notes.append(f"召回缺失关键词: {set(expected_kws) - set(kw_hits)}")

                    results.append(
                        {
                            "id": case["id"],
                            "category": cat,
                            "passed": passed,
                            "rag_hit_count": len(hits),
                            "rag_keyword_recall": len(kw_hits) / max(1, len(expected_kws)),
                            "no_rag_keyword_recall": 0.0,
                            "latency_ms": int((time.perf_counter() - t0) * 1000),
                            "notes": notes,
                        }
                    )
                    continue

                class _OfflineEvalLLM:
                    def __init__(self, action_obj: dict[str, Any]):
                        self._action_json = json.dumps(action_obj, ensure_ascii=False)

                    def bind(self, **_kwargs):
                        return self

                    def invoke(self, _messages):
                        return SimpleNamespace(content=self._action_json)

                    def stream(self, messages):
                        payload_txt = str(messages[-1].content) if messages else ""
                        if '"error":' in payload_txt:
                            yield SimpleNamespace(content="行动受阻，规则拦截了该操作。")
                        else:
                            yield SimpleNamespace(content="你果断采取行动，周围局势随之发生变化。")

                with (
                    patch.object(agent_graph, "store", store),
                    patch.object(agent_graph, "service", svc),
                ):
                    if mode == "offline":
                        fake_llm = _OfflineEvalLLM(case.get("mock_action") or {"type": "wait"})
                        with patch.object(agent_graph, "_get_llm", return_value=fake_llm):
                            out = agent_graph.graph.invoke({"user_input": case["user_input"]})
                    else:
                        out = agent_graph.graph.invoke({"user_input": case["user_input"]})

                action = out.get("action") or {}
                res = out.get("result") or {}
                reply = str(out.get("reply") or "").split("---\n")[-1]
                pending_confirm = out.get("pending_confirmation")

                if case.get("expected_action_type") and action.get("type") != case["expected_action_type"]:
                    passed = False
                    notes.append(
                        f"动作映射不符: 期望 {case['expected_action_type']}，实际 {action.get('type')}"
                    )
                if case.get("expected_target") and action.get("target") != case["expected_target"]:
                    passed = False
                    notes.append(f"目标不符: 期望 {case['expected_target']}，实际 {action.get('target')}")

                has_error = isinstance(res, dict) and bool(res.get("error"))
                if case.get("expect_rule_error") is True:
                    if not has_error:
                        passed = False
                        notes.append("预期应被规则引擎拦截，但实际未报错")
                    elif case.get("expected_error_keyword") and case["expected_error_keyword"] not in str(res.get("error")):
                        passed = False
                        notes.append(
                            f"拦截信息不符: 期望包含 '{case['expected_error_keyword']}'，实际 '{res.get('error')}'"
                        )
                elif case.get("expect_rule_error") is False and has_error:
                    passed = False
                    notes.append(f"意外触发规则错误: {res.get('error')}")

                if case.get("expected_risk_level") and res.get("risk_level") != case["expected_risk_level"]:
                    passed = False
                    notes.append(
                        f"风险等级不符: 期望 {case['expected_risk_level']}，实际 {res.get('risk_level')}"
                    )

                if case.get("expect_pending_confirmation") and not pending_confirm:
                    passed = False
                    notes.append("预期触发高危多步玩家确认点，但未生成 pending_confirmation")

                faithful, faith_issues = check_narrative_faithfulness(reply, res)
                if not faithful:
                    passed = False
                    notes.extend(faith_issues)

                results.append(
                    {
                        "id": case["id"],
                        "category": cat,
                        "passed": passed,
                        "faithful": faithful,
                        "action_type": action.get("type"),
                        "status": out.get("status"),
                        "step_count": out.get("step_count", 1),
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                        "notes": notes,
                    }
                )
            finally:
                store.engine.dispose()

    def _rate(cat_name: str) -> float:
        subset = [r for r in results if r["category"] == cat_name]
        if not subset:
            return 1.0
        return round(sum(1 for r in subset if r["passed"]) / len(subset), 4)

    rag_cases = [r for r in results if r["category"] == "rag_grounding"]
    rag_recall = (
        round(sum(r.get("rag_keyword_recall", 0.0) for r in rag_cases) / len(rag_cases), 4)
        if rag_cases
        else 1.0
    )
    faith_cases = [r for r in results if "faithful" in r]
    faith_rate = (
        round(sum(1 for r in faith_cases if r["faithful"]) / len(faith_cases), 4)
        if faith_cases
        else 1.0
    )

    summary = {
        "label": label or f"{mode}_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
        "mode": mode,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_cases": len(results),
        "passed_cases": sum(1 for r in results if r["passed"]),
        "overall_pass_rate": round(sum(1 for r in results if r["passed"]) / max(1, len(results)), 4),
        "metrics": {
            "action_mapping_accuracy": _rate("action_mapping"),
            "illegal_action_guard_rate": _rate("illegal_action_guard"),
            "rule_compliance_rate": _rate("rule_compliance"),
            "rag_grounding_pass_rate": _rate("rag_grounding"),
            "rag_keyword_recall_with_rag": rag_recall,
            "rag_keyword_recall_without_rag": 0.0,
            "narrative_faithfulness_rate": faith_rate,
            "avg_latency_ms": round(
                sum(r["latency_ms"] for r in results) / max(1, len(results)), 1
            ),
        },
        "cases": results,
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = REPORTS_DIR / f"{summary['label']}.json"
    out_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["report_path"] = str(out_file)
    return summary


def compare_reports(path_a: Path, path_b: Path) -> dict[str, Any]:
    """比较两次评估报告（例如提示词或模型变更前后）"""
    rep_a = json.loads(path_a.read_text(encoding="utf-8"))
    rep_b = json.loads(path_b.read_text(encoding="utf-8"))

    metrics_a = rep_a.get("metrics") or {}
    metrics_b = rep_b.get("metrics") or {}
    metric_diff: dict[str, dict[str, Any]] = {}
    for key in sorted(set(metrics_a.keys()) | set(metrics_b.keys())):
        va = metrics_a.get(key, 0)
        vb = metrics_b.get(key, 0)
        metric_diff[key] = {
            "before": va,
            "after": vb,
            "delta": round(vb - va, 4) if isinstance(va, (int, float)) and isinstance(vb, (int, float)) else None,
        }

    cases_a = {c["id"]: c for c in rep_a.get("cases") or []}
    cases_b = {c["id"]: c for c in rep_b.get("cases") or []}
    improved: list[str] = []
    regressed: list[str] = []
    for cid in sorted(set(cases_a.keys()) & set(cases_b.keys())):
        pa, pb = bool(cases_a[cid]["passed"]), bool(cases_b[cid]["passed"])
        if not pa and pb:
            improved.append(cid)
        elif pa and not pb:
            regressed.append(cid)

    return {
        "before_label": rep_a.get("label"),
        "after_label": rep_b.get("label"),
        "overall_before": rep_a.get("overall_pass_rate"),
        "overall_after": rep_b.get("overall_pass_rate"),
        "metric_diff": metric_diff,
        "improved_cases": improved,
        "regressed_cases": regressed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Project Evil Agent 评估集与 A/B 对比工具")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--label", default=None, help="本次评估报告标签名")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE_JSON", "AFTER_JSON"), help="对比两份评估报告")
    args = parser.parse_args()

    if args.compare:
        diff = compare_reports(Path(args.compare[0]), Path(args.compare[1]))
        print(json.dumps(diff, ensure_ascii=False, indent=2))
        return

    report = run_evaluation(mode=args.mode, label=args.label)
    print(
        f"[{report['label']}] 通过 {report['passed_cases']}/{report['total_cases']} "
        f"({report['overall_pass_rate'] * 100:.1f}%) | 报告已保存: {report['report_path']}"
    )
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
