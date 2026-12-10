"""
server.py - Root entrypoint for the Jamia Hamdard AI Enquiry Chatbot Web Server.

Initializes centralized configuration, RAG engine, SQLite chat memory,
shared thread-safe AppState, and starts the modular HTTP API server.

Run locally:
    python server.py --port 8000
"""

import argparse
import sys

from app.api.router import CleanHTTPServer, make_handler
from app.config import CONFIG
from app.services.memory_service import ChatMemoryStore
from app.services.rag_service import JamiaHamdardBot
from app.state import AppState


def main() -> None:
    parser = argparse.ArgumentParser(description="Jamia Hamdard AI Enquiry Chatbot Web Server")
    parser.add_argument(
        "--host",
        default=CONFIG.default_host,
        help="Host to bind (default: 127.0.0.1 locally, 0.0.0.0 when PORT is set)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=CONFIG.default_port,
        help="Port to listen on (default: 8000)",
    )
    args = parser.parse_args()

    try:
        bot = JamiaHamdardBot(CONFIG.csv_path, model=CONFIG.gemini_model)
        memory = ChatMemoryStore(CONFIG.chats_db_path, database_url=CONFIG.database_url)
    except Exception as exc:
        print(f"Failed to initialize application services: {exc}", file=sys.stderr)
        sys.exit(1)

    db_mode = "PostgreSQL" if memory.is_postgres else "SQLite"
    state = AppState(bot=bot, memory=memory, config=CONFIG)
    server = CleanHTTPServer((args.host, args.port), make_handler(state))
    print(
        f"Jamia Hamdard Chatbot running at http://{args.host}:{args.port} "
        f"({len(bot.records)} chunks from {bot.unique_pages} pages, Modular API & {db_mode} ready)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
