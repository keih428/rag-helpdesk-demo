"""FastAPI service.

    uv run uvicorn app.main:app --reload
    open http://127.0.0.1:8000/  (demo store page with the embedded widget)
"""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import ROOT, get_settings
from .handoff import HandoffStore
from .pipeline import HelpdeskBot
from .security import MAX_USER_CHARS


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_USER_CHARS)


class CitationOut(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    url: str


class ChatOut(BaseModel):
    answer: str
    citations: list[CitationOut]
    confidence: float
    needs_human: bool
    status: str
    debug: dict | None = None


class HandoffIn(BaseModel):
    email: str = Field(..., max_length=254)
    question: str = Field(..., min_length=1, max_length=2000)
    bot_answer: str | None = Field(None, max_length=2000)


class HandoffOut(BaseModel):
    ok: bool
    ticket_id: str


class RateLimiter:
    """Tiny in-memory sliding-window limiter (per client IP). Use the gateway's limiter in production."""

    def __init__(self, limit: int, window_s: float):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


def create_app(bot: HelpdeskBot | None = None, handoffs: HandoffStore | None = None) -> FastAPI:
    settings = get_settings()
    state: dict = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state["bot"] = bot or HelpdeskBot(settings)
        state["handoffs"] = handoffs or HandoffStore(settings.handoff_path)
        yield

    app = FastAPI(title="Help-desk RAG demo", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type"])
    limiter = RateLimiter(int(os.environ.get("HELPDESK_RATE_LIMIT", "30")), 60.0)
    debug = os.environ.get("HELPDESK_DEBUG") == "1"

    def check_rate(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow(ip):
            raise HTTPException(429, "Too many requests, please slow down.")

    @app.get("/health")
    def health() -> dict:
        b: HelpdeskBot = state["bot"]
        return {"ok": True, "mode": b.mode, "chunks": len(b.index.chunks),
                "quarantined": sum(c.quarantined for c in b.index.chunks)}

    @app.post("/chat", response_model=ChatOut, response_model_exclude_none=True)
    def chat(body: ChatIn, request: Request) -> dict:
        check_rate(request)
        result = state["bot"].chat(body.message)
        return result.to_dict(include_debug=debug)

    @app.post("/handoff", response_model=HandoffOut)
    def handoff(body: HandoffIn, request: Request) -> dict:
        check_rate(request)
        try:
            ticket = state["handoffs"].create(body.email, body.question, body.bot_answer)
        except ValueError:
            raise HTTPException(422, "Please enter a valid email address.") from None
        return {"ok": True, "ticket_id": ticket}

    widget_dir = Path(os.environ.get("HELPDESK_WIDGET_DIR", str(ROOT / "widget")))
    if widget_dir.is_dir():
        app.mount("/widget", StaticFiles(directory=str(widget_dir), html=True), name="widget")

        @app.get("/", include_in_schema=False)
        def root() -> RedirectResponse:
            return RedirectResponse("/widget/demo.html")

    return app


app = create_app()
