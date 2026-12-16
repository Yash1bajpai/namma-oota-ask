"""The adversarial corpus, as a gate rather than a report.

tests/corpus.py holds the cases and what each should do. This runs them as a test, so a
routing change that breaks one of them fails the suite instead of turning up in a
recording.

Run:  python3 tests/test_corpus.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

import corpus  # noqa: E402


class Corpus(unittest.TestCase):
    def test_every_case_does_what_it_should(self):
        rows, passed = corpus.run()
        failures = [f"{label}\n      asked: {question}\n      got:   {intent} - {answer}"
                    for ok, label, question, intent, answer in rows if not ok]
        self.assertEqual(failures, [],
                         f"{len(rows) - passed} of {len(rows)} corpus cases fail:\n  "
                         + "\n  ".join(failures))


if __name__ == "__main__":
    unittest.main(verbosity=2)
