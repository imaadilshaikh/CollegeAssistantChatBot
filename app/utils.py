"""
app/utils.py - Reusable utilities shared across API routes, services, and scripts.

Provides structured logging and clean PDF/HTML text chunking.
"""

import logging
import re


def get_logger(name: str = "chatbot") -> logging.Logger:
    """Return a consistently formatted logger instance."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def chunk_text(text: str, max_chars: int = 1400, min_chars: int = 1) -> list[str]:
    """Split multi-line text into clean bounded chunks while removing blank lines."""
    clean_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    clean_lines = [ln for ln in clean_lines if ln]
    normalized = "\n".join(clean_lines)
    if len(normalized) < min_chars:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in clean_lines:
        if cur_len + len(line) + 1 > max_chars and cur:
            joined = "\n".join(cur).strip()
            if len(joined) >= min_chars:
                chunks.append(joined)
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += len(line) + 1
    if cur:
        joined = "\n".join(cur).strip()
        if len(joined) >= min_chars:
            chunks.append(joined)
    return chunks
