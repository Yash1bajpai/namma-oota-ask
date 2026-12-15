"""Ask one question from the shell, for testing.

    python3 src/cli.py "which outlet did best last month"
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics as m  # noqa: E402
import qa  # noqa: E402


def show(answer: qa.Answer):
    print(answer.text)
    if answer.columns and answer.rows:
        widths = [len(str(c)) for c in answer.columns]
        for row in answer.rows:
            for i, cell in enumerate(row):
                if i < len(widths):
                    widths[i] = max(widths[i], len(str(cell)))
        for row in [answer.columns] + answer.rows:
            print("  ".join(str(c).ljust(widths[i]) if i == 0 else str(c).rjust(widths[i])
                            for i, c in enumerate(row)))
    for note in list(getattr(answer.result, "notes", []) or []):
        print(f"\n  note: {note}")
    if answer.result:
        print(f"\n  rows returned: {len(answer.result.rows)}")


def main():
    con = m.connect()
    session = qa.Session()
    last = None
    args = sys.argv[1:]
    if args:
        answer = qa.route(con, " ".join(args), session, None)
        return show(answer)
    print("ask about the books; empty line quits")
    while True:
        try:
            question = input("> ")
        except EOFError:
            break
        if not question.strip():
            break
        answer = qa.route(con, question, session, last)
        last = answer
        show(answer)
        print()


if __name__ == "__main__":
    main()
