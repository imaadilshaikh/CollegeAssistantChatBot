"""
scrape_jamia_hamdard.py - Thorough crawler for https://www.jamiahamdard.ac.in/

Crawls internal HTML pages on jamiahamdard.ac.in, extracts clean structured text,
categorizes each page, captures linked official PDFs/notices, chunks long pages
for accurate retrieval, and writes everything to jamia_hamdard_data.csv.

Usage:
    python scrape_jamia_hamdard.py
    python scrape_jamia_hamdard.py --max-pages 400 --workers 10
"""

import argparse
import csv
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

BASE_URL = "https://www.jamiahamdard.ac.in/"
ALLOWED_HOSTS = {"www.jamiahamdard.ac.in", "jamiahamdard.ac.in"}
SKIP_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot",
    ".mp4", ".mp3", ".avi", ".mov", ".zip", ".rar", ".7z",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
)

USER_AGENT = "Mozilla/5.0 (compatible; JamiaHamdardEnquiryBot/1.0)"
SSL_CTX = ssl.create_default_context()


class PageParser(HTMLParser):
    """Extracts title, clean visible text, internal links, and PDF links from HTML."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe", "template"}
    BLOCK_TAGS = {
        "p", "div", "section", "article", "header", "footer", "li", "tr",
        "h1", "h2", "h3", "h4", "h5", "h6", "br", "td", "th", "blockquote",
    }

    def __init__(self, page_url: str):
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.in_title = False
        self.skip_depth = 0
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.links: set[str] = set()
        self.pdf_links: list[tuple[str, str]] = []
        self._current_link_href: str | None = None
        self._current_link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return

        if tag == "title":
            self.in_title = True

        if tag in self.BLOCK_TAGS:
            self.text_parts.append("\n")

        if tag == "a":
            attr_dict = dict(attrs)
            href = (attr_dict.get("href") or "").strip()
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                abs_url = urllib.parse.urljoin(self.page_url, href)
                abs_url = abs_url.split("#", 1)[0].replace(" ", "%20")
                parsed = urllib.parse.urlparse(abs_url)
                if parsed.scheme in ("http", "https") and parsed.netloc.lower() in ALLOWED_HOSTS:
                    lower_path = parsed.path.lower()
                    if lower_path.endswith(".pdf"):
                        self._current_link_href = abs_url
                        self._current_link_text = []
                    elif not any(lower_path.endswith(ext) for ext in SKIP_EXTENSIONS):
                        self.links.add(abs_url)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return

        if tag == "title":
            self.in_title = False

        if tag == "a" and self._current_link_href:
            label = re.sub(r"\s+", " ", "".join(self._current_link_text)).strip()
            if label:
                self.pdf_links.append((label, self._current_link_href))
            self._current_link_href = None
            self._current_link_text = []

        if tag in self.BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self._current_link_href is not None:
            self._current_link_text.append(data)
        self.text_parts.append(data)


def clean_text(raw: str) -> str:
    lines = []
    seen_recent = set()
    for line in raw.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if len(line) < 3:
            continue
        # Avoid repeating identical short menu items back-to-back
        if len(line) < 60 and line in seen_recent:
            continue
        if len(line) < 60:
            seen_recent.add(line)
        lines.append(line)
    return "\n".join(lines)


def categorize_page(url: str, title: str, text: str) -> str:
    combined = f"{url} {title}".lower()
    if any(k in combined for k in ("admission", "prospectus", "apply", "entrance", "eligibility")):
        return "Admissions"
    if any(k in combined for k in ("fee", "scholarship", "fellowship", "financial")):
        return "Fees & Scholarships"
    if any(k in combined for k in ("course", "program", "syllabus", "curriculum", "academic")):
        return "Academics & Courses"
    if any(k in combined for k in ("school", "department", "faculty", "centre", "center")):
        return "Schools & Departments"
    if any(k in combined for k in ("exam", "result", "controller", "convocation")):
        return "Examinations"
    if any(k in combined for k in ("placement", "career", "recruit", "alumni")):
        return "Placements & Career"
    if any(k in combined for k in ("hostel", "campus", "facility", "hospital", "library", "sport")):
        return "Hostel & Facilities"
    if any(k in combined for k in ("research", "publication", "patent", "phd", "innovation")):
        return "Research"
    if any(k in combined for k in ("notice", "circular", "news", "event", "tender", "vacancy")):
        return "Notices & Events"
    if any(k in combined for k in ("vc", "chancellor", "registrar", "administration", "governance", "iqac", "naac", "nirf")):
        return "Administration & Rankings"
    if any(k in combined for k in ("contact", "about", "history", "vision", "mission", "reach")):
        return "About & Contact"

    # Fallback check on body text
    snippet = text[:800].lower()
    if "admission" in snippet:
        return "Admissions"
    if "department" in snippet or "school of" in snippet:
        return "Schools & Departments"
    return "General Information"


def chunk_text(text: str, max_chars: int = 1400) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines():
        if current_len + len(line) + 1 > max_chars and current:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += len(line) + 1
    if current:
        chunks.append("\n".join(current))
    return chunks


def fetch_page(url: str, timeout: int = 15) -> tuple[str, str, str, set[str], list[tuple[str, str]]] | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" not in ctype and "application/xhtml" not in ctype:
                return None
            raw_bytes = resp.read(2_000_000)
            charset = resp.headers.get_content_charset() or "utf-8"
            html = raw_bytes.decode(charset, errors="replace")
            final_url = resp.geturl().split("#", 1)[0]
    except Exception:
        return None

    parser = PageParser(final_url)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return None

    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip() or "Jamia Hamdard"
    text = clean_text("".join(parser.text_parts))
    return final_url, title, text, parser.links, parser.pdf_links


def crawl(max_pages: int = 350, workers: int = 10) -> list[dict[str, str]]:
    visited: set[str] = set()
    queue: deque[str] = deque([BASE_URL])
    queued: set[str] = {BASE_URL}
    records: list[dict[str, str]] = []
    row_id = 1

    start = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while queue and len(visited) < max_pages:
            batch: list[str] = []
            while queue and len(batch) < workers and len(visited) + len(batch) < max_pages:
                url = queue.popleft()
                if url not in visited:
                    visited.add(url)
                    batch.append(url)

            if not batch:
                break

            futures = {pool.submit(fetch_page, u): u for u in batch}
            for fut in as_completed(futures):
                res = fut.result()
                if not res:
                    continue
                final_url, title, text, links, pdfs = res
                visited.add(final_url)

                for link in links:
                    if link not in visited and link not in queued and len(queued) < max_pages * 3:
                        queued.add(link)
                        queue.append(link)

                if len(text) < 80:
                    continue

                category = categorize_page(final_url, title, text)
                pdf_summary = " | ".join(f"{lbl}: {purl}" for lbl, purl in pdfs[:12])
                for idx, chunk in enumerate(chunk_text(text, max_chars=1400), start=1):
                    records.append({
                        "id": str(row_id),
                        "category": category,
                        "title": title,
                        "url": final_url,
                        "chunk_index": str(idx),
                        "content": chunk,
                        "pdf_links": pdf_summary if idx == 1 else "",
                    })
                    row_id += 1

            print(f"\rCrawled {len(visited)} pages | Extracted {len(records)} knowledge chunks...", end="", flush=True)

    elapsed = time.time() - start
    print(f"\nDone in {elapsed:.1f}s: {len(visited)} pages visited, {len(records)} chunks extracted.")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape jamiahamdard.ac.in into CSV")
    parser.add_argument("--max-pages", type=int, default=350, help="Maximum HTML pages to crawl")
    parser.add_argument("--workers", type=int, default=10, help="Concurrent fetch workers")
    from app.config import CONFIG
    parser.add_argument("--output", default=str(CONFIG.csv_path), help="Output CSV path")
    args = parser.parse_args()

    records = crawl(max_pages=args.max_pages, workers=args.workers)
    out_path = Path(args.output)
    fieldnames = ["id", "category", "title", "url", "chunk_index", "content", "pdf_links"]
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
    print(f"Saved {len(records)} rows to {out_path.resolve()}")


if __name__ == "__main__":
    main()
