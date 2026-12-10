"""
app/config.py - Centralized environment and application configuration.

Loads settings from environment variables first, falling back to `.env` in the
repository root for local development. Keeps all filesystem paths, API limits,
and model identifiers in one place.
"""

from dataclasses import dataclass
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
STATIC_DIR = ROOT_DIR / "static"
MEMORY_DIR = ROOT_DIR / "memory"
ENV_FILE = ROOT_DIR / ".env"


def load_env_var(name: str, default: str = "") -> str:
    """Read a configuration variable from process env or local .env file."""
    val = os.environ.get(name, "").strip()
    if val:
        return val
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, raw_val = stripped.split("=", 1)
            if key.strip() == name:
                return raw_val.strip().strip('"').strip("'")
    return default


@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime configuration for server, RAG engine, and storage."""

    root_dir: Path = ROOT_DIR
    data_dir: Path = DATA_DIR
    static_dir: Path = STATIC_DIR
    memory_dir: Path = MEMORY_DIR
    csv_path: Path = DATA_DIR / "jamia_hamdard_data.csv"
    chats_db_path: Path = MEMORY_DIR / "chats.db"
    embeddings_db_path: Path = MEMORY_DIR / "embeddings.db"
    enquiries_file: Path = DATA_DIR / "enquiries.jsonl"

    gemini_model: str = "gemini-2.5-flash"
    embed_model: str = "gemini-embedding-001"
    embed_dims: int = 768

    admin_token_ttl_seconds: float = 12 * 3600.0
    rate_limit_window_seconds: float = 60.0
    chat_rate_limit: int = 25
    login_rate_limit: int = 5
    enquiry_rate_limit: int = 10

    max_json_bytes: int = 65_536
    max_upload_bytes: int = 15_000_000
    cache_ttl_seconds: int = 1800

    @property
    def gemini_api_key(self) -> str:
        return load_env_var("GEMINI_API_KEY")

    @property
    def admin_username(self) -> str:
        return load_env_var("ADMIN_USERNAME")

    @property
    def admin_password(self) -> str:
        return load_env_var("ADMIN_PASSWORD")

    @property
    def database_url(self) -> str:
        return load_env_var("DATABASE_URL")

    @property
    def default_host(self) -> str:
        return os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")

    @property
    def default_port(self) -> int:
        try:
            return int(os.environ.get("PORT", "8000"))
        except ValueError:
            return 8000


CONFIG = AppConfig()
