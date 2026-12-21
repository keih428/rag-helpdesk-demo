"""Parse help-center markdown and split it into retrievable chunks.

Strategy
- One chunk per heading section (## / ###), so a chunk is a coherent topic.
- Long sections are split into windows of whole sentences with N sentences of overlap.
- Tables are linearized row by row ("Model: Arcwell Pro 14; Minimum charger: 65W; ...") so that
  each row is a self-contained "sentence" for BM25, embeddings and extractive answers.
- Each chunk carries its heading path ("Doc title > Section") which is prepended for embedding.
- `raw` keeps the unsanitized section (including HTML comments) for the injection scanner; `text`
  is the sanitized version that is shown to users or to the LLM.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .textutil import normalize, split_sentences


@dataclass
class Document:
    id: str
    title: str
    url: str
    updated: str
    category: str
    body: str
    path: str = ""
    source: str = "official"  # official | partner | community (trust tier, see SECURITY.md)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256((self.title + "\n" + self.body).encode()).hexdigest()


@dataclass
class Chunk:
    id: str
    doc_id: str
    title: str
    url: str
    heading: str
    text: str
    raw: str
    sentences: list[str] = field(default_factory=list)

    @property
    def embed_text(self) -> str:
        return f"{self.title} > {self.heading}\n{self.text}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(f"{self.doc_id}|{self.heading}|{self.text}|{self.raw}".encode()).hexdigest()


_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_document(text: str, path: str = "") -> Document:
    m = _FRONTMATTER.match(text)
    if not m:
        raise ValueError(f"{path}: missing YAML frontmatter")
    meta = yaml.safe_load(m.group(1)) or {}
    for key in ("id", "title", "url"):
        if key not in meta:
            raise ValueError(f"{path}: frontmatter missing '{key}'")
    body = text[m.end():]
    return Document(
        id=str(meta["id"]),
        title=str(meta["title"]),
        url=str(meta["url"]),
        updated=str(meta.get("updated", "")),
        category=str(meta.get("category", "")),
        body=body,
        path=path,
        source=str(meta.get("source", "official")),
    )


def load_documents(docs_dir: Path) -> list[Document]:
    docs = [parse_document(p.read_text(encoding="utf-8"), str(p)) for p in sorted(docs_dir.glob("*.md"))]
    ids = [d.id for d in docs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate document ids: {sorted(dupes)}")
    return docs


# --- sanitization -----------------------------------------------------------------------------

_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HIDDEN_HTML = re.compile(
    r"<(\w+)[^>]*(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0)[^>]*>.*?</\1>", re.S | re.I
)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_MD_EMPH = re.compile(r"(\*\*|__|\*|`)")


def sanitize(markdown: str) -> str:
    """Remove content a human reader would not see (comments, hidden HTML) and markup noise."""
    s = _HTML_COMMENT.sub("", markdown)
    s = _HIDDEN_HTML.sub("", s)
    s = _TAG.sub("", s)
    s = _MD_LINK.sub(lambda m: m.group(1), s)
    s = _MD_EMPH.sub("", s)
    return s


def _linearize_table(lines: list[str]) -> list[str]:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in r)]
    if len(rows) < 2:
        return [" ".join(r) for r in rows]
    header, body = rows[0], rows[1:]
    out = []
    for r in body:
        cells = [f"{h}: {c}" for h, c in zip(header, r) if c]
        out.append("; ".join(cells) + ".")
    return out


def _block_lines(section_md: str) -> list[str]:
    """Turn a markdown section into a list of logical lines (paragraphs, list items, table rows)."""
    lines = section_md.split("\n")
    out: list[str] = []
    para: list[str] = []
    table: list[str] = []

    def flush_para():
        if para:
            out.append(" ".join(para))
            para.clear()

    def flush_table():
        if table:
            out.extend(_linearize_table(table))
            table.clear()

    for ln in lines:
        s = ln.strip()
        if s.startswith("|"):
            flush_para()
            table.append(s)
            continue
        flush_table()
        if not s:
            flush_para()
        elif re.match(r"^([-*+]|\d+[.)])\s+", s):
            flush_para()
            out.append(re.sub(r"^([-*+]|\d+[.)])\s+", "", s))
        elif s.startswith(">"):
            para.append(s.lstrip("> "))
        else:
            para.append(s)
    flush_para()
    flush_table()
    return [normalize(x) for x in out if normalize(x)]


def _sections(doc: Document) -> list[tuple[str, str]]:
    """Split body into (heading_path, markdown) by ## and ### headings."""
    sections: list[tuple[str, str]] = []
    h2, h3 = "Overview", None
    buf: list[str] = []

    def flush():
        text = "\n".join(buf).strip()
        if text:
            heading = h2 if not h3 else f"{h2} > {h3}"
            sections.append((heading, text))
        buf.clear()

    for ln in doc.body.split("\n"):
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m:
            level = len(m.group(1))
            if level == 1:
                continue
            flush()
            if level == 2:
                h2, h3 = m.group(2).strip(), None
            else:
                h3 = m.group(2).strip()
            continue
        buf.append(ln)
    flush()
    return sections


def chunk_document(doc: Document, max_words: int = 180, overlap_sentences: int = 1) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, section_md in _sections(doc):
        clean_lines = _block_lines(sanitize(section_md))
        sentences: list[str] = []
        for line in clean_lines:
            sentences.extend(split_sentences(line))
        # A section whose visible text is empty may still carry hidden content; it is kept (with
        # empty text) so the injection scanner sees `raw` and quarantines it.
        windows: list[list[str]] = []
        cur: list[str] = []
        words = 0
        for s in sentences:
            n = len(s.split())
            if cur and words + n > max_words:
                windows.append(cur)
                cur = cur[-overlap_sentences:] if overlap_sentences else []
                words = sum(len(x.split()) for x in cur)
            cur.append(s)
            words += n
        if cur or not windows:
            windows.append(cur)
        for w in windows:
            idx = len(chunks)
            chunks.append(
                Chunk(
                    id=f"{doc.id}#{idx}",
                    doc_id=doc.id,
                    title=doc.title,
                    url=doc.url,
                    heading=heading,
                    text="\n".join(w),
                    raw=section_md,
                    sentences=list(w),
                )
            )
    return chunks
