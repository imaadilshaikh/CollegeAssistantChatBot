"""
embeddings_store.py - Gemini Vector Embeddings store for Jamia Hamdard Chatbot.

Uses gemini-embedding-001 (768 dims) via batchEmbedContents and stores
L2-normalized float32 vectors in memory/embeddings.db (SQLite + array BLOBs).

Run directly to build/update embeddings for jamia_hamdard_data.csv:
    python embeddings_store.py
"""

import array
import csv
import hashlib
import json
import math
import os
import sqlite3
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
CSV_PATH = ROOT_DIR / "jamia_hamdard_data.csv"
DB_PATH = ROOT_DIR / "memory" / "embeddings.db"
EMBED_MODEL = "gemini-embedding-001"
EMBED_DIMS = 768
SSL_CTX = ssl.create_default_context()


def _load_env_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT_DIR / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == "GEMINI_API_KEY":
                return v.strip().strip('"').strip("'")
    return ""


def _normalize(vals: list[float]) -> array.array:
    norm = math.sqrt(sum(v * v for v in vals)) or 1.0
    return array.array("f", (v / norm for v in vals))


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]


def embed_batch(texts: list[str], api_key: str, task_type: str = "RETRIEVAL_DOCUMENT") -> list[array.array]:
    endpoint = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{EMBED_MODEL}:batchEmbedContents?key={api_key}"
    )
    requests = [
        {
            "model": f"models/{EMBED_MODEL}",
            "content": {"parts": [{"text": t[:6000]}]},
            "taskType": task_type,
            "outputDimensionality": EMBED_DIMS,
        }
        for t in texts
    ]
    req = urllib.request.Request(
        endpoint,
        data=json.dumps({"requests": requests}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=45, context=SSL_CTX) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return [_normalize(e["values"]) for e in data["embeddings"]]
        except urllib.error.HTTPError as err:
            if err.code in (429, 500, 502, 503, 504) and attempt < 5:
                wait_s = min(65, 20 * (attempt + 1))
                print(f"  Rate limit ({err.code}), waiting {wait_s}s...", flush=True)
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError("Embedding batch failed")


def embed_query(text: str, api_key: str) -> array.array | None:
    if not api_key or not text.strip():
        return None
    endpoint = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{EMBED_MODEL}:embedContent?key={api_key}"
    )
    payload = {
        "model": f"models/{EMBED_MODEL}",
        "content": {"parts": [{"text": text[:2000]}]},
        "taskType": "RETRIEVAL_QUERY",
        "outputDimensionality": EMBED_DIMS,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return _normalize(data["embedding"]["values"])
    except Exception:
        return None


class VectorIndex:
    """In-memory cosine similarity index backed by memory/embeddings.db."""

    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.vectors: dict[str, array.array] = {}
        self.load()

    def load(self) -> None:
        if not self.db_path.is_file():
            self.vectors = {}
            return
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute("SELECT chunk_id, vec FROM chunk_embeddings").fetchall()
            loaded: dict[str, array.array] = {}
            for cid, blob in rows:
                arr = array.array("f")
                arr.frombytes(blob)
                loaded[cid] = arr
            self.vectors = loaded
        except sqlite3.Error:
            self.vectors = {}
        finally:
            conn.close()

    def search(self, query_vec: array.array) -> dict[str, float]:
        """Return {chunk_id: cosine_similarity} for all indexed chunks."""
        if not self.vectors or query_vec is None:
            return {}
        q = query_vec
        scores: dict[str, float] = {}
        for cid, vec in self.vectors.items():
            # Both vectors are L2-normalized, so dot product == cosine similarity
            dot = sum(a * b for a, b in zip(q, vec))
            scores[cid] = dot
        return scores


def build_index(csv_path: Path = CSV_PATH, db_path: Path = DB_PATH, batch_size: int = 40) -> int:
    api_key = _load_env_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not found in .env or environment")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunk_embeddings (
            chunk_id TEXT PRIMARY KEY,
            text_hash TEXT NOT NULL,
            vec BLOB NOT NULL
        )
        """
    )
    existing = {
        cid: h for cid, h in conn.execute("SELECT chunk_id, text_hash FROM chunk_embeddings").fetchall()
    }

    to_embed: list[tuple[str, str, str]] = []
    for r in rows:
        cid = (r.get("id") or "").strip()
        text = f"{r.get('title', '')} | {r.get('category', '')}\n{r.get('content', '')}".strip()
        h = _text_hash(text)
        if cid and existing.get(cid) != h:
            to_embed.append((cid, h, text))

    print(f"Total chunks: {len(rows)} | Already embedded: {len(rows) - len(to_embed)} | To embed: {len(to_embed)}")
    for i in range(0, len(to_embed), batch_size):
        batch = to_embed[i : i + batch_size]
        vecs = embed_batch([item[2] for item in batch], api_key=api_key)
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO chunk_embeddings (chunk_id, text_hash, vec) VALUES (?, ?, ?)",
                [(cid, h, v.tobytes()) for (cid, h, _), v in zip(batch, vecs)],
            )
        print(f"Embedded {min(i + batch_size, len(to_embed))}/{len(to_embed)} chunks...", flush=True)
        if i + batch_size < len(to_embed):
            time.sleep(5.0)

    total = conn.execute("SELECT COUNT(*) FROM chunk_embeddings").fetchone()[0]
    conn.close()
    print(f"Vector index ready at {db_path} ({total} embeddings).")
    return total


if __name__ == "__main__":
    build_index()
