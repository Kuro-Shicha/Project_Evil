"""V0.2 Alpha 通用任务与结局规则测试（可达性校验、反例定位、动态/固定图绑定、非战斗结局、防重放与公开快照过滤）。"""

from pathlib import Path

import pytest

from app.core.map_generator import generate_layered_map_skeleton
from app.core.models import MapGenConfig
from app.core.scenario_models import (
    CONTINUE_BOSS_CHOICE_ID,
    RESERVED_EVENT_ID,
    ScenarioConfig,
)
from app.core.world_loader import save_world_template
from app.database.store import ConcurrencyError, GameStore
from app.services.game_services import GameService
from app.services.scenario_service import validate_scenario_on_map


def _sample_fixture_world(world_id: str = "fixture_a") -> dict:
    return {
        "world_id": world_id,
        "title": "测试世界 A",
        "genre": "调查",
        "background_prompt": "玩家需要从记录中查明事故原因。",
        "goal": "提交记录或完成最终挑战。",
        "map_config": {
            "num_layers": 3,
            "min_nodes_per_layer": 1,
            "max_nodes_per_layer": 1,
            "node_weights": {"town": 0, "event": 1, "combat": 0},
            "enemy_strength": 1.0,
        },
        "scenario": {
            "schema_version": 1,
            "flags": ["has_record"],
            "events": [
                {
                    "id": "inspect",
                    "anchor": "first_middle",
                    "title": "检查记录",
                    "choices": [
                        {"id": "read", "label": "保留记录", "set_flags": ["has_record"]},
                        {"id": "skip", "label": "继续前进", "set_flags": []},
                    ],
                }
            ],
            "quests": [
                {"id": "collect", "title": "取得记录", "all_of": ["has_record"]}
            ],
            "endings": [
                {
                    "id": "submit",
                    "label": "提交记录",
                    "trigger": "before_final",
                    "all_of": ["has_record"],
                },
                {
                    "id": "clear",
                    "label": "完成最终挑战",
                    "trigger": "boss_cleared",
                    "all_of": [],
                },
            ],
        },
    }


def test_scenario_validation_on_3_9_16_layer_maps():
    sc = ScenarioConfig.model_validate(_sample_fixture_world()["scenario"])
    for layers in (3, 9, 16):
        cfg = MapGenConfig(num_layers=layers, min_nodes_per_layer=1, max_nodes_per_layer=2)
        nodes, _, start_id = generate_layered_map_skeleton([], map_config=cfg)
        res = validate_scenario_on_map(sc, nodes, start_id, is_dynamic_map=True)
        assert res["valid"] is True, f"{layers} 层图校验失败: {res['errors']}"
        assert {r["ending_id"] for r in res["routes"]} == {"submit", "clear"}


def test_scenario_rejects_dead_end_skip_and_reserved_ids():
    # 唯一结局要求 has_record，却允许跳过 → 必须报反例 inspect.skip
    dead_end = ScenarioConfig.model_validate(
        {
            "schema_version": 1,
            "flags": ["has_record"],
            "events": [
                {
                    "id": "inspect",
                    "anchor": "first_middle",
                    "title": "检查记录",
                    "choices": [
                        {"id": "read", "label": "保留记录", "set_flags": ["has_record"]},
                        {"id": "skip", "label": "跳过", "set_flags": []},
                    ],
                }
            ],
            "endings": [
                {
                    "id": "only_submit",
                    "label": "仅提交",
                    "trigger": "before_final",
                    "all_of": ["has_record"],
                }
            ],
        }
    )
    nodes, _, start_id = generate_layered_map_skeleton([], map_config=MapGenConfig(num_layers=3))
    res = validate_scenario_on_map(dead_end, nodes, start_id, is_dynamic_map=True)
    assert res["valid"] is False
    assert any("inspect.skip" in e["message"] for e in res["errors"])

    # 未知 schema_version 与保留 $ending 拒绝
    with pytest.raises(Exception):
        ScenarioConfig.model_validate({"schema_version": 2, "endings": [{"id": "e", "label": "E", "trigger": "boss_cleared"}]})
    with pytest.raises(Exception):
        ScenarioConfig.model_validate(
            {
                "schema_version": 1,
                "events": [{"id": RESERVED_EVENT_ID, "anchor": "start", "title": "bad", "choices": [{"id": "c", "label": "C"}]}],
                "endings": [{"id": "e", "label": "E", "trigger": "boss_cleared"}],
            }
        )


def test_non_combat_ending_flow_and_replay_protection(tmp_path: Path):
    worlds_dir = tmp_path / "worlds"
    store = GameStore(f"sqlite:///{(tmp_path / 'game.db').as_posix()}")
    svc = GameService(store, llm_provider=None)

    raw = _sample_fixture_world("fixture_non_combat")
    # 只保留一个无条件的 before_final 非战斗结局，确保不依赖 Boss 战斗
    raw["scenario"] = {
        "schema_version": 1,
        "flags": ["has_record"],
        "events": [
            {
                "id": "inspect",
                "anchor": "first_middle",
                "title": "检查记录",
                "choices": [
                    {"id": "read", "label": "保留记录", "set_flags": ["has_record"]},
                ],
            }
        ],
        "quests": [
            {"id": "collect", "title": "取得记录", "all_of": ["has_record"]}
        ],
        "endings": [
            {
                "id": "submit",
                "label": "提交记录结案",
                "trigger": "before_final",
                "all_of": ["has_record"],
            }
        ],
    }
    save_world_template(raw, worlds_dir=worlds_dir, create_only=True)

    snap0 = svc.init_world(world_id="fixture_non_combat", player_name="调查员", worlds_dir=worlds_dir)
    # 公开快照不得泄露内部冻结规则 scenario_config
    assert "scenario_config" not in snap0["world_meta"]
    assert "scenario_runtime" not in snap0["world_meta"]
    assert snap0["scenario"]["quests"][0]["status"] == "active"

    # 结束起点默认事件后移动到中间层
    start_node = store.get_node(snap0["world"]["current_node_id"])
    assert start_node is not None
    start_node.event_resolved = True
    store.save_node(start_node)
    mid_id = snap0["neighbors"][0]["node_id"]
    svc.move_to(mid_id)

    snap_mid = svc.get_snapshot()
    assert snap_mid["scenario"]["pending_event"]["event_id"] == "inspect"
    # 未处理剧情卡时禁止移动
    assert snap_mid["can_move"] is False
    next_id = snap_mid["neighbors"][0]["node_id"]
    # 先结束节点原有强制随机事件，再确认仍被剧情卡「检查记录」锁定
    mid_node = store.get_node(mid_id)
    assert mid_node is not None
    mid_node.event_resolved = True
    store.save_node(mid_node)
    with pytest.raises(ValueError, match="检查记录"):
        svc.move_to(next_id)

    # 选择保留记录
    res_pick = svc.resolve_scenario_choice(
        event_id="inspect",
        choice_id="read",
        run_id=snap_mid["run_id"],
        expected_version=snap_mid["world"]["version"],
    )
    assert res_pick["victory"] is False

    # 重放旧请求必须触发 ConcurrencyError
    with pytest.raises(ConcurrencyError):
        svc.resolve_scenario_choice(
            event_id="inspect",
            choice_id="read",
            run_id=snap_mid["run_id"],
            expected_version=snap_mid["world"]["version"],
        )

    snap_after_pick = svc.get_snapshot()
    assert snap_after_pick["scenario"]["quests"][0]["status"] == "completed"

    # 进入终点，触发 $ending 且不提供无用的“继续挑战”
    svc.move_to(next_id)

    snap_end = svc.get_snapshot()
    pending_end = snap_end["scenario"]["pending_event"]
    assert pending_end["event_id"] == RESERVED_EVENT_ID
    choice_ids = [c["id"] for c in pending_end["choices"]]
    assert "submit" in choice_ids
    assert CONTINUE_BOSS_CHOICE_ID not in choice_ids

    # 提交非战斗结局直接通关
    res_end = svc.resolve_scenario_choice(
        event_id=RESERVED_EVENT_ID,
        choice_id="submit",
        run_id=snap_end["run_id"],
        expected_version=snap_end["world"]["version"],
    )
    assert res_end["victory"] is True
    snap_final = svc.get_snapshot()
    assert snap_final["game_status"] == "victory"
    assert snap_final["scenario"]["final_ending"]["id"] == "submit"
    assert any(ev["event_type"] == "game_victory" for ev in store.list_events())
