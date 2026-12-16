"""Routing tests: the questions they said they will ask, plus the follow-ups.

Each case checks the intent the router picks and, where it matters, the number
in the headline, so a change in the engine cannot quietly change an answer.

Run:  python3 tests/test_questions.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402
import qa  # noqa: E402


class Routing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = m.connect()

    def ask(self, question, session=None, last=None):
        return qa.route(self.con, question, session or qa.Session(), last)

    def test_their_three_example_questions(self):
        cases = [
            ("How much did Zomato pay us in October, and does it match our sales?", "payout",
             "24,20,192.77"),
            ("Which vendors haven't we paid, and how much do we owe them?", "payables",
             "42,11,215.50"),
            ("Which outlet did best last month?", "sales_rank", "24,01,319.00"),
        ]
        for question, intent, figure in cases:
            answer = self.ask(question)
            self.assertEqual(answer.intent, intent, question)
            self.assertIn(figure, answer.text, question)

    def test_their_two_bonus_questions(self):
        answer = self.ask("Compare Zomato payouts to sales for each outlet in October. "
                          "Which gap is biggest?")
        self.assertEqual(answer.intent, "payout_vs_sales")
        self.assertIn("Koramangala", answer.text)

        answer = self.ask("Which vendors are overdue, and what happens to cash if we pay "
                          "them all this week?")
        self.assertEqual(answer.intent, "overdue_cash")
        self.assertIn("18,60,082.70", answer.text)

    def test_follow_ups_change_one_thing(self):
        session = qa.Session()
        first = self.ask("How much did Zomato pay us in October?", session)
        second = self.ask("and for Swiggy?", session, first)
        self.assertEqual(second.intent, "payout")
        self.assertIn("Swiggy", second.text)
        third = self.ask("what about November?", session, second)
        self.assertEqual(third.intent, "payout")
        self.assertIn("Nov-2026", third.text)

    def test_follow_up_keeps_the_question(self):
        session = qa.Session()
        first = self.ask("Which outlet did best last month?", session)
        second = self.ask("and for Indiranagar?", session, first)
        self.assertEqual(second.intent, "sales_total")
        self.assertIn("Indiranagar", second.text)

    def test_follow_up_narrows_a_payout_to_one_outlet(self):
        """The live failure of 16 Dec: "and for Indiranagar?" after a Zomato payout
        question came back as the chain-wide answer, same headline, same nine-row
        table. The follow-up has to narrow, or say it cannot; repeating the
        unnarrowed number under a narrower question is the one thing that would
        make every other answer here untrustworthy."""
        session = qa.Session()
        first = self.ask("How much did Zomato pay us in October, and does it match our sales?",
                         session)
        self.assertIn("24,20,192.77", first.text)
        second = self.ask("and for Indiranagar?", session, first)
        self.assertNotEqual(second.text, first.text, "the follow-up repeated the answer")
        self.assertIn("Indiranagar", second.text)
        # the outlet's own share, and no chain-wide settlement table underneath it
        self.assertIn("3,53,972.64", second.text)
        self.assertNotIn("40 settlements", second.text)
        # and it still reconciles to the number just shown, so the two add up
        self.assertIn("14.6% of the chain", second.text)

    def test_follow_up_on_a_chain_wide_metric_says_it_cannot_narrow(self):
        """Same defect, other metric: a filter the previous answer cannot apply must
        be refused out loud, not silently dropped."""
        session = qa.Session()
        first = self.ask("How much cash never reached the bank?", session)
        second = self.ask("and for Indiranagar?", session, first)
        self.assertNotEqual(second.text, first.text, "the follow-up repeated the answer")
        self.assertIn("Indiranagar", second.text)

    def test_working_traces_to_sql(self):
        session = qa.Session()
        first = self.ask("How much did Zomato pay us in October?", session)
        second = self.ask("show working", session, first)
        self.assertEqual(second.intent, "working")
        self.assertIn("SELECT", second.text)

    def test_refuses_rather_than_guessing(self):
        for question in ("what will our sales be next quarter",
                         "who is our best employee",
                         "what is the weather in Bengaluru"):
            answer = self.ask(question)
            self.assertEqual(answer.intent, "refused", question)

    def test_other_phrasings(self):
        cases = {
            "how much cash is in the bank": "bank",
            "what is messy in this data": "quality",
            "catering receivable": "catering",
            "petty cash in October": "petty",
            "cash and upi mismatch at Whitefield": "variance",
            "sales by channel in October": "sales_channel",
            "how much do we owe Malnad Oil Mills": "vendor_detail",
            "which month was best": "month_compare",
            "sales per seat": "per_seat",
            "how much did we pay vendors in October": "vendor_payments",
            "which vendors haven't we paid": "payables",
            "how much did we pay Malnad in October": "vendor_detail",
            "central kitchen sales in October": "no_sales_here",
            "catering outstanding": "catering",
        }
        for question, intent in cases.items():
            self.assertEqual(self.ask(question).intent, intent, question)


if __name__ == "__main__":
    unittest.main(verbosity=2)
