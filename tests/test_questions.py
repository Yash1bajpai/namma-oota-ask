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

    def test_every_follow_up_narrows_or_says_it_cannot(self):
        """The class, not the one instance.

        Whatever the previous answer was, a follow-up that names an outlet, a channel
        or a month must come back with that thing in it, or say plainly that this
        figure has no such split. The failure on the live bot was the third option:
        an answer that looked like it had narrowed and had not.
        """
        cases = [
            ("How much did we sell in October?", "and for Indiranagar?", "Indiranagar"),
            ("How much did we sell in October?", "and on Swiggy?", "Swiggy"),
            ("sales by channel in October", "and for Indiranagar?", "Indiranagar"),
            ("Which outlet did best last month?", "and for Indiranagar?", "Indiranagar"),
            ("How much did Zomato pay us in October, and does it match our sales?",
             "and for Indiranagar?", "Indiranagar"),
            ("How much did Zomato pay us in October?", "and on Swiggy?", "Swiggy"),
            ("How much did Zomato pay us in October?", "what about November?", "Nov-2026"),
            ("Compare Zomato payouts to sales for each outlet in October",
             "and for Indiranagar?", "Indiranagar"),
            ("Compare Zomato payouts to sales for each outlet in October", "and on Swiggy?",
             "Swiggy"),
            ("Which vendors haven't we paid, and how much do we owe them?",
             "and for Indiranagar?", "Indiranagar"),
            ("how much did we take in cash vs card", "and for Indiranagar?", "Indiranagar"),
            ("cash and upi mismatch", "and for Indiranagar?", "Indiranagar"),
            ("petty cash in October", "and for Indiranagar?", "Indiranagar"),
            ("purchases in October", "and for Indiranagar?", "Indiranagar"),
            ("which month was best", "and for Indiranagar?", "Indiranagar"),
            ("sales per seat", "what about October?", "Oct-2026"),
            ("how much did we pay vendors in October", "what about November?", "Nov-2026"),
            ("how much cash is in the bank", "what about October?", "Oct-2026"),
            # these have no such split, and must say so rather than repeat themselves
            ("sales per seat", "and for Indiranagar?", "Indiranagar"),
            ("how much did we pay vendors in October", "and for Indiranagar?", "Indiranagar"),
            ("which vendors are overdue", "and for Indiranagar?", "Indiranagar"),
            ("How much cash never reached the bank?", "and for Indiranagar?", "Indiranagar"),
            ("card and upi settlement gaps", "what about November?", "Nov-2026"),
        ]
        for base, follow, token in cases:
            session = qa.Session()
            first = self.ask(base, session)
            second = self.ask(follow, session, first)
            self.assertNotEqual(second.text, first.text,
                                f"{base!r} then {follow!r}: repeated the previous answer")
            self.assertTrue(second.intent == "cannot_narrow"
                            or token.lower() in second.text.lower(),
                            f"{base!r} then {follow!r}: {second.intent} answered "
                            f"{second.text.splitlines()[0][:90]!r}")

    def test_the_brief_example_survives_a_misspelt_aggregator(self):
        """The brief's own example question, typed badly.

        On the live bot on 16 Dec, "how much did zamato pay us in october and does it
        match our sales?" came back as net sales for the whole chain, because the
        misspelt name resolved to nothing and the question fell through to a different
        metric. A reviewer typing that sentence slightly wrong must not get a confident
        answer about something else.
        """
        cases = [
            "How much did Zomato pay us in October, and does it match our sales?",
            "how much did zomato pay us in october and does it match our sales?",
            "how much did zamato pay us in october and does it match our sales?",
            "how much did Zomato pay us in October?",
            "how much did zamato pay us in october",
            "how much did zomatoo pay us in october",
        ]
        for question in cases:
            answer = self.ask(question)
            self.assertEqual(answer.intent, "payout", question)
            self.assertIn("24,20,192.77", answer.text, question)

    def test_a_payer_it_does_not_know_is_refused_not_reinterpreted(self):
        """When the name is not close enough to resolve, say so. Answering a different
        question with a plausible number is the failure this guards."""
        answer = self.ask("how much did amazon pay us in october")
        self.assertEqual(answer.intent, "refused")
        self.assertIn("Swiggy", answer.text)
        self.assertIn("Zomato", answer.text)

    def test_a_misspelt_outlet_still_narrows(self):
        answer = self.ask("how much did we sell at indiranagr in october")
        self.assertEqual(answer.intent, "sales_total")
        self.assertIn("Indiranagar", answer.text)

    def test_a_two_part_question_says_which_part_it_answered(self):
        """The other half of the same class: when one sentence asks two things, the
        router answers one. It must say which, instead of dropping the other silently."""
        answer = self.ask("what is the bank balance and how much did Zomato pay us in October")
        self.assertEqual(answer.intent, "bank", "the first question asked is the one answered")
        self.assertIn("also asks about the aggregator payout", answer.text)
        # the brief's own questions are single questions and must stay clean
        for question in ("How much did Zomato pay us in October, and does it match our sales?",
                         "Which vendors haven't we paid, and how much do we owe them?"):
            self.assertNotIn("also asks about", self.ask(question).text, question)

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
            # the bills carry a bill date and a due date, never a payment date, so a
            # payment cannot be tied to a month: this used to assert the all-months
            # balance and so locked the wrong answer in.
            "how much did we pay Malnad in October": "refused",
            "central kitchen sales in October": "no_sales_here",
            "catering outstanding": "catering",
        }
        for question, intent in cases.items():
            self.assertEqual(self.ask(question).intent, intent, question)


if __name__ == "__main__":
    unittest.main(verbosity=2)
