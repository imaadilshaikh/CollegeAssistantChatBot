"""
app/api/router.py - Scalable HTTP route dispatcher and server factory.

Combines route tables from `chat_routes` and `admin_routes`, enforces centralized
error boundaries, and falls back to safe static asset serving for non-API GET paths.
"""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from urllib.parse import urlparse

from app.api.http_utils import send_error, serve_static_file
from app.api.routes.admin_routes import ADMIN_ROUTES
from app.api.routes.chat_routes import CHAT_ROUTES
from app.state import AppState
from app.utils import get_logger

LOGGER = get_logger("api")

ROUTE_TABLE = {
    **CHAT_ROUTES,
    **ADMIN_ROUTES,
}


class CleanHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with OS-appropriate socket reuse semantics."""

    allow_reuse_address = os.name != "nt"


def make_handler(state: AppState):
    """Create a request handler class bound to the shared AppState instance."""

    class ChatbotHandler(BaseHTTPRequestHandler):
        server_version = "JamiaHamdardEnquiryBot/6.0"

        def log_message(self, format: str, *args) -> None:
            print(f"[{self.log_date_time_string()}] {format % args}")

        def _dispatch(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            handler_fn = ROUTE_TABLE.get((method, path))
            if handler_fn is not None:
                try:
                    handler_fn(self, state, parsed)
                except Exception as exc:
                    LOGGER.exception("Unhandled error in %s %s: %s", method, path, exc)
                    send_error(self, "Internal server error", status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if method == "GET" and not path.startswith("/api/"):
                serve_static_file(self, path)
                return

            send_error(self, "Unknown API endpoint", status=HTTPStatus.NOT_FOUND)

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

    return ChatbotHandler
