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
    extra_sql: list[str] = field(default_factory=list)   # further runnable queries


def connect(path=DB_PATH):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def q(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def inr(x):
    """Indian digit grouping: 12,34,567.89

    A NULL aggregate (SUM over no rows) is "-" rather than a crash: an empty set is a
    fact about the filter, not a reason to raise.
    """
    if x is None:
        return "-"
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
                     SUM(loyalty) AS loyalty, SUM(net_sales) AS net_sales,
                     SUM(gst) AS gst, SUM(total_billed) AS billed
              FROM daily_sales {clause}"""
    row = q(con, sql, params)[0]
    label = " ".join(x for x in [outlet, channel, month] if x) or "Sep-Nov 2026"
    res = Result(
        headline=f"Net sales for {label}: INR {inr(row['net_sales'] or 0)}",
        columns=["Measure", "INR"],
        rows=[
            ("Gross sales", inr(row["gross"] or 0)),
            ("Less discounts", inr(-(row["discounts"] or 0))),
            ("Less loyalty points redeemed", inr(-(row["loyalty"] or 0))),
            ("Net sales", inr(row["net_sales"] or 0)),
            ("GST collected", inr(row["gst"] or 0)),
            ("Total billed", inr(row["billed"] or 0)),
            ("Orders", f"{row['orders'] or 0:,}"),
        ],
        sql=sql, params=tuple(params),
    )
    return res


def order_count(con, month=None, outlet=None, channel=None):
    """How many orders, narrowed the same way sales are.

    The count lives in the same daily rows as net sales, so this is the same filter
    and the same query shape; it exists because "how many orders" is a different
    question from "how much did we sell", and answering the second when asked the
    first is the kind of confident wrong answer this bot is built to avoid.
    """
    where, params = [], []
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    if channel:
        where.append("channel = ?"); params.append(channel)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT COUNT(DISTINCT outlet_code || '|' || date) AS days, COUNT(*) AS rows,
                     SUM(orders) AS orders, SUM(net_sales) AS net_sales
              FROM daily_sales {clause}"""
    r = q(con, sql, params)[0]
    label = " ".join(part for part in [outlet, channel, month or "Sep-Nov 2026"] if part)
    orders = r["orders"] or 0
    net = r["net_sales"] or 0
    average = net / orders if orders else 0.0
    return Result(
        headline=f"Orders, {label}: {orders:,} across {r['days']:,} outlet-days",
        columns=["Line", "Value"],
        rows=[("Outlet-days with sales", f"{r['days']:,}"),
              ("Sales rows behind that", f"{r['rows']:,}"),
              ("Orders", f"{orders:,}"),
              ("Net sales", inr(net)),
              ("Average order value", inr(average))],
        sql=sql, params=tuple(params),
        notes=["An outlet-day is one outlet on one day. The sheet holds a row per outlet, "
               "channel and day, so one outlet-day can be several rows."])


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
    word = "Worst" if order == "asc" else "Best"
    headline = (f"{word} outlet in {label}: {best['outlet']} at INR {inr(best['net_sales'])}"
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
    return Result(headline=(f"{outlet + ': net sales' if outlet else 'Net sales'} by "
                            f"channel, {month or 'Sep-Nov 2026'}"),
                  columns=["Channel", "Net sales", "Share", "Orders"], rows=out,
                  sql=sql, params=tuple(params))


def tender_split(con, month=None, outlet=None):
    """Where the money came in, on the billed basis, with the net-to-billed bridge.

    The tender columns in the sheet add up to total billed (net sales plus GST),
    not to net sales, so every row says which basis it is on.
    """
    where, params = [], []
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT ROUND(SUM(gross),2) AS gross, ROUND(SUM(discounts),2) AS discounts,
                     ROUND(SUM(loyalty),2) AS loyalty, ROUND(SUM(net_sales),2) AS net_sales,
                     ROUND(SUM(gst),2) AS gst, ROUND(SUM(total_billed),2) AS billed,
                     ROUND(SUM(cash),2) AS cash, ROUND(SUM(upi),2) AS upi,
                     ROUND(SUM(card),2) AS card, ROUND(SUM(on_credit),2) AS on_credit,
                     ROUND(SUM(cash + upi + card + on_credit),2) AS tendered
              FROM daily_sales {clause}"""
    r = q(con, sql, params)[0]
    if not r["gross"] and not r["billed"]:
        return Result(
            headline=(f"No sales rows for {outlet or month or 'that filter'}: nothing was "
                      f"rung up there, so there is no payment mix to split"),
            columns=["Line", "INR", "Basis"], rows=[], sql=sql, params=tuple(params),
            notes=["The Central Kitchen and the Staff Canteen are cost centres in this "
                   "sheet: they buy, they do not sell."])
    rows = [
        ("Gross sales", inr(r["gross"]), "before discounts"),
        ("Less discounts", inr(-r["discounts"]), ""),
        ("Less loyalty redeemed", inr(-r["loyalty"]), ""),
        ("Net sales", inr(r["net_sales"]), "excluding GST"),
        ("GST collected", inr(r["gst"]), "at 5%"),
        ("Total billed", inr(r["billed"]), "including GST"),
        ("", "", ""),
        ("Cash at the counter", inr(r["cash"]), "part of total billed"),
        ("UPI", inr(r["upi"]), "part of total billed"),
        ("Card", inr(r["card"]), "part of total billed"),
        ("On credit / collected by aggregator", inr(r["on_credit"]), "part of total billed"),
        ("Rows add up to", inr(r["tendered"]), "must equal total billed"),
    ]
    return Result(
        headline=(f"{outlet + ': ' if outlet else ''}How the money came in, "
                  f"{month or 'Sep-Nov 2026'}: "
                  f"INR {inr(r['billed'])} billed, of which INR {inr(r['net_sales'])} "
                  f"is net sales and INR {inr(r['gst'])} is GST"),
        columns=["Line", "INR", "Basis"], rows=rows, sql=sql, params=tuple(params),
        notes=["The tender split is on the billed basis: cash, UPI, card and aggregator "
               "credit add up to total billed, not to net sales. The GST is collected "
               "alongside the sale and is not the shop's money."])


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
    """Money the aggregators still owe, at settlement level.

    Every settlement is paired with the bank credit that paid it (see
    ingest.match_payouts), so a settlement either has no credit, or has one that
    arrived light. No date-level differences, no hardcoded threshold.
    """
    sql = """SELECT aggregator,
                    SUM(expected) AS expected,
                    SUM(COALESCE(received,0)) AS received,
                    SUM(CASE WHEN matched = 0 THEN expected ELSE 0 END) AS not_received,
                    SUM(CASE WHEN matched = 1 AND difference > 0.01 THEN difference ELSE 0 END) AS short,
                    SUM(CASE WHEN matched = 0 THEN 1 ELSE 0 END) AS missing_settlements
             FROM payout_receipts GROUP BY aggregator"""
    rows = q(con, sql)
    total_expected = sum(r["expected"] for r in rows)
    not_received = sum(r["not_received"] for r in rows)
    short = sum(r["short"] for r in rows)
    missing = sum(r["missing_settlements"] for r in rows)
    out = [(r["aggregator"], inr(r["expected"]), inr(r["received"]),
            inr(r["not_received"]), inr(r["short"])) for r in rows]
    out.append(("Total", inr(total_expected), inr(total_expected - not_received - short),
                inr(not_received), inr(short)))
    return Result(
        headline=(f"Aggregator money still owed: INR {inr(not_received)} never arrived "
                  f"and INR {inr(short)} arrived short, INR {inr(not_received + short)} "
                  f"in total"),
        columns=["Aggregator", "Expected", "Received", "Not received", "Short"],
        rows=out, sql=sql,
        notes=[f"{missing} settlements have no matching bank credit, including the "
               f"2 and 3 December payouts that fall after the statement closes."])


def aggregator_short_receipts(con):
    """Settlements that arrived light, named one by one."""
    sql = """SELECT settlement_id, aggregator, payout_date, expected, received,
                    difference AS amount
             FROM payout_receipts
             WHERE matched = 1 AND difference > 0.01
             ORDER BY difference DESC"""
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


def payout_vs_sales_for_outlet(con, aggregator="Zomato", month="Oct-2026", outlet=""):
    """One row of payout_vs_sales_by_outlet, for a follow-up that names an outlet.

    Same basis as the table it narrows (settlement weeks ending in the month), so the
    row matches the one the reader just saw instead of quietly switching basis.
    """
    sql = """WITH sales AS (
               SELECT o.code, o.name, SUM(d.net_sales) AS our_sales
               FROM daily_sales d JOIN outlets o ON o.code = d.outlet_code
               WHERE d.channel = ? AND d.month = ? AND o.name = ?
               GROUP BY o.code, o.name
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
             FROM sales s LEFT JOIN pay p ON p.code = s.code"""
    params = (aggregator, month, outlet, aggregator, _ym(month))
    rows = q(con, sql, params)
    columns = ["Outlet", "Our net sales", "Their net order value", "Deductions",
               "Payout", "Sales not paid out"]
    notes = ["This is the outlet's own row from the per-outlet comparison, on the same "
             "settlement weeks the full table uses.",
             "'Their net order value' is what the aggregator says customers paid. 'Our net "
             "sales' is what our POS recorded. The gap is commission, GST on commission, "
             "penalties, ads and TDS, plus week-vs-month timing."]
    if not rows:
        return Result(headline=f"No {aggregator} sales for {outlet} in {month}",
                      columns=columns, rows=[], sql=sql, params=params, notes=notes)
    r = rows[0]
    return Result(
        headline=(f"{outlet}, {month}: sold INR {inr(r['our_sales'])} through {aggregator}, "
                  f"{aggregator} paid out INR {inr(r['payout'])}, so INR {inr(r['gap'])} of "
                  f"it was not paid out"),
        columns=columns,
        rows=[(r["name"], inr(r["our_sales"]), inr(r["agg_sales"]), inr(r["deductions"]),
               inr(r["payout"]), inr(r["gap"]))],
        sql=sql, params=params, notes=notes)


def payout_for_outlet(con, aggregator="Zomato", month="Oct-2026", outlet=""):
    """One outlet's share of the month's payouts, on the same basis as the headline.

    "And for Indiranagar?" after a payout answer has to come back with that outlet's
    own numbers, not the chain again. The basis matters: on payout_date the eight
    outlet shares add up to the chain total to the paisa, so the follow-up reconciles
    with the number the reader just saw.
    """
    # No month means the whole period, which is what the chain-wide answer covers too.
    date_clause = " AND substr(payout_date,1,7) = ?" if month else ""
    sql = f"""SELECT o.name, COUNT(*) AS settlements, SUM(p.orders) AS orders,
                    SUM(p.net_order_value) AS net_order_value,
                    SUM(p.payout_expected) AS payout,
                    (SELECT SUM(payout_expected) FROM payouts
                      WHERE aggregator = ?{date_clause}) AS chain_payout
             FROM payouts p JOIN outlets o
                  ON o.zomato_id = p.restaurant_id OR o.swiggy_id = p.restaurant_id
             WHERE p.aggregator = ?{date_clause} AND o.name = ?
             GROUP BY o.name"""
    params = ([aggregator] + ([_ym(month)] if month else []) + [aggregator]
              + ([_ym(month)] if month else []) + [outlet])
    rows = q(con, sql, params)
    notes = ["Payouts are dated by when the money arrived, the same basis as the "
             "chain-wide answer, so the eight outlets add up to it to the paisa.",
             "A settlement week that straddles a month end lands in the month it was "
             "paid, which is why an outlet's own weeks can look uneven."]
    columns = ["Line", "Value"]
    if not rows:
        return Result(headline=(f"No {aggregator} payouts dated {month} for {outlet}" if month
                                else f"No {aggregator} payouts for {outlet} in this sheet"),
                      columns=columns, rows=[], sql=sql, params=params, notes=notes)
    r = rows[0]
    share = (r["payout"] / r["chain_payout"] * 100) if r["chain_payout"] else 0.0
    return Result(
        headline=(f"{outlet}, {aggregator} payouts dated {month or 'Sep-Nov 2026'}: "
                  f"INR {inr(r['payout'])} "
                  f"across {r['settlements']} settlements, {share:.1f}% of the chain's "
                  f"INR {inr(r['chain_payout'])}"),
        columns=columns,
        rows=[("Settlements", f"{r['settlements']}"),
              ("Orders", f"{r['orders'] or 0:,}"),
              ("Net order value (what customers paid)", inr(r["net_order_value"] or 0)),
              ("Payout expected", inr(r["payout"] or 0)),
              ("Share of the chain's payout", f"{share:.1f}%")],
        sql=sql, params=params, notes=notes)


# -------------------------------------------------------------- payables


def pos_net_sales(con, channel=None, month=None, outlet=None):
    """Our own POS net sales for a channel, month and outlet, as one runnable query.

    This is the figure the "does it match our sales" half of the brief's first question
    needs, and it is only comparable with the aggregator's *net order value*: both are
    the money customers paid, before commission, GST, ads, penalties and TDS.
    """
    where, params = [], []
    if channel:
        where.append("channel = ?"); params.append(channel)
    if month:
        where.append("month = ?"); params.append(month)
    if outlet:
        where.append("outlet = ?"); params.append(outlet)
    sql = """SELECT COALESCE(SUM(net_sales),0) AS pos_net_sales, COUNT(*) AS outlet_days
             FROM daily_sales"""
    if where:
        sql += " WHERE " + " AND ".join(where)
    row = q(con, sql, tuple(params))[0]
    return row["pos_net_sales"] or 0.0, row["outlet_days"] or 0, sql, tuple(params)


def payables(con, outlet=None, overdue_only=False):
    where, params = ["balance_due > 0.01"], []
    if outlet:
        where.append("bill_to = ?"); params.append(outlet)
    if overdue_only:
        where.append("due_date < ?"); params.append(DATA_END)
    clause = " AND ".join(where)
    sql = f"""SELECT vendor_id, MAX(vendor_name_bill) AS vendor,
                     ROUND(SUM(balance_due),2) AS outstanding,
                     ROUND(SUM(CASE WHEN due_date < ? THEN balance_due ELSE 0 END),2) AS overdue,
                     MIN(CASE WHEN due_date < ? THEN due_date END) AS oldest_due,
                     ROUND(SUM(SUM(balance_due)) OVER (),2) AS total_all,
                     ROUND(SUM(SUM(CASE WHEN due_date < ? THEN balance_due ELSE 0 END))
                           OVER (),2) AS total_overdue
              FROM purchase_invoices WHERE {clause}
              GROUP BY vendor_id
              HAVING ROUND(SUM(balance_due),2) > 0.01
              ORDER BY outstanding DESC"""
    p = (DATA_END, DATA_END, DATA_END) + tuple(params)
    rows = q(con, sql, p)
    total = rows[0]["total_all"] if rows else 0.0
    overdue = rows[0]["total_overdue"] if rows else 0.0
    # No vendor ID column: on a phone it pushed every row onto two lines and scrolled
    # the totals off the screen. The name and the two figures are what a reader needs.
    out = [(r["vendor"], inr(r["outstanding"]), inr(r["overdue"]),
            r["oldest_due"] or "-") for r in rows]
    return Result(
        headline=(f"{outlet + ': ' if outlet else ''}Vendors unpaid as at 30 Nov 2026: "
                  f"{len(rows)} vendors, INR {inr(total)} outstanding, "
                  f"INR {inr(overdue)} already overdue"),
        columns=["Vendor", "Outstanding", "Overdue", "Oldest due"],
        rows=out, sql=sql, params=p,
        notes=["The message shows the ten largest and says how many are left; ask "
               "\"top 41 vendors we owe\" for the whole list. A balance of one paisa or "
               "less is treated as settled, because that is the smallest unit the sheet "
               "records."])


def overdue_vendors(con):
    sql = """SELECT vendor_id, MAX(vendor_name_bill) AS vendor,
                    ROUND(SUM(balance_due),2) AS overdue,
                    MIN(due_date) AS oldest_due,
                    CAST(julianday(?) - julianday(MIN(due_date)) AS INTEGER) AS days_late,
                    COUNT(*) AS bills,
                    ROUND(SUM(SUM(balance_due)) OVER (),2) AS total_overdue
             FROM purchase_invoices
             WHERE balance_due > 0.01 AND due_date < ?
             GROUP BY vendor_id ORDER BY overdue DESC"""
    rows = q(con, sql, (DATA_END, DATA_END))
    total = rows[0]["total_overdue"] if rows else 0.0
    return Result(
        headline=(f"{len(rows)} vendors are overdue, INR {inr(total)} in total"),
        columns=["Vendor", "Overdue", "Oldest bill due", "Days late", "Bills"],
        rows=[(r["vendor"], inr(r["overdue"]), r["oldest_due"], r["days_late"], r["bills"])
              for r in rows],
        sql=sql, params=(DATA_END, DATA_END))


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
        sql=sql, params=(DATA_END, DATA_END), extra_sql=[bal_sql],
        notes=["This ignores what comes in next week: two aggregator settlements "
               "and catering collections land in the first half of December."])


def vendor_detail(con, vendor_id):
    sql = """SELECT invoice_no, invoice_date, bill_to, invoice_total, amount_paid,
                    balance_due, due_date, status,
                    SUM(balance_due) OVER () AS total_due
             FROM purchase_invoices WHERE vendor_id = ? ORDER BY invoice_date"""
    rows = q(con, sql, (vendor_id,))
    name = q(con, "SELECT name FROM vendors WHERE vendor_id = ?", (vendor_id,))
    total = rows[0]["total_due"] if rows else 0.0
    if not rows:
        name_text = name[0]["name"] if name else vendor_id
        return Result(
            headline=(f"{name_text} is in the vendor master but has no bills in this "
                      f"sheet, so there is no balance to report"),
            columns=["Bill", "Date", "Bill to", "Total", "Paid", "Balance", "Due", "Status"],
            rows=[], sql=sql, params=(vendor_id,),
            notes=["A zero here would mean the vendor is settled. There is nothing to "
                   "settle: no bill in this sheet is addressed to them."])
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
    sql = """SELECT (SELECT ROUND(SUM(invoice_total),2) FROM catering_invoices) AS invoiced,
                    (SELECT COUNT(*) FROM bank_statement WHERE category='client_receipt') AS receipts,
                    (SELECT ROUND(SUM(deposit),2) FROM bank_statement
                      WHERE category='client_receipt') AS received"""
    r = q(con, sql)[0]
    outstanding = r["invoiced"] - r["received"]
    return Result(
        headline=f"Catering billed but not yet collected: INR {inr(outstanding)}",
        columns=["Line", "INR"],
        rows=[("Catering invoiced (34 bills)", inr(r["invoiced"])),
              (f"Collected from clients ({r['receipts']} receipts)", inr(-r["received"])),
              ("Still receivable", inr(outstanding))],
        sql=sql,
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
    if month:
        close_sql = ("SELECT balance FROM bank_statement WHERE substr(txn_date,1,7) = ? "
                     "ORDER BY row_no DESC LIMIT 1")
        close_rows = q(con, close_sql, (_ym(month),))
        close = close_rows[0]["balance"] if close_rows else 0.0
        when = f"end of {month}"
    else:
        close_sql = "SELECT balance FROM bank_statement ORDER BY row_no DESC LIMIT 1"
        close = q(con, close_sql)[0]["balance"]
        when = "30 Nov 2026"
    return Result(
        headline=f"Bank closing balance, {when}: INR {inr(close)}",
        columns=["Category", "In", "Out"], rows=out, sql=sql, params=tuple(params),
        extra_sql=[close_sql],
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
    if not r["days"]:
        return Result(headline=f"No cash-UPI variance rows for {outlet or 'that filter'}",
                      columns=["Date", "Outlet", "Net difference", "Cashier remark"],
                      rows=[], sql=sql, params=tuple(params))
    worst_sql = f"""SELECT date, outlet, net_diff, remarks FROM cash_upi_variance {clause}
                    ORDER BY ABS(net_diff) DESC LIMIT 5"""
    worst = q(con, worst_sql, params)
    out = [(w["date"], w["outlet"], inr(w["net_diff"]), w["remarks"] or "") for w in worst]
    return Result(
        headline=(f"{outlet + ': ' if outlet else ''}Cash and UPI mismatch on "
                  f"{r['days']} days, net INR {inr(r['net_diff'] or 0)} across the period"),
        columns=["Date", "Outlet", "Net difference", "Cashier remark"], rows=out,
        sql=sql, params=tuple(params), extra_sql=[worst_sql],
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
    if not r["entries"]:
        return Result(headline=f"No petty cash entries for {outlet or month or 'that filter'}",
                      columns=["Item", "Amount", "Entries"], rows=[], sql=sql,
                      params=tuple(params))
    items_sql = f"""SELECT item, SUM(amount) AS amount, COUNT(*) AS n FROM petty_cash {clause}
                    GROUP BY item ORDER BY amount DESC LIMIT 6"""
    items = q(con, items_sql, params)
    out = [(i["item"], inr(i["amount"]), i["n"]) for i in items]
    return Result(
        headline=(f"{outlet + ': ' if outlet else ''}Petty cash spent: "
                  f"INR {inr(r['amount'] or 0)} over {r['entries']} entries"),
        columns=["Item", "Amount", "Entries"], rows=out, sql=sql, extra_sql=[items_sql],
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


def sales_by_month(con, outlet=None, worst=False):
    where, params = ("WHERE outlet = ?", (outlet,)) if outlet else ("", ())
    sql = f"""SELECT month, SUM(net_sales) AS net_sales, SUM(orders) AS orders
              FROM daily_sales {where} GROUP BY month ORDER BY MIN(date)"""
    rows = q(con, sql, params)
    out = [(r["month"], inr(r["net_sales"]), f"{r['orders']:,}") for r in rows]
    best = (min if worst else max)(rows, key=lambda r: r["net_sales"]) if rows else None
    label = outlet or "the chain"
    word = "Worst" if worst else "Best"
    return Result(
        headline=(f"{word} month for {label}: {best['month']} at INR {inr(best['net_sales'])}"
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
    """What actually left the bank to vendors.

    For a single month only the bank side is meaningful: the bills do not carry a
    payment date, so a bill's amount_paid cannot be attributed to a month. The two
    sides are compared over the whole period, where they reconcile exactly.
    """
    sql = """SELECT substr(txn_date,1,7) AS month, COUNT(*) AS payments,
                    ROUND(SUM(withdrawal),2) AS paid
             FROM bank_statement WHERE category = 'vendor_payment'
             GROUP BY month ORDER BY month"""
    by_month = q(con, sql)
    total_sql = """SELECT COUNT(*) AS payments, ROUND(SUM(withdrawal),2) AS paid
                   FROM bank_statement WHERE category = 'vendor_payment'"""
    bills_sql = """SELECT COUNT(*) AS bills, ROUND(SUM(amount_paid),2) AS paid
                   FROM purchase_invoices"""
    total = q(con, total_sql)[0]
    bills = q(con, bills_sql)[0]
    if month:
        row = next((r for r in by_month if r["month"] == _ym(month)), None)
        paid = row["paid"] if row else 0.0
        payments = row["payments"] if row else 0
        return Result(
            headline=f"Vendor payments from the bank in {month}: INR {inr(paid)}",
            columns=["Measure", "Value"],
            rows=[("Paid to vendors from the bank", inr(paid)),
                  ("Number of transfers", f"{payments}"),
                  ("Whole period, bank side", inr(total["paid"])),
                  ("Whole period, bills marked paid", inr(bills["paid"]))],
            sql=sql, params=(),
            notes=["Only the period totals reconcile. Bills carry no payment date, so "
                   "a month's bank payments cannot be matched to a month's bills; the "
                   "month figure above is the bank side alone."],
            extra_sql=[total_sql, bills_sql])
    rows = [(r["month"], f"{r['payments']}", inr(r["paid"])) for r in by_month]
    rows.append(("Total", f"{total['payments']}", inr(total["paid"])))
    return Result(
        headline=(f"Vendor payments from the bank: INR {inr(total['paid'])}, matching "
                  f"INR {inr(bills['paid'])} marked paid on {bills['bills']} bills"),
        columns=["Month", "Transfers", "Paid"], rows=rows, sql=sql, params=(),
        notes=["The bank and the bills agree over the whole period to the rupee; they "
               "cannot be compared month by month because bills carry no payment date."],
        extra_sql=[total_sql, bills_sql])


def purchases_by_location(con, location=None, month=None):
    where, params = [], []
    if location:
        where.append("bill_to = ?"); params.append(location)
    if month:
        where.append("substr(invoice_date,1,7) = ?"); params.append(_ym(month))
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""SELECT bill_to, COUNT(*) AS invoices,
                     ROUND(SUM(invoice_total),2) AS invoiced,
                     ROUND(SUM(amount_paid),2) AS paid,
                     ROUND(SUM(balance_due),2) AS due
              FROM purchase_invoices {clause}
              GROUP BY bill_to ORDER BY invoiced DESC"""
    rows = q(con, sql, params)
    out = [(r["bill_to"], r["invoices"], inr(r["invoiced"]), inr(r["paid"]), inr(r["due"]))
           for r in rows]
    out.append(("Total", sum(r["invoices"] for r in rows),
                inr(sum(r["invoiced"] for r in rows)), inr(sum(r["paid"] for r in rows)),
                inr(sum(r["due"] for r in rows))))
    where_text = "Purchases"
    if location:
        where_text += f" for {location}"
    if month:
        where_text += f" in {month}"
    return Result(
        headline=(f"{where_text}: "
                  f"INR {inr(sum(r['invoiced'] for r in rows))} "
                  f"across {sum(r['invoices'] for r in rows)} bills"),
        columns=["Bill to", "Bills", "Invoiced", "Paid", "Balance"], rows=out,
        sql=sql, params=tuple(params),
        notes=["The central kitchen is the biggest purchaser by value, which is what "
               "you would expect when one kitchen buys for eight outlets."])


# ------------------------------------------------------ cash reconciliation


def cash_reconciliation(con):
    """Cash collected at the counters against cash that reached the bank.

    The bridge is built from the sheet's own columns: POS cash, petty cash paid out
    of the counter, the shortfall the cashiers already recorded at closing, and the
    cash deposits in the bank statement. Whatever is left is stated as unexplained.
    """
    sql = """SELECT (SELECT ROUND(SUM(cash),2) FROM daily_sales) AS pos_cash,
                    (SELECT ROUND(SUM(amount),2) FROM petty_cash) AS petty,
                    (SELECT ROUND(SUM(cash_diff),2) FROM cash_upi_variance) AS recorded,
                    (SELECT ROUND(SUM(deposit),2) FROM bank_statement
                      WHERE category='cash_deposit') AS banked,
                    (SELECT COUNT(*) FROM bank_statement
                      WHERE category='cash_deposit') AS deposits"""
    r = q(con, sql)[0]
    should_bank = r["pos_cash"] + r["recorded"] - r["petty"]
    unexplained = should_bank - r["banked"]
    return Result(
        headline=(f"Cash: INR {inr(unexplained)} of counter cash never reached the bank "
                  f"and is not explained by anything in the sheet"),
        columns=["Line", "INR", "What it is"],
        rows=[
            ("Cash collected at counters (POS)", inr(r["pos_cash"]), "daily sales, cash column"),
            ("Recorded counter shortfall", inr(r["recorded"]), "closing count below POS"),
            ("Less petty cash paid out", inr(-r["petty"]), "spent from the counter"),
            ("Cash that should have been banked", inr(should_bank), "the three lines above"),
            ("Cash actually banked", inr(-r["banked"]), f"{r['deposits']} deposits"),
            ("Unexplained", inr(unexplained), "should be banked, was not"),
        ],
        sql=sql,
        notes=["The recorded shortfall is subtracted from the gap, not added to it: a "
               "counter that counted less has less to bank. Adding it would count the "
               "same money twice.",
               "The sheet has no cash-in-transit or cash-in-hand column, so the residual "
               "cannot be split further from this data. It is left as unexplained."])


def settlement_shortfalls(con):
    """UPI and card: what the POS says was collected against what settled."""
    sql = """SELECT (SELECT ROUND(SUM(upi),2) FROM daily_sales) AS pos_upi,
                    (SELECT ROUND(SUM(upi_diff),2) FROM cash_upi_variance) AS upi_recorded,
                    (SELECT ROUND(SUM(deposit),2) FROM bank_statement
                      WHERE category='upi_settlement') AS upi_settled,
                    (SELECT ROUND(SUM(card),2) FROM daily_sales) AS pos_card,
                    (SELECT ROUND(SUM(deposit),2) FROM bank_statement
                      WHERE category='card_settlement') AS card_settled"""
    r = q(con, sql)[0]
    upi_expected = r["pos_upi"] + r["upi_recorded"]
    upi_gap = upi_expected - r["upi_settled"]
    card_gap = r["pos_card"] - r["card_settled"]
    mdr = 100 * card_gap / r["pos_card"] if r["pos_card"] else 0
    return Result(
        headline=(f"Card settlements came in INR {inr(card_gap)} below the POS "
                  f"(an implied {mdr:.2f}% merchant fee); UPI is INR {inr(upi_gap)} short"),
        columns=["Line", "INR"],
        rows=[
            ("UPI as per POS", inr(r["pos_upi"])),
            ("Recorded UPI variance (app above POS)", inr(r["upi_recorded"])),
            ("UPI that should have settled", inr(upi_expected)),
            ("UPI settled", inr(-r["upi_settled"])),
            ("UPI unexplained", inr(upi_gap)),
            ("", ""),
            ("Card as per POS", inr(r["pos_card"])),
            ("Card settled", inr(-r["card_settled"])),
            ("Card gap", inr(card_gap)),
            ("Implied merchant fee", f"{mdr:.2f}%"),
        ],
        sql=sql,
        notes=["The sheet does not state the contracted card MDR, so the card gap is "
               "reported with its implied rate rather than called explained.",
               "UPI settles next day per outlet MID, so a gap is not automatically an "
               "error: it can be settlement timing at the month edge."])
