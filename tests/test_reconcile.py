"""The answer key test.

The client's own Summary tab is the referee. Every number below is recomputed
from the raw tabs and compared with what their Summary tab says, to the rupee.
If one of these fails, the bot is wrong, not the sheet.

Run:  python3 tests/test_reconcile.py
"""
from __future__ import annotations

import csv
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402

TOL = 0.01


def answer_key():
    """Read the Summary tab as supplied (data/summary_answer_key.csv)."""
    with open(ROOT / "data" / "summary_answer_key.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    key = {"outlet": {}, "channel": {}, "purchases": {}, "balances": {}}
    section = None
    for row in rows:
        if not row or not row[0].strip():
            continue
        head = row[0].strip()
        if head.startswith("Net sales by outlet"):
            section = "outlet"; continue
        if head.startswith("Net sales by channel"):
            section = "channel"; continue
        if head.startswith("Purchases by location"):
            section = "purchases"; continue
        if head.startswith("Open balances"):
            section = "balances"; continue
        if section == "outlet" and head != "Outlet":
            key["outlet"][head] = [float(x) for x in row[1:5] if str(x).strip()]
        elif section == "channel" and head != "Channel":
            key["channel"][head] = [float(x) for x in row[1:5] if str(x).strip()]
        elif section == "purchases" and head != "Bill to":
            key["purchases"][head] = [float(x) for x in row[1:5] if str(x).strip()]
        elif section == "balances" and head != "Item":
            key["balances"][head] = float(row[1])
    return key


KEY = answer_key()


class AnswerKey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = m.connect()

    # ---- net sales by outlet and month
    def test_net_sales_by_outlet(self):
        for outlet, expected in KEY["outlet"].items():
            if outlet == "Total":
                continue
            got = m.q(self.con, """SELECT month, SUM(net_sales) AS v FROM daily_sales
                                   WHERE outlet = ? GROUP BY month ORDER BY MIN(date)""",
                      (outlet,))
            values = [g["v"] for g in got] + [sum(g["v"] for g in got)]
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(values[i], exp, delta=TOL,
                                       msg=f"{outlet} month index {i}: {values[i]} != {exp}")

    def test_net_sales_total_by_month(self):
        got = m.q(self.con, "SELECT month, SUM(net_sales) AS v FROM daily_sales GROUP BY month ORDER BY MIN(date)")
        values = [g["v"] for g in got] + [sum(g["v"] for g in got)]
        for i, exp in enumerate(KEY["outlet"]["Total"]):
            self.assertAlmostEqual(values[i], exp, delta=TOL, msg=f"total month {i}")

    # ---- net sales by channel
    def test_net_sales_by_channel(self):
        for channel, expected in KEY["channel"].items():
            if channel == "Total":
                continue
            got = m.q(self.con, """SELECT month, SUM(net_sales) AS v FROM daily_sales
                                   WHERE channel = ? GROUP BY month ORDER BY MIN(date)""",
                      (channel,))
            values = [g["v"] for g in got] + [sum(g["v"] for g in got)]
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(values[i], exp, delta=TOL,
                                       msg=f"{channel} month index {i}: {values[i]} != {exp}")

    # ---- purchases by location
    def test_purchases_by_location(self):
        for where, expected in KEY["purchases"].items():
            if where == "Total":
                continue
            row = m.q(self.con, """SELECT COUNT(*) AS n, SUM(invoice_total) AS total,
                                          SUM(amount_paid) AS paid, SUM(balance_due) AS due
                                   FROM purchase_invoices WHERE bill_to = ?""", (where,))[0]
            got = [row["n"], row["total"], row["paid"], row["due"]]
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(got[i], exp, delta=TOL,
                                       msg=f"{where} col {i}: {got[i]} != {exp}")

    def test_purchases_total(self):
        row = m.q(self.con, """SELECT COUNT(*) AS n, SUM(invoice_total) AS total,
                                      SUM(amount_paid) AS paid, SUM(balance_due) AS due
                               FROM purchase_invoices""")[0]
        for i, exp in enumerate(KEY["purchases"]["Total"]):
            self.assertAlmostEqual([row["n"], row["total"], row["paid"], row["due"]][i], exp,
                                   delta=TOL, msg=f"purchases total col {i}")

    # ---- the five open balances
    def test_vendor_payables_outstanding(self):
        got = m.q(self.con, "SELECT SUM(balance_due) AS v FROM purchase_invoices")[0]["v"]
        self.assertAlmostEqual(got, KEY["balances"]["Vendor payables outstanding"], delta=TOL)
        tab = m.q(self.con, "SELECT SUM(outstanding) AS v FROM vendor_payables")[0]["v"]
        self.assertAlmostEqual(tab, KEY["balances"]["Vendor payables outstanding"], delta=TOL,
                               msg="the payables tab disagrees with the invoices")

    def test_catering_receivable(self):
        r = m.catering_receivable(self.con)
        got = float(r.rows[-1][1].replace(",", ""))
        self.assertAlmostEqual(got, KEY["balances"]["Catering receivable"], delta=TOL)

    def test_aggregator_not_received(self):
        r = m.aggregator_outstanding(self.con)
        got = float(r.rows[-1][3].replace(",", ""))
        self.assertAlmostEqual(got, KEY["balances"]["Aggregator payouts not yet received"], delta=TOL)

    def test_aggregator_short_receipts(self):
        got = sum(x["amount"] for x in m.aggregator_short_receipts(self.con))
        self.assertAlmostEqual(got, KEY["balances"]["Aggregator short receipts"], delta=TOL)

    def test_bank_closing_balance(self):
        got = m.q(self.con, "SELECT balance FROM bank_statement ORDER BY row_no DESC LIMIT 1")[0]["balance"]
        self.assertAlmostEqual(got, KEY["balances"]["Bank closing balance"], delta=TOL)

    # ---- cross-sheet: aggregator order value against our own POS
    def test_aggregator_order_value_matches_pos(self):
        """The aggregator sheets cover 1 Sep to 29 Nov (their last settlement week).
        Inside that window their net order value must equal our POS net sales."""
        last = m.q(self.con, "SELECT MAX(period_to) AS d FROM payouts")[0]["d"]
        for agg in ("Swiggy", "Zomato"):
            theirs = m.q(self.con, "SELECT SUM(net_order_value) AS v FROM payouts "
                                   "WHERE aggregator = ?", (agg,))[0]["v"]
            ours = m.q(self.con, "SELECT SUM(net_sales) AS v FROM daily_sales "
                                 "WHERE channel = ? AND date <= ?", (agg, last))[0]["v"]
            self.assertAlmostEqual(theirs, ours, delta=TOL,
                                   msg=f"{agg}: their order value {theirs} vs our POS {ours}")

    # ---- cash out: vendor payments in the bank vs bills marked paid
    def test_vendor_payments_match_bills(self):
        bank = m.q(self.con, "SELECT SUM(withdrawal) AS v FROM bank_statement "
                             "WHERE category = 'vendor_payment'")[0]["v"]
        bills = m.q(self.con, "SELECT SUM(amount_paid) AS v FROM purchase_invoices")[0]["v"]
        self.assertAlmostEqual(bank, bills, delta=TOL,
                               msg=f"bank vendor payments {bank} vs bills marked paid {bills}")

    # ---- the statement itself has to add up
    def test_bank_statement_runs(self):
        """Every line's balance equals the previous balance plus its own movement."""
        rows = m.q(self.con, "SELECT row_no, withdrawal, deposit, balance FROM bank_statement ORDER BY row_no")
        for prev, cur in zip(rows, rows[1:]):
            self.assertAlmostEqual(prev["balance"] + cur["deposit"] - cur["withdrawal"],
                                   cur["balance"], delta=0.02,
                                   msg=f"balance break at row {cur['row_no']}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
