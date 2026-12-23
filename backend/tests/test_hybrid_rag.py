import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.core.embeddings import EmbeddingConfig, EmbeddingService
from app.core.models import EventType, MapNode, NodeType
from app.core.rag import extract_and_store_turn_facts, ingest_lore_document, retrieve_game_context
from app.database.store import GameStore
from app.services.game_services import GameService


class _StubSemanticEmbeddingService(EmbeddingService):
    """可控语义向量桩：把特定语义概念映射到正交基向量，用于验证 Hybrid RRF 语义召回"""

    def __init__(self, fail: bool = False):
        super().__init__()
        self.fail = fail

    @staticmethod
    def _encode_one(text: str) -> np.ndarray:
        v = np.zeros(4, dtype=np.float32)
        if any(k in text for k in ("独眼", "老汤姆", "绕行", "安全路线")):
            v[0] = 1.0
        if any(k in text for k in ("祭坛", "首领", "圣物", "深处秘密")):
            v[1] = 1.0
        if any(k in text for k in ("黑铁", "符文锻造", "古代工艺")):
            v[2] = 1.0
        if float(np.linalg.norm(v)) < 1e-6:
            v[3] = 1.0
        return v / float(np.linalg.norm(v))

    def embed_texts(self, texts: list[str], config: EmbeddingConfig | None = None):
        if self.fail or (config and config.provider == "disabled"):
            return None
        return [self._encode_one(t) for t in texts]


def _make_env(tmp_path: Path, llm_provider=None) -> tuple[GameStore, GameService]:
    db_path = tmp_path / "hybrid_rag.db"
    store = GameStore(f"sqlite:///{db_path.as_posix()}")
    svc = GameService(store, llm_provider=llm_provider)
    svc.init_world(world_id="dark_forest")
    return store, svc


def test_fog_of_war_blocks_unvisited_nodes_and_gm_lore_for_player(tmp_path: Path):
    store, svc = _make_env(tmp_path)
    cfg = EmbeddingConfig(provider="disabled")
    inst_id = (store.get_world() or {}).get("meta", {}).get("instance_id", "")

    # 写入一条 gm_only 世界书与一条 public 世界书，并重开一局冻结最新世界书版本
    ingest_lore_document(
        store,
        world_id="dark_forest",
        doc_name="暗线设定.md",
        content="# 祭坛暗线\n哥布林首领格鲁克其实受控于深渊低语石。",
        visibility="gm_only",
        instance_id=inst_id,
        embedding_config=cfg,
    )
    ingest_lore_document(
        store,
        world_id="dark_forest",
        doc_name="边陲常识.md",
        content="# 边陲传闻\n老汤姆经营的起点酒馆是冒险者交换情报的据点。",
        visibility="public",
        instance_id=inst_id,
        embedding_config=cfg,
    )
    svc.init_world(world_id="dark_forest")

    # 玩家在起点酒馆（node_1，唯一 visited=True 节点），询问未探索节点 node_6（哥布林祭坛）与 gm_only 暗线
    player_hits = retrieve_game_context(
        store,
        query="哥布林祭坛和深渊低语石",
        top_k=6,
        scope="player",
        embedding_config=cfg,
    )
    assert not any(h["doc_id"] == "node:node_6" for h in player_hits)
    assert not any("深渊低语石" in h["content"] for h in player_hits)

    # GM 视角（如节点懒渲染）可以看到 gm_only 世界书与全量节点
    gm_hits = retrieve_game_context(
        store,
        query="哥布林祭坛和深渊低语石",
        top_k=6,
        scope="gm",
        embedding_config=cfg,
    )
    assert any("深渊低语石" in h["content"] for h in gm_hits)


def test_hybrid_rrf_retrieves_semantic_match_without_lexical_overlap(tmp_path: Path):
    store, svc = _make_env(tmp_path)
    stub_emb = _StubSemanticEmbeddingService()
    cfg = EmbeddingConfig(provider="local", model="stub-semantic-v1")
    inst_id = (store.get_world() or {}).get("meta", {}).get("instance_id", "")

    ingest_lore_document(
        store,
        world_id="dark_forest",
        doc_name="锻造志.md",
        content="# 符文锻造\n矮人大师用星陨铁打造出可以破除腐化护甲的武器。",
        visibility="public",
        instance_id=inst_id,
        embedding_service=stub_emb,
        embedding_config=cfg,
    )
    svc.init_world(world_id="dark_forest")

    # Query 与正文几乎没有字面重合，仅在语义向量上同属“古代工艺/黑铁”维度
    hits = retrieve_game_context(
        store,
        query="黑铁古代工艺",
        top_k=4,
        scope="player",
        embedding_service=stub_emb,
        embedding_config=cfg,
    )
    assert hits
    assert hits[0]["retrieval_mode"] == "hybrid"
    assert any(h["source_type"] == "lorebook" and "星陨铁" in h["content"] for h in hits)


def test_switching_chat_llm_and_reset_preserves_lorebook_rag(tmp_path: Path):
    store, svc = _make_env(tmp_path)
    stub_emb = _StubSemanticEmbeddingService()
    cfg = EmbeddingConfig(provider="local", model="stub-semantic-v1")
    inst_id = (store.get_world() or {}).get("meta", {}).get("instance_id", "")

    ingest_lore_document(
        store,
        world_id="dark_forest",
        doc_name="边陲设定.md",
        content="# 古代工艺\n黑铁矿脉隐藏在北方裂谷之下。",
        visibility="public",
        instance_id=inst_id,
        embedding_service=stub_emb,
        embedding_config=cfg,
    )
    svc.init_world(world_id="dark_forest")
    store.save_memory_fact(
        {
            "fact_id": "fact_1",
            "node_id": "node_1",
            "turn_index": 2,
            "importance": 5,
            "content": "老汤姆透露了绕行墓园的安全路线。",
        }
    )

    # 模拟热切换多个对话 LLM 配置
    store.save_llm_config(
        {
            "config_id": "llm_a",
            "name": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-a",
            "is_active": True,
        }
    )
    store.save_llm_config(
        {
            "config_id": "llm_b",
            "name": "Qwen",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-max",
            "api_key": "sk-b",
            "is_active": False,
        }
    )
    store.activate_llm_config("llm_b")

    hits_after_switch = retrieve_game_context(
        store,
        query="黑铁矿脉",
        top_k=4,
        scope="player",
        embedding_service=stub_emb,
        embedding_config=cfg,
    )
    assert any(h["source_type"] == "lorebook" and "黑铁矿脉" in h["content"] for h in hits_after_switch)

    # 单局 reset 应清空 memory_facts，但保留静态世界书 knowledge_chunks
    store.reset()
    svc.init_world(world_id="dark_forest")
    assert store.list_memory_facts() == []
    assert any(c["doc_name"] == "边陲设定.md" for c in store.list_knowledge_chunks("dark_forest"))


def test_embedding_failure_falls_back_gracefully_to_bm25(tmp_path: Path):
    store, _ = _make_env(tmp_path)
    broken_emb = _StubSemanticEmbeddingService(fail=True)
    cfg = EmbeddingConfig(provider="local", model="broken-model")

    hits = retrieve_game_context(
        store,
        query="老汤姆绕行路线",
        top_k=4,
        scope="player",
        embedding_service=broken_emb,
        embedding_config=cfg,
    )
    assert hits
    assert all(h["retrieval_mode"] == "bm25" for h in hits)
    assert any(h["source_type"] == "npc_profile" and "老汤姆" in h["content"] for h in hits)


def test_node_renderer_receives_gm_rag_context(tmp_path: Path):
    captured_payloads: list[dict] = []

    class _CaptureLLM:
        def invoke(self, messages):
            captured_payloads.append(json.loads(messages[-1].content))
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "node_name": "黑雾断崖",
                        "node_description": "寒风掠过潮湿崖壁，远处传来低沉金属回响。",
                        "event_title": "断崖异响",
                        "event_description": "崖边石碑裂隙间露出半截刻有古代符文的残刃。",
                        "enemy_name": "",
                    },
                    ensure_ascii=False,
                )
            )

    store, svc = _make_env(tmp_path, llm_provider=lambda: _CaptureLLM())
    ingest_lore_document(
        store,
        world_id="dark_forest",
        doc_name="迷雾暗线.md",
        content="# 暗黑奇幻伏笔\n迷雾荒野深处埋藏着古代符文遗迹与腐化哨塔。",
        visibility="gm_only",
        embedding_config=EmbeddingConfig(provider="disabled"),
    )

    new_node = MapNode(
        node_id="node_dyn_1",
        node_name="未知区域",
        node_type=NodeType.EVENT,
        description="",
        difficulty=6,
        layer=2,
        content_generated=False,
        visited=False,
    )
    world = store.get_world()
    svc._prepare_node_event(
        new_node,
        all_entities={},
        world_meta=world["meta"],
        prev_node_name="起点酒馆",
    )

    assert captured_payloads
    rag_ctx = captured_payloads[0].get("rag_context") or []
    assert any("古代符文遗迹" in line or "迷雾荒野" in line for line in rag_ctx)
    assert new_node.node_name == "黑雾断崖"


def test_memory_facts_extraction_and_recall(tmp_path: Path):
    store, svc = _make_env(tmp_path)
    cfg = EmbeddingConfig(provider="disabled")
    snap = svc.get_snapshot()

    # 1. 普通规则拦截与未击杀普攻不应污染 memory_facts
    assert (
        extract_and_store_turn_facts(
            store,
            action={"type": "move", "target": "node_2"},
            result={"error": "当前事件未结束，无法离开"},
            snapshot=snap,
            embedding_config=cfg,
        )
        == []
    )
    assert (
        extract_and_store_turn_facts(
            store,
            action={"type": "attack", "target": "enemy_goblin"},
            result={"damage": 8, "target_defeated": False},
            snapshot=snap,
            embedding_config=cfg,
        )
        == []
    )

    # 2. NPC 对话与击杀掉落应提炼为高信噪比长期事实并可被检索召回
    facts_npc = extract_and_store_turn_facts(
        store,
        action={"type": "talk_npc", "npc_id": "npc_innkeeper", "topic": "秘道"},
        result={"npc_name": "老汤姆", "dialogue_hint": "石棺暗格里藏着银钥匙"},
        snapshot=snap,
        embedding_config=cfg,
    )
    assert len(facts_npc) == 1

    facts_kill = extract_and_store_turn_facts(
        store,
        action={"type": "attack", "target": "enemy_goblin"},
        result={
            "target_name": "洞穴哥布林",
            "target_defeated": True,
            "loot": [{"name": "锈蚀铁钥"}],
        },
        snapshot=snap,
        embedding_config=cfg,
    )
    assert len(facts_kill) == 1

    hits = retrieve_game_context(
        store,
        query="老汤姆说银钥匙藏在哪里？",
        top_k=4,
        scope="player",
        embedding_config=cfg,
    )
    assert any(h["source_type"] == "memory_fact" and "银钥匙" in h["content"] for h in hits)


def test_default_lorebooks_seeded_once_and_respect_user_deletion(tmp_path: Path):
    store, svc = _make_env(tmp_path)
    chunks = store.list_knowledge_chunks("dark_forest")
    doc_names = {c["doc_name"] for c in chunks}
    assert "迷雾荒野编年史.md" in doc_names
    assert "深渊低语暗线.md" in doc_names

    # 用户主动删除后，再次 init_world 不应强行复活已删文档
    store.delete_knowledge_chunks("dark_forest")
    svc.init_world(world_id="dark_forest")
    assert store.list_knowledge_chunks("dark_forest") == []
