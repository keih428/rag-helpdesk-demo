"""Central configuration. Everything can be overridden with environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    docs_dir: Path = field(default_factory=lambda: Path(_env("HELPDESK_DOCS_DIR", str(ROOT / "data" / "docs"))))
    index_path: Path = field(default_factory=lambda: Path(_env("HELPDESK_INDEX", str(ROOT / "data" / "index.sqlite3"))))
    handoff_path: Path = field(default_factory=lambda: Path(_env("HELPDESK_HANDOFF_DB", str(ROOT / "data" / "handoff.sqlite3"))))
    embed_model: str = field(default_factory=lambda: _env("HELPDESK_EMBED_MODEL", "BAAI/bge-small-en-v1.5"))
    embed_cache: Path = field(default_factory=lambda: Path(_env("HELPDESK_EMBED_CACHE", str(ROOT / ".cache" / "fastembed"))))

    # Cross-encoder used to pick answer sentences ("none" disables it)
    reranker: str = field(default_factory=lambda: _env("HELPDESK_RERANKER", "Xenova/ms-marco-MiniLM-L-6-v2"))

    # Answering mode: "extractive" (offline, deterministic) or "llm" (Anthropic API).
    # "auto" picks llm when ANTHROPIC_API_KEY is set, extractive otherwise.
    mode: str = field(default_factory=lambda: _env("HELPDESK_MODE", "auto"))
    llm_model: str = field(default_factory=lambda: _env("HELPDESK_LLM_MODEL", "claude-sonnet-5-5"))

    # Trust tier: allow user-generated "community" articles to be used as answer sources
    allow_community_sources: bool = field(default_factory=lambda: _env("HELPDESK_ALLOW_COMMUNITY", "0") == "1")

    # Chunking
    chunk_max_words: int = 180
    chunk_overlap_sentences: int = 1

    # Retrieval
    top_k: int = 6
    llm_top_k: int = 10  # the model can read a few more chunks than the extractive selector
    rrf_k: int = 60

    # Store identity, used in prompts and canned replies
    store_name: str = "Lumenford Electronics"
    allowed_url_prefixes: tuple[str, ...] = (
        "https://help.lumenford.example/",
        "https://www.lumenford.example/",
    )
    allowed_emails: tuple[str, ...] = ("support@lumenford.example",)

    # CORS origins allowed to embed the widget ("*" for the demo)
    cors_origins: tuple[str, ...] = tuple(
        o.strip() for o in _env("HELPDESK_CORS_ORIGINS", "*").split(",") if o.strip()
    )


def get_settings() -> Settings:
    return Settings()
