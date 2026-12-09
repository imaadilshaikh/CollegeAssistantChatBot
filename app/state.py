"""
app/state.py - Thread-safe application state management.

Manages the active RAG bot instance (supporting hot-reload), SQLite memory store,
expiring admin session tokens, per-IP rate-limit buckets, and background sync status.
"""

from collections import defaultdict
import secrets
import threading
import time
from typing import Any

from app.config import AppConfig, CONFIG


class AppState:
    """Thread-safe container for shared runtime state across HTTP worker threads."""

    def __init__(self, bot: Any, memory: Any, config: AppConfig = CONFIG) -> None:
        self.config = config
        self._lock = threading.RLock()
        self.file_lock = threading.Lock()
        self._bot = bot
        self.memory = memory
        self._admin_tokens: dict[str, float] = {}
        self._rate_buckets: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        self._sync_state: dict[str, str] = {"status": "idle", "message": ""}

    @property
    def bot(self) -> Any:
        with self._lock:
            return self._bot

    def reload_bot(self, new_bot: Any) -> None:
        with self._lock:
            self._bot = new_bot

    def check_rate_limit(self, bucket_name: str, client_ip: str, limit: int | None = None) -> bool:
        max_reqs = limit if limit is not None else self.config.chat_rate_limit
        window = self.config.rate_limit_window_seconds
        now = time.time()
        with self._lock:
            bucket = self._rate_buckets[bucket_name]
            recent = [t for t in bucket[client_ip] if now - t < window]
            if len(recent) >= max_reqs:
                bucket[client_ip] = recent
                return False
            recent.append(now)
            bucket[client_ip] = recent
            return True

    def issue_admin_token(self) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            expired = [t for t, exp in self._admin_tokens.items() if now > exp]
            for t in expired:
                self._admin_tokens.pop(t, None)
            self._admin_tokens[token] = now + self.config.admin_token_ttl_seconds
        return token

    def validate_admin_token(self, token: str) -> bool:
        if not token:
            return False
        now = time.time()
        with self._lock:
            exp = self._admin_tokens.get(token)
            if exp is None:
                return False
            if now > exp:
                self._admin_tokens.pop(token, None)
                return False
            return True

    def revoke_admin_token(self, token: str) -> None:
        if not token:
            return
        with self._lock:
            self._admin_tokens.pop(token, None)

    def get_sync_state(self) -> dict[str, str]:
        with self._lock:
            return dict(self._sync_state)

    def set_sync_state(self, status: str, message: str) -> None:
        with self._lock:
            self._sync_state = {"status": status, "message": message}
