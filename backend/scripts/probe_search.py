"""Prints what retrieval returns for a set of questions. Used to tune MIN_SCORE and KEYWORD_WEIGHT.

Run from backend/ after seeding:  python scripts/probe_search.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import rag  # noqa: E402

QUESTIONS = [
    # should find the right section
    "How many casual leaves am I entitled to in a year?",
    "What is the reimbursement limit for travel?",
    "Can I carry forward my remaining leaves to next year?",
    "hotel limit per night in Mumbai",
    "How often must I change my password?",
    "what is the gift limit from vendors",
    "when is salary credited",
    "laptop not charging what should I do",
    "parking pass cost",
    "maternity leave duration",
    # should find nothing
    "What is the weather in Paris?",
    "Who won the cricket world cup?",
    "Write me a python script",
    "What is the capital of France?",
    "Tell me a joke",
    "stock option vesting schedule",
]

for q in QUESTIONS:
    hits = rag.search(q)
    print(f"\n{q}")
    for h in hits or [{"document": "(nothing)", "section": "", "score": ""}]:
        print(f"   {h['score']}  {h['document']} / {h['section']}")
