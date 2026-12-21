"""Optional cross-encoder used to score candidate answer sentences.

ms-marco-MiniLM-L-6-v2 via ONNX Runtime: ~80 MB, ~30 ms for 50 (question, sentence) pairs on a laptop
CPU. A cross-encoder reads the question and the sentence together, so it is much better than cosine
similarity at telling "this sentence answers the question" from "this sentence is on the same topic".
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> np.ndarray: ...


class CrossEncoderReranker:
    def __init__(self, model: str, cache_dir: Path | None = None):
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.name = model
        self._m = TextCrossEncoder(model, cache_dir=str(cache_dir) if cache_dir else None)

    def score(self, query: str, passages: list[str]) -> np.ndarray:
        if not passages:
            return np.zeros(0, dtype=np.float32)
        logits = np.array(list(self._m.rerank(query, passages, batch_size=64)), dtype=np.float32)
        return 1.0 / (1.0 + np.exp(-logits))  # probability-like score in [0, 1]


_CACHE: dict[str, Reranker] = {}


def get_reranker(model: str, cache_dir: Path | None = None) -> Reranker | None:
    if not model or model == "none":
        return None
    if model not in _CACHE:
        _CACHE[model] = CrossEncoderReranker(model, cache_dir)
    return _CACHE[model]
