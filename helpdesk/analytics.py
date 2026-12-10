"""Usage log in SQLite: what people ask about, what the bot solved, and what became a ticket.

Question text is never stored, only its category and outcome, so the log can't leak PHI.
User IDs are hashed.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS interactions (
    id          TEXT PRIMARY KEY,
    ts          REAL NOT NULL,
    user_hash   TEXT NOT NULL,
    intent      TEXT NOT NULL,
    topic       TEXT,
    confidence  TEXT,
    urgent      INTEGER DEFAULT 0,
    phi_blocked INTEGER DEFAULT 0,
    outcome     TEXT DEFAULT 'answered',   -- answered | resolved | ticket | phi_blocked | declined
    ticket_key  TEXT
);
"""


def _hash(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()[:16]


class Analytics:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()

    def record(self, interaction_id: str, user_id: str, intent: str, *, topic: str = "",
               confidence: str = "", urgent: bool = False, phi_blocked: bool = False,
               outcome: str = "answered") -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO interactions VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                (interaction_id, time.time(), _hash(user_id), intent, topic, confidence,
                 int(urgent), int(phi_blocked), outcome),
            )
            self._db.commit()

    def set_outcome(self, interaction_id: str, outcome: str, ticket_key: str | None = None) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE interactions SET outcome = ?, ticket_key = COALESCE(?, ticket_key) WHERE id = ?",
                (outcome, ticket_key, interaction_id),
            )
            self._db.commit()

    def summary(self, days: int = 30) -> dict:
        since = time.time() - days * 86400
        with self._lock:
            cur = self._db.cursor()
            total = cur.execute("SELECT COUNT(*) FROM interactions WHERE ts >= ?", (since,)).fetchone()[0]
            by_outcome = dict(cur.execute(
                "SELECT outcome, COUNT(*) FROM interactions WHERE ts >= ? GROUP BY outcome", (since,)
            ).fetchall())
            top_topics = cur.execute(
                "SELECT topic, COUNT(*) c FROM interactions WHERE ts >= ? AND topic != '' "
                "GROUP BY topic ORDER BY c DESC LIMIT 5", (since,)
            ).fetchall()
            urgent = cur.execute(
                "SELECT COUNT(*) FROM interactions WHERE ts >= ? AND urgent = 1", (since,)
            ).fetchone()[0]
        tickets = by_outcome.get("ticket", 0)
        handled = total - by_outcome.get("phi_blocked", 0) - by_outcome.get("declined", 0)
        deflection = round(100 * (handled - tickets) / handled) if handled else 0
        return {
            "days": days,
            "total": total,
            "resolved": by_outcome.get("resolved", 0),
            "tickets": tickets,
            "phi_blocked": by_outcome.get("phi_blocked", 0),
            "urgent": urgent,
            "deflection_pct": deflection,
            "top_topics": top_topics,
        }
