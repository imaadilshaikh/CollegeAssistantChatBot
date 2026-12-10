"""
extract_pdfs.py - Extract text from official Jamia Hamdard PDFs (Prospectus, Fees,
Scholarships, Hostel, Admissions) and append them to jamia_hamdard_data.csv.
"""

import csv
import io
import re
import ssl
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pypdf import PdfReader

from app.config import CONFIG
from app.utils import chunk_text

CSV_PATH = CONFIG.csv_path
SSL_CTX = ssl.create_default_context()
USER_AGENT = "Mozilla/5.0 (compatible; JamiaHamdardBot/1.0)"

KEY_TERMS = (
    "prospectus", "fee", "hostel", "scholar", "admis",
    "facilit", "refund", "placement", "eligibility", "campus",
    "syllab", "curricul", "bylaws", "scheme", "ordinance",
    "datesheet", "date_sheet", "schedule", "exam",
)


def categorize_pdf(url: str) -> str:
    u = url.lower()
    if "prospectus" in u or "admis" in u:
        return "Admissions & Prospectus"
    if "fee" in u or "refund" in u:
        return "Fees & Scholarships"
    if "scholar" in u:
        return "Fees & Scholarships"
    if "hostel" in u or "campus" in u or "facilit" in u:
        return "Hostel & Facilities"
    if "placement" in u:
        return "Placements & Career"
    if "datesheet" in u or "date_sheet" in u or "exam" in u or "schedule" in u:
        return "Examinations"
    return "Official Documents"


def pdf_title_from_url(url: str) -> str:
    name = url.rsplit("/", 1)[-1].replace(".pdf", "")
    name = urllib.request.unquote(name)
    name = re.sub(r"[_\-]+", " ", name).strip()
    return f"PDF: {name}"


def chunk_text(text: str, max_chars: int = 1400) -> list[str]:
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


def fetch_and_extract_pdf(url: str) -> tuple[str, list[str]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as resp:
            raw = resp.read(25_000_000)
        reader = PdfReader(io.BytesIO(raw))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages[:180], start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                txt = re.sub(r"[ \t]+", " ", txt)
                pages_text.append(f"[Page {idx}]\n{txt}")
        full_text = "\n".join(pages_text)
        return url, chunk_text(full_text, max_chars=1400) if len(full_text) > 80 else []
    except Exception:
        return url, []


def main() -> None:
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        existing_rows = list(csv.DictReader(f))

    existing_urls = {r["url"] for r in existing_rows}
    pdf_urls: set[str] = set()
    for r in existing_rows:
        for u in re.findall(r"https?://[^\s|]+\.pdf", r.get("pdf_links", ""), re.I):
            if any(k in u.lower() for k in KEY_TERMS) and u not in existing_urls:
                pdf_urls.add(u)

    # Prioritize prospectus & fee PDFs first
    sorted_pdfs = sorted(
        pdf_urls,
        key=lambda u: (
            0 if "prospectus" in u.lower() else 1,
            0 if "syllab" in u.lower() or "fee" in u.lower() else 1,
            u,
        ),
    )[:80]

    print(f"Extracting {len(sorted_pdfs)} key Jamia Hamdard PDFs...")
    next_id = max((int(r["id"]) for r in existing_rows if r["id"].isdigit()), default=len(existing_rows)) + 1
    new_rows: list[dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch_and_extract_pdf, u): u for u in sorted_pdfs}
        for fut in as_completed(futures):
            url, chunks = fut.result()
            if not chunks:
                continue
            title = pdf_title_from_url(url)
            cat = categorize_pdf(url)
            print(f"  + {title[:60]} -> {len(chunks)} chunks")
            for idx, ch in enumerate(chunks, start=1):
                new_rows.append({
                    "id": str(next_id),
                    "category": cat,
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

    print(f"Added {len(new_rows)} PDF chunks. Total rows in {CSV_PATH.name}: {len(all_rows)}")


if __name__ == "__main__":
    main()
