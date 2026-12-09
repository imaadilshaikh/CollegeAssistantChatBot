"""
server.py - Pure-Python web server for the Jamia Hamdard AI Enquiry Chatbot.

Uses jamia_hamdard_data.csv (scraped from https://www.jamiahamdard.ac.in/),
Google Gemini API, SQLite long-term chat memory (memory/chats.db),
and Admin Dashboard (/adminisaadilshaikh).

Run with:
    python server.py
Then open http://127.0.0.1:8000 in your browser.
"""

import argparse
import base64
import csv
import io
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pypdf import PdfReader

from chatbot import JamiaHamdardBot
from memory_store import ChatMemoryStore

ROOT_DIR = Path(__file__).resolve().parent
STATIC_DIR = ROOT_DIR / "static"
CSV_PATH = ROOT_DIR / "jamia_hamdard_data.csv"
ENQUIRIES_FILE = ROOT_DIR / "enquiries.jsonl"

ADMIN_TOKENS: set[str] = set()
RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)
LOGIN_BUCKETS: dict[str, list[float]] = defaultdict(list)
RATE_LIMIT_MAX = 25
RATE_LIMIT_WINDOW = 60.0
SYNC_STATE = {"status": "idle", "message": ""}


def _check_rate_limit(client_ip: str, bucket_map: dict[str, list[float]] = RATE_BUCKETS, limit: int = RATE_LIMIT_MAX) -> bool:
    now = time.time()
    bucket = [t for t in bucket_map[client_ip] if now - t < RATE_LIMIT_WINDOW]
    if len(bucket) >= limit:
        bucket_map[client_ip] = bucket
        return False
    bucket.append(now)
    bucket_map[client_ip] = bucket
    return True


def load_env_var(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    env_file = ROOT_DIR / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    return ""


def _read_enquiries(limit: int = 50) -> list[dict]:
    if not ENQUIRIES_FILE.is_file():
        return []
    items: list[dict] = []
    for line in ENQUIRIES_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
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


def make_handler(bot_ref: list[JamiaHamdardBot], memory: ChatMemoryStore):
    class ChatbotHandler(BaseHTTPRequestHandler):
        server_version = "JamiaHamdardEnquiryBot/5.0"

        def log_message(self, format: str, *args) -> None:
            print(f"[{self.log_date_time_string()}] {format % args}")

        def _client_ip(self) -> str:
            fwd = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            return fwd or self.client_address[0]

        def _send_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Referrer-Policy", "same-origin")

        def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self, max_bytes: int = 15_000_000) -> dict | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length <= 0 or length > max_bytes:
                return None
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        def _is_admin(self) -> bool:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth[7:].strip()
                return token in ADMIN_TOKENS
            return False

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            if clean in ("admin", "admin.html"):
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return
            if clean == "adminisaadilshaikh":
                clean = "admin.html"
            target = (STATIC_DIR / clean).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return

            mime, _ = mimetypes.guess_type(str(target))
            content_type = mime or "application/octet-stream"
            if content_type.startswith("text/") or content_type in {
                "application/javascript",
                "application/json",
            }:
                content_type += "; charset=utf-8"

            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            bot = bot_ref[0]
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/admin/sync-status":
                if not self._is_admin():
                    self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                    return
                self._send_json(SYNC_STATE)
                return

            if path == "/api/admin/dashboard":
                if not self._is_admin():
                    self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                    return
                analytics = memory.get_analytics()
                enquiries = _read_enquiries()
                self._send_json({
                    "dataset": {
                        "total_chunks": len(bot.records),
                        "unique_pages": bot.unique_pages,
                        "categories": bot.categories,
                        "vector_count": len(bot.vector_index.vectors),
                    },
                    "analytics": analytics,
                    "enquiries": enquiries,
                })
                return

            if path == "/api/sessions":
                self._send_json({"sessions": memory.list_sessions()})
                return

            if path == "/api/memory":
                params = parse_qs(parsed.query)
                sid = (params.get("session_id", ["default"])[0]).strip() or "default"
                session = memory.get_session(sid)
                msgs = memory.get_messages(sid)
                self._send_json({
                    "session_id": sid,
                    "session": session,
                    "messages": msgs,
                })
                return

            if path == "/api/health":
                self._send_json({
                    "status": "ok",
                    "faq_count": len(bot.records),
                    "unique_pages": bot.unique_pages,
                    "categories": bot.categories,
                })
                return

            if path == "/api/faqs":
                params = parse_qs(parsed.query)
                cat_filter = (params.get("category", [""])[0]).strip()
                q_filter = (params.get("q", [""])[0]).strip().lower()

                counts = {}
                for r in bot.records:
                    counts[r["category"]] = counts.get(r["category"], 0) + 1

                items = []
                for r in bot.records:
                    if cat_filter and cat_filter.lower() != "all" and r["category"].lower() != cat_filter.lower():
                        continue
                    if q_filter and (
                        q_filter not in r["title"].lower()
                        and q_filter not in r["content"].lower()
                        and q_filter not in r["category"].lower()
                    ):
                        continue
                    items.append({
                        "question": r["title"],
                        "answer": r["content"][:400] + ("..." if len(r["content"]) > 400 else ""),
                        "category": r["category"],
                        "url": r["url"],
                    })

                self._send_json({
                    "faqs": items[:150],
                    "categories": bot.categories,
                    "counts": counts,
                    "total": len(bot.records),
                })
                return

            if path.startswith("/api/"):
                self._send_json({"error": "Unknown API endpoint"}, status=HTTPStatus.NOT_FOUND)
                return

            self._serve_static(path)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/memory":
                params = parse_qs(parsed.query)
                sid = (params.get("session_id", ["default"])[0]).strip() or "default"
                memory.delete_session(sid)
                self._send_json({"status": "cleared", "session_id": sid})
                return
            self._send_json({"error": "Unknown API endpoint"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            bot = bot_ref[0]
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/sessions":
                data = self._read_json_body() or {}
                title = str(data.get("title", "New Chat")).strip() or "New Chat"
                session = memory.create_session(title=title)
                self._send_json({"session": session}, status=HTTPStatus.CREATED)
                return

            data = self._read_json_body()
            if data is None:
                self._send_json({"error": "Invalid or empty JSON body"}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/admin/login":
                if not _check_rate_limit(self._client_ip(), LOGIN_BUCKETS, limit=5):
                    self._send_json(
                        {"error": "Too many login attempts. Please wait 1 minute."},
                        status=HTTPStatus.TOO_MANY_REQUESTS,
                    )
                    return
                expected_user = load_env_var("ADMIN_USERNAME")
                expected_pass = load_env_var("ADMIN_PASSWORD")
                if not expected_user or not expected_pass:
                    self._send_json(
                        {"error": "Admin login is not configured."},
                        status=HTTPStatus.SERVICE_UNAVAILABLE,
                    )
                    return

                u = str(data.get("username", ""))
                p = str(data.get("password", ""))
                if secrets.compare_digest(u, expected_user) and secrets.compare_digest(p, expected_pass):
                    token = secrets.token_urlsafe(32)
                    ADMIN_TOKENS.add(token)
                    self._send_json({"token": token, "username": expected_user})
                    return
                self._send_json({"error": "Invalid username or password."}, status=HTTPStatus.UNAUTHORIZED)
                return

            if path == "/api/admin/logout":
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer "):
                    ADMIN_TOKENS.discard(auth[7:].strip())
                self._send_json({"status": "logged_out"})
                return

            if path == "/api/admin/upload-pdf":
                if not self._is_admin():
                    self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                    return

                filename = str(data.get("filename", "uploaded.pdf")).strip()
                category = str(data.get("category", "Official Documents")).strip() or "Official Documents"
                b64 = str(data.get("data_base64", "")).strip()
                if not b64:
                    self._send_json({"error": "PDF file data is missing."}, status=HTTPStatus.BAD_REQUEST)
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
                    self._send_json({"error": f"Failed to parse PDF: {exc}"}, status=HTTPStatus.BAD_REQUEST)
                    return

                if not chunks:
                    self._send_json({"error": "No readable text found in this PDF."}, status=HTTPStatus.BAD_REQUEST)
                    return

                with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
                    existing_rows = list(csv.DictReader(f))
                next_id = max((int(r["id"]) for r in existing_rows if r["id"].isdigit()), default=len(existing_rows)) + 1
                clean_name = re.sub(r"[_\-]+", " ", Path(filename).stem).strip() or "Uploaded Document"
                title = f"PDF: {clean_name}"
                url = f"https://www.jamiahamdard.ac.in/uploaded/{Path(filename).name}"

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
                with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(all_rows)

                # Hot-reload JamiaHamdardBot with new chunks
                bot_ref[0] = JamiaHamdardBot(CSV_PATH)
                self._send_json({
                    "status": "uploaded",
                    "added_chunks": len(new_rows),
                    "total_chunks": len(all_rows),
                    "title": title,
                })
                return

            if path == "/api/feedback":
                session_id = str(data.get("session_id", "default")).strip() or "default"
                question = str(data.get("question", "")).strip()
                answer = str(data.get("answer", "")).strip()
                category = data.get("category")
                rating = int(data.get("rating", 1))
                memory.add_feedback(session_id, question, answer, category, rating)
                self._send_json({"status": "saved"})
                return

            if path == "/api/admin/sync":
                if not self._is_admin():
                    self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                    return
                if SYNC_STATE["status"] == "running":
                    self._send_json({"status": "running", "message": "Sync is already in progress."})
                    return

                def _run_sync():
                    SYNC_STATE["status"] = "running"
                    SYNC_STATE["message"] = "Syncing Jamia Hamdard Repository PYQPs..."
                    try:
                        import extract_repository_pyqps
                        extract_repository_pyqps.main()
                        bot_ref[0] = JamiaHamdardBot(CSV_PATH)
                        SYNC_STATE["status"] = "done"
                        SYNC_STATE["message"] = f"Sync complete! {len(bot_ref[0].records)} chunks loaded."
                    except Exception as exc:
                        SYNC_STATE["status"] = "error"
                        SYNC_STATE["message"] = f"Sync failed: {exc}"

                threading.Thread(target=_run_sync, daemon=True).start()
                self._send_json({"status": "running", "message": "Background sync started."})
                return

            if path == "/api/eligibility":
                if not _check_rate_limit(self._client_ip()):
                    self._send_json({"error": "Too many requests. Please wait a minute."}, status=HTTPStatus.TOO_MANY_REQUESTS)
                    return
                try:
                    pct = float(data.get("percentage", 0))
                except (TypeError, ValueError):
                    self._send_json({"error": "Please enter a valid percentage."}, status=HTTPStatus.BAD_REQUEST)
                    return
                if pct < 0 or pct > 100:
                    self._send_json({"error": "Percentage must be between 0 and 100."}, status=HTTPStatus.BAD_REQUEST)
                    return
                stream = str(data.get("stream", "Any")).strip() or "Any"
                res = bot.check_eligibility(pct, stream)
                self._send_json(res)
                return

            if path == "/api/chat":
                if not _check_rate_limit(self._client_ip()):
                    self._send_json({"error": "Rate limit exceeded (max 25 messages/min). Please wait a moment."}, status=HTTPStatus.TOO_MANY_REQUESTS)
                    return
                message = str(data.get("message", "")).strip()
                if not message:
                    self._send_json({"error": "Message cannot be empty"}, status=HTTPStatus.BAD_REQUEST)
                    return

                api_key = str(data.get("api_key", "")).strip() or None
                session_id = str(data.get("session_id", "default")).strip() or "default"

                session = memory.get_session(session_id) or memory.create_session(session_id=session_id)
                all_msgs = memory.get_messages(session_id)
                history = data.get("history") if isinstance(data.get("history"), list) else all_msgs[-10:]
                summary = session.get("summary", "")

                result = bot.ask(message, api_key=api_key, history=history, summary=summary)

                score = float(result.get("score", 0.0))
                confidence = "high" if score >= 0.45 else ("medium" if score >= 0.15 else "none")
                sources = result.get("sources") or []
                answer_text = result.get("answer", "")
                if sources and result.get("mode") not in ("empty", "gemini"):
                    src_lines = "\n".join(f"• {s['title']} ({s['url']})" for s in sources[:3])
                    answer_text = f"{answer_text}\n\nOfficial Sources:\n{src_lines}"

                memory.add_message(session_id, "user", message)
                memory.add_message(
                    session_id,
                    "bot",
                    answer_text,
                    category=result.get("category"),
                    score=score,
                    confidence=confidence,
                )

                updated_msgs = memory.get_messages(session_id)
                if len(updated_msgs) >= 8 and len(updated_msgs) % 4 == 0:
                    def _bg_summarize(sid: str, prev_sum: str, msgs: list[dict], key: str | None):
                        new_sum = bot.summarize_conversation(prev_sum, msgs[-8:], api_key=key)
                        if new_sum and new_sum != prev_sum:
                            memory.update_summary(sid, new_sum)

                    threading.Thread(
                        target=_bg_summarize,
                        args=(session_id, summary, updated_msgs, api_key),
                        daemon=True,
                    ).start()

                updated_session = memory.get_session(session_id)
                self._send_json({
                    "answer": answer_text,
                    "category": result.get("category"),
                    "score": score,
                    "confidence": confidence,
                    "mode": result.get("mode"),
                    "sources": sources,
                    "session_id": session_id,
                    "session_title": updated_session["title"] if updated_session else "New Chat",
                    "cached": bool(result.get("cached", False)),
                    "suggestions": [],
                })
                return

            if path == "/api/enquiry":
                name = str(data.get("name", "")).strip()
                email = str(data.get("email", "")).strip()
                topic = str(data.get("topic", "General")).strip() or "General"
                question = str(data.get("question", "")).strip()

                if not question:
                    self._send_json({"error": "Please enter your question."}, status=HTTPStatus.BAD_REQUEST)
                    return

                entry = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "name": name or "Anonymous Student",
                    "email": email,
                    "topic": topic,
                    "question": question,
                }
                with ENQUIRIES_FILE.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")

                self._send_json({
                    "status": "received",
                    "message": "Your enquiry has been logged for the Jamia Hamdard office.",
                })
                return

            self._send_json({"error": "Unknown API endpoint"}, status=HTTPStatus.NOT_FOUND)

    return ChatbotHandler


class CleanHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"


def main() -> None:
    default_host = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    parser = argparse.ArgumentParser(description="Jamia Hamdard AI Enquiry Chatbot Web Server")
    parser.add_argument("--host", default=default_host, help="Host to bind (default: 127.0.0.1 locally, 0.0.0.0 when PORT is set)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8000")),
        help="Port to listen on (default: 8000)",
    )
    args = parser.parse_args()

    bot_ref = [JamiaHamdardBot(CSV_PATH)]
    memory = ChatMemoryStore()
    server = CleanHTTPServer((args.host, args.port), make_handler(bot_ref, memory))
    print(
        f"Jamia Hamdard Chatbot running at http://{args.host}:{args.port} "
        f"({len(bot_ref[0].records)} chunks from {bot_ref[0].unique_pages} pages, Admin & SQLite ready)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
