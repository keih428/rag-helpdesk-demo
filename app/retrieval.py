"""Hybrid retrieval: BM25 (lexical) + dense cosine, fused with Reciprocal Rank Fusion.

BM25 catches exact tokens that embeddings blur (model names like "Pro 14", "$12.99", "DDR5");
the dense model catches paraphrases ("send it back" ~ "return"). RRF needs no score calibration
between the two, which is why it is the default fusion method.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np

from .embeddings import Embedder
from .store import IndexedChunk, LoadedIndex
from .textutil import content_terms, expand_query


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype=np.float32)
        self.avg = float(self.len.mean()) if len(docs) else 0.0
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.n = n

    def idf_of(self, term: str) -> float:
        # Unseen terms get the maximum possible idf (they are maximally specific).
        return self.idf.get(term, math.log(1 + (self.n + 0.5) / 0.5))

    def scores(self, query_terms: list[str]) -> np.ndarray:
        s = np.zeros(self.n, dtype=np.float32)
        for t in set(query_terms):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t)
                if f:
                    s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


@dataclass
class Hit:
    chunk: IndexedChunk
    rrf: float
    bm25: float
    dense: float
    bm25_rank: int
    dense_rank: int


class HybridRetriever:
    def __init__(self, index: LoadedIndex, embedder: Embedder, rrf_k: int = 60, include_quarantined: bool = False,
                 include_community: bool = False):
        self.index = index
        self.embedder = embedder
        self.rrf_k = rrf_k
        # Quarantined chunks are excluded from both indexes: they can never be retrieved.
        # (include_quarantined exists only for the "defenses off" ablation in the eval.)
        # A document with even one quarantined chunk is tainted as a whole: whoever planted instructions in
        # it may also have edited its harmless-looking sections, so none of its chunks is an answer source.
        # Community (user-generated) content is not a policy source and is excluded by default.
        tainted = set() if include_quarantined else {c.doc_id for c in index.chunks if c.quarantined}
        self.live = [i for i, c in enumerate(index.chunks)
                     if c.doc_id not in tainted and (include_community or c.source != "community")]
        self.bm25 = BM25([content_terms(f"{index.chunks[i].title} {index.chunks[i].heading} {index.chunks[i].text}")
                          for i in self.live])
        self.matrix = index.matrix[self.live] if self.live else index.matrix

    def search(self, query: str, k: int = 6, qvec: np.ndarray | None = None) -> list[Hit]:
        if not self.live:
            return []
        terms = content_terms(expand_query(query))
        bm = self.bm25.scores(terms)
        if qvec is None:
            qvec = self.embedder.embed_query(query)
        dense = self.matrix @ qvec
        bm_order = np.argsort(-bm, kind="stable")
        de_order = np.argsort(-dense, kind="stable")
        bm_rank = np.empty(len(bm), dtype=int)
        bm_rank[bm_order] = np.arange(len(bm))
        de_rank = np.empty(len(dense), dtype=int)
        de_rank[de_order] = np.arange(len(dense))
        rrf = 1.0 / (self.rrf_k + 1 + de_rank)
        rrf = rrf + np.where(bm > 0, 1.0 / (self.rrf_k + 1 + bm_rank), 0.0)
        order = np.argsort(-rrf, kind="stable")[:k]
        return [
            Hit(self.index.chunks[self.live[i]], float(rrf[i]), float(bm[i]), float(dense[i]),
                int(bm_rank[i]), int(de_rank[i]))
            for i in order
        ]
