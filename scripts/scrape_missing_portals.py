"""
scripts/scrape_missing_portals.py - Crawl HIMSR (himsr.co.in) and CDOE Online
(jamiahamdardonline.ac.in) HTML pages + key MBBS/Fee PDFs and append unique chunks
to data/jamia_hamdard_data.csv.
"""

from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import io
import re
import ssl
import urllib.parse
import urllib.request

from pypdf import PdfReader

from app.config import CONFIG
from app.utils import chunk_text
from scripts.scrape_website import PageParser, SKIP_EXTENSIONS

SSL_CTX = ssl.create_default_context()
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def _fetch_bytes(url: str, timeout: int = 20) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        return ctype, resp.read()


def _chunk_text(text: str, max_chars: int = 1400) -> list[str]:
    clean_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    clean_lines = [ln for ln in clean_lines if ln]
    text = "\n".join(clean_lines)
    if len(text) <= max_chars:
        return [text] if len(text) >= 60 else []
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.splitlines():
        if cur_len + len(line) + 1 > max_chars and cur:
            joined = "\n".join(cur).strip()
            if len(joined) >= 60:
                chunks.append(joined)
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += len(line) + 1
    if cur:
        joined = "\n".join(cur).strip()
        if len(joined) >= 60:
            chunks.append(joined)
    return chunks


def _infer_category(url: str, title: str, text: str) -> str:
    blob = f"{url} {title} {text[:400]}".lower()
    if "fee" in blob or "scholarship" in blob:
        return "Fees & Scholarships"
    if "admission" in blob or "neet" in blob or "mcc" in blob or "prospectus" in blob:
        return "Admissions"
    if "hospital" in blob or "hahc" in blob or "hostel" in blob:
        return "Hostel & Facilities"
    if "mbbs" in blob or "himsr" in blob or "md/" in blob or "ms/" in blob or "medical" in blob:
        return "Medical & HIMSR (MBBS/MD/MS)"
    if "contact" in blob or "about" in blob:
        return "About & Contact"
    return "Academics & Courses"


def _fetch_sitemap_urls(sitemap_urls: list[str], limit: int = 120) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for sm in sitemap_urls:
        try:
            _, raw = _fetch_bytes(sm, timeout=15)
            xml = raw.decode("utf-8", errors="ignore")
            for loc in re.findall(r"<loc>([^<]+)</loc>", xml):
                u = loc.strip().split("#")[0].rstrip("/")
                if u and u not in seen:
                    seen.add(u)
                    found.append(u)
                    if len(found) >= limit:
                        return found
        except Exception:
            continue
    return found


def crawl_domain(
    start_url: str,
    allowed_hosts: set[str],
    max_pages: int = 120,
    max_pdfs: int = 20,
    seed_urls: list[str] | None = None,
) -> list[dict]:
    queue = deque(seed_urls or [start_url])
    visited: set[str] = set()
    pdf_candidates: list[tuple[str, str]] = []
    seen_pdfs: set[str] = set()
    records: list[dict] = []

    urls_to_fetch: list[str] = []
    while queue and len(urls_to_fetch) < max_pages:
        url = queue.popleft().split("#")[0].rstrip("/")
        if not url or url in visited:
            continue
        parsed = urllib.parse.urlparse(url)
        if parsed.netloc.lower() not in allowed_hosts:
            continue
        if any(parsed.path.lower().endswith(ext) for ext in SKIP_EXTENSIONS + (".pdf",)):
            continue
        visited.add(url)
        urls_to_fetch.append(url)

    def _process_page(url: str):
        parsed = urllib.parse.urlparse(url)
        ctype, raw = _fetch_bytes(url, timeout=15)
        if "html" not in ctype and "text" not in ctype:
            return None
        html = raw.decode("utf-8", errors="ignore")
        parser = PageParser(url)
        parser.feed(html)
        title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip() or parsed.netloc
        body = re.sub(r"[ \t]+", " ", "\n".join(parser.text_parts)).strip()
        raw_pdfs = re.findall(r"https?://[A-Za-z0-9_./%:-]+?\.pdf", html, re.I)
        combined_pdfs = list(parser.pdf_links)
        known_urls = {u for _, u in combined_pdfs}
        for rp in raw_pdfs:
            if rp not in known_urls:
                known_urls.add(rp)
                name = urllib.parse.unquote(rp.rsplit("/", 1)[-1]).replace(".pdf", "").replace("-", " ")
                combined_pdfs.append((name, rp))
        return url, title, body, combined_pdfs, parser.links

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_process_page, u) for u in urls_to_fetch]
        for fut in as_completed(futs):
            try:
                res = fut.result()
            except Exception:
                continue
            if not res:
                continue
            url, title, body, pdf_links, links = res
            pdf_str = " | ".join(f"{t}: {u}" for t, u in pdf_links[:8])
            for p_title, p_url in pdf_links:
                p_low = f"{p_title} {p_url}".lower()
                if p_url not in seen_pdfs and any(k in p_low for k in ("mbbs", "fee", "prospectus", "admission", "seat", "neet", "md", "ms", "hostel", "brochure")):
                    seen_pdfs.add(p_url)
                    pdf_candidates.append((p_title, p_url))
            cat = _infer_category(url, title, body)
            for idx, ch in enumerate(chunk_text(body, min_chars=60), start=1):
                records.append({
                    "category": cat,
                    "title": title[:160],
                    "url": url,
                    "chunk_index": str(idx),
                    "content": ch,
                    "pdf_links": pdf_str,
                })

    # Extract high-value PDFs (MBBS fee structure, seat matrix, admission guidelines)
    for p_title, p_url in pdf_candidates[:max_pdfs]:
        try:
            ctype, raw = _fetch_bytes(p_url, timeout=25)
            if "pdf" not in ctype and not p_url.lower().endswith(".pdf"):
                continue
            reader = PdfReader(io.BytesIO(raw))
            pages_txt = []
            for p_idx, page in enumerate(reader.pages[:40], start=1):
                txt = re.sub(r"[ \t]+", " ", (page.extract_text() or "").strip())
                if txt:
                    pages_txt.append(f"[Page {p_idx}]\n{txt}")
            full_pdf = "\n".join(pages_txt)
            if len(full_pdf) < 60:
                continue
            cat = _infer_category(p_url, p_title, full_pdf)
            for idx, ch in enumerate(chunk_text(full_pdf, min_chars=60), start=1):
                records.append({
                    "category": cat,
                    "title": f"PDF: {p_title[:140]}",
                    "url": p_url,
                    "chunk_index": str(idx),
                    "content": ch,
                    "pdf_links": "",
                })
        except Exception:
            continue

    return records


def main() -> None:
    print("Fetching HIMSR sitemap URLs...")
    himsr_sitemaps = [
        "https://www.himsr.co.in/admission_ug-sitemap.xml",
        "https://www.himsr.co.in/admission_pg-sitemap.xml",
        "https://www.himsr.co.in/page-sitemap.xml",
        "https://www.himsr.co.in/courseslist-sitemap.xml",
        "https://www.himsr.co.in/department-sitemap.xml",
        "https://www.himsr.co.in/download-sitemap.xml",
    ]
    himsr_seeds = [
        "https://www.himsr.co.in/admission-exam",
        "https://www.himsr.co.in/mbbs-admission",
    ] + _fetch_sitemap_urls(himsr_sitemaps, limit=150)
    print(f"  -> Found {len(himsr_seeds)} HIMSR URLs from sitemaps. Crawling...")
    himsr_rows = crawl_domain(
        "https://www.himsr.co.in/",
        {"www.himsr.co.in", "himsr.co.in"},
        max_pages=130,
        max_pdfs=20,
        seed_urls=himsr_seeds or ["https://www.himsr.co.in/"],
    )
    print(f"  -> Extracted {len(himsr_rows)} chunks from HIMSR")

    print("Crawling CDOE Online (jamiahamdardonline.ac.in)...")
    cdoe_seeds = _fetch_sitemap_urls(["https://www.jamiahamdardonline.ac.in/sitemap.xml", "https://www.jamiahamdardonline.ac.in/page-sitemap.xml"], limit=40)
    cdoe_rows = crawl_domain(
        "https://www.jamiahamdardonline.ac.in/",
        {"www.jamiahamdardonline.ac.in", "jamiahamdardonline.ac.in"},
        max_pages=40,
        max_pdfs=8,
        seed_urls=cdoe_seeds or ["https://www.jamiahamdardonline.ac.in/"],
    )
    print(f"  -> Extracted {len(cdoe_rows)} chunks from jamiahamdardonline.ac.in")

    new_rows = himsr_rows + cdoe_rows
    if not new_rows:
        print("No new chunks fetched.")
        return

    csv_path = CONFIG.csv_path
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        existing = list(csv.DictReader(handle))

    # Replace any prior rows from these newly crawled hosts cleanly
    target_hosts = {"www.himsr.co.in", "himsr.co.in", "www.jamiahamdardonline.ac.in", "jamiahamdardonline.ac.in"}
    kept = [r for r in existing if urllib.parse.urlparse(r["url"]).netloc.lower() not in target_hosts]
    next_id = max((int(r["id"]) for r in kept if r["id"].isdigit()), default=len(kept)) + 1

    final_new = []
    for r in new_rows:
        r["id"] = str(next_id)
        next_id += 1
        final_new.append(r)

    merged = kept + final_new
    fieldnames = ["id", "category", "title", "url", "chunk_index", "content", "pdf_links"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(merged)

    print(f"Updated {csv_path}: {len(kept)} existing + {len(final_new)} new = {len(merged)} total chunks.")


if __name__ == "__main__":
    main()
