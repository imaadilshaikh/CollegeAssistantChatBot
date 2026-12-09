<div align="center">

# Jamia Hamdard AI Enquiry Chatbot

**An intelligent, multilingual university enquiry assistant powered by Hybrid RAG (Vector Embeddings + TF-IDF), Google Gemini, and SQLite long-term memory.**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Google Gemini](https://img.shields.io/badge/Gemini-2.5%20Flash-4285F4?style=for-the-badge&logo=googlegemini&logoColor=white)](https://ai.google.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-Memory%20%26%20Vectors-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Render Ready](https://img.shields.io/badge/Render-Deploy%20Ready-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://render.com/)

*Built by **Aadil Shaikh** · Student Project Prototype (Not an official Jamia Hamdard service)*

</div>

---

## Overview

The **Jamia Hamdard AI Enquiry Chatbot** helps prospective students, applicants, and parents get instant, grounded answers about Jamia Hamdard (New Delhi) — including admissions, course-wise fee structures, eligibility criteria, scholarships, hostels, placements, datesheets, and DSpace Previous Year Question Papers (`PYQPs`).

Unlike generic chatbots, every answer is retrieved from a verified knowledge base (**2,764 chunks across 607 pages**) built from official Jamia Hamdard portals (`jamiahamdard.ac.in`, `ums.jamiahamdard.ac.in`, `repository.jamiahamdard.ac.in`, and `library.jamiahamdard.ac.in`) and strictly cited.

---

## Key Features

- **Hybrid RAG Retrieval Engine (`chatbot.py`, `embeddings_store.py`)**
  - Combines **768-dimensional Gemini Vector Embeddings (`gemini-embedding-001`)** with **pure-Python TF-IDF**, domain synonym expansion, fee-table boosting, and boilerplate deduplication.
  - **Context-Aware Query Rewriting:** Automatically expands short follow-up queries (e.g., *"btech fees"*, *"what about bba?"*) using recent conversation context.
  - **Strict Language Matching:** Automatically detects and replies in the exact language/script of the user's latest question (**English**, **casual Hinglish**, **Hindi Devanagari**, or **Urdu**).
- **Zero-Framework Production Server (`server.py`)**
  - Built on Python's `ThreadingHTTPServer` with rate limiting, security headers, health checks (`/api/health`), and hot-reloadable knowledge base updates.
- **Persistent Chat Memory (`memory_store.py`)**
  - Stores multi-turn sessions, messages, rolling conversation summaries, and `👍 / 👎` feedback in SQLite (`memory/chats.db`).
- **Modern Branded Web UI (`static/`)**
  - 0–100% animated preloader, Light/Dark themes, Saved Chats sidebar, Course Eligibility checker, Knowledge Base browser, and Office Enquiry submission modal.
- **Protected Admin Dashboard**
  - Authenticated dashboard (`ADMIN_USERNAME` / `ADMIN_PASSWORD`) for viewing chat analytics, feedback, student enquiries, triggering DSpace PYQP sync, and uploading new PDFs with instant hot-reload.

---

## Architecture

```mermaid
flowchart LR
    U["User (Web UI / Mobile)"] --> S["server.py (HTTP + REST API)"]
    S --> M["memory_store.py (SQLite chats.db)"]
    S --> B["chatbot.py (Hybrid RAG Engine)"]
    B --> V["embeddings_store.py (768-d Vectors)"]
    B --> CSV["jamia_hamdard_data.csv (2,764 Chunks)"]
    B --> G["Google Gemini 2.5 Flash API"]
    B --> D["DSpace PYQP Live Search"]
```

---

## Project Structure

| Path | Description |
|---|---|
| `server.py` | Root entrypoint wiring `CONFIG`, services, `AppState`, and the HTTP server |
| `app/config.py` | Centralized environment configuration, paths, rate limits, and model settings |
| `app/state.py` | Thread-safe runtime state (`AppState`: hot-reload bot, expiring admin tokens, rate limits, sync status) |
| `app/services/rag_service.py` | Hybrid RAG engine (query rewriting, vector + TF-IDF scoring, language detection, Gemini generation) |
| `app/services/embedding_service.py` | Builds and queries 768-d Gemini vector embeddings in `memory/embeddings.db` |
| `app/services/memory_service.py` | SQLite persistence for sessions, messages, summaries, and user feedback |
| `app/api/router.py` | Scalable HTTP route dispatcher with error boundaries and `CleanHTTPServer` |
| `app/api/http_utils.py` | Shared JSON parsing, security headers, client IP extraction, and static asset serving |
| `app/api/routes/` | Modular route handlers (`chat_routes.py`, `admin_routes.py`) |
| `data/jamia_hamdard_data.csv` | Structured knowledge base (2,764 chunks from HTML pages, PDFs, and DSpace PYQPs) |
| `static/` | Organized frontend (`index.html`, `admin.html`, `css/styles.css`, `js/state.js`, `js/api.js`, `js/app.js`, `assets/`) |
| `scripts/` | Data-ingestion utilities (`scrape_website.py`, `extract_pdfs.py`, `sync_repository_pyqps.py`) |
| `test_chatbot.py` | Automated config, router, and retrieval verification suite |
| `render.yaml` / `Procfile` | Render.com deployment blueprint and process configuration |

---

## Quick Start (Local Development)

### 1. Clone & Set Up Virtual Environment
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your credentials:
```env
GEMINI_API_KEY=your_gemini_api_key_here
ADMIN_USERNAME=your_admin_username
ADMIN_PASSWORD=your_admin_password
```
> Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

### 3. Run the Server
```powershell
.venv\Scripts\python.exe server.py --port 8000
```
- **Chatbot UI:** `http://127.0.0.1:8000`
- **Health Check:** `http://127.0.0.1:8000/api/health`

### 4. Run Tests
```powershell
.venv\Scripts\python.exe test_chatbot.py
```

---

## Deploying to Render

This repository includes [render.yaml](render.yaml) and [Procfile](Procfile) for one-click deployment on **Render**:

1. Push your repository to GitHub.
2. Open the **Render Dashboard** → **New +** → **Blueprint** (or **Web Service**) and select your repository.
3. Render automatically configures:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python server.py --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/api/health`
4. Add the required Environment Variables in Render:
   - `GEMINI_API_KEY`
   - `ADMIN_USERNAME`
   - `ADMIN_PASSWORD`

---

## Data Refresh Utilities

```powershell
# Re-crawl Jamia Hamdard web pages
.venv\Scripts\python.exe scripts\scrape_website.py

# Extract official Prospectus, Fee, and Datesheet PDFs
.venv\Scripts\python.exe scripts\extract_pdfs.py

# Sync Previous Year Question Papers from DSpace Repository
.venv\Scripts\python.exe -m scripts.sync_repository_pyqps

# Rebuild local Gemini vector embeddings
.venv\Scripts\python.exe -m app.services.embedding_service
```

---

## 🛡️ License

**MIT License**

📄 This project is licensed under the MIT License.  
✅ You are free to:
- **Use**
- **Modify**
- **Share** *(with attribution)*

---

## 👨‍💻 Author

**Aadil Shaikh**

<div align="center">

**Made with 💙 by Aadil Shaikh**

*Disclaimer: This project is an independent student prototype built for educational and demonstration purposes and is not officially affiliated with Jamia Hamdard.*

</div>
