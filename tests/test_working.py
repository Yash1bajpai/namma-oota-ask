"""Every number an answer shows must come from a query the answer carries.

For each metric: run the SQL it returns (and any extra queries), then check that the
first figure in the headline appears in what those queries return. If someone edits a
metric and forgets to update the query, or writes a headline by hand, this fails.

Run:  python3 tests/test_working.py
"""
from __future__ import annotations

import re
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402

MONEY = re.compile(r"-?\d[\d,]*\.\d{2}")


def first_figure(text):
    hit = MONEY.search(text or "")
    return hit.group(0).replace(",", "") if hit else None


class WorkingSQL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = m.connect()

    def values(self, res):
        """Every cell the answer's own queries return, formatted the way answers print."""
        seen = set()
        for row in res.rows:
            for cell in row:
                seen.add(str(cell))
        queries = [(res.sql, res.params)] + [(sql, res.params) for sql in res.extra_sql]
        for sql, params in queries:
            try:
                rows = self.con.execute(sql, params).fetchall()
            except sqlite3.ProgrammingError:
                rows = self.con.execute(sql).fetchall()
            for row in rows:
                for cell in row:
                    if isinstance(cell, (int, float)):
                        seen.add(m.inr(float(cell)))
                        seen.add(str(cell))
                    elif cell is not None:
                        seen.add(str(cell))
        return seen

    def check(self, res, label):
        self.assertTrue(res.sql.strip().lower().startswith(("select", "with")),
                        f"{label}: query is not a runnable statement")
        figure = first_figure(res.headline)
        if figure is None:
            return
        self.assertIn(m.inr(float(figure)), self.values(res),
                      f"{label}: headline figure {figure} is not in what the query returns")

    def test_every_metric(self):
        cases = [
            ("sales_summary", m.sales_summary(self.con, "Oct-2026")),
            ("sales_summary_outlet", m.sales_summary(self.con, "Oct-2026", "Indiranagar")),
            ("sales_by_outlet", m.sales_by_outlet(self.con, "Oct-2026")),
            ("sales_by_outlet_worst", m.sales_by_outlet(self.con, "Oct-2026", order="asc")),
            ("sales_by_channel", m.sales_by_channel(self.con, "Oct-2026")),
            ("sales_by_month", m.sales_by_month(self.con)),
            ("sales_per_seat", m.sales_per_seat(self.con, "Nov-2026")),
            ("tender_split", m.tender_split(self.con, "Oct-2026")),
            ("payouts_summary", m.payouts_summary(self.con, "Zomato", "Oct-2026")),
            ("payout_vs_sales", m.payout_vs_sales_by_outlet(self.con, "Zomato", "Oct-2026")),
            ("aggregator_outstanding", m.aggregator_outstanding(self.con)),
            ("payables", m.payables(self.con)),
            ("overdue_vendors", m.overdue_vendors(self.con)),
            ("overdue_cash", m.overdue_cash_impact(self.con)),
            ("vendor_detail", m.vendor_detail(self.con, "V004")),
            ("catering_receivable", m.catering_receivable(self.con)),
            ("bank_summary", m.bank_summary(self.con)),
            ("cash_upi_variance", m.cash_upi_variance(self.con)),
            ("petty_cash", m.petty_cash(self.con, "Oct-2026")),
            ("vendor_payments", m.vendor_payments(self.con)),
            ("vendor_payments_month", m.vendor_payments(self.con, "Oct-2026")),
            ("purchases_by_location", m.purchases_by_location(self.con)),
            ("cash_reconciliation", m.cash_reconciliation(self.con)),
            ("settlement_shortfalls", m.settlement_shortfalls(self.con)),
            ("data_quality", m.data_quality(self.con)),
        ]
        for label, res in cases:
            with self.subTest(metric=label):
                self.check(res, label)

    def test_extra_queries_run(self):
        for label, res in [("cash_upi_variance", m.cash_upi_variance(self.con, "Whitefield")),
                           ("petty_cash", m.petty_cash(self.con, "Oct-2026")),
                           ("bank_summary", m.bank_summary(self.con)),
                           ("overdue_cash", m.overdue_cash_impact(self.con)),
                           ("vendor_payments", m.vendor_payments(self.con, "Oct-2026"))]:
            for sql in res.extra_sql:
                with self.subTest(metric=label):
                    try:
                        self.con.execute(sql, res.params).fetchall()
                    except sqlite3.ProgrammingError:
                        self.con.execute(sql).fetchall()


class ShowWorking(unittest.TestCase):
    """The printed working has to carry every query the answer used, not just the first."""

    @classmethod
    def setUpClass(cls):
        import qa
        cls.qa = qa
        cls.con = m.connect()

    def test_every_query_is_printed(self):
        cases = [
            ("what is the bank balance", m.bank_summary(self.con)),
            ("how much did we pay vendors in October", m.vendor_payments(self.con, "Oct-2026")),
            ("petty cash in October", m.petty_cash(self.con, "Oct-2026")),
            ("cash variance at Whitefield", m.cash_upi_variance(self.con, "Whitefield")),
            ("which vendors are overdue and what happens to cash if we pay them all this week",
             m.overdue_cash_impact(self.con)),
        ]
        for question, res in cases:
            if not res.extra_sql:
                continue
            answer = self.qa.Answer(res.headline, res.columns, res.rows, res, "x", {})
            text = self.qa.answer_working(self.qa.Session(), answer).text
            with self.subTest(question=question):
                self.assertIn(res.sql.strip()[:60], text)
                for sql in res.extra_sql:
                    self.assertIn(sql.strip()[:60], text,
                                  f"{question}: a query behind this answer is not printed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
