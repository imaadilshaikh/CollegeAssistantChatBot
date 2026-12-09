"""
app/api/routes/admin_routes.py - Protected admin REST API routes.

Handles admin authentication, dashboard analytics, DSpace PYQP sync, and
live PDF ingestion into the knowledge base.
"""

import base64
import csv
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import io
import json
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import ParseResult, quote

from pypdf import PdfReader

from app.api.http_utils import extract_bearer_token, get_client_ip, read_json_body, send_error, send_json
from app.services.rag_service import JamiaHamdardBot
from app.state import AppState


def _require_admin(handler: BaseHTTPRequestHandler, state: AppState) -> bool:
    token = extract_bearer_token(handler)
    if not state.validate_admin_token(token):
        send_error(handler, "Unauthorized", status=HTTPStatus.UNAUTHORIZED)
        return False
    return True


def _read_enquiries(state: AppState, limit: int = 50) -> list[dict]:
    enq_file = state.config.enquiries_file
    if not enq_file.is_file():
        return []
    items: list[dict] = []
    for line in enq_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            items.append(json.loads(stripped))
        except json.JSONDecodeError:
            continue
    items.reverse()
    return items[:limit]


def _chunk_pdf_text(text: str, max_chars: int = 1400) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.splitlines():
        if cur_len + len(line) + 1 > max_chars and cur:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def handle_admin_login(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("login", get_client_ip(handler), limit=state.config.login_rate_limit):
        send_error(handler, "Too many login attempts. Please wait 1 minute.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    data = read_json_body(handler)
    if data is None:
        send_error(handler, "Invalid or empty JSON body")
        return

    expected_user = state.config.admin_username
    expected_pass = state.config.admin_password
    if not expected_user or not expected_pass:
        send_error(handler, "Admin login is not configured.", status=HTTPStatus.SERVICE_UNAVAILABLE)
        return

    u = str(data.get("username", ""))
    p = str(data.get("password", ""))
    if secrets.compare_digest(u, expected_user) and secrets.compare_digest(p, expected_pass):
        token = state.issue_admin_token()
        send_json(handler, {"token": token, "username": expected_user})
        return
    send_error(handler, "Invalid username or password.", status=HTTPStatus.UNAUTHORIZED)


def handle_admin_logout(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    token = extract_bearer_token(handler)
    state.revoke_admin_token(token)
    send_json(handler, {"status": "logged_out"})


def handle_admin_sync_status(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not _require_admin(handler, state):
        return
    send_json(handler, state.get_sync_state())


def handle_admin_dashboard(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not _require_admin(handler, state):
        return
    bot = state.bot
    send_json(handler, {
        "dataset": {
            "total_chunks": len(bot.records),
            "unique_pages": bot.unique_pages,
            "categories": bot.categories,
            "vector_count": len(bot.vector_index.vectors),
        },
        "analytics": state.memory.get_analytics(),
        "enquiries": _read_enquiries(state),
    })


def handle_admin_sync(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not _require_admin(handler, state):
        return
    cur = state.get_sync_state()
    if cur["status"] == "running":
        send_json(handler, {"status": "running", "message": "Sync is already in progress."})
        return

    def _run_sync() -> None:
        state.set_sync_state("running", "Syncing Jamia Hamdard Repository PYQPs...")
        try:
            from scripts import sync_repository_pyqps
            sync_repository_pyqps.main()
            new_bot = JamiaHamdardBot(state.config.csv_path)
            state.reload_bot(new_bot)
            state.set_sync_state("done", f"Sync complete! {len(new_bot.records)} chunks loaded.")
        except Exception as exc:
            state.set_sync_state("error", f"Sync failed: {exc}")

    threading.Thread(target=_run_sync, daemon=True).start()
    send_json(handler, {"status": "running", "message": "Background sync started."})


def handle_admin_upload_pdf(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not _require_admin(handler, state):
        return
    data = read_json_body(handler, max_bytes=state.config.max_upload_bytes)
    if data is None:
        send_error(handler, "Invalid or oversized PDF payload")
        return

    filename = str(data.get("filename", "uploaded.pdf")).strip()
    category = (str(data.get("category", "Official Documents")).strip() or "Official Documents")[:80]
    b64 = str(data.get("data_base64", "")).strip()
    if not b64:
        send_error(handler, "PDF file data is missing.")
        return

    try:
        raw_bytes = base64.b64decode(b64)
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text = []
        for idx, page in enumerate(reader.pages[:150], start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                txt = re.sub(r"[ \t]+", " ", txt)
                pages_text.append(f"[Page {idx}]\n{txt}")
        full_text = "\n".join(pages_text)
        chunks = _chunk_pdf_text(full_text) if len(full_text) > 40 else []
    except Exception as exc:
        send_error(handler, f"Failed to parse PDF: {exc}")
        return

    if not chunks:
        send_error(handler, "No readable text found in this PDF.")
        return

    csv_path = state.config.csv_path
    clean_name = re.sub(r"[_\-]+", " ", Path(filename).stem).strip() or "Uploaded Document"
    title = f"PDF: {clean_name}"
    url = f"https://www.jamiahamdard.ac.in/uploaded/{quote(Path(filename).name)}"

    with state.file_lock:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            existing_rows = list(csv.DictReader(handle))
        next_id = max((int(r["id"]) for r in existing_rows if r["id"].isdigit()), default=len(existing_rows)) + 1

        new_rows = []
        for idx, ch in enumerate(chunks, start=1):
            new_rows.append({
                "id": str(next_id),
                "category": category,
                "title": title,
                "url": url,
                "chunk_index": str(idx),
                "content": ch,
                "pdf_links": "",
            })
            next_id += 1

        all_rows = existing_rows + new_rows
        fieldnames = ["id", "category", "title", "url", "chunk_index", "content", "pdf_links"]
        with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(all_rows)

    state.reload_bot(JamiaHamdardBot(csv_path))
    send_json(handler, {
        "status": "uploaded",
        "added_chunks": len(new_rows),
        "total_chunks": len(all_rows),
        "title": title,
    })


ADMIN_ROUTES = {
    ("POST", "/api/admin/login"): handle_admin_login,
    ("POST", "/api/admin/logout"): handle_admin_logout,
    ("GET", "/api/admin/sync-status"): handle_admin_sync_status,
    ("GET", "/api/admin/dashboard"): handle_admin_dashboard,
    ("POST", "/api/admin/sync"): handle_admin_sync,
    ("POST", "/api/admin/upload-pdf"): handle_admin_upload_pdf,
}
