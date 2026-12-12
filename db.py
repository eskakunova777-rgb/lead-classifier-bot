"""Слой хранения: SQLite и репозиторий. Остальной код не пишет SQL сам."""
import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL,
    created_at TEXT    NOT NULL,
    text       TEXT    NOT NULL,
    category   TEXT    NOT NULL,
    urgency    TEXT    NOT NULL,
    summary    TEXT    NOT NULL,
    next_step  TEXT    NOT NULL,
    provider   TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
"""

EXPORT_COLUMNS = ("id", "created_at", "category", "urgency", "summary", "next_step", "text", "provider")


@dataclass
class Record:
    id: int
    chat_id: int
    created_at: str
    text: str
    category: str
    urgency: str
    summary: str
    next_step: str
    provider: str


class Repository:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, chat_id: int, text: str, category: str, urgency: str,
            summary: str, next_step: str, provider: str = "") -> int:
        created = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages (chat_id, created_at, text, category, urgency, summary, next_step, provider)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (chat_id, created, text, category, urgency, summary, next_step, provider))
            return cur.lastrowid

    def last(self, chat_id: int, limit: int = 5) -> list[Record]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
                (chat_id, limit)).fetchall()
        return [Record(**dict(r)) for r in rows]

    def stats(self, chat_id: int) -> dict[str, int]:
        """Сколько сообщений в каждой категории, по убыванию."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT category, COUNT(*) AS n FROM messages WHERE chat_id = ?"
                " GROUP BY category ORDER BY n DESC, category",
                (chat_id,)).fetchall()
        return {r["category"]: r["n"] for r in rows}

    def urgent_count(self, chat_id: int) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM messages WHERE chat_id = ? AND urgency = 'high'",
                (chat_id,)).fetchone()[0]

    def export_csv(self, chat_id: int) -> bytes:
        """CSV с BOM, чтобы Excel сразу открыл кириллицу."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(EXPORT_COLUMNS)} FROM messages WHERE chat_id = ? ORDER BY id",
                (chat_id,)).fetchall()
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(EXPORT_COLUMNS)
        writer.writerows(tuple(r) for r in rows)
        return buf.getvalue().encode("utf-8-sig")
