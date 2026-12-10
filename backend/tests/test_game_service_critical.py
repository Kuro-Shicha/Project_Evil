from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from app.agent import simple_graph
from app.core.models import EventType, Item, NodeType
from app.database.store import ConcurrencyError, GameStore
from app.main import app
from app.services.game_services import GameService


def _make_service(tmp_path: Path) -> tuple[GameStore, GameService]:
    db_path = tmp_path / "test_game.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=None)
    return store, svc


def test_init_world_uses_script_nodes_and_all_preset_enemies(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    snap = svc.init_world(world_id="dark_forest", player_name="测试勇者")

    # 剧本 dark_forest.json 的 6 个节点和起点必须被真实使用
    assert snap["world"]["current_node_id"] == "node_1"
    node_ids = {n["node_id"] for n in snap["all_nodes"]}
    assert node_ids == {"node_1", "node_2", "node_3", "node_4", "node_5", "node_6"}

    # 剧本作者编写的节点名被保留（不是随机骨架的 "未知区域"）
    node_map = {n["node_id"]: n for n in snap["all_nodes"]}
    assert node_map["node_1"]["node_name"] == "起点酒馆"
    assert node_map["node_3"]["node_name"] == "阴暗山洞"
    assert node_map["node_6"]["is_boss_node"] is True

    # 剧本里的所有预设敌人都已入库（不仅限 Boss）
    entities = {e.entity_id: e for e in store.list_entities(is_player=False)}
    assert "enemy_goblin" in entities
    assert "enemy_boss" in entities


def test_preset_combat_node_always_triggers_combat_with_preset_enemy(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 结束起点事件，移动到 node_2，结束 node_2，移动到 node_3（阴暗山洞，预设敌人 enemy_goblin）
    n1 = store.get_node("node_1")
    assert n1 is not None
    n1.event_resolved = True
    store.save_node(n1)

    svc.move_to("node_2")
    n2 = store.get_node("node_2")
    assert n2 is not None
    n2.event_resolved = True
    store.save_node(n2)

    res = svc.move_to("node_3")
    assert res["triggered_event"]["event_type"] == EventType.COMBAT.value
    snap = svc.get_snapshot()
    enemy_ids = [e["entity_id"] for e in snap["node_enemies"]]
    assert enemy_ids == ["enemy_goblin"]


def test_move_to_is_atomic_on_commit_failure(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 解锁起点以便移动
    n1 = store.get_node("node_1")
    assert n1 is not None
    n1.event_resolved = True
    store.save_node(n1)

    before_world = store.get_world()
    before_events = store.list_events(limit=100)
    before_entities = {e.entity_id for e in store.list_entities()}

    with patch.object(store, "commit_turn", side_effect=ConcurrencyError("模拟提交失败")):
        with pytest.raises(ConcurrencyError):
            svc.move_to("node_2")

    # 失败后数据库必须完全回滚/未产生任何半完成写入
    assert store.get_world() == before_world
    assert store.list_events(limit=100) == before_events
    assert {e.entity_id for e in store.list_entities()} == before_entities
    n2_after = store.get_node("node_2")
    assert n2_after is not None
    assert n2_after.visited is False
    assert n2_after.active_event is None


def test_optimistic_locking_raises_concurrency_error(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 正常版本 0 -> 1 成功
    store.commit_turn(
        version=1,
        action_count=0,
        current_node_id="node_1",
        expected_version=0,
        events=[(1, "test_ev", {"ok": True})],
    )

    # 携带过期版本 expected_version=0 必须抛出 ConcurrencyError，而不是覆盖或抛 IntegrityError
    with pytest.raises(ConcurrencyError):
        store.commit_turn(
            version=1,
            action_count=0,
            current_node_id="node_1",
            expected_version=0,
            events=[(1, "stale_ev", {"ok": False})],
        )

    assert store.get_world()["version"] == 1
    assert len(store.list_events()) == 1


def test_concurrent_service_mutations_do_not_collide(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest")

    # 放入 8 件待拾取战利品，多线程并发丢弃，验证无 IntegrityError 且版本严格递增
    player = store.get_entity("player_1")
    assert player is not None
    for idx in range(8):
        player.inventory.pending_loot.append(
            Item(item_id=f"loot_{idx}", name=f"战利品{idx}", width=1, height=1)
        )
    store.save_entity(player)

    def _discard(i: int):
        return svc.discard_pending_loot(item_id=f"loot_{i}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_discard, range(8)))

    assert len(results) == 8
    world = store.get_world()
    assert world is not None
    assert world["version"] == 8
    player_after = store.get_entity("player_1")
    assert player_after is not None
    assert player_after.inventory.pending_loot == []


def test_ensure_initialized_does_not_silently_wipe_save_on_error(tmp_path: Path):
    store, svc = _make_service(tmp_path)
    svc.init_world(world_id="dark_forest", player_name="珍贵存档")

    with (
        patch.object(simple_graph, "store", store),
        patch.object(simple_graph, "service", svc),
        patch.object(store, "get_world", side_effect=RuntimeError("瞬时磁盘错误")),
        patch.object(store, "reset") as mock_reset,
    ):
        with pytest.raises(RuntimeError, match="瞬时磁盘错误"):
            simple_graph.ensure_initialized()
        mock_reset.assert_not_called()

    # 原存档完好无损
    saved_player = store.get_entity("player_1")
    assert saved_player is not None
    assert saved_player.name == "珍贵存档"


def test_no_duplicate_api_routes_and_no_dead_loot_method():
    # 确认死代码 _roll_loot_items 已被移除
    assert not hasattr(GameService, "_roll_loot_items")

    # 确认 FastAPI 中没有重复注册的 (method, path) 路由
    route_keys: list[tuple[str, str]] = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if methods and path:
            for m in methods:
                if m in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                    route_keys.append((m, path))
    duplicates = {k: c for k, c in Counter(route_keys).items() if c > 1}
    assert duplicates == {}, f"发现重复注册的路由: {duplicates}"
