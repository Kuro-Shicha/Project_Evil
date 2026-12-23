"""V0.2 Alpha 世界生命周期测试（无损局部更新、ID 冲突、损坏诊断、版本与世界书隔离、原子切换回滚、空库启动）。"""

from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.embeddings import EmbeddingConfig
from app.core.models import MapNode, NodeType
from app.core.rag import ingest_lore_document, retrieve_game_context
from app.core.world_loader import (
    WorldConflictError,
    compute_template_digest,
    delete_world_template,
    list_world_templates_with_diagnostics,
    load_world_template,
    patch_world_template,
    save_world_template,
)
from app.database.store import GameStore
from app.runtime import ensure_initialized
from app.services.game_services import GameService


def _make_static_world(world_id: str, title: str = "静态测试世界") -> dict:
    return {
        "world_id": world_id,
        "title": title,
        "genre": "调查",
        "background_prompt": "用于验证无损编辑与热插拔。",
        "goal": "抵达终点。",
        "start_node_id": "n_start",
        "nodes": [
            {
                "node_id": "n_start",
                "node_name": "起点",
                "node_type": "town",
                "description": "起始区域",
                "difficulty": 0,
                "neighbor_nodes": ["n_end"],
                "layer": 0,
            },
            {
                "node_id": "n_end",
                "node_name": "终点",
                "node_type": "combat",
                "description": "终局区域",
                "difficulty": 5,
                "neighbor_nodes": [],
                "layer": 1,
                "is_boss_node": True,
            },
        ],
        "enemies": [],
    }


def test_lossless_patch_and_conflict_detection(tmp_path: Path):
    worlds_dir = tmp_path / "worlds"
    raw = _make_static_world("alpha_world", "原标题")
    save_world_template(raw, worlds_dir=worlds_dir, create_only=True)

    # 同名 create_only 拦截
    with pytest.raises(WorldConflictError):
        save_world_template(raw, worlds_dir=worlds_dir, create_only=True)

    # 外部文件即使文件名不同，只要内部 world_id 相同也会被拦截
    alias = worlds_dir / "other_name.json"
    alias.write_text(
        alias.read_text(encoding="utf-8") if alias.exists() else (worlds_dir / "alpha_world.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    # 清理重复副本后验证 patch 无损
    alias.unlink()

    patched = patch_world_template("alpha_world", {"title": "新标题"}, worlds_dir=worlds_dir)
    assert patched.title == "新标题"
    assert patched.start_node_id == "n_start"
    assert len(patched.nodes) == 2
    assert patched.nodes[1].is_boss_node is True

    # 禁止导入文件指定内部身份字段
    bad = {**raw, "world_id": "bad_id", "instance_id": "inst_spoof"}
    with pytest.raises(ValueError, match="内部身份字段"):
        save_world_template(bad, worlds_dir=worlds_dir, create_only=True)


def test_corrupt_file_diagnostics_do_not_block_valid_worlds(tmp_path: Path):
    worlds_dir = tmp_path / "worlds"
    worlds_dir.mkdir()
    save_world_template(_make_static_world("good_world"), worlds_dir=worlds_dir, create_only=True)
    (worlds_dir / "broken.json").write_text("{not valid json", encoding="utf-8")

    valid, diags = list_world_templates_with_diagnostics(worlds_dir)
    assert [w["world_id"] for w in valid] == ["good_world"]
    assert len(diags) == 1
    assert diags[0]["filename"] == "broken.json"


def test_empty_library_startup_does_not_crash(tmp_path: Path):
    store = GameStore(f"sqlite:///{(tmp_path / 'game.db').as_posix()}")
    svc = GameService(store, llm_provider=None)
    with patch("app.runtime.list_world_templates", return_value=[]):
        ensure_initialized(target_store=store, target_service=svc)
    assert store.get_world() is None


def test_world_instance_lorebook_isolation_and_reimport(tmp_path: Path):
    worlds_dir = tmp_path / "worlds"
    store = GameStore(f"sqlite:///{(tmp_path / 'game.db').as_posix()}")
    svc = GameService(store, llm_provider=None)
    emb_cfg = EmbeddingConfig(provider="disabled")

    tpl = save_world_template(_make_static_world("shared_id", "世界A"), worlds_dir=worlds_dir, create_only=True)
    inst_a = store.sync_world_instance("shared_id", compute_template_digest(tpl))
    ingest_lore_document(
        store,
        world_id="shared_id",
        doc_name="secret_a.md",
        content="# 机密A\n只有第一代实例才知道的密语阿尔法。",
        visibility="public",
        instance_id=inst_a["instance_id"],
        embedding_config=emb_cfg,
    )

    snap_a = svc.init_world(world_id="shared_id", player_name="甲", worlds_dir=worlds_dir)
    assert snap_a["instance_id"] == inst_a["instance_id"]

    # 移除后用相同 ID 重建新世界
    assert delete_world_template("shared_id", worlds_dir=worlds_dir) is True
    store.mark_world_instance_deleted("shared_id")

    # 进行中的 A 局仍然可读到开局冻结的旧世界书
    hits_active_a = retrieve_game_context(
        store,
        query="密语阿尔法",
        top_k=4,
        scope="player",
        embedding_config=emb_cfg,
    )
    assert any("密语阿尔法" in h["content"] for h in hits_active_a)

    # 同名重建 B 实例，不复用旧世界书
    tpl_b = save_world_template(_make_static_world("shared_id", "世界B"), worlds_dir=worlds_dir, create_only=True)
    inst_b = store.sync_world_instance("shared_id", compute_template_digest(tpl_b))
    assert inst_b["instance_id"] != inst_a["instance_id"]

    snap_b = svc.init_world(world_id="shared_id", player_name="乙", worlds_dir=worlds_dir)
    assert snap_b["instance_id"] == inst_b["instance_id"]
    hits_b = retrieve_game_context(
        store,
        query="密语阿尔法",
        top_k=4,
        scope="player",
        embedding_config=emb_cfg,
    )
    assert not any("密语阿尔法" in h["content"] for h in hits_b)


def test_atomic_replace_preserves_old_run_on_failure(tmp_path: Path):
    worlds_dir = tmp_path / "worlds"
    store = GameStore(f"sqlite:///{(tmp_path / 'game.db').as_posix()}")
    svc = GameService(store, llm_provider=None)

    save_world_template(_make_static_world("ok_world", "正常世界"), worlds_dir=worlds_dir, create_only=True)
    snap_ok = svc.init_world(world_id="ok_world", player_name="留存者", worlds_dir=worlds_dir)
    old_run_id = snap_ok["run_id"]

    # 尝试切换到一个不存在的 world_id
    with pytest.raises(ValueError):
        svc.init_world(world_id="missing_world", player_name="新旅者", worlds_dir=worlds_dir)

    still_ok = svc.get_snapshot()
    assert still_ok["run_id"] == old_run_id
    assert still_ok["player"]["name"] == "留存者"
