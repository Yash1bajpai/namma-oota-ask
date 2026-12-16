"""The Telegram adapter must be able to deliver what the engine produces.

Telegram rejects any message over 4096 characters, and it rejects a message with an
unclosed tag. Both are easy to hit: the vendor list alone is over 4000 characters.

Run:  python3 tests/test_telegram.py
"""
from __future__ import annotations

import html
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402
import qa  # noqa: E402
import telegram_bot as tb  # noqa: E402

QUESTIONS = [
    "How much did Zomato pay us in October, and does it match our sales?",
    "Which vendors haven't we paid, and how much do we owe them?",
    "Which outlet did best last month?",
    "and for Indiranagar?",
    "How much cash never reached the bank?",
    "show working",
]


class TelegramDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = m.connect()
        cls.answers = []
        session, last = qa.Session(), None
        for question in QUESTIONS:
            last = qa.route(cls.con, question, session, last)
            cls.answers.append((question, last, tb.render(last)))

    def test_every_part_fits(self):
        for question, _, text in self.answers:
            for part in tb.split_message(text):
                self.assertLessEqual(len(part), 4096, question)

    def test_tags_are_balanced_in_every_part(self):
        for question, _, text in self.answers:
            for part in tb.split_message(text):
                self.assertEqual(part.count("<pre>"), part.count("</pre>"), question)
                self.assertEqual(part.count("<b>"), part.count("</b>"), question)
                self.assertEqual(part.count("<i>"), part.count("</i>"), question)

    def test_nothing_printed_is_lost_in_the_split(self):
        """Whatever the message shows must survive the split, in order."""
        for question, answer, text in self.answers:
            joined = "\n".join(tb.split_message(text))
            for row in answer.rows[:tb.CARD_MAX]:
                for cell in row:
                    if str(cell):
                        self.assertIn(html.escape(str(cell)), joined,
                                      f"{question}: lost {cell}")

    def test_the_vendor_list_fits_one_message_and_names_the_rest(self):
        """The list is bounded so it reads on a phone, and it says what is left."""
        _, answer, text = self.answers[1]
        self.assertLessEqual(len(text), 4096)
        self.assertEqual(len(tb.split_message(text)), 1)
        self.assertIn(f"and {len(answer.rows) - tb.CARD_MAX} more", text)
        self.assertIn("top 41", text)
        self.assertGreater(len(answer.rows), tb.CARD_MAX)

    def test_a_wide_table_becomes_cards_not_a_monospace_block(self):
        _, _, text = self.answers[1]
        self.assertNotIn("<pre>", text)
        self.assertIn("1. ", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
