"""Human handoff: when the bot is unsure, the customer leaves an e-mail and the question is queued.

In production this would create a ticket in the help-desk tool; here it is a SQLite table.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS handoffs (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, email TEXT NOT NULL, question TEXT NOT NULL,
    bot_answer TEXT, status TEXT NOT NULL DEFAULT 'open'
);
"""


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email or "")) and ".." not in email


class HandoffStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(path), check_same_thread=False)
        self.con.executescript(SCHEMA)

    def create(self, email: str, question: str, bot_answer: str | None = None) -> str:
        if not valid_email(email):
            raise ValueError("invalid email")
        ticket = "HO-" + uuid.uuid4().hex[:8].upper()
        with self.con:
            self.con.execute(
                "INSERT INTO handoffs(id, created_at, email, question, bot_answer) VALUES(?,?,?,?,?)",
                (ticket, datetime.now(timezone.utc).isoformat(), email.strip().lower(), question[:2000],
                 (bot_answer or "")[:2000]),
            )
        return ticket

    def list_open(self) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, created_at, email, question FROM handoffs WHERE status='open' ORDER BY created_at"
        ).fetchall()
        return [dict(zip(("id", "created_at", "email", "question"), r)) for r in rows]
