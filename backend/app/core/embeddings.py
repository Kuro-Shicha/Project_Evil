from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
import threading
from typing import Any, Sequence

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_LOCAL_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
EMBEDDING_SETTING_KEY = "rag_embedding_config"


@dataclass(frozen=True)
class EmbeddingConfig:
    """独立于对话 LLM 配置的 Embedding 设置（支持本地 ONNX / 独立云端 API / 禁用纯 BM25）"""

    provider: str = "local"  # "local" | "openai_compatible" | "disabled"
    model: str = DEFAULT_LOCAL_EMBEDDING_MODEL
    base_url: str = ""
    api_key: str = ""

    @property
    def fingerprint(self) -> str:
        """用于向量表校验的模型唯一指纹"""
        if self.provider == "disabled":
            return "disabled"
        return f"{self.provider}:{self.model}"

    def to_dict(self) -> dict[str, str]:
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "api_key": self.api_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "EmbeddingConfig":
        if not isinstance(data, dict):
            return cls.from_env()
        provider = str(data.get("provider") or "local").strip().lower()
        if provider not in ("local", "openai_compatible", "disabled"):
            provider = "local"
        model = str(data.get("model") or DEFAULT_LOCAL_EMBEDDING_MODEL).strip()
        return cls(
            provider=provider,
            model=model or DEFAULT_LOCAL_EMBEDDING_MODEL,
            base_url=str(data.get("base_url") or "").strip(),
            api_key=str(data.get("api_key") or "").strip(),
        )

    @classmethod
    def from_env(cls) -> "EmbeddingConfig":
        provider = os.getenv("RAG_EMBEDDING_PROVIDER", "local").strip().lower()
        if provider not in ("local", "openai_compatible", "disabled"):
            provider = "local"
        model = os.getenv("RAG_EMBEDDING_MODEL", DEFAULT_LOCAL_EMBEDDING_MODEL).strip()
        return cls(
            provider=provider,
            model=model or DEFAULT_LOCAL_EMBEDDING_MODEL,
            base_url=os.getenv("RAG_EMBEDDING_BASE_URL", "").strip(),
            api_key=os.getenv("RAG_EMBEDDING_API_KEY", "").strip(),
        )


def load_embedding_config(store: Any | None = None) -> EmbeddingConfig:
    """优先从 SQLite app_settings 读取独立 Embedding 配置，否则回退环境变量默认配置"""
    if store is not None and hasattr(store, "get_setting"):
        raw = store.get_setting(EMBEDDING_SETTING_KEY)
        if raw:
            try:
                return EmbeddingConfig.from_dict(json.loads(raw))
            except Exception:
                logger.warning("解析 rag_embedding_config 失败，使用默认配置")
    return EmbeddingConfig.from_env()


def normalize_vector(vec: Sequence[float] | np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm > 1e-12:
        arr = arr / norm
    return arr


def vector_to_blob(vec: Sequence[float] | np.ndarray) -> bytes:
    """将向量 L2 归一化后序列化为 float32 字节串存入 SQLite BLOB"""
    return normalize_vector(vec).tobytes()


def blob_to_vector(blob: bytes | None, expected_dim: int | None = None) -> np.ndarray | None:
    if not blob:
        return None
    arr = np.frombuffer(blob, dtype=np.float32)
    if arr.size == 0:
        return None
    if expected_dim is not None and arr.size != expected_dim:
        return None
    return arr


def cosine_similarities(query_vec: np.ndarray, doc_vecs: list[np.ndarray]) -> list[float]:
    """计算已归一化向量的批量余弦相似度"""
    if not doc_vecs:
        return []
    q = normalize_vector(query_vec)
    mat = np.vstack([normalize_vector(v) for v in doc_vecs])
    scores = mat @ q
    return [float(s) for s in scores]


class EmbeddingService:
    """
    与对话 LLM 完全解耦的 Embedding 服务：
    - 默认使用本地 fastembed (ONNX Runtime) 运行 BAAI/bge-small-zh-v1.5
    - 可选独立 OpenAI 兼容 /embeddings 接口
    - 内置内存 LRU 缓存避免每回合重复编码未变动的节点/日志
    - 任何异常均安全返回 None，交由 RAG 自动降级为 BM25
    """

    def __init__(self, max_cache_size: int = 2048):
        self._lock = threading.Lock()
        self._local_models: dict[str, Any] = {}
        self._failed_fingerprints: set[str] = set()
        self._text_cache: dict[tuple[str, str], np.ndarray] = {}
        self._max_cache_size = max_cache_size

    def reset_failures(self) -> None:
        with self._lock:
            self._failed_fingerprints.clear()

    def _get_local_model(self, model_name: str) -> Any | None:
        with self._lock:
            if model_name in self._local_models:
                return self._local_models[model_name]
        try:
            from fastembed import TextEmbedding

            model = TextEmbedding(model_name=model_name)
            with self._lock:
                self._local_models[model_name] = model
            return model
        except Exception as exc:
            logger.warning("加载本地 Embedding 模型 (%s) 失败，自动降级 BM25: %s", model_name, exc)
            return None

    def _embed_remote(self, config: EmbeddingConfig, texts: list[str]) -> list[np.ndarray] | None:
        if not config.base_url or not config.model:
            return None
        try:
            from openai import OpenAI

            client = OpenAI(
                base_url=config.base_url,
                api_key=config.api_key or "sk-placeholder",
                timeout=15.0,
            )
            resp = client.embeddings.create(model=config.model, input=texts)
            ordered = sorted(resp.data, key=lambda item: item.index)
            return [normalize_vector(item.embedding) for item in ordered]
        except Exception as exc:
            logger.warning("远程 Embedding API (%s) 调用失败，自动降级 BM25: %s", config.model, exc)
            return None

    def embed_texts(
        self,
        texts: list[str],
        config: EmbeddingConfig | None = None,
    ) -> list[np.ndarray] | None:
        """批量编码文本并返回归一化向量列表；不可用时返回 None（由调用方降级 BM25）"""
        cfg = config or EmbeddingConfig.from_env()
        if cfg.provider == "disabled" or not texts:
            return None

        fp = cfg.fingerprint
        if fp in self._failed_fingerprints:
            return None

        keys = [(fp, hashlib.sha256(t.encode("utf-8")).hexdigest()) for t in texts]
        results: list[np.ndarray | None] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_texts: list[str] = []

        with self._lock:
            for idx, key in enumerate(keys):
                cached = self._text_cache.get(key)
                if cached is not None:
                    results[idx] = cached
                else:
                    missing_indices.append(idx)
                    missing_texts.append(texts[idx])

        if missing_texts:
            computed: list[np.ndarray] | None = None
            if cfg.provider == "local":
                model = self._get_local_model(cfg.model)
                if model is not None:
                    try:
                        computed = [normalize_vector(v) for v in model.embed(missing_texts)]
                    except Exception as exc:
                        logger.warning("本地 Embedding 推理失败，自动降级 BM25: %s", exc)
                        computed = None
            elif cfg.provider == "openai_compatible":
                computed = self._embed_remote(cfg, missing_texts)

            if computed is None or len(computed) != len(missing_texts):
                with self._lock:
                    self._failed_fingerprints.add(fp)
                return None

            with self._lock:
                if len(self._text_cache) + len(computed) > self._max_cache_size:
                    # 简单清理最旧一半缓存，避免长驻进程内存增长
                    drop_count = max(1, len(self._text_cache) // 2)
                    for old_key in list(self._text_cache.keys())[:drop_count]:
                        self._text_cache.pop(old_key, None)
                for idx, vec in zip(missing_indices, computed):
                    results[idx] = vec
                    self._text_cache[keys[idx]] = vec

        if any(v is None for v in results):
            return None
        return [v for v in results if v is not None]

    def embed_query(self, query: str, config: EmbeddingConfig | None = None) -> np.ndarray | None:
        vecs = self.embed_texts([query], config=config)
        return vecs[0] if vecs else None


_default_embedding_service = EmbeddingService()


def get_embedding_service() -> EmbeddingService:
    return _default_embedding_service
