from pathlib import Path
import pytest

from app.core.world_loader import (
    delete_world_template,
    load_world_template,
    save_world_template,
    validate_world_id,
)


def _sample_world(world_id: str = "test_world") -> dict:
    return {
        "world_id": world_id,
        "title": "测试剧本",
        "genre": "暗黑奇幻",
        "background_prompt": "测试背景",
        "goal": "测试目标",
        "start_node_id": "n1",
        "nodes": [
            {
                "node_id": "n1",
                "node_name": "起点",
                "node_type": "town",
                "description": "安全的起点",
                "difficulty": 0,
                "neighbor_nodes": ["n2"],
                "enemy_ids": [],
                "visited": True,
            },
            {
                "node_id": "n2",
                "node_name": "终点",
                "node_type": "combat",
                "description": "危险的终点",
                "difficulty": 10,
                "neighbor_nodes": ["n1"],
                "enemy_ids": [],
                "visited": False,
            },
        ],
        "enemies": [],
    }


@pytest.mark.parametrize(
    "bad_id",
    [
        "../../app/pwn",
        "../evil",
        "sub/dir",
        "sub\\dir",
        "..\\evil",
        "world.json",
        "world id",
        "",
        "a" * 65,
    ],
)
def test_path_traversal_world_id_rejected(tmp_path: Path, bad_id: str):
    with pytest.raises(ValueError):
        validate_world_id(bad_id)

    with pytest.raises(ValueError):
        save_world_template(_sample_world(bad_id), worlds_dir=tmp_path)

    with pytest.raises(ValueError):
        load_world_template(bad_id, worlds_dir=tmp_path)

    with pytest.raises(ValueError):
        delete_world_template(bad_id, worlds_dir=tmp_path)

    # 确认没有在临时目录外或目录内写入任何文件
    assert list(tmp_path.glob("*")) == []


def test_save_load_delete_valid_world_template(tmp_path: Path):
    saved = save_world_template(_sample_world("valid_world-01"), worlds_dir=tmp_path)
    assert saved.world_id == "valid_world-01"
    assert (tmp_path / "valid_world-01.json").exists()

    loaded = load_world_template("valid_world-01", worlds_dir=tmp_path)
    assert loaded.title == "测试剧本"
    assert len(loaded.nodes) == 2

    assert delete_world_template("valid_world-01", worlds_dir=tmp_path) is True
    assert not (tmp_path / "valid_world-01.json").exists()


def test_bfs_connectivity_rejects_island_node(tmp_path: Path):
    raw = _sample_world("island_world")
    raw["nodes"].append(
        {
            "node_id": "n3",
            "node_name": "孤岛",
            "node_type": "event",
            "description": "无法到达",
            "difficulty": 5,
            "neighbor_nodes": [],
            "enemy_ids": [],
            "visited": False,
        }
    )
    with pytest.raises(ValueError, match="孤岛节点"):
        save_world_template(raw, worlds_dir=tmp_path)


def test_world_template_without_nodes_or_enemies_and_custom_map_config(tmp_path: Path):
    from app.core.map_generator import generate_layered_map_skeleton
    from app.core.models import MapGenConfig, NodeType, NodeWeightConfig
    from app.database.store import GameStore
    from app.services.game_services import GameService

    # 1. 不传 nodes / enemies 也能保存并加载世界观（节点与敌人由系统/LLM 动态生成）
    raw = {
        "world_id": "dynamic_space",
        "title": "星际遗迹",
        "genre": "科幻太空",
        "background_prompt": "荒废的轨道空间站。",
        "goal": "重启主反应堆并击败失控核心。",
        "map_config": {
            "num_layers": 6,
            "min_nodes_per_layer": 3,
            "max_nodes_per_layer": 4,
            "node_weights": {"town": 0.0, "event": 0.0, "combat": 1.0},
            "enemy_strength": 1.5,
        },
    }
    saved = save_world_template(raw, worlds_dir=tmp_path)
    assert saved.nodes == []
    assert saved.enemies == []
    assert saved.map_config.num_layers == 6
    assert saved.map_config.enemy_strength == 1.5

    # 2. 按自定义 MapGenConfig 生成地图，验证层数、每层节点数与节点类型权重严格生效
    cfg = MapGenConfig(
        num_layers=6,
        min_nodes_per_layer=3,
        max_nodes_per_layer=3,
        node_weights=NodeWeightConfig(town=0.0, event=0.0, combat=1.0),
        enemy_strength=1.5,
    )
    nodes, enemies, start_id = generate_layered_map_skeleton(map_config=cfg)
    assert start_id == "node_start"
    assert enemies == []
    by_layer: dict[int, list] = {}
    for n in nodes:
        by_layer.setdefault(n.layer, []).append(n)
    assert sorted(by_layer.keys()) == [0, 1, 2, 3, 4, 5]
    assert len(by_layer[0]) == 1
    assert len(by_layer[5]) == 1 and by_layer[5][0].is_boss_node is True
    for mid in (1, 2, 3, 4):
        assert len(by_layer[mid]) == 3
        assert all(n.node_type == NodeType.COMBAT for n in by_layer[mid])

    # 3. 验证敌人强度倍率确实影响动态生成的 Boss 属性与血量
    db_path = tmp_path / "map_cfg.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=None)
    boss_node = by_layer[5][0]
    weak_boss = svc._build_random_enemy(boss_node, genre="暗黑奇幻", enemy_strength=0.6)
    strong_boss = svc._build_random_enemy(boss_node, genre="暗黑奇幻", enemy_strength=1.8)
    assert strong_boss.max_hp > weak_boss.max_hp
    assert strong_boss.attributes.strength > weak_boss.attributes.strength
    store.engine.dispose()
