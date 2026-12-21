"""SQLite-backed index: documents, chunks (with embeddings), and sentence embeddings.

Why SQLite + numpy instead of a vector database: the whole help center is a few hundred chunks.
Brute-force cosine similarity over a (n_chunks x 384) float32 matrix takes well under a
millisecond, the index is a single file that ships inside the container, and re-indexing is
transactional. pgvector (see docker-compose.yml / README) becomes worth it when the corpus grows
past ~100k chunks, when several services must share one index, or when the client already runs
Postgres.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .chunking import Chunk, Document, chunk_document, load_documents
from .embeddings import Embedder
from .security import scan_instructions

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, category TEXT, updated TEXT,
    source TEXT NOT NULL DEFAULT 'official', content_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    position INTEGER NOT NULL, heading TEXT NOT NULL, text TEXT NOT NULL, raw TEXT NOT NULL,
    content_hash TEXT NOT NULL, embedding BLOB NOT NULL,
    quarantined INTEGER NOT NULL DEFAULT 0, scan_score REAL NOT NULL DEFAULT 0, scan_reasons TEXT
);
CREATE TABLE IF NOT EXISTS sentences (
    chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE CASCADE, idx INTEGER NOT NULL,
    text TEXT NOT NULL, embedding BLOB NOT NULL, PRIMARY KEY (chunk_id, idx)
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con


def _blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


@dataclass
class ReindexReport:
    documents: int = 0
    chunks_total: int = 0
    chunks_embedded: int = 0
    chunks_unchanged: int = 0
    chunks_deleted: int = 0
    quarantined: list[dict] = field(default_factory=list)


def reindex(con: sqlite3.Connection, docs_dir: Path, embedder: Embedder, *, allowed_url_prefixes=(),
            max_words: int = 180, overlap: int = 1, full: bool = False) -> ReindexReport:
    """Incrementally (re)build the index. Only chunks whose content hash changed are re-embedded."""
    rep = ReindexReport()
    docs = load_documents(docs_dir)
    rep.documents = len(docs)

    prev_model = con.execute("SELECT value FROM meta WHERE key='embed_model'").fetchone()
    if full or (prev_model and prev_model[0] != embedder.name):
        con.execute("DELETE FROM documents")  # cascades
    existing = {r[0]: r[1] for r in con.execute("SELECT id, content_hash FROM chunks")}

    all_chunks: list[tuple[Document, Chunk, int]] = []
    for d in docs:
        for pos, c in enumerate(chunk_document(d, max_words, overlap)):
            all_chunks.append((d, c, pos))
    rep.chunks_total = len(all_chunks)

    with con:
        for d in docs:
            con.execute(
                "INSERT INTO documents(id,title,url,category,updated,source,content_hash) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title, url=excluded.url, category=excluded.category, "
                "updated=excluded.updated, source=excluded.source, content_hash=excluded.content_hash",
                (d.id, d.title, d.url, d.category, d.updated, d.source, d.content_hash),
            )
        keep_ids = {c.id for _, c, _ in all_chunks}
        stale = [cid for cid in existing if cid not in keep_ids]
        for cid in stale:
            con.execute("DELETE FROM chunks WHERE id=?", (cid,))
        rep.chunks_deleted = len(stale)
        live_doc_ids = {d.id for d in docs}
        for (did,) in con.execute("SELECT id FROM documents").fetchall():
            if did not in live_doc_ids:
                con.execute("DELETE FROM documents WHERE id=?", (did,))

        todo = [(d, c, p) for d, c, p in all_chunks if existing.get(c.id) != c.content_hash]
        rep.chunks_unchanged = rep.chunks_total - len(todo)
        if todo:
            chunk_vecs = embedder.embed_documents([c.embed_text for _, c, _ in todo])
            sent_texts = [s for _, c, _ in todo for s in c.sentences]
            sent_vecs = embedder.embed_documents(sent_texts)
            si = 0
            for (d, c, pos), vec in zip(todo, chunk_vecs):
                scan = scan_instructions(c.raw, allowed_url_prefixes)
                con.execute("DELETE FROM chunks WHERE id=?", (c.id,))
                con.execute(
                    "INSERT INTO chunks(id,doc_id,position,heading,text,raw,content_hash,embedding,quarantined,"
                    "scan_score,scan_reasons) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (c.id, d.id, pos, c.heading, c.text, c.raw, c.content_hash, _blob(vec),
                     int(scan.flagged), scan.score, json.dumps(scan.reasons)),
                )
                for i, s in enumerate(c.sentences):
                    con.execute("INSERT INTO sentences(chunk_id,idx,text,embedding) VALUES(?,?,?,?)",
                                (c.id, i, s, _blob(sent_vecs[si])))
                    si += 1
            rep.chunks_embedded = len(todo)
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('embed_model',?)", (embedder.name,))

    for row in con.execute(
        "SELECT c.id, c.doc_id, c.heading, c.scan_score, c.scan_reasons FROM chunks c WHERE quarantined=1 ORDER BY c.id"
    ):
        rep.quarantined.append({"chunk_id": row[0], "doc_id": row[1], "heading": row[2],
                                "score": row[3], "reasons": json.loads(row[4] or "[]")})
    return rep


@dataclass
class IndexedChunk:
    id: str
    doc_id: str
    title: str
    url: str
    heading: str
    text: str
    quarantined: bool
    scan_reasons: list[str]
    sentences: list[str]
    sentence_vecs: np.ndarray
    source: str = "official"


@dataclass
class LoadedIndex:
    chunks: list[IndexedChunk]
    matrix: np.ndarray  # (n, d) normalized chunk embeddings
    embed_model: str

    @property
    def corpus_text(self) -> str:
        return "\n".join(c.text for c in self.chunks if not c.quarantined and c.source != "community")


def load_index(con: sqlite3.Connection) -> LoadedIndex:
    model = con.execute("SELECT value FROM meta WHERE key='embed_model'").fetchone()
    if not model:
        raise RuntimeError("index is empty - run `uv run python scripts/reindex.py` first")
    sents: dict[str, list[tuple[int, str, bytes]]] = {}
    for cid, idx, text, emb in con.execute("SELECT chunk_id, idx, text, embedding FROM sentences"):
        sents.setdefault(cid, []).append((idx, text, emb))
    chunks: list[IndexedChunk] = []
    vecs = []
    q = ("SELECT c.id, c.doc_id, d.title, d.url, c.heading, c.text, c.quarantined, c.scan_reasons, c.embedding, "
         "d.source FROM chunks c JOIN documents d ON d.id = c.doc_id ORDER BY c.doc_id, c.position")
    for cid, did, title, url, heading, text, quar, reasons, emb, source in con.execute(q):
        ss = sorted(sents.get(cid, []))
        sv = np.stack([np.frombuffer(e, dtype=np.float32) for _, _, e in ss]) if ss else np.zeros((0, 1), np.float32)
        chunks.append(IndexedChunk(cid, did, title, url, heading, text, bool(quar), json.loads(reasons or "[]"),
                                   [t for _, t, _ in ss], sv, source))
        vecs.append(np.frombuffer(emb, dtype=np.float32))
    matrix = np.stack(vecs) if vecs else np.zeros((0, 1), np.float32)
    return LoadedIndex(chunks, matrix, model[0])
