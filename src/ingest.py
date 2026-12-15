"""Load the client's finance pack (data/*.csv) into SQLite.

The CSVs in data/ are a straight copy of the Google Sheet the client supplied
("Restaurant chain dummy data Sep-Nov 2026"). Nothing is invented here: this
module only cleans and types what the sheet already says, and every cleaning
rule below is written down in README.md.

Run:  python3 src/ingest.py
"""
from __future__ import annotations

import csv
import datetime as dt
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB_PATH = ROOT / "db" / "namma.db"
SCHEMA = Path(__file__).resolve().parent / "schema.sql"

# ---------------------------------------------------------------- helpers

DATE_FORMATS = ("%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d")


def parse_date(value):
    """The sheet mixes four date formats in one column (see README).

    All four are day-first: the raw data contains 17-09-2026 and 24/09/26, which
    cannot be month-first, so day-first is the only reading that fits.
    """
    s = (value or "").strip()
    if not s:
        return None
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"unparseable date: {s!r}")


def money(value):
    s = str(value or "").strip().replace(",", "").replace("\u20b9", "")
    if s in ("", "-", "None"):
        return 0.0
    return float(s)


def integer(value):
    s = str(value or "").strip().replace(",", "")
    if s in ("", "-", "None"):
        return 0
    return int(float(s))


def month_of(iso_date):
    d = dt.date.fromisoformat(iso_date)
    return d.strftime("%b-%Y")


# Outlet names are not spelled the same way on every tab. This map is the only
# place spelling is normalised; every alias below appears in the raw data.
OUTLET_ALIASES = {
    "blr01": "Koramangala", "blr02": "Indiranagar", "blr03": "HSR Layout",
    "blr04": "Whitefield", "blr05": "Jayanagar", "blr06": "JP Nagar",
    "blr07": "Malleshwaram", "blr08": "Electronic City",
    "koramangala": "Koramangala", "kormangala": "Koramangala",
    "indiranagar": "Indiranagar", "indira nagar": "Indiranagar",
    "hsr layout": "HSR Layout", "hsr": "HSR Layout",
    "whitefield": "Whitefield", "jayanagar": "Jayanagar",
    "jp nagar": "JP Nagar", "malleshwaram": "Malleshwaram",
    "malleswaram": "Malleshwaram", "electronic city": "Electronic City",
    "ck": "Central Kitchen - Bommasandra",
    "central kitchen": "Central Kitchen - Bommasandra",
    "central kitchen - bommasandra": "Central Kitchen - Bommasandra",
    "staff canteen": "Staff Canteen (CK)", "staff canteen (ck)": "Staff Canteen (CK)",
}


def outlet_name(raw):
    key = re.sub(r"\s+", " ", str(raw or "").strip().lower())
    return OUTLET_ALIASES.get(key, str(raw or "").strip())


def norm_name(raw):
    """Loose key for matching a name across tabs: case, punctuation, spacing."""
    s = str(raw or "").lower()
    s = s.replace("&", " and ")
    s = re.sub(r"\b(pvt|private|ltd|limited|co|company|llp|enterprises|traders)\b", " ", s)
    s = re.sub(r"\b(sri|shri|shree)\b", "sri", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def read_csv(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header = [h.strip() for h in rows[0]]
    body = [r for r in rows[1:] if any(str(c).strip() for c in r)]
    return header, body


def col(header, row, name):
    """Read a column by header name, tolerating short rows."""
    try:
        i = header.index(name)
    except ValueError:
        return ""
    return row[i] if i < len(row) else ""


# ---------------------------------------------------------------- loaders


def load_outlets(cur):
    header, body = read_csv("outlets.csv")
    for row in body:
        code = str(col(header, row, "Outlet code")).strip()
        if not code:
            continue
        cur.execute(
            "INSERT OR REPLACE INTO outlets VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                code, outlet_name(code), col(header, row, "Address"),
                col(header, row, "Format"), integer(col(header, row, "Seats")),
                str(col(header, row, "Swiggy restaurant ID")),
                str(col(header, row, "Zomato restaurant ID")),
                str(col(header, row, "UPI MID")), str(col(header, row, "Card MID")),
                col(header, row, "Outlet manager"), col(header, row, "Cashiers"),
                col(header, row, "POS"),
            ),
        )
    return len(body)


def load_daily_sales(cur):
    header, body = read_csv("daily_sales.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        date = parse_date(col(header, row, "Date"))
        if not date:
            continue
        code = str(col(header, row, "Outlet code")).strip()
        cur.execute(
            "INSERT INTO daily_sales VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                date, col(header, row, "Day"), month_of(date), code,
                outlet_name(col(header, row, "Outlet") or code),
                str(col(header, row, "Channel")).strip(),
                integer(col(header, row, "Orders")),
                money(col(header, row, "Gross sales")),
                money(col(header, row, "Discounts")),
                money(col(header, row, "Loyalty redeemed")),
                money(col(header, row, "Net sales")),
                money(col(header, row, "GST @5%")),
                money(col(header, row, "Total billed")),
                money(col(header, row, "Cash")),
                money(col(header, row, "UPI")),
                money(col(header, row, "Card")),
                money(col(header, row, "Collected by aggregator / on credit")),
                money(col(header, row, "Aggregator commission")),
                money(col(header, row, "GST on commission")),
                money(col(header, row, "Penalties")),
                i,
            ),
        )
        n += 1
    return n


def load_payouts(cur):
    header, body = read_csv("aggregator_payouts.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        sid = str(col(header, row, "Settlement ID")).strip()
        if not sid:
            continue
        cur.execute(
            "INSERT OR REPLACE INTO payouts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid, col(header, row, "Aggregator"),
                str(col(header, row, "Restaurant ID")).strip(),
                parse_date(col(header, row, "Period from")),
                parse_date(col(header, row, "Period to")),
                integer(col(header, row, "Orders")),
                money(col(header, row, "Net order value")),
                money(col(header, row, "Commission")),
                money(col(header, row, "GST on commission (18%)")),
                money(col(header, row, "Penalties")),
                money(col(header, row, "Ads / promotions")),
                money(col(header, row, "TDS 194-O")),
                money(col(header, row, "Payout expected")),
                parse_date(col(header, row, "Payout date")),
                i,
            ),
        )
        n += 1
    return n


def match_payouts(cur):
    """Pair each settlement with the bank credit that paid it.

    Settlement-level, not date-level: the aggregator pays one credit per settlement
    on the payout date, so a settlement either has a credit, has one that arrived
    light, or has none. Exact amounts are matched first, then the nearest credit
    within 10% of the settlement value, so a credit that came in short still pairs
    with the settlement it belongs to instead of shifting onto its neighbour.
    """
    settlements = {}
    for sid, agg, date, expected in cur.execute(
            "SELECT settlement_id, aggregator, payout_date, payout_expected FROM payouts"):
        settlements.setdefault((agg, date), []).append((expected, sid))
    credits = {}
    for agg, date, amount in cur.execute(
            "SELECT party, txn_date, deposit FROM bank_statement "
            "WHERE category = 'aggregator_receipt'"):
        credits.setdefault((agg, date), []).append(amount)

    for key, rows in settlements.items():
        rows.sort()
        available = sorted(credits.get(key, []))
        used = [False] * len(available)
        picked = {}
        # Pass 1: exact amounts. A credit that matches a settlement to the paisa is
        # that settlement's credit, so every exact pair is made before any guess.
        for expected, sid in rows:
            for i, amount in enumerate(available):
                if not used[i] and abs(amount - expected) < 0.01:
                    used[i] = True
                    picked[sid] = i
                    break
        # Pass 2: whatever is left, take the nearest credit within 10% of the value.
        # That is a credit that arrived light, not a different settlement's money.
        for expected, sid in rows:
            if sid in picked:
                continue
            best = None
            for i, amount in enumerate(available):
                if not used[i] and abs(amount - expected) < expected * 0.10:
                    if best is None or abs(available[best] - expected) > abs(amount - expected):
                        best = i
            if best is not None:
                used[best] = True
                picked[sid] = best
        for expected, sid in rows:
            if sid in picked:
                received = available[picked[sid]]
                cur.execute("INSERT INTO payout_receipts VALUES (?,?,?,?,?,?,1)",
                            (sid, key[0], key[1], expected, received, expected - received))
            else:
                cur.execute("INSERT INTO payout_receipts VALUES (?,?,?,?,?,?,0)",
                            (sid, key[0], key[1], expected, None, expected))


def load_vendors(cur):
    header, body = read_csv("vendors.csv")
    for row in body:
        vid = str(col(header, row, "Vendor ID")).strip()
        if not vid:
            continue
        cur.execute(
            "INSERT OR REPLACE INTO vendors VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                vid, col(header, row, "Vendor name"), col(header, row, "Category"),
                col(header, row, "Status"), col(header, row, "GSTIN"),
                col(header, row, "Area"), integer(col(header, row, "Credit days")),
                col(header, row, "Contact person"), col(header, row, "Phone"),
                col(header, row, "Bank"), col(header, row, "Account no"),
                parse_date(col(header, row, "Onboarded on")),
            ),
        )
    return len(body)


def load_purchase_invoices(cur):
    header, body = read_csv("purchase_invoices.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        raw_date = str(col(header, row, "Invoice date")).strip()
        if not str(col(header, row, "Vendor invoice no")).strip():
            continue
        bill_to = str(col(header, row, "Bill to")).strip()
        cur.execute(
            "INSERT INTO purchase_invoices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(col(header, row, "Vendor invoice no")).strip(),
                parse_date(raw_date), raw_date,
                str(col(header, row, "Vendor ID")).strip(),
                col(header, row, "Vendor name (as on bill)"),
                col(header, row, "Vendor GSTIN"), bill_to,
                outlet_name(bill_to),
                col(header, row, "Category"), col(header, row, "Description"),
                money(col(header, row, "Taxable value")),
                float(str(col(header, row, "GST rate") or 0) or 0),
                money(col(header, row, "CGST")), money(col(header, row, "SGST")),
                money(col(header, row, "IGST")), money(col(header, row, "Invoice total")),
                parse_date(col(header, row, "Due date")),
                money(col(header, row, "Amount paid")),
                money(col(header, row, "Balance due")),
                col(header, row, "Payment status"), col(header, row, "Payment ref"),
                i,
            ),
        )
        n += 1
    return n


def load_catering(cur):
    header, body = read_csv("catering_invoices.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        inv = str(col(header, row, "Invoice no")).strip()
        if not inv:
            continue
        cur.execute(
            "INSERT OR REPLACE INTO catering_invoices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                inv, parse_date(col(header, row, "Invoice date")),
                parse_date(col(header, row, "Event date")), col(header, row, "Client"),
                outlet_name(col(header, row, "Billed by outlet")),
                integer(col(header, row, "Pax")), money(col(header, row, "Rate per plate")),
                money(col(header, row, "Gross")), money(col(header, row, "Discount")),
                money(col(header, row, "Net")), money(col(header, row, "GST @5%")),
                money(col(header, row, "Invoice total")),
                integer(col(header, row, "Credit days")),
                parse_date(col(header, row, "Due date")), i,
            ),
        )
        n += 1
    return n


def load_petty_cash(cur):
    header, body = read_csv("petty_cash.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        date = parse_date(col(header, row, "Date"))
        if not date:
            continue
        raw_outlet = str(col(header, row, "Outlet")).strip()
        cur.execute(
            "INSERT INTO petty_cash VALUES (?,?,?,?,?,?,?,?,?)",
            (
                date, raw_outlet, outlet_name(raw_outlet), col(header, row, "Item"),
                col(header, row, "Paid to"), money(col(header, row, "Amount")),
                col(header, row, "Bill available"), col(header, row, "Paid by (cashier)"), i,
            ),
        )
        n += 1
    return n


def load_variance(cur):
    header, body = read_csv("cash_upi_variance.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        date = parse_date(col(header, row, "Date"))
        if not date:
            continue
        raw_outlet = str(col(header, row, "Outlet")).strip()
        cur.execute(
            "INSERT INTO cash_upi_variance VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                date, raw_outlet, outlet_name(raw_outlet), col(header, row, "Cashier"),
                money(col(header, row, "Cash as per POS")),
                money(col(header, row, "UPI as per POS")),
                money(col(header, row, "Cash counted at closing")),
                money(col(header, row, "UPI as per payment app report")),
                money(col(header, row, "Cash difference")),
                money(col(header, row, "UPI difference")),
                money(col(header, row, "Net difference")),
                col(header, row, "Cashier remarks"), i,
            ),
        )
        n += 1
    return n


def load_bank_accounts(cur):
    header, body = read_csv("bank_accounts.csv")
    for row in body:
        cur.execute(
            "INSERT INTO bank_accounts VALUES (?,?,?,?,?,?,?,?)",
            (
                col(header, row, "Account"), col(header, row, "Bank"),
                col(header, row, "Branch"), col(header, row, "Account no"),
                col(header, row, "IFSC"), col(header, row, "Type"),
                col(header, row, "Used for"),
                money(col(header, row, "Opening balance 1 Sep 2026")),
            ),
        )
    return len(body)


def load_payables_tab(cur):
    header, body = read_csv("vendor_payables.csv")
    start = 0
    for i, row in enumerate(body):
        if row and str(row[0]).strip() == "Vendor ID":
            start = i + 1
            break
    n = 0
    for row in body[start:]:
        if not row or not str(row[0]).strip().startswith("V"):
            continue
        cur.execute(
            "INSERT INTO vendor_payables VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(row[0]).strip(), row[1], row[2], integer(row[3]), integer(row[4]),
                money(row[5]), money(row[6]), money(row[7]), money(row[8]),
                money(row[9]), money(row[10]), money(row[11]), money(row[12]),
            ),
        )
        n += 1
    return n


# Bank narrations are cut short by the bank, so classification is by prefix and
# by the MID / outlet code / party name that survives inside the narration.
MID_TO_OUTLET = {}


def classify(narration):
    n = narration.upper()
    outlet = None
    for mid, name in MID_TO_OUTLET.items():
        if mid in n:
            outlet = name
            break
    if "OPENING BALANCE" in n:
        return "opening", "", None
    if "BULK SALARY" in n:
        return "salary", "", None
    if n.startswith("MERCHANT SETTL"):
        return "card_settlement", "", outlet
    if n.startswith("UPI SETTLEMENT"):
        return "upi_settlement", "", outlet
    if n.startswith("CASH DEP"):
        m = re.search(r"-\s*(BLR0\d)", n)
        if m:
            outlet = OUTLET_ALIASES.get(m.group(1).lower())
        return "cash_deposit", "", outlet
    if "SWIGGY" in n:
        return "aggregator_receipt", "Swiggy", None
    if "ZOMATO" in n:
        return "aggregator_receipt", "Zomato", None
    if "NEFT CR" in n:
        party = n.split("NEFT CR-", 1)[1].split("-")[0].strip()
        return "client_receipt", party, None
    if "RENT" in n:
        return "rent", "", outlet
    if n.startswith("BILLPAY"):
        return "power", "BESCOM", outlet
    if n.startswith("GST CHALLAN"):
        return "gst", "", None
    if n.startswith("CHGS"):
        return "bank_charges", "", None
    if n.startswith(("IMPS DR", "RTGS DR", "NEFT DR")):
        party = re.split(r"-(?:INV-?)?", n, maxsplit=1)
        party = n.split("-", 1)[1].split("-")[0].strip() if "-" in n else ""
        return "vendor_payment", party, None
    return "other", "", None


def load_bank_statement(cur):
    header, body = read_csv("bank_statement.csv")
    n = 0
    for i, row in enumerate(body, start=2):
        date = parse_date(col(header, row, "Txn date"))
        if not date:
            continue
        narration = str(col(header, row, "Narration")).strip()
        category, party, outlet = classify(narration)
        cur.execute(
            "INSERT INTO bank_statement VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                i, date, parse_date(col(header, row, "Value date")), narration,
                col(header, row, "Ref no"),
                money(col(header, row, "Withdrawal (Dr)")),
                money(col(header, row, "Deposit (Cr)")),
                money(col(header, row, "Balance")),
                category, party, outlet,
            ),
        )
        n += 1
    return n


# ---------------------------------------------------------------- quality


def record_quality(cur):
    """Things that are genuinely untidy in the sheet, counted rather than guessed."""
    def add(kind, detail, count, example=""):
        cur.execute("INSERT INTO data_quality VALUES (?,?,?,?)", (kind, detail, count, example))

    cur.execute(
        "SELECT COUNT(*), MIN(invoice_date_raw) FROM purchase_invoices "
        "WHERE invoice_date_raw NOT LIKE '__-___-____'"
    )
    count, example = cur.fetchone()
    add("date_formats", "purchase invoice dates use 4 different formats in one column", count, example or "")

    cur.execute("SELECT COUNT(*) FROM purchase_invoices WHERE vendor_name_bill NOT IN "
                "(SELECT name FROM vendors)")
    add("name_variants", "vendor name on the bill differs from the vendor master "
        "(matched by Vendor ID, not by name)", cur.fetchone()[0], "Shree Balaji vs Shree Balaji Cleaning Supplies Co.")

    cur.execute("SELECT COUNT(*) FROM petty_cash WHERE outlet_raw IN (SELECT code FROM outlets)")
    add("name_variants", "petty cash rows that carry an outlet code instead of a name", cur.fetchone()[0], "BLR01")

    cur.execute("SELECT COUNT(*) FROM cash_upi_variance WHERE outlet_raw <> outlet")
    add("name_variants", "cash-UPI variance rows with a misspelt outlet name", cur.fetchone()[0], "Indira Nagar")

    cur.execute("SELECT COUNT(*) FROM vendors WHERE status='Inactive'")
    add("blanks", "inactive vendors in the master (kept, excluded from payables)", cur.fetchone()[0], "")

    cur.execute("SELECT COUNT(*) FROM purchase_invoices WHERE gstin=''")
    add("blanks", "purchase invoices with no vendor GSTIN", cur.fetchone()[0], "")

    cur.execute("SELECT COUNT(*) FROM purchase_invoices WHERE payment_ref='' AND status='Paid'")
    add("blanks", "bills marked Paid with no payment reference", cur.fetchone()[0], "")

    cur.execute("SELECT COUNT(*) FROM bank_statement WHERE withdrawal=0 AND deposit=0")
    add("blanks", "bank rows with neither a debit nor a credit", cur.fetchone()[0], "")

    cur.execute("SELECT COUNT(*) FROM daily_sales WHERE on_credit > 0 AND channel IN ('Dine-in','Takeaway')")
    add("odd_values", "walk-in rows with an amount sitting in the on-credit column", cur.fetchone()[0], "")


# ---------------------------------------------------------------- main


def build(db_path=DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    cur.executescript(SCHEMA.read_text())

    counts = {
        "outlets": load_outlets(cur),
        "daily_sales": load_daily_sales(cur),
        "payouts": load_payouts(cur),
        "vendors": load_vendors(cur),
        "purchase_invoices": load_purchase_invoices(cur),
        "catering_invoices": load_catering(cur),
        "petty_cash": load_petty_cash(cur),
        "cash_upi_variance": load_variance(cur),
        "bank_accounts": load_bank_accounts(cur),
        "vendor_payables": load_payables_tab(cur),
    }
    # MIDs live in the outlet master and appear inside bank narrations.
    for code, name, upi_mid, card_mid in cur.execute(
            "SELECT code, name, upi_mid, card_mid FROM outlets"):
        for mid in (upi_mid, card_mid):
            if mid:
                MID_TO_OUTLET[mid] = name
    counts["bank_statement"] = load_bank_statement(cur)
    match_payouts(cur)
    record_quality(cur)
    con.commit()
    con.close()
    return counts


if __name__ == "__main__":
    print(build())
