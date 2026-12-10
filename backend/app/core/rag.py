from collections import Counter
from dataclasses import dataclass
import math
import re
from typing import Any

from app.core.models import MapNode
from app.database.store import GameStore


_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")


def _tokenize(text: str) -> list[str]:
    """轻量中英文混合分词：英文单词 + 中文单字与双字词（2-gram），无需外部模型即可精准召回中文专有名词"""
    raw = text.lower().strip()
    if not raw:
        return []
    base_tokens = _TOKEN_RE.findall(raw)
    tokens: list[str] = list(base_tokens)
    # 追加中文连续双字词（bigram），显著提升实体名/地点名/关键词匹配精度
    for i in range(len(base_tokens) - 1):
        a, b = base_tokens[i], base_tokens[i + 1]
        if len(a) == 1 and len(b) == 1 and "\u4e00" <= a <= "\u9fff" and "\u4e00" <= b <= "\u9fff":
            tokens.append(a + b)
    return tokens


@dataclass(frozen=True)
class RagDocument:
    doc_id: str
    source_type: str  # "world_lore" | "node_lore" | "npc_profile" | "history"
    source_label: str
    title: str
    content: str


class GameKnowledgeRetriever:
    """面向世界观、节点、NPC 资料与历史剧情的零依赖 BM25 检索器（带来源追踪与得分）"""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b

    @staticmethod
    def build_corpus(
        world_meta: dict[str, Any] | None,
        nodes: list[MapNode],
        narrative_logs: list[dict[str, Any]],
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

        # 2. 地图节点设定与 NPC 档案
        for node in nodes:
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

        # 3. 历史剧情与对话记录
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

    def retrieve(
        self,
        query: str,
        docs: list[RagDocument],
        top_k: int = 4,
        min_score: float = 0.2,
    ) -> list[dict[str, Any]]:
        """执行 BM25 检索并返回带来源与分数的召回列表"""
        query_tokens = _tokenize(query)
        if not query_tokens or not docs:
            return []

        tokenized_docs = [_tokenize(f"{d.title} {d.content}") for d in docs]
        doc_count = len(docs)
        avg_dl = sum(len(t) for t in tokenized_docs) / max(1, doc_count)

        df: Counter[str] = Counter()
        for toks in tokenized_docs:
            for tok in set(toks):
                df[tok] += 1

        scored: list[tuple[float, RagDocument]] = []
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

            # 对标题/实体名直接命中的文档给予轻微加权
            q_lower = query.lower()
            if doc.title.lower() in q_lower or any(
                part in q_lower for part in doc.title.lower().split() if len(part) >= 2
            ):
                score += 1.5

            if score >= min_score:
                scored.append((score, doc))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "doc_id": doc.doc_id,
                "source_type": doc.source_type,
                "source_label": doc.source_label,
                "title": doc.title,
                "content": doc.content,
                "score": round(score, 3),
            }
            for score, doc in scored[:top_k]
        ]


def retrieve_game_context(
    store: GameStore,
    query: str,
    *,
    world_meta: dict[str, Any] | None = None,
    top_k: int = 4,
) -> list[dict[str, Any]]:
    """便捷入口：从 SQLite 当前存档实时构建语料并检索相关设定、NPC 与历史剧情"""
    world = store.get_world() or {}
    meta = world_meta if world_meta is not None else (world.get("meta") or {})
    nodes = store.list_nodes()
    logs = store.list_narrative_logs(limit=80)
    retriever = GameKnowledgeRetriever()
    corpus = retriever.build_corpus(world_meta=meta, nodes=nodes, narrative_logs=logs)
    return retriever.retrieve(query=query, docs=corpus, top_k=top_k)
