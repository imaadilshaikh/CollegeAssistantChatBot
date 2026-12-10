"""
app/services/memory_service.py - Persistent chat memory for Jamia Hamdard Chatbot.

Supports PostgreSQL (when `DATABASE_URL` is configured, e.g. on Render/Neon/Supabase)
for durable cloud persistence across restarts, and falls back seamlessly to local
SQLite (`memory/chats.db`) when `DATABASE_URL` is not set.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from app.config import CONFIG

DB_PATH = CONFIG.chats_db_path


class ChatMemoryStore:
    def __init__(self, db_path: Path = DB_PATH, database_url: str = ""):
        self.db_path = Path(db_path)
        raw_url = (database_url or "").strip()
        if raw_url.startswith("postgres://"):
            raw_url = "postgresql://" + raw_url[len("postgres://"):]
        self.database_url = raw_url
        self.is_postgres = bool(self.database_url)
        if not self.is_postgres:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        if self.is_postgres:
            import psycopg2
            from psycopg2.extras import RealDictCursor

            conn = psycopg2.connect(self.database_url, cursor_factory=RealDictCursor)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _sql(self, query: str) -> str:
        return query.replace("?", "%s") if self.is_postgres else query

    def _exec(self, conn, query: str, params: tuple = ()):
        cur = conn.cursor()
        cur.execute(self._sql(query), params)
        return cur

    def _scalar(self, conn, query: str, params: tuple = ()) -> int:
        row = self._exec(conn, query, params).fetchone()
        if row is None:
            return 0
        return int(list(row.values())[0] if self.is_postgres else row[0])

    def _init_db(self) -> None:
        id_col = "SERIAL PRIMARY KEY" if self.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self._conn() as conn:
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    user_deleted INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            self._exec(
                conn,
                f"""
                CREATE TABLE IF NOT EXISTS messages (
                    id {id_col},
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    category TEXT,
                    score REAL DEFAULT 0,
                    confidence TEXT,
                    created_at TEXT NOT NULL
                )
                """,
            )
            self._exec(
                conn,
                f"""
                CREATE TABLE IF NOT EXISTS feedback (
                    id {id_col},
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    category TEXT,
                    rating INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
            )
            self._exec(
                conn,
                f"""
                CREATE TABLE IF NOT EXISTS enquiries (
                    id {id_col},
                    name TEXT NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    topic TEXT NOT NULL,
                    question TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                )
                """,
            )
            if self.is_postgres:
                self._exec(conn, "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_deleted INTEGER NOT NULL DEFAULT 0")
            else:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
                if "client_id" not in cols:
                    conn.execute("ALTER TABLE sessions ADD COLUMN client_id TEXT NOT NULL DEFAULT ''")
                if "user_deleted" not in cols:
                    conn.execute("ALTER TABLE sessions ADD COLUMN user_deleted INTEGER NOT NULL DEFAULT 0")
            self._exec(conn, "CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id, id)")
            self._exec(conn, "CREATE INDEX IF NOT EXISTS idx_sessions_client_id ON sessions(client_id, updated_at)")

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_session(self, session_id: str | None = None, title: str = "New Chat", client_id: str = "") -> dict:
        sid = (session_id or "").strip() or f"jh_{uuid.uuid4().hex[:10]}"
        cid = (client_id or "").strip()
        now = self._now()
        with self._conn() as conn:
            existing = self._exec(conn, "SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
            if existing:
                if existing["client_id"] == cid:
                    return dict(existing)
                sid = f"jh_{uuid.uuid4().hex[:10]}"
            self._exec(
                conn,
                "INSERT INTO sessions (id, client_id, title, summary, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
                (sid, cid, title, now, now),
            )
        return {"id": sid, "client_id": cid, "title": title, "summary": "", "created_at": now, "updated_at": now}

    def list_sessions(self, client_id: str = "", limit: int = 40) -> list[dict]:
        cid = (client_id or "").strip()
        if not cid:
            return []
        with self._conn() as conn:
            rows = self._exec(
                conn,
                """
                SELECT s.id, s.title, s.summary, s.created_at, s.updated_at,
                       COUNT(m.id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.id
                WHERE s.client_id = ? AND COALESCE(s.user_deleted, 0) = 0
                GROUP BY s.id, s.title, s.summary, s.created_at, s.updated_at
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
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT * FROM sessions WHERE id = ? AND client_id = ? AND COALESCE(user_deleted, 0) = 0",
                (session_id, cid),
            ).fetchone()
        return dict(row) if row else None

    def get_messages(self, session_id: str, client_id: str = "", limit: int = 200) -> list[dict]:
        cid = (client_id or "").strip()
        if not cid:
            return []
        with self._conn() as conn:
            rows = self._exec(
                conn,
                """
                SELECT m.id, m.session_id, m.role, m.text, m.category, m.score, m.confidence, m.created_at
                FROM messages m
                INNER JOIN sessions s ON s.id = m.session_id
                WHERE m.session_id = ? AND s.client_id = ? AND COALESCE(s.user_deleted, 0) = 0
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

        with self._conn() as conn:
            self._exec(
                conn,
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
            self._exec(
                conn,
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ? AND client_id = ?",
                (new_title, now, session_id, cid),
            )
        return session_id

    def update_summary(self, session_id: str, summary: str, client_id: str = "") -> None:
        cid = (client_id or "").strip()
        with self._conn() as conn:
            self._exec(
                conn,
                "UPDATE sessions SET summary = ?, updated_at = ? WHERE id = ? AND client_id = ?",
                (summary.strip(), self._now(), session_id, cid),
            )

    def delete_session(self, session_id: str, client_id: str = "") -> None:
        """Soft-delete for the student UI so Admin Panel retains analytics history."""
        cid = (client_id or "").strip()
        if not cid:
            return
        with self._conn() as conn:
            self._exec(
                conn,
                "UPDATE sessions SET user_deleted = 1, updated_at = ? WHERE id = ? AND client_id = ?",
                (self._now(), session_id, cid),
            )

    def delete_questions(self, msg_ids: list[int]) -> int:
        """Permanently delete selected question rows (Admin-only)."""
        clean_ids = [int(i) for i in msg_ids if str(i).isdigit()]
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._conn() as conn:
            cur = self._exec(
                conn,
                f"DELETE FROM messages WHERE id IN ({placeholders})",
                tuple(clean_ids),
            )
            return int(cur.rowcount or 0)

    def add_feedback(
        self,
        session_id: str,
        question: str,
        answer: str,
        category: str | None,
        rating: int,
    ) -> None:
        with self._conn() as conn:
            self._exec(
                conn,
                """
                INSERT INTO feedback (session_id, question, answer, category, rating, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, question, answer[:800], category, 1 if rating >= 0 else -1, self._now()),
            )

    def add_enquiry(self, name: str, email: str, topic: str, question: str) -> None:
        with self._conn() as conn:
            self._exec(
                conn,
                """
                INSERT INTO enquiries (name, email, topic, question, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, email, topic, question, self._now()),
            )

    def list_enquiries(self, limit: int = 50) -> list[dict]:
        with self._conn() as conn:
            rows = self._exec(
                conn,
                "SELECT id, name, email, topic, question, timestamp FROM enquiries ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_analytics(self) -> dict:
        with self._conn() as conn:
            total_sessions = self._scalar(conn, "SELECT COUNT(*) AS cnt FROM sessions")
            total_questions = self._scalar(conn, "SELECT COUNT(*) AS cnt FROM messages WHERE role = 'user'")
            thumbs_up = self._scalar(conn, "SELECT COUNT(*) AS cnt FROM feedback WHERE rating > 0")
            thumbs_down = self._scalar(conn, "SELECT COUNT(*) AS cnt FROM feedback WHERE rating < 0")

            top_cats = [
                dict(r)
                for r in self._exec(
                    conn,
                    """
                    SELECT COALESCE(category, 'General') AS category, COUNT(*) AS count
                    FROM messages
                    WHERE role = 'bot'
                    GROUP BY category
                    ORDER BY count DESC
                    LIMIT 8
                    """,
                ).fetchall()
            ]
            recent_questions = [
                dict(r)
                for r in self._exec(
                    conn,
                    """
                    SELECT m.id, m.text AS question, m.created_at, s.title AS session_title
                    FROM messages m
                    LEFT JOIN sessions s ON s.id = m.session_id
                    WHERE m.role = 'user'
                    ORDER BY m.id DESC
                    LIMIT 100
                    """,
                ).fetchall()
            ]
            recent_feedback = [
                dict(r)
                for r in self._exec(
                    conn,
                    """
                    SELECT id, question, answer, category, rating, created_at
                    FROM feedback
                    ORDER BY id DESC
                    LIMIT 25
                    """,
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
