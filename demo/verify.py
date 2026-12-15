"""Check the recording against the engine: every figure on screen came from the app.

Run after record.py. For each question it re-runs the engine and asserts that the
headline and every table cell in the answer appear in what the page rendered.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402
import qa  # noqa: E402

captured = json.loads((ROOT / "demo" / "frames" / "answers.json").read_text())
con = m.connect()
failures = 0
session = qa.Session()          # one chat, exactly as the recording ran
last = None
for item in captured:
    answer = qa.route(con, item["question"], session, last)
    last = answer
    on_screen = " ".join(item["dom_text"].split())
    headline = " ".join(answer.text.splitlines()[0].split())
    missing = []
    if headline not in on_screen:
        missing.append("headline")
    for row in answer.rows:
        for cell in row:
            if str(cell) and str(cell) not in on_screen:
                missing.append(str(cell))
    if answer.intent == "working":
        missing = [] if "SELECT" in on_screen else ["query"]
    status = "ok" if not missing else f"MISMATCH {missing[:5]}"
    if missing:
        failures += 1
    print(f"{item['question'][:58]:60} {answer.intent:14} {status}")
print("mismatches:", failures)
sys.exit(1 if failures else 0)
