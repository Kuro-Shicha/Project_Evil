from collections import Counter
from dataclasses import dataclass
import hashlib
import math
import re
from typing import Any, Literal

from app.core.embeddings import (
    EmbeddingConfig,
    EmbeddingService,
    blob_to_vector,
    cosine_similarities,
    get_embedding_service,
    load_embedding_config,
    vector_to_blob,
)
from app.core.models import MapNode
from app.database.store import GameStore


_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")


def _tokenize(text: str) -> list[str]:
    """轻量中英文混合分词：英文单词 + 中文单字与双字词（2-gram），无需外部模型即可精准召回中文专有名词"""
    raw = text.lower().strip()
    if not raw:
        return []
    base_tokens = _TOKEN_RE.findall(raw)
    tokens: list[str] = list(base_tokens)
    for i in range(len(base_tokens) - 1):
        a, b = base_tokens[i], base_tokens[i + 1]
        if len(a) == 1 and len(b) == 1 and "\u4e00" <= a <= "\u9fff" and "\u4e00" <= b <= "\u9fff":
            tokens.append(a + b)
    return tokens


@dataclass(frozen=True)
class RagDocument:
    doc_id: str
    source_type: str  # "world_lore" | "lorebook" | "node_lore" | "npc_profile" | "memory_fact" | "history"
    source_label: str
    title: str
    content: str
    embedding_model: str = ""
    embedding_dim: int = 0
    embedding_blob: bytes | None = None
    importance: int = 3


def split_lore_markdown(
    text: str,
    *,
    world_id: str,
    doc_name: str,
    visibility: str = "public",
    max_chars: int = 420,
    overlap: int = 60,
) -> list[dict[str, Any]]:
    """按 Markdown 标题与段落切分世界书文档，输出待入库切片列表"""
    raw = text.strip()
    if not raw:
        return []

    sections: list[tuple[str, list[str]]] = []
    cur_title = doc_name
    cur_lines: list[str] = []

    for line in raw.splitlines():
        m = _HEADING_RE.match(line.strip())
        if m:
            if cur_lines:
                sections.append((cur_title, cur_lines))
                cur_lines = []
            cur_title = m.group(2).strip()
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_title, cur_lines))

    chunks: list[dict[str, Any]] = []
    safe_overlap = max(0, min(overlap, max_chars // 3))
    idx = 0

    for sec_title, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        start = 0
        while start < len(body):
            piece = body[start : start + max_chars].strip()
            if piece:
                digest = hashlib.sha1(f"{world_id}:{doc_name}:{idx}:{piece}".encode("utf-8")).hexdigest()[:12]
                chunks.append(
                    {
                        "chunk_id": f"lore_{world_id}_{digest}",
                        "world_id": world_id,
                        "doc_name": doc_name,
                        "title": sec_title,
                        "content": piece,
                        "visibility": "gm_only" if visibility == "gm_only" else "public",
                    }
                )
                idx += 1
            if start + max_chars >= len(body):
                break
            start += max(1, max_chars - safe_overlap)

    return chunks


def ingest_lore_document(
    store: GameStore,
    *,
    world_id: str,
    doc_name: str,
    content: str,
    visibility: str = "public",
    instance_id: str = "",
    embedding_service: EmbeddingService | None = None,
    embedding_config: EmbeddingConfig | None = None,
) -> dict[str, Any]:
    """切分、向量化并持久化世界书文档到 SQLite（支持按 instance_id 隔离与无 Embedding 时纯文本落盘）"""
    chunks = split_lore_markdown(
        content,
        world_id=world_id,
        doc_name=doc_name,
        visibility=visibility,
    )
    if not chunks:
        return {"world_id": world_id, "doc_name": doc_name, "chunk_count": 0, "embedded": False}

    # 为同一世界不同实例生成互不冲突的 chunk_id
    for chunk in chunks:
        chunk["instance_id"] = instance_id
        if instance_id:
            digest = hashlib.sha1(
                f"{instance_id}:{doc_name}:{chunk['chunk_id']}".encode("utf-8")
            ).hexdigest()[:12]
            chunk["chunk_id"] = f"lore_{world_id}_{digest}"

    cfg = embedding_config or load_embedding_config(store)
    emb_svc = embedding_service or get_embedding_service()
    texts = [f"{c['title']} {c['content']}" for c in chunks]
    vecs = emb_svc.embed_texts(texts, config=cfg)

    embedded = vecs is not None and len(vecs) == len(chunks)
    if embedded and vecs is not None:
        for chunk, vec in zip(chunks, vecs):
            chunk["embedding_model"] = cfg.fingerprint
            chunk["embedding_dim"] = int(vec.size)
            chunk["embedding_blob"] = vector_to_blob(vec)
    else:
        for chunk in chunks:
            chunk["embedding_model"] = ""
            chunk["embedding_dim"] = 0
            chunk["embedding_blob"] = None

    store.delete_knowledge_chunks(
        world_id=world_id,
        doc_name=doc_name,
        instance_id=instance_id if instance_id else None,
    )
    saved = store.save_knowledge_chunks(chunks)
    return {
        "world_id": world_id,
        "instance_id": instance_id,
        "doc_name": doc_name,
        "chunk_count": saved,
        "embedded": embedded,
        "embedding_model": cfg.fingerprint if embedded else "bm25_only",
    }


class GameKnowledgeRetriever:
    """
    面向世界观、世界书、节点、NPC 资料与历史记忆的混合检索器：
    - 稀疏路：中英文 2-gram BM25
    - 稠密路：独立 Embedding 余弦相似度（校验模型指纹，切对话 LLM 零影响）
    - 融合层：RRF（Reciprocal Rank Fusion），Embedding 不可用时自动无缝降级纯 BM25
    - 权限层：支持 player（战争迷雾防剧透）与 gm（内容生成视角）双模式
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75, rrf_k: int = 60):
        self.k1 = k1
        self.b = b
        self.rrf_k = rrf_k

    @staticmethod
    def build_corpus(
        world_meta: dict[str, Any] | None,
        nodes: list[MapNode],
        narrative_logs: list[dict[str, Any]],
        *,
        current_node_id: str = "",
        scope: Literal["player", "gm"] = "player",
        knowledge_chunks: list[dict[str, Any]] | None = None,
        memory_facts: list[dict[str, Any]] | None = None,
    ) -> list[RagDocument]:
        docs: list[RagDocument] = []
        meta = world_meta or {}

        # 1. 世界观总设定与主线目标
        if meta.get("background_prompt") or meta.get("goal"):
            title = str(meta.get("title") or meta.get("world_id") or "当前世界观")
            genre = str(meta.get("genre") or "")
            docs.append(
                RagDocument(
                    doc_id="lore:world_bg",
                    source_type="world_lore",
                    source_label=f"世界观设定 · {title}",
                    title=f"{title} ({genre})" if genre else title,
                    content=f"世界观：{title}（{genre}）。背景：{meta.get('background_prompt', '')} 本局目标：{meta.get('goal', '')}",
                )
            )

        # 2. 静态世界书 / Lorebook 切片（按 visibility 过滤）
        for chunk in knowledge_chunks or []:
            vis = str(chunk.get("visibility") or "public")
            if scope == "player" and vis != "public":
                continue
            doc_name = str(chunk.get("doc_name") or "世界书")
            title = str(chunk.get("title") or doc_name)
            content = str(chunk.get("content") or "").strip()
            if not content:
                continue
            docs.append(
                RagDocument(
                    doc_id=f"lorebook:{chunk.get('chunk_id', '')}",
                    source_type="lorebook",
                    source_label=f"世界书 · {doc_name}" + (" [GM]" if vis == "gm_only" else ""),
                    title=title,
                    content=content,
                    embedding_model=str(chunk.get("embedding_model") or ""),
                    embedding_dim=int(chunk.get("embedding_dim") or 0),
                    embedding_blob=chunk.get("embedding_blob"),
                )
            )

        # 3. 地图节点设定与 NPC 档案（player 视角严格执行战争迷雾过滤，防止剧透未探索区域）
        for node in nodes:
            is_visible_to_player = bool(node.visited) or (
                bool(current_node_id) and node.node_id == current_node_id
            )
            if scope == "player" and not is_visible_to_player:
                continue
            if node.description.strip():
                docs.append(
                    RagDocument(
                        doc_id=f"node:{node.node_id}",
                        source_type="node_lore",
                        source_label=f"区域设定 · {node.node_name}",
                        title=node.node_name,
                        content=(
                            f"区域【{node.node_name}】({node.node_type.value}, 难度{node.difficulty})："
                            f"{node.description}"
                        ),
                    )
                )
            for npc in node.npcs:
                status = "存活" if npc.is_alive else "已死亡"
                docs.append(
                    RagDocument(
                        doc_id=f"npc:{npc.npc_id}",
                        source_type="npc_profile",
                        source_label=f"NPC 档案 · {npc.name}",
                        title=f"{npc.name} ({npc.role})",
                        content=(
                            f"NPC【{npc.name}】({npc.role}，状态：{status}，位于【{node.node_name}】)："
                            f"{npc.description} 情报提示：{npc.dialogue_hint}"
                        ),
                    )
                )

        # 4. 单局提炼事实记忆（高信噪比长期记忆）
        for fact in memory_facts or []:
            content = str(fact.get("content") or "").strip()
            if not content:
                continue
            turn_idx = int(fact.get("turn_index") or 0)
            docs.append(
                RagDocument(
                    doc_id=f"fact:{fact.get('fact_id', turn_idx)}",
                    source_type="memory_fact",
                    source_label=f"关键记忆 · 第 {turn_idx} 回合",
                    title=f"第 {turn_idx} 回合关键事实",
                    content=content[:360],
                    embedding_model=str(fact.get("embedding_model") or ""),
                    embedding_dim=int(fact.get("embedding_dim") or 0),
                    embedding_blob=fact.get("embedding_blob"),
                    importance=int(fact.get("importance") or 3),
                )
            )

        # 5. 历史剧情与对话记录
        for idx, log in enumerate(narrative_logs):
            text = str(log.get("text") or "").strip()
            if not text:
                continue
            role = "玩家" if log.get("role") == "player" else "DM"
            ts = str(log.get("timestamp") or "")
            docs.append(
                RagDocument(
                    doc_id=f"history:{log.get('id', idx)}",
                    source_type="history",
                    source_label=f"历史剧情 · {role}" + (f" ({ts})" if ts else ""),
                    title=f"第 {idx + 1} 条记录 ({role})",
                    content=text[:320],
                )
            )

        return docs

    def _score_bm25(self, query: str, docs: list[RagDocument]) -> dict[str, float]:
        query_tokens = _tokenize(query)
        if not query_tokens or not docs:
            return {}

        tokenized_docs = [_tokenize(f"{d.title} {d.content}") for d in docs]
        doc_count = len(docs)
        avg_dl = sum(len(t) for t in tokenized_docs) / max(1, doc_count)

        df: Counter[str] = Counter()
        for toks in tokenized_docs:
            for tok in set(toks):
                df[tok] += 1

        q_lower = query.lower()
        scores: dict[str, float] = {}
        for doc, toks in zip(docs, tokenized_docs):
            if not toks:
                continue
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for q_tok in set(query_tokens):
                freq = tf.get(q_tok, 0)
                if freq <= 0:
                    continue
                n_qi = df.get(q_tok, 0)
                idf = math.log(1.0 + (doc_count - n_qi + 0.5) / (n_qi + 0.5))
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / max(1.0, avg_dl)))
                score += idf * (freq * (self.k1 + 1.0)) / denom

            if doc.title.lower() in q_lower or any(
                part in q_lower for part in doc.title.lower().split() if len(part) >= 2
            ):
                score += 1.5

            if score > 0.0:
                scores[doc.doc_id] = score
        return scores

    def _score_vector(
        self,
        query: str,
        docs: list[RagDocument],
        *,
        embedding_service: EmbeddingService,
        embedding_config: EmbeddingConfig,
    ) -> dict[str, float] | None:
        if embedding_config.provider == "disabled" or not docs:
            return None

        query_vec = embedding_service.embed_query(query, config=embedding_config)
        if query_vec is None:
            return None

        fp = embedding_config.fingerprint
        doc_vecs: list[Any] = [None] * len(docs)
        missing_indices: list[int] = []
        missing_texts: list[str] = []

        for idx, doc in enumerate(docs):
            # 严格校验模型指纹，避免不同 Embedding 模型向量混算
            if doc.embedding_blob and doc.embedding_model == fp:
                cached = blob_to_vector(doc.embedding_blob, expected_dim=doc.embedding_dim or int(query_vec.size))
                if cached is not None and cached.size == query_vec.size:
                    doc_vecs[idx] = cached
                    continue
            missing_indices.append(idx)
            missing_texts.append(f"{doc.title} {doc.content}")

        if missing_texts:
            computed = embedding_service.embed_texts(missing_texts, config=embedding_config)
            if computed is None or len(computed) != len(missing_indices):
                return None
            for idx, vec in zip(missing_indices, computed):
                doc_vecs[idx] = vec

        if any(v is None for v in doc_vecs):
            return None

        sims = cosine_similarities(query_vec, doc_vecs)
        return {doc.doc_id: sim for doc, sim in zip(docs, sims)}

    def retrieve(
        self,
        query: str,
        docs: list[RagDocument],
        top_k: int = 4,
        min_score: float = 0.2,
        *,
        embedding_service: EmbeddingService | None = None,
        embedding_config: EmbeddingConfig | None = None,
        min_vector_score: float = 0.28,
    ) -> list[dict[str, Any]]:
        """执行混合检索（BM25 + Dense Cosine + RRF）；若 Embedding 不可用则自动降级纯 BM25"""
        if not query.strip() or not docs:
            return []

        bm25_scores = self._score_bm25(query, docs)
        vector_scores: dict[str, float] | None = None
        if embedding_service is not None and embedding_config is not None:
            vector_scores = self._score_vector(
                query,
                docs,
                embedding_service=embedding_service,
                embedding_config=embedding_config,
            )

        doc_map = {d.doc_id: d for d in docs}

        # 纯 BM25 降级路径
        if vector_scores is None:
            ranked = sorted(
                ((score, doc_map[doc_id]) for doc_id, score in bm25_scores.items() if score >= min_score),
                key=lambda pair: pair[0],
                reverse=True,
            )
            return [
                {
                    "doc_id": doc.doc_id,
                    "source_type": doc.source_type,
                    "source_label": doc.source_label,
                    "title": doc.title,
                    "content": doc.content,
                    "score": round(score, 3),
                    "bm25_score": round(score, 3),
                    "vector_score": None,
                    "retrieval_mode": "bm25",
                }
                for score, doc in ranked[:top_k]
            ]

        # Hybrid RRF 融合路径
        bm25_rank = {
            doc_id: rank
            for rank, (doc_id, score) in enumerate(
                sorted(bm25_scores.items(), key=lambda kv: kv[1], reverse=True),
                start=1,
            )
            if score >= min_score
        }
        vec_rank = {
            doc_id: rank
            for rank, (doc_id, score) in enumerate(
                sorted(vector_scores.items(), key=lambda kv: kv[1], reverse=True),
                start=1,
            )
            if score >= min_vector_score
        }

        candidate_ids = set(bm25_rank.keys()) | set(vec_rank.keys())
        fused: list[tuple[float, RagDocument]] = []
        for doc_id in candidate_ids:
            doc = doc_map[doc_id]
            rrf = 0.0
            if doc_id in bm25_rank:
                rrf += 1.0 / (self.rrf_k + bm25_rank[doc_id])
            if doc_id in vec_rank:
                rrf += 1.2 / (self.rrf_k + vec_rank[doc_id])
            # 对关键记忆事实给予轻微重要性加权
            if doc.source_type == "memory_fact" and doc.importance >= 4:
                rrf *= 1.08
            fused.append((rrf, doc))

        fused.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "doc_id": doc.doc_id,
                "source_type": doc.source_type,
                "source_label": doc.source_label,
                "title": doc.title,
                "content": doc.content,
                "score": round(rrf_score, 4),
                "bm25_score": round(bm25_scores.get(doc.doc_id, 0.0), 3),
                "vector_score": round(vector_scores.get(doc.doc_id, 0.0), 3),
                "retrieval_mode": "hybrid",
            }
            for rrf_score, doc in fused[:top_k]
        ]


def extract_and_store_turn_facts(
    store: GameStore,
    *,
    action: dict[str, Any] | None,
    result: dict[str, Any] | None,
    snapshot: dict[str, Any] | None,
    story: str = "",
    embedding_service: EmbeddingService | None = None,
    embedding_config: EmbeddingConfig | None = None,
) -> list[dict[str, Any]]:
    """
    确定性高信噪比长期事实记忆提炼（零额外 LLM 调用，不增加回合延迟）：
    仅提取具备长期剧情价值的事件（NPC 情报、开锁、击杀敌人/掉落、领悟技能、新区域遭遇、检定成功），
    过滤普通掉血/挥砍流水账，并自动向量化写入 SQLite memory_facts 表。
    """
    if not isinstance(action, dict) or not isinstance(result, dict) or "error" in result:
        return []

    snap = snapshot or {}
    cur_node = snap.get("current_node") or {}
    node_id = str(cur_node.get("node_id") or "")
    node_name = str(cur_node.get("node_name") or "未知区域")
    world = store.get_world() or {}
    turn_index = int(world.get("action_count") or 0)
    atype = str(action.get("type") or "")

    candidates: list[tuple[int, str]] = []  # (importance, fact_text)

    # 1. 与 NPC 对话获取情报
    if atype == "talk_npc":
        npc_name = str(result.get("npc_name") or action.get("npc_id") or "NPC")
        topic = str(result.get("topic") or action.get("topic") or "").strip()
        hint = str(result.get("dialogue_hint") or "").strip()
        detail = hint or story.strip()[:140]
        if detail:
            topic_part = f"（话题：{topic[:30]}）" if topic else ""
            candidates.append((5, f"在【{node_name}】与【{npc_name}】交谈{topic_part}：{detail}"))

    # 2. 使用钥匙开锁
    elif atype == "unlock":
        key_name = str(result.get("used_key_name") or "钥匙")
        target_name = str(result.get("target_node_name") or "封锁区域")
        candidates.append((4, f"在【{node_name}】使用「{key_name}」解锁了通往【{target_name}】的道路。"))

    # 3. 击败敌人 / 首领或掉落战利品
    if atype in ("attack", "cast_skill"):
        target_defeated = bool(result.get("target_defeated") or result.get("victory"))
        loot_items = result.get("loot") or result.get("dropped_items") or []
        if target_defeated or loot_items:
            enemy_name = str(result.get("target_name") or result.get("defender_name") or "敌人")
            loot_names = "、".join(
                str(it.get("name") or "") for it in loot_items if isinstance(it, dict) and it.get("name")
            )
            imp = 5 if result.get("victory") else 4
            text = f"在【{node_name}】击败了【{enemy_name}】"
            if loot_names:
                text += f"，获得战利品：{loot_names}"
            candidates.append((imp, text + "。"))

    # 4. 移动抵达新区域并触发随机事件
    if atype == "move":
        triggered = result.get("triggered_event") or cur_node.get("active_event")
        if isinstance(triggered, dict) and triggered.get("title"):
            ev_title = str(triggered.get("title") or "")
            ev_desc = str(triggered.get("description") or "").strip()[:100]
            candidates.append((3, f"抵达【{node_name}】并遭遇【{ev_title}】：{ev_desc}"))

    # 5. 自由属性检定成功（施加状态或化解遭遇）
    if atype == "attribute_check":
        outcome = str((result.get("roll_result") or {}).get("outcome") or "")
        if outcome in ("success", "critical_success"):
            intent = str(action.get("intent_summary") or result.get("intent_summary") or "").strip()
            eff = result.get("applied_effect")
            eff_name = str(eff.get("name") or "") if isinstance(eff, dict) else ""
            if intent:
                text = f"在【{node_name}】成功完成了「{intent[:60]}」"
                if eff_name:
                    text += f"（施加效果：{eff_name}）"
                candidates.append((3, text + "。"))

    # 6. 领悟新技能（可伴随任意战斗/事件回合出现）
    for skill_key in ("learned_skill", "pending_skill"):
        sk = result.get(skill_key)
        if isinstance(sk, dict) and sk.get("name"):
            sk_name = str(sk.get("name"))
            sk_desc = str(sk.get("description") or "").strip()[:80]
            candidates.append((4, f"在【{node_name}】领悟了技能「{sk_name}」：{sk_desc}"))

    if not candidates:
        return []

    existing_contents = {str(f.get("content") or "") for f in store.list_memory_facts(limit=40)}
    unique_candidates = [
        (imp, text) for imp, text in candidates if text and text not in existing_contents
    ]
    if not unique_candidates:
        return []

    cfg = embedding_config or load_embedding_config(store)
    emb_svc = embedding_service if embedding_service is not None else get_embedding_service()
    vecs = emb_svc.embed_texts([text for _, text in unique_candidates], config=cfg)
    has_vecs = vecs is not None and len(vecs) == len(unique_candidates)

    saved_facts: list[dict[str, Any]] = []
    for idx, (imp, text) in enumerate(unique_candidates):
        digest = hashlib.sha1(f"{turn_index}:{node_id}:{text}".encode("utf-8")).hexdigest()[:10]
        fact_payload: dict[str, Any] = {
            "fact_id": f"fact_{turn_index}_{digest}",
            "node_id": node_id,
            "turn_index": turn_index,
            "importance": imp,
            "content": text,
            "embedding_model": cfg.fingerprint if has_vecs else "",
            "embedding_dim": int(vecs[idx].size) if (has_vecs and vecs is not None) else 0,
            "embedding_blob": vector_to_blob(vecs[idx]) if (has_vecs and vecs is not None) else None,
        }
        saved_facts.append(store.save_memory_fact(fact_payload))
    return saved_facts


HybridKnowledgeRetriever = GameKnowledgeRetriever


def retrieve_game_context(
    store: GameStore,
    query: str,
    *,
    world_meta: dict[str, Any] | None = None,
    top_k: int = 4,
    scope: Literal["player", "gm"] = "player",
    current_node_id: str | None = None,
    embedding_service: EmbeddingService | None = None,
    embedding_config: EmbeddingConfig | None = None,
) -> list[dict[str, Any]]:
    """
    便捷入口：从 SQLite 当前存档与世界书实时构建语料，执行防剧透 Hybrid RAG 检索。
    - scope="player"：仅召回已探索节点/NPC 与 public 世界书（默认）
    - scope="gm"：允许召回 gm_only 世界书与全量节点上下文（用于节点懒渲染等后台生成）
    """
    world = store.get_world() or {}
    meta = world_meta if world_meta is not None else (world.get("meta") or {})
    cur_nid = current_node_id if current_node_id is not None else str(world.get("current_node_id") or "")
    world_id = str(meta.get("world_id") or "")

    nodes = store.list_nodes()
    logs = store.list_narrative_logs(limit=80)
    visibilities = ("public",) if scope == "player" else ("public", "gm_only")
    run_id = str(meta.get("run_id") or "")
    lore_frozen = bool(meta.get("lore_frozen"))
    if run_id and lore_frozen:
        # 活跃对局严格读取开局冻结的世界书快照，隔离后续模板/世界书修改与删除
        chunks = store.list_run_lore_chunks(run_id, visibilities=visibilities)
    elif world_id:
        inst_id = meta.get("instance_id")
        chunks = store.list_knowledge_chunks(
            world_id,
            instance_id=str(inst_id) if inst_id else None,
            visibilities=visibilities,
        )
    else:
        chunks = []
    facts = store.list_memory_facts(limit=100)

    retriever = GameKnowledgeRetriever()
    corpus = retriever.build_corpus(
        world_meta=meta,
        nodes=nodes,
        narrative_logs=logs,
        current_node_id=cur_nid,
        scope=scope,
        knowledge_chunks=chunks,
        memory_facts=facts,
    )
    cfg = embedding_config or load_embedding_config(store)
    emb_svc = embedding_service if embedding_service is not None else get_embedding_service()
    return retriever.retrieve(
        query=query,
        docs=corpus,
        top_k=top_k,
        embedding_service=emb_svc,
        embedding_config=cfg,
    )
