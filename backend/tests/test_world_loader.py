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
