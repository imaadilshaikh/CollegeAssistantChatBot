"""Run: python test_chatbot.py - tests JamiaHamdardBot retrieval, config, and API router."""
from app.api.router import ROUTE_TABLE
from app.config import CONFIG
from app.services.rag_service import JamiaHamdardBot

assert CONFIG.csv_path.is_file(), f"Missing dataset at {CONFIG.csv_path}"
assert ("GET", "/api/health") in ROUTE_TABLE
assert ("POST", "/api/chat") in ROUTE_TABLE
assert ("POST", "/api/admin/login") in ROUTE_TABLE

bot = JamiaHamdardBot()
print(f"Loaded {len(bot.records)} chunks across {bot.unique_pages} Jamia Hamdard pages.")
print(f"Categories: {', '.join(bot.categories)}\n")

queries = [
    "How can I apply for admission in Jamia Hamdard?",
    "What pharmacy or B.Pharm courses are offered?",
    "Tell me about Jamia Hamdard hostel facilities",
    "What is the fee structure and scholarship information?",
    "How do I contact Jamia Hamdard or find the campus address?",
    "Tell me about placements and career cell",
]

passed = 0
for q in queries:
    hits = bot.retrieve(q, top_k=3)
    ok = len(hits) > 0 and hits[0][0] > 0.1
    passed += ok
    top_title = hits[0][1]["title"] if hits else "None"
    top_score = hits[0][0] if hits else 0.0
    print(f"{'PASS' if ok else 'FAIL'} | {q!r:55} | score={top_score:.2f} | top={top_title[:45]}")

print(f"\n{passed}/{len(queries)} retrieval checks passed")
if passed != len(queries):
    raise SystemExit(1)
