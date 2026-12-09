"""
app/api/http_utils.py - Shared HTTP request parsing, response, and static serving helpers.
"""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import json
import mimetypes
from pathlib import Path
import re
from typing import Any

from app.config import CONFIG

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

STATIC_ALIASES = {
    "favicon.ico": "assets/favicon.ico",
    "favicon.jpg": "assets/favicon.jpg",
    "jh-logo.png": "assets/jh-logo.png",
    "styles.css": "css/styles.css",
    "app.js": "js/app.js",
}


def get_client_ip(handler: BaseHTTPRequestHandler) -> str:
    """Resolve client IP using rightmost trusted proxy hop in X-Forwarded-For."""
    fwd_header = handler.headers.get("X-Forwarded-For", "").strip()
    if fwd_header:
        hops = [h.strip() for h in fwd_header.split(",") if h.strip()]
        if hops:
            return hops[-1]
    return handler.client_address[0]


def extract_bearer_token(handler: BaseHTTPRequestHandler) -> str:
    """Extract Bearer token from Authorization header if present."""
    auth = handler.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return ""


def get_client_token(handler: BaseHTTPRequestHandler) -> str:
    """Extract and validate per-browser X-Client-Id header for session isolation."""
    raw = (handler.headers.get("X-Client-Id", "") or "").strip()
    return raw if _CLIENT_ID_RE.match(raw) else ""


def send_security_headers(handler: BaseHTTPRequestHandler) -> None:
    """Attach standard browser hardening headers to every HTTP response."""
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    handler.send_header("Referrer-Policy", "same-origin")
    handler.send_header("Permissions-Policy", "geolocation=(), camera=()")


def send_json(handler: BaseHTTPRequestHandler, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
    """Serialize payload as UTF-8 JSON and write response."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    send_security_headers(handler)
    handler.end_headers()
    handler.wfile.write(body)


def send_error(handler: BaseHTTPRequestHandler, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
    """Send a consistent JSON error payload."""
    send_json(handler, {"error": message}, status=status)


def read_json_body(handler: BaseHTTPRequestHandler, max_bytes: int = CONFIG.max_json_bytes) -> dict[str, Any] | None:
    """Read and parse a bounded JSON request body, returning None on invalid input."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        return None
    if length <= 0 or length > max_bytes:
        return None
    raw = handler.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def serve_static_file(handler: BaseHTTPRequestHandler, rel_path: str) -> None:
    """Serve static frontend files safely with path-traversal protection."""
    clean = rel_path.lstrip("/") or "index.html"
    if clean in ("admin", "admin.html"):
        send_error(handler, "Not found", status=HTTPStatus.NOT_FOUND)
        return
    if clean == "adminisaadilshaikh":
        clean = "admin.html"
    clean = STATIC_ALIASES.get(clean, clean)

    static_root = CONFIG.static_dir.resolve()
    target = (static_root / clean).resolve()
    if not target.is_relative_to(static_root) or not target.is_file():
        send_error(handler, "Not found", status=HTTPStatus.NOT_FOUND)
        return

    mime, _ = mimetypes.guess_type(str(target))
    content_type = mime or "application/octet-stream"
    if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
        content_type += "; charset=utf-8"

    data = target.read_bytes()
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    send_security_headers(handler)
    handler.end_headers()
    handler.wfile.write(data)
