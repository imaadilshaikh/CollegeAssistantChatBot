"""Run: python test_chatbot.py - tests JamiaHamdardBot retrieval over jamia_hamdard_data.csv."""
from chatbot import JamiaHamdardBot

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
