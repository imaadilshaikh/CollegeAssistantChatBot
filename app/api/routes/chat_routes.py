"""
app/api/routes/chat_routes.py - Public student-facing REST API routes.

Handles health checks, chat Q&A, eligibility checks, knowledge-base browsing,
session memory CRUD, feedback, and office enquiry submissions.
"""

from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import json
import threading
from urllib.parse import ParseResult, parse_qs

from app.api.http_utils import get_client_ip, get_client_token, read_json_body, send_error, send_json
from app.state import AppState


def handle_health(_handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    bot = state.bot
    send_json(_handler, {
        "status": "ok",
        "faq_count": len(bot.records),
        "unique_pages": bot.unique_pages,
        "categories": bot.categories,
    })


def handle_list_sessions(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    cid = get_client_token(handler)
    send_json(handler, {"sessions": state.memory.list_sessions(client_id=cid)})


def handle_create_session(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("chat", get_client_ip(handler)):
        send_error(handler, "Too many requests. Please wait a minute.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    cid = get_client_token(handler)
    if not cid:
        send_error(handler, "Missing or invalid X-Client-Id header.")
        return
    data = read_json_body(handler, max_bytes=8192) or {}
    title = (str(data.get("title", "New Chat")).strip() or "New Chat")[:80]
    session = state.memory.create_session(title=title, client_id=cid)
    send_json(handler, {"session": session}, status=HTTPStatus.CREATED)


def handle_get_memory(handler: BaseHTTPRequestHandler, state: AppState, parsed: ParseResult) -> None:
    cid = get_client_token(handler)
    params = parse_qs(parsed.query)
    sid = (params.get("session_id", ["default"])[0]).strip() or "default"
    session = state.memory.get_session(sid, client_id=cid)
    msgs = state.memory.get_messages(sid, client_id=cid)
    send_json(handler, {"session_id": sid, "session": session, "messages": msgs})


def handle_delete_memory(handler: BaseHTTPRequestHandler, state: AppState, parsed: ParseResult) -> None:
    cid = get_client_token(handler)
    params = parse_qs(parsed.query)
    sid = (params.get("session_id", ["default"])[0]).strip() or "default"
    state.memory.delete_session(sid, client_id=cid)
    send_json(handler, {"status": "cleared", "session_id": sid})


def handle_get_faqs(handler: BaseHTTPRequestHandler, state: AppState, parsed: ParseResult) -> None:
    bot = state.bot
    params = parse_qs(parsed.query)
    cat_filter = (params.get("category", [""])[0]).strip()
    q_filter = (params.get("q", [""])[0]).strip().lower()

    counts: dict[str, int] = {}
    for rec in bot.records:
        counts[rec["category"]] = counts.get(rec["category"], 0) + 1

    items = []
    for rec in bot.records:
        if cat_filter and cat_filter.lower() != "all" and rec["category"].lower() != cat_filter.lower():
            continue
        if q_filter and (
            q_filter not in rec["title"].lower()
            and q_filter not in rec["content"].lower()
            and q_filter not in rec["category"].lower()
        ):
            continue
        items.append({
            "question": rec["title"],
            "answer": rec["content"][:400] + ("..." if len(rec["content"]) > 400 else ""),
            "category": rec["category"],
            "url": rec["url"],
        })

    send_json(handler, {
        "faqs": items[:150],
        "categories": bot.categories,
        "counts": counts,
        "total": len(bot.records),
    })


def handle_eligibility(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("chat", get_client_ip(handler)):
        send_error(handler, "Too many requests. Please wait a minute.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    data = read_json_body(handler)
    if data is None:
        send_error(handler, "Invalid or empty JSON body")
        return

    try:
        pct = float(data.get("percentage", 0))
    except (TypeError, ValueError):
        send_error(handler, "Please enter a valid percentage.")
        return
    if pct < 0 or pct > 100:
        send_error(handler, "Percentage must be between 0 and 100.")
        return

    stream = str(data.get("stream", "Any")).strip() or "Any"
    res = state.bot.check_eligibility(pct, stream)
    send_json(handler, res)


def handle_chat(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("chat", get_client_ip(handler)):
        send_error(handler, "Rate limit exceeded (max 25 messages/min). Please wait a moment.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    data = read_json_body(handler)
    if data is None:
        send_error(handler, "Invalid or empty JSON body")
        return

    message = str(data.get("message", "")).strip()
    if not message:
        send_error(handler, "Message cannot be empty")
        return

    api_key = str(data.get("api_key", "")).strip() or None
    cid = get_client_token(handler) or f"anon_{get_client_ip(handler)}"
    requested_sid = (str(data.get("session_id", "")).strip())[:64]

    session = (
        state.memory.get_session(requested_sid, client_id=cid) if requested_sid else None
    ) or state.memory.create_session(session_id=requested_sid or None, client_id=cid)
    session_id = session["id"]
    all_msgs = state.memory.get_messages(session_id, client_id=cid)
    history = data.get("history") if isinstance(data.get("history"), list) else all_msgs[-10:]
    summary = session.get("summary", "")

    bot = state.bot
    result = bot.ask(message, api_key=api_key, history=history, summary=summary)

    score = float(result.get("score", 0.0))
    confidence = "high" if score >= 0.45 else ("medium" if score >= 0.15 else "none")
    sources = result.get("sources") or []
    answer_text = result.get("answer", "")
    if sources and result.get("mode") not in ("empty", "gemini"):
        src_lines = "\n".join(f"• {s['title']} ({s['url']})" for s in sources[:3])
        answer_text = f"{answer_text}\n\nOfficial Sources:\n{src_lines}"

    state.memory.add_message(session_id, "user", message, client_id=cid)
    state.memory.add_message(
        session_id,
        "bot",
        answer_text,
        category=result.get("category"),
        score=score,
        confidence=confidence,
        client_id=cid,
    )

    updated_msgs = state.memory.get_messages(session_id, client_id=cid)
    if len(updated_msgs) >= 8 and len(updated_msgs) % 4 == 0:
        def _bg_summarize(sid: str, client_owner: str, prev_sum: str, msgs: list[dict], key: str | None) -> None:
            try:
                new_sum = bot.summarize_conversation(prev_sum, msgs[-8:], api_key=key)
                if new_sum and new_sum != prev_sum:
                    state.memory.update_summary(sid, new_sum, client_id=client_owner)
            except Exception:
                pass

        threading.Thread(
            target=_bg_summarize,
            args=(session_id, cid, summary, updated_msgs, api_key),
            daemon=True,
        ).start()

    updated_session = state.memory.get_session(session_id, client_id=cid)
    send_json(handler, {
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


def handle_feedback(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("chat", get_client_ip(handler)):
        send_error(handler, "Too many requests. Please wait a minute.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    data = read_json_body(handler)
    if data is None:
        send_error(handler, "Invalid or empty JSON body")
        return

    session_id = (str(data.get("session_id", "default")).strip() or "default")[:64]
    question = str(data.get("question", "")).strip()[:1000]
    answer = str(data.get("answer", "")).strip()[:4000]
    category = str(data.get("category", "") or "").strip()[:100] or None
    try:
        rating = 1 if int(data.get("rating", 1)) > 0 else -1
    except (TypeError, ValueError):
        rating = 1
    state.memory.add_feedback(session_id, question, answer, category, rating)
    send_json(handler, {"status": "saved"})


def handle_enquiry(handler: BaseHTTPRequestHandler, state: AppState, _parsed: ParseResult) -> None:
    if not state.check_rate_limit("enquiry", get_client_ip(handler), limit=state.config.enquiry_rate_limit):
        send_error(handler, "Too many enquiry submissions. Please wait a minute.", status=HTTPStatus.TOO_MANY_REQUESTS)
        return
    data = read_json_body(handler)
    if data is None:
        send_error(handler, "Invalid or empty JSON body")
        return

    name = str(data.get("name", "")).strip()[:100]
    email = str(data.get("email", "")).strip()[:150]
    topic = (str(data.get("topic", "General")).strip() or "General")[:80]
    question = str(data.get("question", "")).strip()[:2000]
    if not question:
        send_error(handler, "Please enter your question.")
        return

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "name": name or "Anonymous Student",
        "email": email,
        "topic": topic,
        "question": question,
    }
    enq_file = state.config.enquiries_file
    enq_file.parent.mkdir(parents=True, exist_ok=True)
    with state.file_lock:
        with enq_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    send_json(handler, {
        "status": "received",
        "message": "Your enquiry has been logged for the Jamia Hamdard office.",
    })


CHAT_ROUTES = {
    ("GET", "/api/health"): handle_health,
    ("GET", "/api/sessions"): handle_list_sessions,
    ("POST", "/api/sessions"): handle_create_session,
    ("GET", "/api/memory"): handle_get_memory,
    ("DELETE", "/api/memory"): handle_delete_memory,
    ("GET", "/api/faqs"): handle_get_faqs,
    ("POST", "/api/eligibility"): handle_eligibility,
    ("POST", "/api/chat"): handle_chat,
    ("POST", "/api/feedback"): handle_feedback,
    ("POST", "/api/enquiry"): handle_enquiry,
}
