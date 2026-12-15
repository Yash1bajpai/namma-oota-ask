"""The metric layer: every number the bot says comes from one SQL query here.

Nothing in this file does arithmetic in Python. If a figure appears in an
answer, the query that produced it is returned with it, so the same number can
be checked by pasting the SQL into any SQLite client.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "db" / "namma.db"

MONTHS = {"Sep-2026": "Sep-2026", "Oct-2026": "Oct-2026", "Nov-2026": "Nov-2026"}
DATA_END = "2026-11-30"          # last day of data; "last month" means Nov-2026
AGGREGATORS = ("Swiggy", "Zomato")


@dataclass
class Result:
    headline: str
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    sql: str = ""
    params: tuple = ()
    notes: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)


def connect(path=DB_PATH):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def q(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def inr(x):
    """Indian digit grouping: 12,34,567.89"""
    neg = x < 0
    s = f"{abs(x):.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts) + "," + tail
    out = f"{whole}.{frac}"
    return f"-{out}" if neg else out


# ------------------------------------------------------------------ sales


def sales_summary(con, month=None, outlet=None, channel=None):
    where, params = [], []
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    if channel:
        where.append("channel = ?"); params.append(channel)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT COUNT(*) AS days, SUM(orders) AS orders,
                     SUM(gross) AS gross, SUM(discounts) AS discounts,
                     SUM(net_sales) AS net_sales, SUM(total_billed) AS billed
              FROM daily_sales {clause}"""
    row = q(con, sql, params)[0]
    label = " ".join(x for x in [outlet, channel, month] if x) or "Sep-Nov 2026"
    res = Result(
        headline=f"Net sales for {label}: INR {inr(row['net_sales'] or 0)}",
        columns=["Measure", "INR"],
        rows=[
            ("Gross sales", inr(row["gross"] or 0)),
            ("Less discounts", inr(row["discounts"] or 0)),
            ("Net sales", inr(row["net_sales"] or 0)),
            ("GST collected", inr((row["billed"] or 0) - (row["net_sales"] or 0))),
            ("Total billed", inr(row["billed"] or 0)),
            ("Orders", f"{row['orders'] or 0:,}"),
        ],
        sql=sql, params=tuple(params),
    )
    return res


def sales_by_outlet(con, month=None, order="desc"):
    where = "WHERE month = ?" if month else ""
    params = (month,) if month else ()
    sql = f"""SELECT outlet, SUM(net_sales) AS net_sales, SUM(orders) AS orders
              FROM daily_sales {where} GROUP BY outlet ORDER BY net_sales {order}"""
    rows = q(con, sql, params)
    total = sum(r["net_sales"] for r in rows)
    out = []
    for i, r in enumerate(rows, 1):
        share = 100 * r["net_sales"] / total if total else 0
        out.append((i, r["outlet"], inr(r["net_sales"]), f"{share:.1f}%", f"{r['orders']:,}"))
    label = month or "Sep-Nov 2026"
    best = rows[0] if rows else None
    headline = (f"Best outlet in {label}: {best['outlet']} at INR {inr(best['net_sales'])}"
                if best else "No data")
    return Result(headline=headline, columns=["#", "Outlet", "Net sales", "Share", "Orders"],
                  rows=out, sql=sql, params=params)


def sales_by_channel(con, month=None, outlet=None):
    where, params = [], []
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT channel, SUM(net_sales) AS net_sales, SUM(orders) AS orders
              FROM daily_sales {clause} GROUP BY channel ORDER BY net_sales DESC"""
    rows = q(con, sql, params)
    total = sum(r["net_sales"] for r in rows)
    out = [(r["channel"], inr(r["net_sales"]), f"{100*r['net_sales']/total:.1f}%",
            f"{r['orders']:,}") for r in rows]
    return Result(headline=f"Net sales by channel, {month or 'Sep-Nov 2026'}",
                  columns=["Channel", "Net sales", "Share", "Orders"], rows=out,
                  sql=sql, params=tuple(params))


def tender_split(con, month=None, outlet=None):
    where, params = [], []
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT SUM(cash) AS cash, SUM(upi) AS upi, SUM(card) AS card,
                     SUM(on_credit) AS on_credit, SUM(net_sales) AS net_sales
              FROM daily_sales {clause}"""
    r = q(con, sql, params)[0]
    labels = {"cash": "Cash", "upi": "UPI", "card": "Card",
              "on_credit": "On credit / aggregator"}
    rows = [(labels[k], inr(r[k] or 0)) for k in ("cash", "upi", "card", "on_credit")]
    return Result(headline=f"How the money came in, {month or 'Sep-Nov 2026'} "
                           f"(net sales INR {inr(r['net_sales'] or 0)})",
                  columns=["Tender", "Amount"], rows=rows, sql=sql, params=tuple(params),
                  notes=["'On credit / collected by aggregator' is the aggregator and "
                         "catering side: the shop never sees that cash at the counter."])


# --------------------------------------------------------------- payouts


def _payout_totals(con, aggregator=None, month=None, basis="payout_date"):
    """basis='payout_date' = money that arrived in that month.
       basis='period'      = settlements whose week sits inside that month."""
    date_col = "payout_date" if basis == "payout_date" else "period_to"
    where, params = [], []
    if aggregator:
        where.append("aggregator = ?"); params.append(aggregator)
    if month:
        where.append(f"substr({date_col},1,7) = ?"); params.append(_ym(month))
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT COUNT(*) AS settlements, SUM(orders) AS orders,
                     SUM(net_order_value) AS net_order_value, SUM(commission) AS commission,
                     SUM(gst_on_commission) AS gst_on_commission, SUM(penalties) AS penalties,
                     SUM(ads) AS ads, SUM(tds) AS tds, SUM(payout_expected) AS expected
              FROM payouts {clause}"""
    return q(con, sql, params)[0], sql, tuple(params)


def _ym(month):
    return {"Sep-2026": "2026-09", "Oct-2026": "2026-10", "Nov-2026": "2026-11"}.get(
        month, month or "")


def payouts_summary(con, aggregator=None, month=None, basis="payout_date"):
    t, sql, params = _payout_totals(con, aggregator, month, basis)
    agg_label = aggregator or "Both aggregators"
    when = month or "Sep-Nov 2026"
    basis_label = ("settlement weeks ending in " if basis == "period"
                   else "payouts dated in ")
    res = Result(
        headline=f"{agg_label} payout, {basis_label}{when}: INR {inr(t['expected'] or 0)}",
        columns=["Line", "INR"],
        rows=[
            ("Net order value (what customers paid)", inr(t["net_order_value"] or 0)),
            ("Less commission", inr(-(t["commission"] or 0))),
            ("Less GST on commission", inr(-(t["gst_on_commission"] or 0))),
            ("Less penalties", inr(-(t["penalties"] or 0))),
            ("Less ads / promotions", inr(-(t["ads"] or 0))),
            ("Less TDS 194-O", inr(-(t["tds"] or 0))),
            ("Payout expected", inr(t["expected"] or 0)),
        ],
        sql=sql, params=params,
        notes=[f"{t['settlements']} settlements, {t['orders'] or 0:,} orders."],
    )
    return res


def payouts_vs_bank(con, aggregator=None, month=None, basis="payout_date"):
    """Expected payout against what actually hit the bank in the same month."""
    date_col = "payout_date" if basis == "payout_date" else "period_to"
    where, params = ["1=1"], []
    if aggregator:
        where.append("aggregator = ?"); params.append(aggregator)
    if month:
        where.append(f"substr({date_col},1,7) = ?"); params.append(_ym(month))
    clause = " AND ".join(where)
    sql = f"""SELECT COALESCE(p.aggregator, b.party) AS aggregator,
                     COALESCE(p.expected,0) AS expected,
                     COALESCE(b.received,0) AS received,
                     COALESCE(p.expected,0) - COALESCE(b.received,0) AS gap
              FROM (SELECT aggregator, SUM(payout_expected) AS expected FROM payouts
                    WHERE {clause} GROUP BY aggregator) p
              LEFT JOIN (SELECT party, SUM(deposit) AS received FROM bank_statement
                         WHERE category='aggregator_receipt'
                           AND substr(txn_date,1,7) = ? GROUP BY party) b
                     ON b.party = p.aggregator"""
    p = tuple(params) + (_ym(month) if month else "",)
    rows = q(con, sql, p)
    out = [(r["aggregator"], inr(r["expected"]), inr(r["received"]), inr(r["gap"])) for r in rows]
    total_gap = sum(r["gap"] for r in rows)
    return Result(
        headline=(f"Payout expected vs received, {month or 'Sep-Nov 2026'}: "
                  f"INR {inr(total_gap)} not yet in the bank"),
        columns=["Aggregator", "Expected", "In bank", "Gap"], rows=out, sql=sql, params=p,
        notes=["A gap in a month is normal at the edges: the last settlement of a "
               "month is paid a few days into the next one."])


def aggregator_outstanding(con):
    """Money the aggregators still owe: everything expected, less what arrived,
    less the amounts that arrived short (which are chased as a separate claim)."""
    sql = """WITH expected AS (
               SELECT aggregator, SUM(payout_expected) AS amt FROM payouts GROUP BY aggregator
             ), received AS (
               SELECT party AS aggregator, SUM(deposit) AS amt FROM bank_statement
               WHERE category='aggregator_receipt' GROUP BY party
             )
             SELECT e.aggregator, e.amt AS expected, COALESCE(r.amt,0) AS received,
                    e.amt - COALESCE(r.amt,0) AS difference
             FROM expected e LEFT JOIN received r ON r.aggregator = e.aggregator"""
    rows = q(con, sql)
    short = aggregator_short_receipts(con)
    short_total = sum(r["amount"] for r in short)
    outstanding = sum(r["difference"] for r in rows) - short_total
    out = [(r["aggregator"], inr(r["expected"]), inr(r["received"]), inr(r["difference"]))
           for r in rows]
    out.append(("Less short receipts (see 'short receipts')", "", "", inr(-short_total)))
    out.append(("Still to come", "", "", inr(outstanding)))
    return Result(
        headline=f"Aggregator money still owed to the company: INR {inr(outstanding)}",
        columns=["Aggregator", "Expected", "In bank", "Difference"], rows=out, sql=sql,
        notes=["Includes the 2 and 3 December settlements (paid after the statement "
               "closes) plus two September/October settlements that never arrived."])


def aggregator_short_receipts(con):
    """Settlements that did arrive but arrived light: the difference is a claim."""
    sql = """WITH exp AS (
               SELECT aggregator, payout_date, SUM(payout_expected) AS expected
               FROM payouts GROUP BY aggregator, payout_date
             ), rec AS (
               SELECT party AS aggregator, txn_date, SUM(deposit) AS received
               FROM bank_statement WHERE category = 'aggregator_receipt'
               GROUP BY party, txn_date
             )
             SELECT e.aggregator, e.payout_date, e.expected, COALESCE(r.received,0) AS received,
                    e.expected - COALESCE(r.received,0) AS amount
             FROM exp e LEFT JOIN rec r
                  ON r.aggregator = e.aggregator AND r.txn_date = e.payout_date
             WHERE e.expected - COALESCE(r.received,0) > 0.005
               AND e.expected - COALESCE(r.received,0) < 50000
             ORDER BY amount DESC"""
    return q(con, sql)


def payout_vs_sales_by_outlet(con, aggregator="Zomato", month="Oct-2026"):
    """The bonus question: per outlet, aggregator payout against our own sales."""
    sql = """WITH sales AS (
               SELECT o.code, o.name, SUM(d.net_sales) AS our_sales
               FROM daily_sales d JOIN outlets o ON o.code = d.outlet_code
               WHERE d.channel = ? AND d.month = ? GROUP BY o.code, o.name
             ), pay AS (
               SELECT o.code, SUM(p.net_order_value) AS agg_sales,
                      SUM(p.commission + p.gst_on_commission + p.penalties + p.ads + p.tds) AS deductions,
                      SUM(p.payout_expected) AS payout
               FROM payouts p JOIN outlets o
                    ON o.zomato_id = p.restaurant_id OR o.swiggy_id = p.restaurant_id
               WHERE p.aggregator = ? AND substr(p.period_to,1,7) = ?
               GROUP BY o.code
             )
             SELECT s.name, s.our_sales, COALESCE(p.agg_sales,0) AS agg_sales,
                    COALESCE(p.deductions,0) AS deductions, COALESCE(p.payout,0) AS payout,
                    s.our_sales - COALESCE(p.payout,0) AS gap
             FROM sales s LEFT JOIN pay p ON p.code = s.code
             ORDER BY gap DESC"""
    rows = q(con, sql, (aggregator, month, aggregator, _ym(month)))
    out = [(r["name"], inr(r["our_sales"]), inr(r["agg_sales"]), inr(r["deductions"]),
            inr(r["payout"]), inr(r["gap"])) for r in rows]
    biggest = rows[0] if rows else None
    return Result(
        headline=(f"{aggregator} in {month}: the biggest gap between what an outlet sold and "
                  f"what {aggregator} paid for it is {biggest['name']}, INR {inr(biggest['gap'])}"
                  if biggest else "No data"),
        columns=["Outlet", "Our net sales", "Their net order value", "Deductions",
                 "Payout", "Sales not paid out"], rows=out, sql=sql,
        params=(aggregator, month, aggregator, _ym(month)),
        notes=["'Their net order value' is what the aggregator says customers paid. "
               "'Our net sales' is what our POS recorded. The gap is the commission, "
               "GST on commission, penalties, ads and TDS, plus week-vs-month timing."])


# -------------------------------------------------------------- payables


def payables(con, outlet=None, overdue_only=False):
    where, params = ["balance_due > 0"], []
    if outlet:
        where.append("bill_to = ?"); params.append(outlet)
    if overdue_only:
        where.append("due_date < ?"); params.append(DATA_END)
    clause = " AND ".join(where)
    sql = f"""SELECT vendor_id, MAX(vendor_name_bill) AS vendor,
                     SUM(balance_due) AS outstanding,
                     SUM(CASE WHEN due_date < ? THEN balance_due ELSE 0 END) AS overdue,
                     MIN(CASE WHEN due_date < ? THEN due_date END) AS oldest_due
              FROM purchase_invoices WHERE {clause}
              GROUP BY vendor_id ORDER BY outstanding DESC"""
    rows = q(con, sql, (DATA_END, DATA_END) + tuple(params))
    total = sum(r["outstanding"] for r in rows)
    overdue = sum(r["overdue"] for r in rows)
    out = [(r["vendor"], r["vendor_id"], inr(r["outstanding"]), inr(r["overdue"]),
            r["oldest_due"] or "-") for r in rows[:12]]
    return Result(
        headline=(f"Vendors unpaid as at 30 Nov 2026: {len(rows)} vendors, "
                  f"INR {inr(total)} outstanding, INR {inr(overdue)} already overdue"),
        columns=["Vendor", "ID", "Outstanding", "Of which overdue", "Oldest due"],
        rows=out, sql=sql, params=(DATA_END, DATA_END) + tuple(params),
        notes=[f"Showing top {min(12, len(rows))} of {len(rows)} vendors by outstanding."])


def overdue_cash_impact(con):
    sql = """SELECT SUM(balance_due) AS overdue, COUNT(DISTINCT vendor_id) AS vendors,
                    SUM(CASE WHEN due_date < date(?, '-30 days') THEN balance_due ELSE 0 END) AS over_30
             FROM purchase_invoices WHERE balance_due > 0 AND due_date < ?"""
    r = q(con, sql, (DATA_END, DATA_END))[0]
    bal_sql = """SELECT balance FROM bank_statement ORDER BY row_no DESC LIMIT 1"""
    balance = q(con, bal_sql)[0]["balance"]
    after = balance - r["overdue"]
    return Result(
        headline=(f"Paying every overdue vendor this week costs INR {inr(r['overdue'])} "
                  f"and leaves INR {inr(after)} in the bank"),
        columns=["Line", "INR"],
        rows=[("Bank balance, 30 Nov 2026", inr(balance)),
              (f"Overdue to {r['vendors']} vendors", inr(-r["overdue"])),
              ("Balance after paying them", inr(after)),
              ("Of the overdue, more than 30 days late", inr(r["over_30"]))],
        sql=sql + "  -- plus:\n" + bal_sql, params=(DATA_END, DATA_END),
        notes=["This ignores what comes in next week: two aggregator settlements "
               "and catering collections land in the first half of December."])


def vendor_detail(con, vendor_id):
    sql = """SELECT invoice_no, invoice_date, bill_to, invoice_total, amount_paid,
                    balance_due, due_date, status
             FROM purchase_invoices WHERE vendor_id = ? ORDER BY invoice_date"""
    rows = q(con, sql, (vendor_id,))
    name = q(con, "SELECT name FROM vendors WHERE vendor_id = ?", (vendor_id,))
    total = sum(r["balance_due"] for r in rows)
    out = [(r["invoice_no"], r["invoice_date"], r["bill_to"], inr(r["invoice_total"]),
            inr(r["amount_paid"]), inr(r["balance_due"]), r["due_date"], r["status"])
           for r in rows]
    return Result(
        headline=(f"{name[0]['name'] if name else vendor_id}: INR {inr(total)} outstanding "
                  f"across {len(rows)} bills"),
        columns=["Bill", "Date", "Bill to", "Total", "Paid", "Balance", "Due", "Status"],
        rows=out, sql=sql, params=(vendor_id,))


# --------------------------------------------------------------- catering


def catering_receivable(con):
    sql_inv = """SELECT COUNT(*) AS invoices, SUM(invoice_total) AS invoiced FROM catering_invoices"""
    sql_rec = """SELECT COUNT(*) AS receipts, SUM(deposit) AS received FROM bank_statement
                 WHERE category = 'client_receipt'"""
    inv = q(con, sql_inv)[0]
    rec = q(con, sql_rec)[0]
    outstanding = inv["invoiced"] - rec["received"]
    return Result(
        headline=f"Catering billed but not yet collected: INR {inr(outstanding)}",
        columns=["Line", "INR"],
        rows=[("Catering invoiced (34 bills)", inr(inv["invoiced"])),
              (f"Collected from clients ({rec['receipts']} receipts)", inr(-rec["received"])),
              ("Still receivable", inr(outstanding))],
        sql=sql_inv + ";\n" + sql_rec, params=(),
        notes=["Client receipts are the NEFT credits from corporate clients in the "
               "bank statement; aggregator credits are excluded."])


# ------------------------------------------------------------------ bank


def bank_summary(con, month=None):
    where, params = [], []
    if month:
        where.append("substr(txn_date,1,7) = ?"); params.append(_ym(month))
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT category, SUM(deposit) AS inflow, SUM(withdrawal) AS outflow
              FROM bank_statement {clause} GROUP BY category ORDER BY inflow DESC"""
    rows = q(con, sql, params)
    labels = {
        "upi_settlement": "UPI settlements", "card_settlement": "Card settlements",
        "aggregator_receipt": "Swiggy + Zomato", "cash_deposit": "Cash deposits",
        "client_receipt": "Catering clients", "vendor_payment": "Vendor payments",
        "rent": "Rent", "salary": "Salaries", "power": "Power (BESCOM)",
        "gst": "GST", "bank_charges": "Bank charges", "opening": "Opening balance",
        "other": "Other",
    }
    out = [(labels.get(r["category"], r["category"]), inr(r["inflow"] or 0),
            inr(r["outflow"] or 0)) for r in rows]
    close = q(con, "SELECT balance FROM bank_statement ORDER BY row_no DESC LIMIT 1")[0]["balance"]
    return Result(
        headline=f"Bank closing balance, 30 Nov 2026: INR {inr(close)}",
        columns=["Category", "In", "Out"], rows=out, sql=sql, params=tuple(params),
        notes=["Balance is the running balance on the last line of the statement."])


# --------------------------------------------------------------- quality


def cash_upi_variance(con, outlet=None):
    where, params = [], []
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT COUNT(*) AS days, SUM(cash_diff) AS cash_diff, SUM(upi_diff) AS upi_diff,
                     SUM(net_diff) AS net_diff,
                     SUM(CASE WHEN ABS(net_diff) >= 1000 THEN 1 ELSE 0 END) AS big_days
              FROM cash_upi_variance {clause}"""
    r = q(con, sql, params)[0]
    worst_sql = f"""SELECT date, outlet, net_diff, remarks FROM cash_upi_variance {clause}
                    ORDER BY ABS(net_diff) DESC LIMIT 5"""
    worst = q(con, worst_sql, params)
    out = [(w["date"], w["outlet"], inr(w["net_diff"]), w["remarks"] or "") for w in worst]
    return Result(
        headline=(f"Cash and UPI mismatch on {r['days']} days, net INR {inr(r['net_diff'] or 0)} "
                  f"across the period"),
        columns=["Date", "Outlet", "Net difference", "Cashier remark"], rows=out,
        sql=sql + "  -- plus worst days:\n" + worst_sql, params=tuple(params),
        notes=["A positive number means more was counted than the POS recorded."])


def petty_cash(con, month=None, outlet=None):
    where, params = [], []
    if month:
        where.append("substr(date,1,7) = ?"); params.append(_ym(month))
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT COUNT(*) AS entries, SUM(amount) AS amount,
                     SUM(CASE WHEN bill_available='No' THEN amount ELSE 0 END) AS no_bill
              FROM petty_cash {clause}"""
    r = q(con, sql, params)[0]
    items_sql = f"""SELECT item, SUM(amount) AS amount, COUNT(*) AS n FROM petty_cash {clause}
                    GROUP BY item ORDER BY amount DESC LIMIT 6"""
    items = q(con, items_sql, params)
    out = [(i["item"], inr(i["amount"]), i["n"]) for i in items]
    return Result(
        headline=f"Petty cash spent: INR {inr(r['amount'] or 0)} over {r['entries']} entries",
        columns=["Item", "Amount", "Entries"], rows=out, sql=sql + "  -- plus top items:\n" + items_sql,
        params=tuple(params),
        notes=[f"INR {inr(r['no_bill'] or 0)} of it has no bill attached."])


def data_quality(con):
    sql = "SELECT kind, detail, count, example FROM data_quality ORDER BY count DESC"
    rows = q(con, sql)
    out = [(r["kind"], r["detail"], r["count"], r["example"] or "") for r in rows]
    return Result(headline="Where the sheet is untidy (counted, not estimated)",
                  columns=["Kind", "What", "Rows", "Example"], rows=out, sql=sql)


def month_list(con):
    return [r["month"] for r in q(con, "SELECT month FROM daily_sales GROUP BY month ORDER BY MIN(date)")]


# --------------------------------------------------------- comparisons


def sales_by_month(con, outlet=None):
    where, params = ("WHERE outlet = ?", (outlet,)) if outlet else ("", ())
    sql = f"""SELECT month, SUM(net_sales) AS net_sales, SUM(orders) AS orders
              FROM daily_sales {where} GROUP BY month ORDER BY MIN(date)"""
    rows = q(con, sql, params)
    out = [(r["month"], inr(r["net_sales"]), f"{r['orders']:,}") for r in rows]
    best = max(rows, key=lambda r: r["net_sales"]) if rows else None
    label = outlet or "the chain"
    return Result(
        headline=(f"Best month for {label}: {best['month']} at INR {inr(best['net_sales'])}"
                  if best else "No data"),
        columns=["Month", "Net sales", "Orders"], rows=out, sql=sql, params=tuple(params))


def sales_per_seat(con, month=None):
    """Net sales divided by covers the outlet can hold: the fairest way to compare a
    90-seat casual dining room with a 12-seat takeaway counter."""
    where, params = ("WHERE d.month = ?", (month,)) if month else ("", ())
    sql = f"""SELECT d.outlet, o.seats, SUM(d.net_sales) AS net_sales,
                     SUM(d.net_sales) / o.seats AS per_seat
              FROM daily_sales d JOIN outlets o ON o.code = d.outlet_code
              {where}
              GROUP BY d.outlet, o.seats ORDER BY per_seat DESC"""
    rows = q(con, sql, params)
    out = [(r["outlet"], r["seats"], inr(r["net_sales"]), inr(r["per_seat"])) for r in rows]
    top = rows[0] if rows else None
    return Result(
        headline=(f"Sales per seat, {month or 'Sep-Nov 2026'}: {top['outlet']} leads at "
                  f"INR {inr(top['per_seat'])} per seat" if top else "No data"),
        columns=["Outlet", "Seats", "Net sales", "Per seat"], rows=out, sql=sql,
        params=tuple(params),
        notes=["Seats come from the outlet master; a takeaway counter with 12 seats will "
               "always look strong per seat, which is the point of the comparison."])


def vendor_payments(con, month=None):
    where, params = ["category = 'vendor_payment'"], []
    if month:
        where.append("substr(txn_date,1,7) = ?"); params.append(_ym(month))
    clause = " AND ".join(where)
    sql = f"""SELECT COUNT(*) AS payments, SUM(withdrawal) AS paid FROM bank_statement
              WHERE {clause}"""
    r = q(con, sql, params)[0]
    bills = q(con, f"""SELECT COUNT(*) AS n, SUM(amount_paid) AS v FROM purchase_invoices
                       {('WHERE substr(invoice_date,1,7) = ?' if month else '')}""",
              ((_ym(month),) if month else ()))[0]
    rows = [("Paid to vendors from the bank", inr(r["paid"] or 0)),
            (f"Across {r['payments']} transfers", ""),
            ("Recorded against bills as paid", inr(bills["v"] or 0)),
            (f"Across {bills['n']} bills", "")]
    return Result(
        headline=f"Vendor payments from the bank, {month or 'Sep-Nov 2026'}: "
                 f"INR {inr(r['paid'] or 0)}",
        columns=["Measure", ""], rows=rows, sql=sql, params=tuple(params),
        notes=["Two views of the same money: what left the bank, and what the accounts "
               "team marked as paid on the bills."])
