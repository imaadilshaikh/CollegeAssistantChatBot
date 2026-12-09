"""
memory_store.py - SQLite-backed long-term chat memory for Jamia Hamdard Chatbot.

Stores chat sessions, rolling conversation summaries, and full message history
in memory/chats.db using Python's built-in sqlite3 module.
"""

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.config import CONFIG

DB_PATH = CONFIG.chats_db_path


class ChatMemoryStore:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    category TEXT,
                    score REAL DEFAULT 0,
                    confidence TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session_id
                    ON messages(session_id, id);
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    category TEXT,
                    rating INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "client_id" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN client_id TEXT NOT NULL DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_client_id ON sessions(client_id, updated_at)")

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_session(self, session_id: str | None = None, title: str = "New Chat", client_id: str = "") -> dict:
        sid = (session_id or "").strip() or f"jh_{uuid.uuid4().hex[:10]}"
        cid = (client_id or "").strip()
        now = self._now()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
            if existing:
                if existing["client_id"] == cid:
                    return dict(existing)
                # Collision with another user's session_id: allocate a fresh private session_id
                sid = f"jh_{uuid.uuid4().hex[:10]}"
            conn.execute(
                "INSERT INTO sessions (id, client_id, title, summary, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
                (sid, cid, title, now, now),
            )
        return {"id": sid, "client_id": cid, "title": title, "summary": "", "created_at": now, "updated_at": now}

    def list_sessions(self, client_id: str = "", limit: int = 40) -> list[dict]:
        cid = (client_id or "").strip()
        if not cid:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.title, s.summary, s.created_at, s.updated_at,
                       COUNT(m.id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.id
                WHERE s.client_id = ?
                GROUP BY s.id
                ORDER BY s.updated_at DESC
                LIMIT ?
                """,
                (cid, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_session(self, session_id: str, client_id: str = "") -> dict | None:
        cid = (client_id or "").strip()
        if not cid:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ? AND client_id = ?",
                (session_id, cid),
            ).fetchone()
        return dict(row) if row else None

    def get_messages(self, session_id: str, client_id: str = "", limit: int = 200) -> list[dict]:
        cid = (client_id or "").strip()
        if not cid:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.session_id, m.role, m.text, m.category, m.score, m.confidence, m.created_at
                FROM messages m
                INNER JOIN sessions s ON s.id = m.session_id
                WHERE m.session_id = ? AND s.client_id = ?
                ORDER BY m.id ASC
                LIMIT ?
                """,
                (session_id, cid, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_message(
        self,
        session_id: str,
        role: str,
        text: str,
        category: str | None = None,
        score: float = 0.0,
        confidence: str | None = None,
        client_id: str = "",
    ) -> str:
        now = self._now()
        cid = (client_id or "").strip()
        session = self.get_session(session_id, client_id=cid)
        if not session:
            session = self.create_session(session_id=session_id, client_id=cid)
            session_id = session["id"]

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (session_id, role, text, category, score, confidence, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, text, category, float(score or 0.0), confidence, now),
            )
            new_title = session["title"]
            if role == "user" and new_title == "New Chat":
                clean = " ".join(text.split())
                new_title = clean[:48] + ("..." if len(clean) > 48 else "")
            conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ? AND client_id = ?",
                (new_title, now, session_id, cid),
            )
        return session_id

    def update_summary(self, session_id: str, summary: str, client_id: str = "") -> None:
        cid = (client_id or "").strip()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET summary = ?, updated_at = ? WHERE id = ? AND client_id = ?",
                (summary.strip(), self._now(), session_id, cid),
            )

    def delete_session(self, session_id: str, client_id: str = "") -> None:
        cid = (client_id or "").strip()
        if not cid:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE id = ? AND client_id = ?", (session_id, cid))

    def add_feedback(
        self,
        session_id: str,
        question: str,
        answer: str,
        category: str | None,
        rating: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO feedback (session_id, question, answer, category, rating, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, question, answer[:800], category, 1 if rating >= 0 else -1, self._now()),
            )

    def get_analytics(self) -> dict:
        with self._connect() as conn:
            total_sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            total_questions = conn.execute("SELECT COUNT(*) FROM messages WHERE role = 'user'").fetchone()[0]
            thumbs_up = conn.execute("SELECT COUNT(*) FROM feedback WHERE rating > 0").fetchone()[0]
            thumbs_down = conn.execute("SELECT COUNT(*) FROM feedback WHERE rating < 0").fetchone()[0]

            top_cats = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT COALESCE(category, 'General') AS category, COUNT(*) AS count
                    FROM messages
                    WHERE role = 'bot'
                    GROUP BY category
                    ORDER BY count DESC
                    LIMIT 8
                    """
                ).fetchall()
            ]
            recent_questions = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT m.text AS question, m.created_at, s.title AS session_title
                    FROM messages m
                    LEFT JOIN sessions s ON s.id = m.session_id
                    WHERE m.role = 'user'
                    ORDER BY m.id DESC
                    LIMIT 20
                    """
                ).fetchall()
            ]
            recent_feedback = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, question, answer, category, rating, created_at
                    FROM feedback
                    ORDER BY id DESC
                    LIMIT 25
                    """
                ).fetchall()
            ]

        return {
            "total_sessions": total_sessions,
            "total_questions": total_questions,
            "thumbs_up": thumbs_up,
            "thumbs_down": thumbs_down,
            "top_categories": top_cats,
            "recent_questions": recent_questions,
            "recent_feedback": recent_feedback,
        }
