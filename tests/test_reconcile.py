"""The answer key test.

The client's own Summary tab is the referee. Every check below asks the bot's own
metric functions - not a private query - so a bug in the code under test cannot pass
by being repeated in the test.

Two checks use raw SQL on purpose: the bank statement's running balance and the
cross-sheet aggregator tie-out. Those are properties of the data, not numbers the bot
says, so they are checked directly.

Run:  python3 tests/test_reconcile.py
"""
from __future__ import annotations

import csv
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import metrics as m  # noqa: E402

TOL = 0.01
MONEY = re.compile(r"-?\d[\d,]*\.\d{2}")
MONTHS = ["Sep-2026", "Oct-2026", "Nov-2026"]


def money(text):
    return [float(x.replace(",", "")) for x in MONEY.findall(text or "")]


def row_value(result, label, column=1):
    for row in result.rows:
        if str(row[0]).strip().lower() == label.lower():
            return float(str(row[column]).replace(",", ""))
    raise AssertionError(f"no row {label!r} in {result.headline}")


def cell(result, index, row_index=0):
    return float(str(result.rows[row_index][index]).replace(",", ""))


def answer_key():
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

    def test_net_sales_by_outlet(self):
        for outlet, expected in KEY["outlet"].items():
            if outlet == "Total":
                continue
            values = [row_value(m.sales_summary(self.con, month, outlet), "Net sales")
                      for month in MONTHS]
            values.append(sum(values))
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(values[i], exp, delta=TOL, msg=f"{outlet} idx {i}")

    def test_net_sales_total_by_month(self):
        values = [row_value(m.sales_summary(self.con, month), "Net sales") for month in MONTHS]
        values.append(sum(values))
        for i, exp in enumerate(KEY["outlet"]["Total"]):
            self.assertAlmostEqual(values[i], exp, delta=TOL, msg=f"total month {i}")

    def test_net_sales_by_channel(self):
        for channel, expected in KEY["channel"].items():
            if channel == "Total":
                continue
            values = [row_value(m.sales_summary(self.con, month, None, channel), "Net sales")
                      for month in MONTHS]
            values.append(sum(values))
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(values[i], exp, delta=TOL, msg=f"{channel} idx {i}")

    def test_sales_bridge_adds_up(self):
        res = m.sales_summary(self.con, "Oct-2026")
        self.assertAlmostEqual(row_value(res, "Gross sales") + row_value(res, "Less discounts")
                               + row_value(res, "Less loyalty points redeemed"),
                               row_value(res, "Net sales"), delta=TOL)

    def test_purchases_by_location(self):
        for where, expected in KEY["purchases"].items():
            if where == "Total":
                continue
            res = m.purchases_by_location(self.con, where)
            got = [cell(res, 1), cell(res, 2), cell(res, 3), cell(res, 4)]
            for i, exp in enumerate(expected):
                self.assertAlmostEqual(got[i], exp, delta=TOL, msg=f"{where} col {i}")

    def test_purchases_total(self):
        res = m.purchases_by_location(self.con)
        total_row = [r for r in res.rows if r[0] == "Total"][0]
        got = [float(str(total_row[i]).replace(",", "")) for i in (1, 2, 3, 4)]
        for i, exp in enumerate(KEY["purchases"]["Total"]):
            self.assertAlmostEqual(got[i], exp, delta=TOL, msg=f"purchases total col {i}")

    def test_vendor_payables_outstanding(self):
        got = money(m.payables(self.con).headline)[0]
        self.assertAlmostEqual(got, KEY["balances"]["Vendor payables outstanding"], delta=TOL)
        tab = m.q(self.con, "SELECT SUM(outstanding) AS v FROM vendor_payables")[0]["v"]
        self.assertAlmostEqual(tab, KEY["balances"]["Vendor payables outstanding"], delta=TOL)

    def test_catering_receivable(self):
        got = row_value(m.catering_receivable(self.con), "Still receivable")
        self.assertAlmostEqual(got, KEY["balances"]["Catering receivable"], delta=TOL)

    def test_aggregator_not_received(self):
        res = m.aggregator_outstanding(self.con)
        total_row = [r for r in res.rows if r[0] == "Total"][0]
        self.assertAlmostEqual(float(str(total_row[3]).replace(",", "")),
                               KEY["balances"]["Aggregator payouts not yet received"], delta=TOL)

    def test_aggregator_short_receipts(self):
        got = sum(x["amount"] for x in m.aggregator_short_receipts(self.con))
        self.assertAlmostEqual(got, KEY["balances"]["Aggregator short receipts"], delta=TOL)

    def test_every_settlement_has_one_match(self):
        settlements = m.q(self.con, "SELECT COUNT(*) AS n FROM payouts")[0]["n"]
        matches = m.q(self.con, "SELECT COUNT(*) AS n FROM payout_receipts")[0]["n"]
        self.assertEqual(settlements, matches)

    def test_bank_closing_balance(self):
        self.assertAlmostEqual(money(m.bank_summary(self.con).headline)[0],
                               KEY["balances"]["Bank closing balance"], delta=TOL)

    def test_vendor_payments_match_bills(self):
        got = money(m.vendor_payments(self.con).headline)[0]
        bills = m.q(self.con, "SELECT SUM(amount_paid) AS v FROM purchase_invoices")[0]["v"]
        self.assertAlmostEqual(got, bills, delta=TOL)

    def test_vendor_payments_by_month(self):
        """The month view is bank-side only, and the answer has to say so."""
        res = m.vendor_payments(self.con, "Oct-2026")
        got = money(res.headline)[0]
        bank = m.q(self.con, """SELECT SUM(withdrawal) AS v FROM bank_statement
                                WHERE category='vendor_payment'
                                  AND substr(txn_date,1,7) = '2026-10'""")[0]["v"]
        self.assertAlmostEqual(got, bank, delta=TOL)
        self.assertTrue(any("period totals reconcile" in n for n in res.notes),
                        "the month answer must say that only the period reconciles")
        self.assertNotAlmostEqual(got, money(m.vendor_payments(self.con).headline)[0],
                                  delta=1, msg="the month figure must differ from the period")

    def test_cash_reconciliation(self):
        res = m.cash_reconciliation(self.con)
        pos = row_value(res, "Cash collected at counters (POS)")
        recorded = row_value(res, "Recorded counter shortfall")
        petty = row_value(res, "Less petty cash paid out")
        should = row_value(res, "Cash that should have been banked")
        banked = -row_value(res, "Cash actually banked")
        unexplained = row_value(res, "Unexplained")
        self.assertAlmostEqual(pos + recorded + petty, should, delta=TOL)
        self.assertAlmostEqual(should - banked, unexplained, delta=TOL)
        self.assertAlmostEqual(unexplained, 165295.00, delta=TOL,
                               msg="the unexplained cash changed, so the answer did too")

    def test_settlement_shortfalls(self):
        res = m.settlement_shortfalls(self.con)
        upi_pos = row_value(res, "UPI as per POS")
        upi_var = row_value(res, "Recorded UPI variance (app above POS)")
        upi_settled = -row_value(res, "UPI settled")
        upi_gap = row_value(res, "UPI unexplained")
        self.assertAlmostEqual(upi_pos + upi_var - upi_settled, upi_gap, delta=TOL)
        card_gap = row_value(res, "Card gap")
        self.assertGreater(card_gap, 0)

    def test_bank_statement_runs(self):
        rows = m.q(self.con, "SELECT row_no, withdrawal, deposit, balance FROM bank_statement "
                             "ORDER BY row_no")
        for prev, cur in zip(rows, rows[1:]):
            self.assertAlmostEqual(prev["balance"] + cur["deposit"] - cur["withdrawal"],
                                   cur["balance"], delta=0.02,
                                   msg=f"balance break at row {cur['row_no']}")

    def test_aggregator_order_value_matches_pos(self):
        last = m.q(self.con, "SELECT MAX(period_to) AS d FROM payouts")[0]["d"]
        for agg in ("Swiggy", "Zomato"):
            theirs = m.q(self.con, "SELECT SUM(net_order_value) AS v FROM payouts "
                                   "WHERE aggregator = ?", (agg,))[0]["v"]
            ours = m.q(self.con, "SELECT SUM(net_sales) AS v FROM daily_sales "
                                 "WHERE channel = ? AND date <= ?", (agg, last))[0]["v"]
            self.assertAlmostEqual(theirs, ours, delta=TOL, msg=f"{agg} tie-out")


if __name__ == "__main__":
    unittest.main(verbosity=2)
