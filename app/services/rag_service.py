"""
chatbot.py - Jamia Hamdard AI Enquiry Engine (CSV Knowledge Base + Gemini API RAG)

1. Loads structured data scraped from https://www.jamiahamdard.ac.in/ (jamia_hamdard_data.csv)
2. Retrieves the most relevant official pages/chunks using pure-Python TF-IDF + synonyms + fuzzy matching
3. Sends the retrieved Jamia Hamdard context + user question to Google Gemini API
   (via REST, zero external dependencies) to generate an accurate, grounded answer with citations.
"""

import csv
import difflib
import json
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from app.config import CONFIG, load_env_var
from app.services.embedding_service import VectorIndex, embed_query

DEFAULT_CSV_PATH = CONFIG.csv_path
DEFAULT_GEMINI_MODEL = CONFIG.gemini_model
SSL_CTX = ssl.create_default_context()

STOP_WORDS = frozenset({
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "as", "at", "be", "because", "been", "before", "being", "below",
    "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing",
    "down", "during", "each", "few", "for", "from", "further", "get", "got", "had",
    "has", "have", "having", "he", "her", "here", "hers", "herself", "him",
    "himself", "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself",
    "just", "me", "more", "most", "my", "myself", "need", "no", "nor", "not", "now",
    "of", "off", "on", "once", "only", "or", "other", "our", "ours", "ourselves",
    "out", "over", "own", "please", "s", "same", "she", "should", "so", "some",
    "such", "t", "tell", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those", "through",
    "to", "too", "under", "until", "up", "very", "want", "was", "we", "were",
    "what", "when", "where", "which", "while", "who", "whom", "why", "will",
    "with", "would", "you", "your", "yours", "yourself", "yourselves",
    "jamia", "hamdard", "university", "college",
})

SYNONYMS = {
    "money": "fee",
    "cost": "fee",
    "fees": "fee",
    "tuition": "fee",
    "pay": "fee",
    "join": "admission",
    "enroll": "admission",
    "apply": "admission",
    "admissions": "admission",
    "courses": "programme",
    "course": "programme",
    "program": "programme",
    "programs": "programme",
    "programmes": "programme",
    "degree": "programme",
    "degrees": "programme",
    "btech": "engineering",
    "mbbs": "medical",
    "bpharm": "pharmacy",
    "mpharm": "pharmacy",
    "dorm": "hostel",
    "room": "hostel",
    "accommodation": "hostel",
    "job": "placement",
    "jobs": "placement",
    "placements": "placement",
    "salary": "placement",
    "recruiter": "placement",
    "aid": "scholarship",
    "scholarships": "scholarship",
    "fellowship": "scholarship",
    "exam": "examination",
    "exams": "examination",
    "examinations": "examination",
    "result": "examination",
    "results": "examination",
    "address": "contact",
    "location": "contact",
    "phone": "contact",
    "email": "contact",
    "syllabus": "semester",
    "curriculum": "semester",
    "subjects": "semester",
    "pyq": "question",
    "pyqp": "question",
    "pyqps": "question",
    "paper": "question",
    "papers": "question",
    "obstetrics": "obst",
    "gynaecology": "gynae",
    "gynecology": "gynae",
    "paediatrics": "pediatrics",
    "orthopaedics": "orthopedics",
    "anaesthesiology": "anesthesiology",
    "radiology": "radio",
}


def load_env_key() -> str:
    """Read GEMINI_API_KEY from centralized app configuration."""
    return load_env_var("GEMINI_API_KEY")


def preprocess(text: str) -> str:
    text = str(text).lower()
    text = re.sub(r"\bb\.?\s*tech\b", "btech", text)
    text = re.sub(r"\bm\.?\s*tech\b", "mtech", text)
    text = re.sub(r"\bb\.?\s*pharm\b", "bpharm", text)
    text = re.sub(r"\bm\.?\s*pharm\b", "mpharm", text)
    text = re.sub(r"\bb\.?\s*com\b", "bcom", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def tokenize(text: str, vocab: set[str] | None = None) -> list[str]:
    cleaned = preprocess(text)
    if not cleaned:
        return []
    tokens: list[str] = []
    for raw in cleaned.split():
        if raw in STOP_WORDS or len(raw) <= 1:
            continue
        word = SYNONYMS.get(raw, raw)
        if vocab is not None and word not in vocab and len(word) >= 4:
            close = difflib.get_close_matches(word, vocab, n=1, cutoff=0.82)
            if close:
                word = close[0]
        tokens.append(word)
        if word != raw and raw not in STOP_WORDS:
            tokens.append(raw)
    bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    return tokens + bigrams


def load_knowledge_base(path: str | Path = DEFAULT_CSV_PATH) -> list[dict[str, str]]:
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"Jamia Hamdard dataset not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Knowledge base CSV is empty")
        rows: list[dict[str, str]] = []
        for row in reader:
            content = (row.get("content") or "").strip()
            title = (row.get("title") or "").strip()
            url = (row.get("url") or "").strip()
            category = (row.get("category") or "General Information").strip()
            pdf_links = (row.get("pdf_links") or "").strip()
            if content:
                rows.append({
                    "id": (row.get("id") or str(len(rows) + 1)).strip(),
                    "category": category,
                    "title": title or "Jamia Hamdard",
                    "url": url or "https://www.jamiahamdard.ac.in/",
                    "content": content,
                    "pdf_links": pdf_links,
                })
    return rows


class JamiaHamdardBot:
    """RAG Chatbot backed by jamia_hamdard_data.csv and Google Gemini API."""

    def __init__(
        self,
        csv_path: str | Path = DEFAULT_CSV_PATH,
        model: str = DEFAULT_GEMINI_MODEL,
    ):
        self.csv_path = Path(csv_path)
        self.model = model
        self.records = load_knowledge_base(self.csv_path)
        if not self.records:
            raise ValueError("No valid records found in jamia_hamdard_data.csv")

        self.categories = sorted({r["category"] for r in self.records})
        self.unique_pages = len({r["url"] for r in self.records})

        self.vocab: set[str] = set()
        doc_tokens: list[list[str]] = []
        for r in self.records:
            # Weight title & category higher by repeating them
            doc_text = f"{r['title']} {r['title']} {r['category']} {r['content']}"
            toks = tokenize(doc_text)
            doc_tokens.append(toks)
            for t in toks:
                if "_" not in t:
                    self.vocab.add(t)

        n_docs = len(doc_tokens)
        df: Counter[str] = Counter()
        for toks in doc_tokens:
            df.update(set(toks))

        self.idf: dict[str, float] = {
            term: math.log((1 + n_docs) / (1 + count)) + 1.0
            for term, count in df.items()
        }
        self.doc_vectors = [self._vectorize(toks) for toks in doc_tokens]

        self._by_category: dict[str, list[dict[str, str]]] = defaultdict(list)
        for r in self.records:
            self._by_category[r["category"]].append(r)

        self.vector_index = VectorIndex()
        self._cache: dict[str, tuple[float, dict]] = {}
        self._cache_ttl = 600.0  # 10 minutes

    def _vectorize(self, tokens: list[str]) -> dict[str, float]:
        if not tokens:
            return {}
        tf = Counter(tokens)
        vec = {
            term: (1.0 + math.log(count)) * self.idf[term]
            for term, count in tf.items()
            if term in self.idf
        }
        norm = math.sqrt(sum(v * v for v in vec.values()))
        if norm == 0.0:
            return {}
        return {term: val / norm for term, val in vec.items()}

    @staticmethod
    def _cosine(v1: dict[str, float], v2: dict[str, float]) -> float:
        if not v1 or not v2:
            return 0.0
        if len(v1) > len(v2):
            v1, v2 = v2, v1
        return sum(val * v2.get(term, 0.0) for term, val in v1.items())

    def retrieve(self, query: str, top_k: int = 10, api_key: str | None = None) -> list[tuple[float, dict[str, str]]]:
        tokens = tokenize(query, vocab=self.vocab)
        q_vec = self._vectorize(tokens) if tokens else {}

        vec_scores: dict[str, float] = {}
        key = (api_key or "").strip() or load_env_key()
        if key and self.vector_index.vectors:
            q_emb = embed_query(query, key)
            if q_emb is not None:
                vec_scores = self.vector_index.search(q_emb)

        if not q_vec and not vec_scores:
            return []

        unigram_terms = {t for t in tokens if "_" not in t}
        q_low = query.lower()
        scored: list[tuple[float, dict[str, str]]] = []
        for idx, doc_vec in enumerate(self.doc_vectors):
            rec = self.records[idx]
            tfidf_score = self._cosine(q_vec, doc_vec) if q_vec else 0.0
            if vec_scores and rec["id"] in vec_scores:
                sem_score = max(0.0, vec_scores[rec["id"]])
                base_score = 0.65 * sem_score + 0.35 * tfidf_score
                min_gate = 0.22
            else:
                base_score = tfidf_score
                min_gate = 0.03

            is_pyq_match = (
                rec["category"] == "Previous Year Question Papers"
                and any(k in q_low for k in ("question paper", "previous year", "pyq", "paper"))
            )
            if base_score > min_gate or (is_pyq_match and tfidf_score > 0.0):
                content_lower = rec["content"].lower()
                body_hits = sum(1 for t in unigram_terms if t in content_lower)
                boost = min(0.25, body_hits * 0.06)
                if "syllabus" in q_low or "curriculum" in q_low or "subjects" in q_low:
                    if "semester" in content_lower and ("credit" in content_lower or "core" in content_lower or "101" in content_lower):
                        boost += 0.22
                if "question paper" in q_low or "previous year" in q_low or "pyq" in q_low or "paper" in q_low:
                    if rec["category"] == "Previous Year Question Papers":
                        boost += 0.55
                if "datesheet" in q_low or "date sheet" in q_low or "exam schedule" in q_low or "timetable" in q_low:
                    title_low = rec["title"].lower()
                    pdf_low = rec.get("pdf_links", "").lower()
                    if "bye" in title_low and "law" in title_low:
                        boost -= 0.25
                    elif "datesheet" in title_low or "date sheet" in title_low or "datesheet" in pdf_low or "examination.htm" in rec["url"].lower():
                        boost += 0.45
                    elif "schedule" in title_low or "exam" in title_low:
                        boost += 0.20
                if any(k in q_low for k in ("mbbs", "himsr", "medical", "neet")):
                    if "himsr.co.in" in rec["url"].lower():
                        boost += 0.35
                        if any(k in content_lower for k in ("mbbs", "150", "14,00", "1400000", "mcc", "neet", "md", "ms", "admission")):
                            boost += 0.15
                if any(k in q_low for k in ("fee", "fees", "cost", "money", "tuition", "seat", "seats", "intake", "course", "courses", "details")):
                    title_low = rec["title"].lower()
                    has_fee_nums = bool(re.search(r"(?:₹|\b)\d[\d,]{3,7}\b", content_lower)) or "lakhs" in content_lower
                    if ("fee" in title_low or "prospectus" in title_low) and has_fee_nums:
                        boost += 0.38
                    elif ("tenders careers distance ed" in content_lower or "employee login" in content_lower or "hahc hospital" in content_lower) and not has_fee_nums:
                        boost -= 0.25
                    if ("cme" in title_low or "workshop" in title_low or "conducted a" in content_lower) and not has_fee_nums:
                        boost -= 0.18
                    if "/gid000" in content_lower:
                        boost -= 0.45
                    if any(k in q_low for k in ("odl", "cdoe", "distance", "online")) and "cdoe" in title_low:
                        boost += 0.55
                        if "total fee" in content_lower or "list of odl/online" in content_lower:
                            boost += 0.35
                    is_pg_med_query = bool(re.search(
                        r"\b(md|ms|pg|neet[\s-]?pg|obst|gyna|pediat|paediat|ortho|radio|ent|anesthes|anaesthes|ophthalm|microbiolog|pharmacolog|patholog|biochem|anatom|community\s+medicine|stipend|himsr)\b",
                        q_low,
                    ))
                    if is_pg_med_query:
                        if "pg fee" in title_low or "pg-fee-details" in rec["url"].lower():
                            boost += 0.55
                        if "sanctioned intake" in title_low or ("sanctioned intake" in content_lower and ("md " in content_lower or "ms " in content_lower)):
                            boost += 0.48
                    if not any(k in q_low for k in ("nri", "foreign", "saarc", "usd", "dollar", "international")):
                        if "$ " in rec["content"] and "inr" not in content_lower:
                            boost -= 0.08
                scored.append((base_score + boost, rec))

        scored.sort(key=lambda x: x[0], reverse=True)
        selected: list[tuple[float, dict[str, str]]] = []
        url_counts: Counter[str] = Counter()
        seen_snippets: set[str] = set()
        for score, rec in scored:
            max_per_url = 4 if rec["url"].lower().endswith(".pdf") else 2
            if url_counts[rec["url"]] >= max_per_url:
                continue
            snippet_sig = re.sub(r"\s+", " ", rec["content"][:120]).strip().lower()
            if snippet_sig in seen_snippets:
                continue
            seen_snippets.add(snippet_sig)
            selected.append((score, rec))
            url_counts[rec["url"]] += 1
            if len(selected) >= top_k:
                break
        return selected

    def _search_repository_pyqps(self, query: str) -> str:
        """Live-query Jamia Hamdard DSpace Repository for matching Previous Year Question Papers."""
        q_low = query.lower()
        if not any(k in q_low for k in ("question paper", "previous year", "pyq", "paper")):
            return ""

        # Detect semester number (1st/2nd/... -> 1..8) and strip noisy words for clean DSpace search
        sem_match = re.search(r"\b([1-8])(?:st|nd|rd|th)?\s*(?:sem|semester)?\b", q_low)
        sem_num = sem_match.group(1) if sem_match else None

        clean_terms = re.sub(
            r"\b(previous|year|question|papers|paper|pyq|pyqp|pyqps|give|me|show|chahiye|ke|ka|ki|for|of|in|at|jamia|hamdard|semester|sem|[1-8](?:st|nd|rd|th))\b",
            " ",
            q_low,
        )
        search_q = re.sub(r"\s+", " ", clean_terms).strip() or "question"
        encoded_q = urllib.request.quote(search_q)

        # Try exact subject tag first when course + semester are both present (e.g., BCA-1)
        candidate_urls = []
        course_token = search_q.split()[0].upper() if search_q != "question" else ""
        if sem_num and course_token in {"BCA", "BBA", "MCA", "MBA", "BCOM", "BTECH", "MTECH", "BPHARM", "MPHARM"}:
            subj_tag = urllib.request.quote(f"{course_token}-{sem_num},equals")
            candidate_urls.append(
                "https://repository.jamiahamdard.ac.in/server/api/discover/search/objects"
                f"?scope=af367af0-6c85-4f68-b772-d539b21b460b&f.subject={subj_tag}&size=25"
            )
        candidate_urls.append(
            "https://repository.jamiahamdard.ac.in/server/api/discover/search/objects"
            f"?scope=af367af0-6c85-4f68-b772-d539b21b460b&query={encoded_q}&size=25"
        )

        try:
            objs = []
            total = 0
            for api_url in candidate_urls:
                req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0 (compatible; JamiaHamdardBot/1.0)"})
                with urllib.request.urlopen(req, timeout=8, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                sr = data.get("_embedded", {}).get("searchResult", {})
                objs = sr.get("_embedded", {}).get("objects", [])
                total = sr.get("page", {}).get("totalElements", 0)
                if objs:
                    break
            if not objs:
                return ""
            browse_url = (
                f"https://repository.jamiahamdard.ac.in/communities/af367af0-6c85-4f68-b772-d539b21b460b/browse/subject?value={course_token}-{sem_num}"
                if (sem_num and course_token)
                else "https://repository.jamiahamdard.ac.in/communities/af367af0-6c85-4f68-b772-d539b21b460b"
            )
            lines = [
                f"[Live Jamia Hamdard PYQP Repository Search for '{search_q}' — {total} total papers found]",
                f"Repository Browse Link: {browse_url}",
            ]
            for obj in objs[:20]:
                it = obj.get("_embedded", {}).get("indexableObject", {})
                if it.get("type") != "item":
                    continue
                meta = it.get("metadata", {})
                title = (meta.get("dc.title") or [{}])[0].get("value", it.get("name", ""))
                date = (meta.get("dc.date.issued") or [{}])[0].get("value", "")
                subjects = ", ".join(s.get("value", "") for s in (meta.get("dc.subject") or [])[:4])
                item_url = f"https://repository.jamiahamdard.ac.in/items/{it.get('id', '')}"
                lines.append(f"- {title} | Subject/Tag: {subjects or 'N/A'} | Year: {date or 'N/A'} | Link: {item_url}")
            return "\n".join(lines)
        except Exception:
            return ""

    def _fetch_live_page(self, url: str) -> str:
        """Fetch fresh full-page text from jamiahamdard.ac.in for richer context."""
        if not url.startswith("https://www.jamiahamdard.ac.in") and not url.startswith("https://jamiahamdard.ac.in"):
            return ""
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; JamiaHamdardBot/1.0)"})
            with urllib.request.urlopen(req, timeout=6, context=SSL_CTX) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" not in ctype:
                    return ""
                html = resp.read(1_000_000).decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
            # Strip scripts/styles and tags
            html = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
            text = re.sub(r"<[^>]+>", "\n", html)
            lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
            clean = "\n".join(ln for ln in lines if len(ln) >= 3)
            return clean[:6000]
        except Exception:
            return ""

    def _call_gemini(
        self,
        question: str,
        contexts: list[tuple[float, dict[str, str]]],
        api_key: str,
        history: list[dict[str, str]] | None = None,
        summary: str = "",
    ) -> str:
        # Live-fetch the top matching official page & live PYQP search if applicable
        live_pyq = self._search_repository_pyqps(question)
        live_extra = ""
        if contexts:
            top_url = contexts[0][1].get("url", "")
            live_text = self._fetch_live_page(top_url)
            if live_text:
                live_extra = f"[Live Official Page: {top_url}]\n{live_text}"

        context_blocks = []
        if live_pyq:
            context_blocks.append(live_pyq)
        if live_extra:
            context_blocks.append(live_extra)

        for i, (score, rec) in enumerate(contexts, start=1):
            block = (
                f"[Source {i}] Title: {rec['title']}\n"
                f"Category: {rec['category']}\n"
                f"URL: {rec['url']}\n"
                f"Content:\n{rec['content']}"
            )
            if rec.get("pdf_links"):
                block += f"\nRelated Official PDFs/Links: {rec['pdf_links']}"
            context_blocks.append(block)

        context_text = "\n\n---\n\n".join(context_blocks) if context_blocks else "No matching pages found in dataset."

        system_prompt = (
            "You are the AI Enquiry Assistant for Jamia Hamdard (New Delhi).\n"
            "Rules:\n"
            "1. Stay STRICTLY on the exact topic, course, and semester the user asked about. NEVER drift into unrelated courses, schools, or extra topics from other context chunks.\n"
            "2. Give a COMPLETE, detailed, and direct answer to the user's question using only the matching facts from the provided Jamia Hamdard website context.\n"
            "3. NEVER tell the user 'please check/visit the Jamia Hamdard website for details' as an excuse to skip answering—extract and present the actual information directly in your answer.\n"
            "4. Structure the answer cleanly with headings or bullet points so it is easy to read.\n"
            "5. If the requested information is NOT present in the provided context (or if the user asks for specific books/PDF downloads, since library.jamiahamdard.ac.in is a Koha catalog gated by browser verification rather than direct book PDFs), DO NOT give vague filler or mention unrelated courses. Directly and clearly state in 1-2 sentences that this specific data is not available.\n"
            "6. Note on CDOE (ODL/Online) fees: In the CDOE Prospectus fee table, the 'Total Fee with Registration' column (e.g., ₹16,500 for BCA) represents the per-semester fee (including registration) rather than the full 3-year degree total.\n"
            "7. Fee Currency & Category Rule: In Jamia Hamdard's Fee_structure.pdf, tables with '$' (like $ 2100 or $ 2500) are in US Dollars (USD) for Foreign/NRI/SAARC students—NEVER present '$' amounts as Indian Rupees (₹/Rs). Always show Indian Students (INR ₹) fees first unless the user specifically asks for NRI/Foreign/SAARC fees, and clearly label the currency (INR ₹ vs USD $).\n"
            "8. Language Matching: Always reply in the EXACT same language and script as the user's latest question, IGNORING the language of earlier conversation history (English -> pure English; Hinglish -> casual everyday Hinglish in Latin script using common English words like 'available', 'required', 'details', NOT heavy formal Hindi; Hindi Devanagari -> Hindi; Urdu -> Urdu).\n"
            "9. At the very end of your response, add a single short closing note in that same language:\n"
            "   - English: 'Note: This information has been fetched from the official Jamia Hamdard website (jamiahamdard.ac.in).'\n"
            "   - Hinglish: 'Note: Yeh information Jamia Hamdard ki official website (jamiahamdard.ac.in) se fetch ki gayi hai.'\n"
            "   - Hindi: 'नोट: यह जानकारी जामिया हमदर्द की आधिकारिक वेबसाइट (jamiahamdard.ac.in) से ली गई है।'"
        )
        if summary and summary.strip():
            system_prompt += f"\n\nConversation Memory Summary so far:\n{summary.strip()}"

        contents = []
        if history:
            for msg in history[-10:]:
                role = "user" if msg.get("role") == "user" else "model"
                text = (msg.get("text") or "").strip()
                if text:
                    contents.append({"role": role, "parts": [{"text": text}]})

        target_lang = self._detect_language(question)
        user_prompt = (
            f"Official Jamia Hamdard Website Context:\n{context_text}\n\n"
            f"Reply Language Required: {target_lang}\n"
            f"User Question: {question}"
        )
        contents.append({"role": "user", "parts": [{"text": user_prompt}]})

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.25,
                "maxOutputTokens": 1400,
            },
        }

        models_to_try = [self.model, "gemini-2.5-flash-lite", self.model]
        last_err: Exception | None = None
        data = None
        for model_name in models_to_try:
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent?key={api_key}"
            )
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as err:
                last_err = err
                if err.code in (429, 500, 502, 503, 504):
                    time.sleep(1.5)
                    continue
                raise

        if data is None:
            if last_err:
                raise last_err
            raise RuntimeError("Gemini request failed")

        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini returned no candidates")
        parts = candidates[0].get("content", {}).get("parts", [])
        answer = "".join(p.get("text", "") for p in parts).strip()
        if not answer:
            raise RuntimeError("Gemini returned an empty response")
        return self._clean_hinglish_terms(answer, question)

    @staticmethod
    def _detect_language(question: str) -> str:
        """Detect the user's question language/script so Gemini matches it strictly."""
        if re.search(r"[\u0600-\u06FF]", question):
            return "Urdu (Arabic/Urdu script)"
        if re.search(r"[\u0900-\u097F]", question):
            return "Hindi (Devanagari script)"
        strong_hinglish = {
            "kya", "hai", "hain", "mein", "aur", "kitni", "kitna", "kaise",
            "kaha", "kahan", "kab", "batao", "bataye", "bataiye", "chahiye",
            "milega", "hota", "hoti", "karna", "nahi", "nhi", "kyu", "kyun",
            "kiska", "kiski", "konsa", "kaunsa", "wala", "wali", "wale",
            "dedo", "puch", "raha", "rahi", "mera", "meri",
        }
        weak_hinglish = {"ki", "ka", "ke", "ko", "kar", "liye", "hum", "aap", "tum"}
        words = set(re.findall(r"[a-z]+", question.lower()))
        if (words & strong_hinglish) or len(words & weak_hinglish) >= 2:
            return "Casual Hinglish (Hindi in Latin/English script with everyday English words)"
        return "English"

    @staticmethod
    def _clean_hinglish_terms(answer: str, question: str) -> str:
        """Replace overly formal Sanskritized Hindi words in Latin-script replies."""
        if re.search(r"[\u0900-\u097F]", question):
            return answer
        replacements = [
            (r"\bupalabdh\b", "available"),
            (r"\buplabdh\b", "available"),
            (r"\bupyog\b", "use"),
            (r"\bdwara\b", "by"),
            (r"\bdvara\b", "by"),
            (r"\bmadhyam\b", "medium"),
            (r"\baavashyak\b", "required"),
            (r"\bavashyak\b", "required"),
            (r"\bantargat\b", "under"),
            (r"\bvistrit\b", "detailed"),
            (r"\bsuvidha\b", "facility"),
            (r"\bsuvidhaen\b", "facilities"),
            (r"\bsuvidhayein\b", "facilities"),
            (r"\bpradan\b", "provide"),
            (r"\bprapt\b", "get"),
            (r"\bsampark\b", "contact"),
            (r"\badhikarik\b", "official"),
            (r"\bpravesh\b", "admission"),
            (r"\bshulk\b", "fee"),
            (r"\bniyam\b", "rules"),
            (r"\bsambandhit\b", "related"),
            (r"\bmahatvapurna\b", "important"),
            (r"\bvibhag\b", "department"),
            (r"\badhyayan\b", "study"),
            (r"\bpunah\b", "again"),
        ]
        out = answer
        for pattern, repl in replacements:
            out = re.sub(pattern, repl, out, flags=re.IGNORECASE)
        return out

    def _rewrite_query(
        self,
        question: str,
        api_key: str,
        history: list[dict[str, str]] | None = None,
        summary: str = "",
    ) -> str:
        """Rewrite follow-up or Hinglish queries into a standalone English search query."""
        if not api_key:
            return question
        needs_rewrite = len(question.split()) <= 7 or bool(history)
        if not needs_rewrite:
            return question

        hist_lines = []
        for m in (history or [])[-4:]:
            who = "User" if m.get("role") == "user" else "Bot"
            txt = " ".join((m.get("text") or "").split())[:180]
            if txt:
                hist_lines.append(f"{who}: {txt}")

        prompt = (
            "Rewrite the user's latest question into a single, clear, standalone English search query "
            "for Jamia Hamdard University. If the latest message is a short follow-up specifying a new course "
            "(e.g., 'btech cse ki de de', 'what about bba'), ALWAYS carry forward the exact topic from the "
            "previous turn (such as datesheet, syllabus, fee structure, or previous year question papers). "
            "Return ONLY the rewritten query.\n\n"
            f"Summary: {summary or 'None'}\n"
            "Recent Chat:\n" + ("\n".join(hist_lines) if hist_lines else "None") + "\n"
            f"Latest Question: {question}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 60},
        }
        for model_name in ("gemini-2.5-flash-lite", self.model):
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent?key={api_key}"
            )
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                rewritten = "".join(p.get("text", "") for p in parts).strip().strip('"')
                if rewritten and len(rewritten) <= 220:
                    return rewritten
            except Exception:
                continue
        return question

    def ask(
        self,
        question: str,
        api_key: str | None = None,
        history: list[dict[str, str]] | None = None,
        summary: str = "",
    ) -> dict:
        clean_q = (question or "").strip()
        if not clean_q:
            return {
                "answer": "Please enter a question about Jamia Hamdard.",
                "category": None,
                "score": 0.0,
                "mode": "empty",
                "sources": [],
            }

        cache_key = preprocess(clean_q)
        if not history and cache_key in self._cache:
            ts, cached_res = self._cache[cache_key]
            if time.time() - ts < self._cache_ttl:
                res_copy = dict(cached_res)
                res_copy["cached"] = True
                return res_copy

        key = (api_key or "").strip() or load_env_key()
        retrieval_query = self._rewrite_query(clean_q, key, history=history, summary=summary) if key else clean_q
        if not key and history and len(clean_q.split()) <= 6:
            prev_users = [m.get("text", "") for m in history if m.get("role") == "user" and m.get("text")]
            if prev_users:
                retrieval_query = f"{prev_users[-1]} {clean_q}"

        retrieved = self.retrieve(retrieval_query, top_k=10, api_key=key)
        top_score = round(float(retrieved[0][0]), 4) if retrieved else 0.0
        top_category = retrieved[0][1]["category"] if retrieved else "General Information"

        sources = []
        seen_urls = set()
        for score, rec in retrieved[:4]:
            if rec["url"] not in seen_urls:
                seen_urls.add(rec["url"])
                sources.append({
                    "title": rec["title"],
                    "url": rec["url"],
                    "category": rec["category"],
                    "score": round(float(score), 3),
                })

        if key:
            try:
                answer = self._call_gemini(clean_q, retrieved, key, history=history, summary=summary)
                result = {
                    "answer": answer,
                    "category": top_category,
                    "score": top_score,
                    "mode": "gemini",
                    "sources": sources,
                }
                if not history and cache_key and not api_key:
                    if len(self._cache) >= 200:
                        self._cache.pop(next(iter(self._cache)))
                    self._cache[cache_key] = (time.time(), dict(result))
                return result
            except urllib.error.HTTPError as err:
                err_body = err.read().decode("utf-8", errors="ignore")
                fallback = self._format_retrieval_fallback(retrieved, notice=f"Gemini API error ({err.code}). Showing direct matches from Jamia Hamdard website data:")
                return {
                    "answer": fallback,
                    "category": top_category,
                    "score": top_score,
                    "mode": "retrieval_fallback",
                    "error": err_body[:200],
                    "sources": sources,
                }
            except Exception as exc:
                fallback = self._format_retrieval_fallback(retrieved, notice=f"Gemini API unavailable ({exc}). Showing direct matches from Jamia Hamdard website data:")
                return {
                    "answer": fallback,
                    "category": top_category,
                    "score": top_score,
                    "mode": "retrieval_fallback",
                    "sources": sources,
                }

        # No Gemini API key set yet
        answer = self._format_retrieval_fallback(
            retrieved,
            notice="Gemini API key is not configured yet (set GEMINI_API_KEY in .env). Meanwhile, here are the most relevant official Jamia Hamdard website excerpts:",
        )
        return {
            "answer": answer,
            "category": top_category,
            "score": top_score,
            "mode": "retrieval_only",
            "sources": sources,
        }

    def check_eligibility(
        self,
        percentage: float,
        stream: str,
        api_key: str | None = None,
    ) -> dict:
        """Check eligible Jamia Hamdard UG courses based on 12th percentage and stream."""
        stream_clean = (stream or "Any").strip()

        # Gather diverse Prospectus chunks covering all major UG programmes
        ug_buckets = [
            "b.tech", "bca", "bba", "b.com", "b.pharm", "b.sc",
            "ll.b", "nursing", "hotel management", "journalism",
        ]
        selected_chunks: list[dict[str, str]] = []
        seen_ids: set[str] = set()

        for kw in ug_buckets:
            best_rec = None
            best_score = -1.0
            for rec in self.records:
                if rec["id"] in seen_ids:
                    continue
                low = rec["content"].lower()
                title_low = rec["title"].lower()
                if kw not in low or "eligibility" not in low:
                    continue
                s = 1.0
                if "prospectus" in title_low:
                    s += 2.0
                if "2026" in title_low:
                    s += 0.5
                if "50%" in low or "45%" in low or "10+2" in low or "senior secondary" in low:
                    s += 0.8
                if "aipmt" in low:
                    s -= 1.0
                if s > best_score:
                    best_score = s
                    best_rec = rec
            if best_rec is not None:
                seen_ids.add(best_rec["id"])
                selected_chunks.append(best_rec)

        key = (api_key or "").strip() or load_env_key()
        if not key:
            return {
                "answer": self._format_retrieval_fallback(
                    [(1.0, r) for r in selected_chunks],
                    notice=f"Eligibility excerpts for {percentage}% in {stream_clean}:",
                ),
                "mode": "retrieval_only",
            }

        context_text = "\n\n---\n\n".join(
            f"[{r['title']}]\n{r['content']}" for r in selected_chunks
        )
        prompt = (
            "You are the Jamia Hamdard Course Eligibility Checker.\n"
            f"A student scored {percentage}% in Class 12 ({stream_clean} stream).\n"
            "Scan ALL the Jamia Hamdard Prospectus sections below and list EVERY undergraduate (UG) "
            "programme the student is eligible for (e.g., B.Tech, BCA, BBA, B.Com, B.Pharm, B.Sc., B.A. LL.B, BHM, Nursing, etc.).\n"
            "Rules:\n"
            f"1. Exclude programmes whose required subjects (e.g. Biology/PCB for B.Pharm/Nursing/MBBS if student is {stream_clean}) or minimum % are NOT met by {percentage}% in {stream_clean}.\n"
            "2. For each eligible programme, list: **Programme Name**, **Minimum % & Subject Requirement**, and **Selection Process** (CUET / JEE / NEET / Merit).\n"
            "3. Respond in clean English bullet points, ending with: 'Note: This information has been fetched from the official Jamia Hamdard website (jamiahamdard.ac.in).'\n\n"
            f"Jamia Hamdard Prospectus Context:\n{context_text}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1400},
        }
        for model_name in (self.model, "gemini-2.5-flash-lite", self.model):
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent?key={key}"
            )
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                answer = "".join(p.get("text", "") for p in parts).strip()
                if answer:
                    return {"answer": answer, "mode": "gemini"}
            except urllib.error.HTTPError as err:
                if err.code in (429, 500, 502, 503, 504):
                    time.sleep(1.5)
                    continue
                break
            except Exception:
                continue

        return {
            "answer": self._format_retrieval_fallback(
                [(1.0, r) for r in selected_chunks],
                notice="Gemini API temporarily busy. Showing direct eligibility excerpts:",
            ),
            "mode": "retrieval_fallback",
        }

    def summarize_conversation(
        self,
        existing_summary: str,
        messages: list[dict],
        api_key: str | None = None,
    ) -> str:
        """Compress older Jamia Hamdard conversation turns into a concise memory summary."""
        cache_key = preprocess(clean_q)
        if not history and cache_key in self._cache:
            ts, cached_res = self._cache[cache_key]
            if time.time() - ts < self._cache_ttl:
                res_copy = dict(cached_res)
                res_copy["cached"] = True
                return res_copy

        key = (api_key or "").strip() or load_env_key()
        if not key or not messages:
            return existing_summary

        lines = []
        for m in messages:
            who = "Student" if m.get("role") == "user" else "Assistant"
            txt = " ".join((m.get("text") or "").split())[:350]
            if txt:
                lines.append(f"{who}: {txt}")

        prompt = (
            "Summarize this Jamia Hamdard enquiry conversation in 2-4 concise sentences, "
            "preserving the student's target programme/course, key facts already given, and open questions.\n\n"
            f"Previous Summary: {existing_summary or 'None'}\n\n"
            "Recent Messages:\n" + "\n".join(lines)
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 200},
        }
        for model_name in (self.model, "gemini-2.5-flash-lite"):
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent?key={key}"
            )
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                summary = "".join(p.get("text", "") for p in parts).strip()
                if summary:
                    return summary
            except Exception:
                continue
        return existing_summary

    @staticmethod
    def _format_retrieval_fallback(retrieved: list[tuple[float, dict[str, str]]], notice: str) -> str:
        if not retrieved:
            return f"{notice}\n\nNo direct match found in the scraped dataset. Please try rephrasing or visit https://www.jamiahamdard.ac.in/."
        lines = [notice, ""]
        for _, rec in retrieved[:3]:
            snippet = rec["content"][:420].strip()
            if len(rec["content"]) > 420:
                snippet += "..."
            lines.append(f"**{rec['title']}** ({rec['category']})\n{snippet}")
            lines.append("")
        return "\n".join(lines).strip()
