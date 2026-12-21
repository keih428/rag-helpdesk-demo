"""Embedding backends behind one tiny interface.

`FastEmbedEmbedder` runs BAAI/bge-small-en-v1.5 through ONNX Runtime (no torch, CPU only, ~130 MB).
`HashingEmbedder` is a deterministic bag-of-hashed-ngrams embedder used by unit tests so the test
suite never needs to download a model.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Protocol

import numpy as np

from .textutil import content_terms


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _l2(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    n[n == 0] = 1.0
    return (m / n).astype(np.float32)


class FastEmbedEmbedder:
    def __init__(self, model: str, cache_dir: Path | None = None):
        from fastembed import TextEmbedding  # imported lazily: heavy

        self.name = model
        self._model = TextEmbedding(model, cache_dir=str(cache_dir) if cache_dir else None)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        return _l2(np.array(list(self._model.passage_embed(texts, batch_size=64))))

    def embed_query(self, text: str) -> np.ndarray:
        return _l2(np.array(list(self._model.query_embed([text]))))[0]


class HashingEmbedder:
    """Deterministic, dependency-free embedder for tests (not for production quality)."""

    def __init__(self, dims: int = 256):
        self.name = f"hashing-{dims}"
        self.dims = dims

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dims, dtype=np.float32)
        terms = content_terms(text)
        feats = terms + [a + "_" + b for a, b in zip(terms, terms[1:])]
        for f in feats:
            h = int(hashlib.md5(f.encode()).hexdigest(), 16)
            v[h % self.dims] += 1.0 if (h >> 64) & 1 else -1.0
        return v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dims), dtype=np.float32)
        return _l2(np.stack([self._vec(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return _l2(self._vec(text)[None, :])[0]


_CACHE: dict[str, Embedder] = {}


def get_embedder(model: str, cache_dir: Path | None = None) -> Embedder:
    if model.startswith("hashing"):
        return HashingEmbedder()
    if model not in _CACHE:
        _CACHE[model] = FastEmbedEmbedder(model, cache_dir)
    return _CACHE[model]
