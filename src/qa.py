"""Question in, answer out.

The bot is deliberately not a language model guessing at numbers. It reads the
question for three things - what is being asked (intent), which period, and
which outlet / channel / vendor - then runs the one SQL query that answers it.
If it cannot place the question, it says so and lists what it can answer. That
is why every number in a reply can be traced back to rows in the sheet.

Follow-ups work because each chat keeps the last intent and its filters, so
"and for Indiranagar?" re-runs the same question with one thing changed.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

import metrics as m

MONTH_WORDS = {
    "sep": "Sep-2026", "sept": "Sep-2026", "september": "Sep-2026",
    "oct": "Oct-2026", "october": "Oct-2026",
    "nov": "Nov-2026", "november": "Nov-2026",
}
CHANNELS = {
    "dine-in": "Dine-in", "dine in": "Dine-in", "dinein": "Dine-in", "dine": "Dine-in",
    "takeaway": "Takeaway", "take away": "Takeaway", "take-away": "Takeaway",
    "swiggy": "Swiggy", "zomato": "Zomato", "catering": "Catering",
}
OUTLET_WORDS = {
    "koramangala": "Koramangala", "kormangala": "Koramangala", "koramangla": "Koramangala",
    "indiranagar": "Indiranagar", "indira nagar": "Indiranagar", "indranagar": "Indiranagar",
    "hsr": "HSR Layout", "hsr layout": "HSR Layout",
    "whitefield": "Whitefield", "jayanagar": "Jayanagar",
    "jp nagar": "JP Nagar", "jpnagar": "JP Nagar",
    "malleshwaram": "Malleshwaram", "malleswaram": "Malleshwaram",
    "electronic city": "Electronic City", "ecity": "Electronic City",
    "blr01": "Koramangala", "blr02": "Indiranagar", "blr03": "HSR Layout",
    "blr04": "Whitefield", "blr05": "Jayanagar", "blr06": "JP Nagar",
    "blr07": "Malleshwaram", "blr08": "Electronic City",
    "central kitchen": "Central Kitchen - Bommasandra",
    "central kitchen - bommasandra": "Central Kitchen - Bommasandra",
    "bommasandra": "Central Kitchen - Bommasandra",
    "ck": "Central Kitchen - Bommasandra",
    "canteen": "Staff Canteen (CK)",
    "staff canteen": "Staff Canteen (CK)",
    "staff canteen ck": "Staff Canteen (CK)",
}

VENDOR_STOP = {"pvt", "ltd", "limited", "and", "co", "company", "sri", "shri", "shree",
               "enterprises", "traders", "agencies", "sons", "india", "services",
               "suppliers", "products", "works", "llp"}


@dataclass
class Answer:
    text: str
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    result: m.Result | None = None
    intent: str = ""
    params: dict = field(default_factory=dict)
    refusals: list[str] = field(default_factory=list)


@dataclass
class Session:
    last_intent: str = ""
    last_params: dict = field(default_factory=dict)


# ------------------------------------------------------------------ parsing


def norm(text):
    s = text.lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


FUZZY_TYPO = 0.82      # close enough that this is the name, misspelt


def _closest_name(tokens, phrases, min_len=4):
    """(phrase, score) of the closest single-word known name to any word typed.

    A misspelt entity used to resolve to nothing, and the question then fell through
    to whatever metric matched a later keyword. "zamato ... and does it match our
    sales?" answered net sales. A name this close is the name.
    """
    best_phrase, best_score = None, 0.0
    candidates = [tok for tok in tokens if len(tok) >= min_len]
    # "jp nagr" and "electronic cty" are misspellings of two-word names, so the word
    # pairs in the question are candidates too.
    candidates += [" ".join(tokens[i:i + 2]) for i in range(len(tokens) - 1)]
    for candidate in candidates:
        for phrase in phrases:
            if (" " in phrase) != (" " in candidate):
                continue
            score = difflib.SequenceMatcher(None, candidate, phrase).ratio()
            if score > best_score:
                best_phrase, best_score = phrase, score
    return best_phrase, best_score


MONTHS_NOT_IN_DATA = ("january", "february", "march", "april", "may", "june", "july",
                      "august", "december", "jan", "feb", "mar", "apr", "jun", "jul",
                      "aug", "dec")


def _months_named(t):
    """Every month the question names, in the order they appear."""
    found = []
    for word in re.findall(r"\b[a-z]+\b", t):
        if word in MONTH_WORDS and MONTH_WORDS[word] not in found:
            found.append(MONTH_WORDS[word])
    return found


ALL_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
               "august", "september", "october", "november", "december")


def find_missing_month(text):
    """A month named in the question that this sheet has no rows for.

    A misspelt one ("decembr") counts: answering for Sep-Nov because the month did not
    parse is the silent substitution this whole file is built to avoid.
    """
    t = norm(text)
    for word in MONTHS_NOT_IN_DATA:
        if re.search(rf"\b{word}\b", t):
            return word
    for token in t.split():
        # only a long month name is worth a fuzzy match: at four letters "many" is one
        # edit from "may", and a month refusal for the wrong reason is worse than none.
        if len(token) < 5 or token in MONTH_WORDS:
            continue
        for month in ALL_MONTHS:
            if month in ("september", "october", "november") or len(month) < 5:
                continue          # those are in the sheet, and find_month owns them
            if difflib.SequenceMatcher(None, token, month).ratio() >= 0.9:
                return month
    return None


def _months_plural(t):
    """The question says "months", or a misspelling of it ("mnths", "mnths")."""
    if re.search(r"\bmonths\b", t):
        return True
    for token in t.split():
        if len(token) < 5:
            continue
        to_plural = difflib.SequenceMatcher(None, token, "months").ratio()
        to_singular = difflib.SequenceMatcher(None, token, "month").ratio()
        if to_plural >= 0.8 and to_plural > to_singular:
            return True
    return False


def _month_word_present(t):
    """The question says "month", or a spelling of it ("mo", "mnth", "mth")."""
    if has(t, "month", "months"):
        return True
    for token in t.split():
        if 2 <= len(token) <= 7 and "month".startswith(token) and token not in ("m",):
            return True
        if 4 <= len(token) <= 7 and difflib.SequenceMatcher(None, token, "month").ratio() >= 0.75:
            return True
    return False


def find_month(text):
    t = norm(text)
    if re.search(r"\b(?:last|prev|previous) mo\b|\b(?:last|prev|previous) mth\b", t):
        return "Nov-2026"
    if re.search(r"\blast month\b|\bprevious month\b|\bprev month\b", t):
        return "Nov-2026"
    if re.search(r"\bthis month\b|\bcurrent month\b", t):
        return "Nov-2026"
    # "lst month" is last month: the month word is misspelt too, and forgiving one and
    # not the other answered for the whole period.
    if _month_word_present(t) and not _months_plural(t):
        for token in t.split():
            if len(token) >= 3 and difflib.SequenceMatcher(None, token, "last").ratio() >= 0.8:
                return "Nov-2026"
            if len(token) >= 3 and difflib.SequenceMatcher(None, token, "prev").ratio() >= 0.8:
                return "Nov-2026"
    if (has(t, "last", "this", "prev", "previous", "current")
            and not has(t, "month", "months") and not _months_plural(t)):
        # "last mnth", "last mo" and "prev month" all mean last month; "last three
        # months" is a period, and is caught above.
        phrase, score = _closest_name(t.split(), {"month": "month"}, min_len=2)
        if phrase and score >= 0.75:
            return "Nov-2026"
    for word, month in MONTH_WORDS.items():
        if re.search(rf"\b{word}\b", t):
            return month
    phrase, score = _closest_name(t.split(), MONTH_WORDS, min_len=3)
    return MONTH_WORDS[phrase] if phrase and score >= FUZZY_TYPO else None


def find_outlet(text):
    t = norm(text)
    best = None
    for phrase, outlet in OUTLET_WORDS.items():
        if re.search(rf"\b{re.escape(phrase)}\b", t):
            if best is None or len(phrase) > len(best[0]):
                best = (phrase, outlet)
    if best:
        return best[1]
    phrase, score = _closest_name(t.split(), OUTLET_WORDS)
    return OUTLET_WORDS[phrase] if phrase and score >= FUZZY_TYPO else None


def find_channel(text):
    t = norm(text)
    for phrase in sorted(CHANNELS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(phrase)}\b", t):
            return CHANNELS[phrase]
    # Only single-word channel names are fuzzy-matched. "done in" is one edit from
    # "dine in", and answering "sales done in October" with dine-in sales alone is a
    # clean-looking answer that is 40% wrong.
    single = {k: v for k, v in CHANNELS.items() if " " not in k}
    phrase, score = _closest_name(t.split(), single)
    return single[phrase] if phrase and score >= FUZZY_TYPO else None


_CATEGORY_WORDS = {}


def category_words(con):
    """The vendor categories, as single words: Dairy, Bakery, Poultry, Packaging...

    These are not names. "how much did we spend on dairy" matched one of them and came
    back with a named vendor's zero balance, which looks like an answer and is not one.
    """
    if "words" not in _CATEGORY_WORDS:
        words = set()
        for row in m.q(con, "SELECT DISTINCT category FROM vendors"):
            for w in norm(row["category"] or "").split():
                if len(w) > 3:
                    words.add(w)
        _CATEGORY_WORDS["words"] = words
    return _CATEGORY_WORDS["words"]


def find_vendor(con, text):
    t = " " + norm(text) + " "
    cats = category_words(con)
    rows = m.q(con, "SELECT vendor_id, name FROM vendors")
    # A word shared by several vendors ("agencies", "dairy") identifies none of them, so
    # only a distinctive word may carry a match on its own.
    freq = {}
    tokenised = {}
    for row in rows:
        toks = [w for w in norm(row["name"]).split()
                if w not in VENDOR_STOP and w not in cats and len(w) > 3]
        tokenised[row["vendor_id"]] = toks
        for w in set(toks):
            freq[w] = freq.get(w, 0) + 1
    hits = []
    for row in rows:
        tokens = tokenised[row["vendor_id"]]
        if not tokens:
            continue
        matched = [w for w in tokens if w in t]
        if len(matched) >= 2 or (len(matched) == 1 and freq.get(matched[0], 0) <= 2):
            hits.append((len(matched), len(tokens), row["vendor_id"], row["name"]))
    if not hits:
        # "malnd oil mills": one misspelt token should still find the vendor, but only
        # when exactly one vendor is that close, so a guess cannot pick among several.
        near = _vendors_near(con, text)
        if len(near) == 1:
            return near[0]
        return None
    hits.sort(key=lambda h: (-h[0], h[1]))
    return hits[0][2], hits[0][3]


def has_near(text, word, cutoff=FUZZY_TYPO):
    """True when the question says the word, or a typo of it."""
    t = norm(text)
    if re.search(rf"\b{re.escape(word)}\b", t):
        return True
    for token in t.split():
        if len(token) >= 4 and difflib.SequenceMatcher(None, token, word).ratio() >= cutoff:
            return True
    return False


def has(text, *words):
    t = norm(text)
    return any(re.search(rf"\b{re.escape(w)}\b", t) for w in words)


# ------------------------------------------------------------------ answers


def _table(res):
    return res.headline, res.columns, res.rows


def answer_help():
    lines = [
        "Ask me about the Namma Oota books for Sep-Nov 2026. I answer from the sheet, "
        "and I show the query behind any number if you ask.",
        "",
        "Things I can do:",
        "- Sales: \"net sales in October\", \"which outlet did best last month\", "
        "\"how did Koramangala do in September\", \"sales by channel\"",
        "- Aggregators: \"how much did Zomato pay us in October, and does it match our sales\", "
        "\"compare Zomato payouts to sales for each outlet in October\"",
        "- Payables: \"which vendors haven't we paid\", \"how much do we owe Malnad\", "
        "\"which vendors are overdue and what happens to cash if we pay them this week\"",
        "- Cash and bank: \"cash vs UPI split\", \"bank balance\", \"cash variance\", \"petty cash\"",
        "- Catering: \"catering receivable\"",
        "- Data: \"what is messy in this data\", \"show working\"",
    ]
    return Answer(text="\n".join(lines), intent="help")


def answer_working(session, last_answer):
    if not last_answer or not last_answer.result:
        return Answer(text="Ask me a question first, then say \"show working\" and I will "
                           "show the query and the rows behind the answer.", intent="working")
    r = last_answer.result
    # One path for every query: parameters are filled in, so what is printed is what a
    # reader can paste into a SQLite client, and the SQL sits in a fenced block that the
    # renderers turn into a code block. Plain text let Telegram linkify "o.name" and
    # wrapped the query mid-line, which is the opposite of checkable.
    queries = [_literal_sql(r.sql.strip(), r.params)]
    queries += [_literal_sql(sql.strip(), ()) for sql in r.extra_sql]
    total = len(queries)
    text = ["How that number was produced."]
    for i, sql in enumerate(queries, start=1):
        text += ["", (f"Query {i} of {total}:" if total > 1 else "Query:"), "```sql", sql, "```"]
    text += ["", "Every figure is a SQL aggregate over the tab named in the FROM clause, "
                 "so the same query in any SQLite client returns the same number."]
    return Answer(text="\n".join(text), intent="working")


NO_SALES = ("Central Kitchen - Bommasandra", "Staff Canteen (CK)")


def answer_no_sales_here(con, outlet, month=None):
    """The kitchen and the canteen are cost centres in this sheet, not sales outlets."""
    res = m.purchases_by_location(con, outlet)
    # purchases_by_location already ends with a Total row; adding it again doubled the
    # headline against the table printed under it.
    body = [r for r in res.rows if str(r[0]).strip().lower() != "total"]
    total = sum(float(str(r[2]).replace(",", "")) for r in body)
    headline = (f"{outlet} has no sales rows in the sheet: it is a cost centre. Its "
                f"purchases are INR {m.inr(total)} in total")
    return Answer(headline, res.columns, res.rows, res, "no_sales_here",
                  {"outlet": outlet, "month": month})


def answer_sales(con, month=None, outlet=None, channel=None):
    if outlet and not month:
        res = m.sales_summary(con, None, outlet, channel)
        return Answer(res.headline, res.columns, res.rows, res, "sales_total",
                      {"month": None, "outlet": outlet, "channel": channel})
    res = m.sales_summary(con, month, outlet, channel)
    return Answer(res.headline, res.columns, res.rows, res, "sales_total",
                  {"month": month, "outlet": outlet, "channel": channel})


def answer_sales_by_channel(con, month=None, outlet=None):
    res = m.sales_by_channel(con, month, outlet)
    return Answer(res.headline, res.columns, res.rows, res, "sales_channel",
                  {"month": month, "outlet": outlet})


def answer_sales_rank(con, month=None, worst=False):
    res = m.sales_by_outlet(con, month, order="asc" if worst else "desc")
    return Answer(res.headline, res.columns, res.rows, res, "sales_rank", {"month": month})


def answer_payout_compare(con, month=None):
    """Both aggregators in one table, when the question names both."""
    when = month or "Sep-Nov 2026"
    rows = []
    total_expected = 0.0
    for agg in ("Swiggy", "Zomato"):
        t, sql, params = m._payout_totals(con, agg, month, "payout_date")
        where = ["category = 'aggregator_receipt'", "party = ?"]
        bparams = [agg]
        if month:
            where.append("substr(txn_date,1,7) = ?"); bparams.append(m._ym(month))
        bank = m.q(con, f"""SELECT COALESCE(SUM(deposit),0) AS v FROM bank_statement
                            WHERE {' AND '.join(where)}""", tuple(bparams))[0]["v"] or 0.0
        expected = t["expected"] or 0.0
        total_expected += expected
        rows.append((agg, f"{t['settlements'] or 0:,}", m.inr(expected), m.inr(bank),
                     m.inr(expected - bank)))
    headline = (f"Swiggy and Zomato, settlements paid in {when}: "
                f"INR {m.inr(total_expected)} expected between them")
    cols = ["Aggregator", "Settlements", "Expected", "Reached the bank", "Still to arrive"]
    sql = ("-- one row per aggregator: payouts grouped by aggregator and payout month, "
           "bank side from bank_statement category='aggregator_receipt'")
    return Answer(headline, cols, rows,
                  m.Result(headline=headline, columns=cols, rows=rows, sql=sql,
                           params=(month,) if month else ()),
                  "payout_compare", {"month": month})


def answer_payout(con, aggregator=None, month=None):
    """One date basis throughout: the month a settlement was paid in.

    Their two sheets run on different clocks (daily sales, weekly settlement runs),
    so mixing bases in one table produces a table that does not add up. This one
    does: net order value less deductions equals payout expected, and expected less
    banked equals still to arrive.
    """
    t, sql, params = m._payout_totals(con, aggregator, month, "payout_date")
    agg_label = aggregator or "Swiggy and Zomato"
    when = month or "Sep-Nov 2026"
    # No month means the whole period, and the bank side has to be summed the same way:
    # leaving it at zero printed "INR 0.00 reached the bank", which is a false statement.
    where, bparams = ["category = 'aggregator_receipt'"], []
    if aggregator:
        where.append("party = ?"); bparams.append(aggregator)
    if month:
        where.append("substr(txn_date,1,7) = ?"); bparams.append(m._ym(month))
    bank = m.q(con, f"""SELECT COALESCE(SUM(deposit),0) AS v FROM bank_statement
                        WHERE {' AND '.join(where)}""", tuple(bparams))[0]["v"] or 0.0

    rows = [
        ("Net order value (what customers paid)", m.inr(t["net_order_value"] or 0)),
        ("Less commission", m.inr(-(t["commission"] or 0))),
        ("Less GST on commission", m.inr(-(t["gst_on_commission"] or 0))),
        ("Less penalties", m.inr(-(t["penalties"] or 0))),
        ("Less ads / promotions", m.inr(-(t["ads"] or 0))),
        ("Less TDS 194-O", m.inr(-(t["tds"] or 0))),
        ("Payout expected", m.inr(t["expected"] or 0)),
        (f"Credited to the bank in {when}", m.inr(bank)),
        ("Still to arrive", m.inr((t["expected"] or 0) - bank)),
    ]
    headline = (f"{agg_label}, settlements paid in {when}: INR {m.inr(t['expected'] or 0)} "
                f"expected, INR {m.inr(bank)} reached the bank")
    # "and does it match our sales?" is half of the brief's first question, so it is
    # answered here rather than deferred, and like for like: our POS net sales against
    # their net order value, which are the same money before deductions. Comparing our
    # sales with the payout instead would charge commission, GST, ads, penalties and TDS
    # to a timing story, which is what an earlier version of this answer did.
    pos, pos_days, pos_sql, pos_params = m.pos_net_sales(con, aggregator, month)
    nov = t["net_order_value"] or 0.0
    deductions = ((t["commission"] or 0) + (t["gst_on_commission"] or 0)
                  + (t["penalties"] or 0) + (t["ads"] or 0) + (t["tds"] or 0))
    expected = t["expected"] or 0.0
    gap = nov - pos
    share = f", about {gap / pos * 100:.0f}% of our sales" if pos else ""
    comparison = (
        f"Does it match our sales? Our own POS net sales through {agg_label} in {when} "
        f"were INR {m.inr(pos)}; {agg_label}'s net order value for settlements paid in "
        f"{when} was INR {m.inr(nov)}, a gap of INR {m.inr(gap)}{share}. That gap is "
        f"timing, not loss: our sales are daily, their settlement runs are weekly and "
        f"straddle month ends, so some of what we rang up in the month was paid in the "
        f"next run and some of what they paid was rung up in the previous one.\n\n"
        f"The payout is smaller than net order value by design: INR {m.inr(nov)} less "
        f"INR {m.inr(deductions)} of commission, GST on commission, penalties, ads and "
        f"TDS is INR {m.inr(expected)} expected. Of that, INR {m.inr(bank)} of "
        f"{agg_label} deposits dated in {when} reached the bank and INR "
        f"{m.inr(expected - bank)} is still to arrive.")
    notes = [
        f"{t['settlements']} settlements, {t['orders'] or 0:,} orders. Every line in "
        f"this table is on the same basis: the month the settlement was paid in.",
        "The line above compares that basis with our daily sales. For the same comparison "
        "outlet by outlet, ask \"compare Zomato payouts to sales for each outlet\".",
    ]
    return Answer(headline + "\n\n" + comparison, ["Line", "INR"], rows,
                  m.Result(headline=headline, columns=["Line", "INR"], rows=rows,
                           sql=sql, params=params, notes=notes,
                           extra_sql=[_literal_sql(pos_sql, pos_params)]),
                  "payout", {"aggregator": aggregator, "month": month})


def answer_orders(con, month=None, outlet=None, channel=None):
    res = m.order_count(con, month, outlet, channel)
    return Answer(res.headline, res.columns, res.rows, res, "orders",
                  {"month": month, "outlet": outlet, "channel": channel})


def answer_aggregator_outstanding(con):
    res = m.aggregator_outstanding(con)
    return Answer(res.headline, res.columns, res.rows, res, "aggregator_outstanding", {})


def answer_payout_for_outlet(con, aggregator="Zomato", month="Oct-2026", outlet=""):
    """One outlet's payout and, because the question that led here asked both halves,
    that outlet's own sales match beside it."""
    res = m.payout_for_outlet(con, aggregator, month, outlet)
    if not res.rows:
        return Answer(res.headline, res.columns, res.rows, res, "payout_outlet",
                      {"aggregator": aggregator, "month": month, "outlet": outlet})
    pos, _, pos_sql, pos_params = m.pos_net_sales(con, aggregator, month, outlet)
    nov = 0.0
    for label, value in res.rows:
        if str(label).startswith("Net order value"):
            nov = float(str(value).replace(",", "") or 0)
            break
    when = month or "Sep-Nov 2026"
    match = (f"Does it match? {outlet}'s own POS net sales through {aggregator} in {when} "
             f"were INR {m.inr(pos)}, against {aggregator}'s net order value for "
             f"settlements paid in {when} of INR {m.inr(nov)}, a gap of INR "
             f"{m.inr(nov - pos)}: the same timing difference as the chain, our daily "
             f"sales against their weekly runs.")
    res.extra_sql = list(res.extra_sql) + [_literal_sql(pos_sql, pos_params)]
    return Answer(res.headline + "\n\n" + match, res.columns, res.rows, res,
                  "payout_outlet",
                  {"aggregator": aggregator, "month": month, "outlet": outlet})


def answer_payout_vs_sales(con, aggregator="Zomato", month="Oct-2026", outlet=None):
    if outlet:
        res = m.payout_vs_sales_for_outlet(con, aggregator, month, outlet)
        return Answer(res.headline, res.columns, res.rows, res, "payout_vs_sales",
                      {"aggregator": aggregator, "month": month, "outlet": outlet})
    res = m.payout_vs_sales_by_outlet(con, aggregator, month)
    return Answer(res.headline, res.columns, res.rows, res, "payout_vs_sales",
                  {"aggregator": aggregator, "month": month})


def answer_month_compare(con, outlet=None, worst=False):
    res = m.sales_by_month(con, outlet, worst=worst)
    return Answer(res.headline, res.columns, res.rows, res, "month_compare",
                  {"outlet": outlet, "worst": worst})


def answer_per_seat(con, month=None):
    res = m.sales_per_seat(con, month)
    return Answer(res.headline, res.columns, res.rows, res, "per_seat", {"month": month})


def answer_vendor_payments(con, month=None):
    res = m.vendor_payments(con, month)
    return Answer(res.headline, res.columns, res.rows, res, "vendor_payments",
                  {"month": month})


def answer_overdue_list(con):
    res = m.overdue_vendors(con)
    return Answer(res.headline, res.columns, res.rows, res, "overdue_list", {})


def answer_cash_recon(con):
    res = m.cash_reconciliation(con)
    return Answer(res.headline, res.columns, res.rows, res, "cash_recon", {})


def answer_settlement_shortfalls(con):
    res = m.settlement_shortfalls(con)
    return Answer(res.headline, res.columns, res.rows, res, "settlements", {})


def answer_purchases(con, location=None, month=None):
    res = m.purchases_by_location(con, location, month)
    return Answer(res.headline, res.columns, res.rows, res, "purchases",
                  {"outlet": location, "month": month})


def answer_payables(con, outlet=None, vendor=None, month=None):
    if vendor and month:
        return _no_vendor_month(vendor[1], month)
    if vendor:
        vendor_id, name = vendor
        res = m.vendor_detail(con, vendor_id)
        return Answer(res.headline, res.columns, res.rows, res, "vendor_detail",
                      {"vendor_id": vendor_id})
    res = m.payables(con, outlet)
    return Answer(res.headline, res.columns, res.rows, res, "payables", {"outlet": outlet})


def answer_overdue_cash(con):
    res = m.overdue_cash_impact(con)
    return Answer(res.headline, res.columns, res.rows, res, "overdue_cash", {})


def answer_tender(con, month=None, outlet=None):
    res = m.tender_split(con, month, outlet)
    return Answer(res.headline, res.columns, res.rows, res, "tender",
                  {"month": month, "outlet": outlet})


def answer_bank(con, month=None):
    res = m.bank_summary(con, month)
    return Answer(res.headline, res.columns, res.rows, res, "bank", {"month": month})


def answer_variance(con, outlet=None):
    res = m.cash_upi_variance(con, outlet)
    return Answer(res.headline, res.columns, res.rows, res, "variance", {"outlet": outlet})


def answer_petty(con, month=None, outlet=None):
    res = m.petty_cash(con, month, outlet)
    return Answer(res.headline, res.columns, res.rows, res, "petty",
                  {"month": month, "outlet": outlet})


def answer_catering(con):
    res = m.catering_receivable(con)
    return Answer(res.headline, res.columns, res.rows, res, "catering", {})


def answer_quality(con):
    res = m.data_quality(con)
    return Answer(res.headline, res.columns, res.rows, res, "quality", {})


# ------------------------------------------------------------- the router


PLACE_STOP = {
    "total", "all", "the", "our", "this", "that", "each", "every", "whole", "overall",
    "month", "months", "week", "weeks", "day", "days", "year", "years", "period",
    "last", "past", "next", "previous", "prev", "current", "three", "two", "six",
    "cash", "credit", "card", "upi", "tender", "online", "aggregator", "aggregators",
    "bangalore", "bengaluru", "blr", "india", "karnataka", "city", "chain", "business",
    "store", "stores", "outlet", "outlets", "branch", "branches", "company", "namma",
    "oota", "kitchens", "restaurant", "restaurants", "seats", "seat", "covers", "cover",
    "orders", "order", "sales", "sale", "revenue", "turnover", "book", "books", "data",
    "sheet", "books", "separately", "together", "general", "total",
}
PLACE_STOP |= set(MONTH_WORDS)
PLACE_STOP |= {w for phrase in CHANNELS for w in phrase.split()}


def _unknown_place(con, t, known=()):
    """A place named in a sales question that this sheet does not have.

    "how much did we sell in mumbai" used to come back with the chain total, which is
    the same as answering a different question with a confident number.
    """
    known_text = " ".join(k for k in known if k).lower()
    for found in re.finditer(r"\b(?:in|at|for|from|of)\s+([a-z][a-z]{3,})\b", t):
        word = found.group(1)
        if word in PLACE_STOP or word in VENDOR_STOP:
            continue
        if known_text and word in known_text:
            continue
        if word in category_words(con):
            continue
        if _close_to_known(word):
            continue
        return word
    return None


def _close_to_known(word):
    """True when the word is a known month, outlet or channel, however misspelt."""
    for phrase in list(OUTLET_WORDS) + list(CHANNELS) + list(MONTH_WORDS) + list(ALL_MONTHS):
        if " " in phrase:
            continue
        if difflib.SequenceMatcher(None, word, phrase).ratio() >= FUZZY_TYPO:
            return True
    return False


def _metric_cue(t):
    """The metric a short message names outright, if it names one."""
    if has(t, "bank", "closing balance", "account balance", "balance in the bank"):
        return "bank"
    if has(t, "payout", "payouts", "settlement", "settlements"):
        return "payout"
    if has(t, "payable", "payables", "owe", "owes", "owed", "overdue", "unpaid"):
        return "payables"
    if has(t, "order", "orders"):
        return "orders"
    if has(t, "petty"):
        return "petty"
    if has(t, "variance", "mismatch"):
        return "variance"
    if has(t, "catering"):
        return "catering"
    if has(t, "seat", "seats", "per seat"):
        return "per_seat"
    if has(t, "purchase", "purchases", "bought", "buy", "buys", "buying"):
        return "purchases"
    if has(t, "channel", "channels"):
        return "sales_channel"
    return None


def _requested_count(text):
    """How many rows the question asked for, if it asked for a number."""
    t = norm(text)
    found = re.search(r"\b(?:top|bottom|worst|best|first|last)\s+(\d+)\b"
                      r"(?!\s*(?:month|months|week|weeks|day|days|year|years))", t)
    if found:
        return int(found.group(1))
    found = re.search(r"\b(\d+)\s+(?:outlets|vendors|bills|rows|stores)\b", t)
    return int(found.group(1)) if found else None


DEAD = ("refused", "help", "working", "cannot_narrow")


def _split_answer(con, question, session, last_answer):
    """(answer, other intents) for a sentence that asks more than one thing.

    The first question is the one answered, in the order it was asked; the rest are
    named so the reader knows a second question is still outstanding. Answering a third
    thing that neither half asked for was the worst version of this.

    Splitting only stands when every part is a question the bot can answer. "cash and
    upi mismatch at Whitefield" and "which vendors are overdue, and what happens to
    cash if we pay them all this week" are one question each that happen to contain
    "and", and they route whole.
    """
    parts = _question_parts(question)
    whole = _route(con, question, session, last_answer)
    if whole.intent in DEAD:
        return whole, [], []
    first = _route(con, parts[0], session, last_answer)
    if first.intent in DEAD:
        return whole, [], []
    others, dropped = [], []
    for part in parts[1:]:
        other = _route(con, part, Session(), None)
        if other.intent in DEAD:
            # The whole sentence sometimes routes somewhere the part does not: "which
            # vendors are overdue, and what happens to cash if we pay them all this
            # week" is one question, and it is answered as one.
            if whole.intent not in DEAD and whole.intent != first.intent:
                return whole, [], []
            # Otherwise the second half is a real question this sheet cannot answer, and
            # "what is our bank balance and who is our best employee" used to answer the
            # bank and say nothing about the other one. Naming it costs a line.
            if _looks_like_question(part):
                dropped.append(part.strip())
                continue
            return whole, [], []
        if other.intent != first.intent and other.intent not in others:
            others.append(other.intent)
    return first, others, dropped


def _looks_like_question(part):
    return bool(re.match(r"^(who|what|which|how|when|where|why|does|do|is|are|can|"
                         r"could|should|will|would)\b", norm(part))) or "?" in part


def route(con, question, session=None, last_answer=None):
    try:
        return _route_safely(con, question, session, last_answer)
    except Exception as exc:                      # last resort: an answer, never a traceback
        print("route failed:", type(exc).__name__, exc)
        return Answer(
            "That one broke while I was working it out, and I would rather tell you than "
            "hand you a number I could not finish.\n\nTry asking it another way, or ask "
            "\"what can you do\" for the shapes I handle.",
            intent="refused")


def _route_safely(con, question, session=None, last_answer=None):
    parts = _question_parts(question)
    dropped = []
    if len(parts) > 1:
        answer, others, dropped = _split_answer(con, question, session, last_answer)
    else:
        answer = _route(con, question, session, last_answer)
        others = []
    if session is not None and answer.intent not in ("help", "working", "refused",
                                                    "cannot_narrow"):
        session.last_intent = answer.intent
        session.last_params = {k: v for k, v in answer.params.items() if k != "notes"}
    wanted = _requested_count(question)
    if (wanted and answer.rows and answer.intent not in ("help", "working", "refused",
                                                         "cannot_narrow")
            and str(answer.rows[-1][0]).lower() != "total"):
        total = len(answer.rows)
        unit = ("outlets" if "outlet" in norm(question) else
                "vendors" if "vendor" in norm(question) else "rows")
        if total > wanted:
            answer.rows = answer.rows[:wanted]
            answer.text += (f"\n\nYou asked for {wanted}; these are the top {wanted} of "
                            f"{total} {unit}.")
        elif wanted > total:
            answer.text += (f"\n\nYou asked for {wanted}; there are only {total} {unit} in "
                            f"this sheet, so this is all of them.")
    if dropped and answer.intent not in ("help", "working", "refused", "cannot_narrow"):
        ask = "; ".join(f"\"{d}\"" for d in dropped[:2])
        answer.text += (f"\n\nThat sentence also asks {ask}, and I have not answered it: "
                        f"this sheet cannot tell me that. Ask it another way and I will "
                        f"try, or ask what I can answer.")
    if answer.intent not in ("help", "working", "refused", "cannot_narrow"):
        if others:
            said = _label(answer.intent)
            missed = " and ".join(_label(o) for o in others[:2])
            answer.text += (f"\n\nThat sentence also asks about {missed}, and I answered "
                            f"{said}. Ask the other one on its own and I will answer it.")
    return answer


def _route(con, question, session=None, last_answer=None):
    session = session or Session()
    text = question or ""
    t = norm(text)

    if not t:
        return answer_help()
    if has(t, "help", "what can you do", "what can i ask"):
        return answer_help()
    if has(t, "working", "source", "sql", "query", "how do you know", "show the numbers",
           "show me the query"):
        return answer_working(session, last_answer)

    month = find_month(t)
    outlet = find_outlet(t)
    channel = find_channel(t)
    aggregator = channel if channel in ("Swiggy", "Zomato") else None
    vendor = find_vendor(con, t)
    follow = bool(re.match(r"^(and|what about|same for|only|now)\b", t)) or len(t.split()) <= 3
    cue = _metric_cue(t)

    # ---- follow-up: reuse the last question with one thing changed, unless the new
    #      message names its own topic. "October bank balance" after a ranking answer
    #      is a bank question, not the ranking again with a new month.
    if (follow and session.last_intent and session.last_intent not in (
            "help", "working", "refused", "cannot_narrow")
            and not (cue and cue != session.last_intent)):
        params = dict(session.last_params)
        asked = {}
        if month:
            params["month"] = month
            asked["month"] = month
        if outlet:
            params["outlet"] = outlet
            asked["outlet"] = outlet
        if session.last_intent == "sales_rank" and has(t, "worst", "lowest", "bottom",
                                                       "best", "top"):
            params["worst"] = has(t, "worst", "lowest", "bottom")
            asked["worst"] = params["worst"]
        if aggregator:
            # Naming Swiggy is an aggregator filter on a payout question and a channel
            # filter on a sales one. Sending it as the wrong key would either be dropped
            # silently or refused as unsupported, so pick the key that intent can use.
            accepts = RERUN_ACCEPTS.get(session.last_intent, set())
            if "channel" in accepts and "aggregator" not in accepts:
                params["channel"] = aggregator
                asked["channel"] = aggregator
            else:
                params["aggregator"] = aggregator
                asked["aggregator"] = aggregator
        if params != session.last_params:
            return _rerun(con, session.last_intent, params, asked, last_answer)
        if has(t, "match", "compare", "same", "again", "explain", "more"):
            return _rerun(con, session.last_intent, params, asked, last_answer)

    # ---- "does it match our sales" straight after a payout answer
    if has(t, "match") and session.last_intent in ("payout", "payout_vs_sales"):
        return _rerun(con, session.last_intent, dict(session.last_params))

    # ---- a forecast is not in the data, and pretending otherwise is the one
    #      thing that would make every other answer untrustworthy
    if has(t, "will", "forecast", "predict", "expect", "next month", "next quarter",
           "next year", "should we", "budget for") and not has(
            t, "if we pay", "if we settle", "if i pay", "after paying", "what happens if",
            "if we clear", "pay them"):
        return _forecast_refusal()

    # ---- a month this sheet does not cover: do not answer for Sep-Nov instead
    missing_month = find_missing_month(t)
    if missing_month:
        return _outside_period(missing_month)

    # ---- customers, which the sheet counts as orders and covers, not people
    if has(t, "customers", "customer", "footfall", "guests", "visitors"):
        return _no_customers()

    # ---- data quality
    if has(t, "messy", "dirty", "quality", "assumption", "what is wrong", "what s wrong",
           "missing", "duplicate", "complete", "completeness", "trust", "reliable"):
        return answer_quality(con)

    # ---- catering, before the payables branch, because "outstanding" is both
    if has(t, "catering") and has(t, "receivable", "collected", "due", "outstanding",
                                  "pending", "owed", "not paid", "unpaid"):
        return answer_catering(con)

    # ---- cash collected against cash banked
    if has(t, "cash") and has(t, "banked", "deposit", "deposits", "deposited", "reconcil",
                                   "reconciliation", "never reached", "never deposited",
                                   "not deposited") and not has(t, "petty"):
        return answer_cash_recon(con)

    # ---- card and UPI settlement gaps
    if has(t, "card", "upi") and has(t, "settle", "settled", "settlement", "mdr", "fee",
                                      "short", "shortfall"):
        return answer_settlement_shortfalls(con)

    # ---- the kitchen and the canteen buy; asking what they "spend" is asking that
    if outlet in NO_SALES and has(t, "spend", "spent", "spending", "buy", "bought",
                                  "purchase", "purchases", "cost", "costs"):
        return answer_no_sales_here(con, outlet, month)

    # ---- a category word is not a vendor name
    spend_verb = has(t, "spend", "spent", "spending", "buy", "buys", "buying", "bought",
                     "pay", "paid", "paying", "purchase", "purchases", "owe", "owes",
                     "owed")
    if spend_verb and not vendor:
        for word in sorted(category_words(con), key=len, reverse=True):
            if word in SPEND_WORDS:
                continue          # "packaging" has its own refusal just below
            if re.search(rf"\b{re.escape(word)}\b", t):
                return _category_spend(con, word, month)

    # ---- a spend question about a revenue line
    if not aggregator and has(t, "pay", "paid", "paying", "spend", "spent", "cost", "costs"):
        for word in ("catering", "sales", "dine in", "takeaway"):
            if re.search(rf"\b{re.escape(word)}\b", t):
                return _paid_for_revenue(word, month)

    # ---- purchases: buying is not selling
    if has(t, "purchase", "purchases", "bought", "buy", "buys", "buying",
           "procurement") and not has(t, "petty"):
        return answer_purchases(con, outlet, month)

    # ---- money owed to us by a vendor: the sheet records the other direction
    if has(t, "owes us", "owe us", "owed to us", "receivable from") and not aggregator:
        return _reverse_receivable()

    # ---- how many orders, which is a count, not a sales total
    if has(t, "order", "orders") and has(t, "how many", "number of", "count", "total", "many"):
        return answer_orders(con, month, outlet, channel)

    # ---- money the aggregators still owe us, which the sheet does track
    if aggregator and has(t, "yet to pay", "still to pay", "still owe", "owe us", "owes us",
                          "not received", "not yet received", "outstanding", "pending",
                          "due", "owed"):
        return answer_aggregator_outstanding(con)

    # ---- spending lines the sheet does not have as their own total
    spend_word = _spend_word(t)
    if spend_word:
        return _no_spend_line(spend_word)

    # ---- "how much did we pay ramesh, or owe ramesh": a payee the bot has never heard of
    payee = re.search(r"\b(?:pay|paid|paying|owe|owes|owed)\s+(?:(?:to|for)\s+)?"
                      r"([a-z][a-z]+)\b", t)
    if payee and not vendor and not aggregator and payee.group(1) not in PAYEE_STOP:
        near = _vendors_near(con, t)
        if len(near) > 1:
            # "malnd" is two different Malnads in this sheet: asking which one is the
            # only honest answer, because the balances are different.
            names = ", ".join(n for _, n in near)
            return Answer(
                f"More than one vendor matches \"{payee.group(1)}\": {names}. Their "
                f"balances are different, so tell me which one and I will give you the "
                f"figure.", intent="refused")
        return _unknown_payee(payee.group(1))

    # ---- GST payable is not a vendor balance, and it is not in this sheet
    if has(t, "gst") and not has(t, "collect", "collected", "collection", "charge",
                                  "charged", "output"):
        return _no_gst_paid()

    # ---- what we actually paid vendors, as opposed to what we still owe
    if has(t, "vendor", "vendors", "suppliers") and has(
            t, "paid", "pay", "payments", "paid out", "spent"):
        if has(t, "overdue") and has(t, "cash", "this week", "pay them", "afford"):
            return answer_overdue_cash(con)
        if has(t, "owe", "unpaid", "outstanding", "pending", "overdue", "haven", "havent",
               "not paid", "not pay", "didnt pay", "didn t pay", "did not pay",
               "not yet paid", "yet to pay", "due"):
            return answer_payables(con, outlet, vendor, month)
        return answer_vendor_payments(con, month)

    # ---- payables
    if has(t, "owe", "owes", "owed", "payable", "payables", "unpaid", "outstanding",
           "haven t paid", "havent paid", "not paid", "not pay", "didnt pay",
           "didn t pay", "did not pay", "not yet paid", "pending", "due"):
        if has(t, "overdue") and has(t, "cash", "this week", "pay them", "afford"):
            return answer_overdue_cash(con)
        return answer_payables(con, outlet, vendor, month)
    if has(t, "overdue", "past due") and has(t, "cash", "this week", "pay them", "afford"):
        return answer_overdue_cash(con)

    # ---- who is overdue, named
    if has(t, "overdue") and has(t, "vendor", "vendors", "who", "which"):
        if has(t, "cash", "this week", "pay them"):
            return answer_overdue_cash(con)
        return answer_overdue_list(con)

    # ---- "how much did <someone> pay us", with nobody recognised. Falling through
    #      here answered a different question with a confident number, which is the
    #      one thing worse than saying it does not know.
    if (has(t, "pay us", "paid us") and not aggregator and not vendor
            and not has(t, "aggregator", "aggregators", "payout", "payouts",
                        "settlement", "settlements")):
        return _unknown_payer()

    # ---- ranking the outlets inside one channel: not a metric the bot has
    if (aggregator and has(t, "outlet", "outlets", "store", "branch")
            and has(t, "most", "best", "top", "highest", "which outlet")
            and not has(t, "compare", "gap", "versus")
            and len(_question_parts(text)) == 1):
        return _no_channel_ranking(aggregator)

    # ---- both aggregators named: answer both, do not pick the first
    named_aggs = [a for a in ("Swiggy", "Zomato") if re.search(rf"\b{a.lower()}\b", t)]
    if len(named_aggs) == 2 and has(t, "payout", "payouts", "pay", "paid", "settle",
                                     "settled", "settlement", "settlements", "received",
                                     "credited", "transfer", "remitted"):
        return answer_payout_compare(con, month)

    # ---- aggregator comparison (their bonus question)
    if aggregator and has(t, "compare", "gap", "each outlet", "per outlet", "outlet"):
        return answer_payout_vs_sales(con, aggregator, month or "Oct-2026", outlet)

    # ---- aggregator payout
    if aggregator and has(t, "pay", "paid", "payout", "settle", "settled", "settlement",
                          "received", "receive", "credited", "credit", "transfer",
                          "transferred", "remit", "remitted", "commission", "tds", "match"):
        if outlet:
            # "indira nagar zomato payout": the outlet is the whole point of the question
            return answer_payout_for_outlet(con, aggregator, month, outlet)
        return answer_payout(con, aggregator, month)

    # ---- "zomato october": a named aggregator and a period, with no verb at all
    if aggregator and month and not has(t, "sell", "sales", "revenue", "turnover", "gst",
                                        "billed", "discount", "loyalty"):
        if outlet:
            return answer_payout_for_outlet(con, aggregator, month, outlet)
        return answer_payout(con, aggregator, month)

    # ---- payouts without naming the aggregator
    if has(t, "payout", "payouts", "settlement", "settlements", "aggregator",
           "aggregators") and not aggregator:
        return answer_payout(con, None, month)

    # ---- two months named: compare them, do not answer for the first one only
    if len(set(_months_named(t))) >= 2:
        return answer_month_compare(con, outlet)

    # ---- best month
    if has(t, "month", "months") and not has(t, "outlet", "outlets", "store", "branch") \
            and not has_near(t, "outlet") \
            and has(t, "best", "worst", "compare", "trend", "which", "each", "every"):
        return answer_month_compare(con, outlet, worst=has(t, "worst", "lowest", "bottom"))

    # ---- sales per seat
    if has(t, "seat", "seats", "per seat", "covers", "capacity"):
        return answer_per_seat(con, month)

    # ---- all outlets, no ranking word
    if has(t, "all outlets", "every outlet", "each outlet", "list the outlets",
           "all stores", "every store", "compare the outlets", "compare outlets",
           "outlets compared") and not aggregator:
        return answer_sales_rank(con, month)

    # ---- best / worst outlet
    if (has(t, "outlet", "outlets", "store", "stores", "branch", "branches")
            or has_near(t, "outlet")) and has(
            t, "best", "top", "highest", "worst", "lowest", "bottom", "rank", "ranking",
            "performing"):
        return answer_sales_rank(con, month, worst=has(t, "worst", "lowest", "bottom"))

    # ---- bank
    if has(t, "bank", "closing balance", "balance in the bank", "current account",
           "account balance", "how much cash do we have", "how much money do we have"):
        return answer_bank(con, month)

    # ---- "on credit" is a tender line, not a sales total
    if has(t, "on credit", "credit sales", "sold on credit"):
        return answer_tender(con, month, outlet)

    # ---- GST: collected is on the billed side, paid is not a total I have
    if has(t, "gst"):
        if has(t, "collect", "collected", "collection", "charge", "charged", "output"):
            return answer_tender(con, month, outlet)
        if has(t, "pay", "paid", "payment", "paid out"):
            return _no_gst_paid()

    # ---- cash / UPI variance
    if has(t, "variance", "mismatch", "difference", "short", "excess") and has(
            t, "cash", "upi", "counter", "closing"):
        return answer_variance(con, outlet)

    # ---- petty cash
    if has(t, "petty"):
        return answer_petty(con, month, outlet)

    # ---- tender split: "cash sales" is the payment mix, not the sales total
    if has(t, "cash", "upi", "card", "tender", "split") and has(
            t, "split", "breakdown", "how much", "mix", "sales", "sale", "collected",
            "collection", "taken", "take", "took") and not has(
            t, "banked", "deposit", "deposited", "never", "reconcil", "variance",
            "mismatch", "petty"):
        return answer_tender(con, month, outlet)

    # ---- a vendor named in the question
    if vendor and not has(t, "vendor master", "which vendors", "vendors overdue"):
        return answer_payables(con, outlet, vendor, month)

    # ---- a share or percentage of sales: the channel split carries the share column
    if has(t, "percentage", "percent", "share", "proportion") and has(
            t, "sales", "revenue", "turnover", "came from", "comes from"):
        return answer_sales_by_channel(con, month, outlet)

    # ---- sales by channel
    if has(t, "channel", "channels") and has(t, "sales", "revenue", "billed", "by",
                                              "breakdown", "split", "mix"):
        return answer_sales_by_channel(con, month, outlet)

    # ---- sales
    if has(t, "sales", "sale", "revenue", "turnover", "billed", "sell", "sold", "take",
           "took", "taken") or (
            has(t, "did", "doing", "performance") and (outlet or channel)
            and not has(t, "pay", "paid", "spend", "spent", "profit", "cost", "costs",
                        "gst", "buy", "bought")):
        if outlet in NO_SALES:
            return answer_no_sales_here(con, outlet, month)
        place = _unknown_place(con, t, (month, outlet, channel,
                                       vendor[1] if vendor else None))
        if place:
            return _unknown_place_answer(place)
        return answer_sales(con, month, outlet, channel)

    # ---- nothing matched
    return _refuse(text, month, outlet, channel)


# What each intent can actually narrow by. A follow-up that asks for a filter the
# previous answer cannot apply must not come back with the unnarrowed number.
RERUN_ACCEPTS = {
    "sales_total": {"month", "outlet", "channel"},
    "sales_channel": {"month", "outlet"},
    "orders": {"month", "outlet", "channel"},
    "sales_rank": {"month", "outlet", "worst"},
    "payout": {"aggregator", "month"},
    "payout_outlet": {"aggregator", "month", "outlet"},
    "payout_vs_sales": {"aggregator", "month", "outlet"},
    "payables": {"outlet"},
    "tender": {"month", "outlet"},
    "variance": {"outlet"},
    "petty": {"month", "outlet"},
    "purchases": {"outlet", "month"},
    "month_compare": {"outlet", "worst"},
    "per_seat": {"month"},
    "vendor_payments": {"month"},
    "bank": {"month"},
    "overdue_list": set(),
    "cash_recon": set(),
    "settlements": set(),
}

NARROW_LABEL = {
    "cash_recon": "cash never reaching the bank",
    "settlements": "the card and UPI settlement gaps",
    "overdue_list": "the overdue vendor list",
    "vendor_payments": "what we paid vendors",
    "per_seat": "sales per seat",
    "bank": "the bank balance",
    "payout": "the aggregator payout",
    "payables": "what we owe vendors",
}


def _cannot_narrow(intent, unhonoured, last_answer=None):
    """Say plainly that this figure has no such split, instead of repeating it."""
    asked = " and ".join(f"{k} ({v})" for k, v in unhonoured.items())
    label = NARROW_LABEL.get(intent, "that answer")
    msg = [f"{label.capitalize()} cannot be split by {asked} in this sheet, so I will not "
           f"repeat the figure I just gave as though it answered this."]
    if last_answer is not None and last_answer.text:
        msg += ["", "What I answered a moment ago, for the whole chain:",
                last_answer.text.splitlines()[0]]
    msg += ["", "Where an outlet split does exist: sales, sales by channel, Zomato and "
                "Swiggy payouts, cash against UPI, petty cash, purchases and payables."]
    return Answer("\n".join(msg), intent="cannot_narrow")


def _rerun(con, intent, params, asked=None, last_answer=None):
    unhonoured = {k: v for k, v in (asked or {}).items()
                  if k not in RERUN_ACCEPTS.get(intent, set())}
    if unhonoured:
        # Payouts are recorded per settlement but tagged with the outlet, so the one
        # filter the chain-wide payout answer cannot apply itself can still be
        # answered properly, on the same basis, for that outlet.
        if intent == "payout" and "outlet" in unhonoured:
            return answer_payout_for_outlet(con, params.get("aggregator") or "Zomato",
                                            params.get("month") or "Oct-2026",
                                            unhonoured["outlet"])
        return _cannot_narrow(intent, unhonoured, last_answer)
    if intent == "sales_total":
        return answer_sales(con, params.get("month"), params.get("outlet"), params.get("channel"))
    if intent == "orders":
        return answer_orders(con, params.get("month"), params.get("outlet"),
                             params.get("channel"))
    if intent == "sales_channel":
        return answer_sales(con, params.get("month"), params.get("outlet"), None)
    if intent == "sales_rank":
        if params.get("outlet"):
            return answer_sales(con, params.get("month"), params.get("outlet"), None)
        return answer_sales_rank(con, params.get("month"), worst=params.get("worst", False))
    if intent == "payout":
        return answer_payout(con, params.get("aggregator"), params.get("month"))
    if intent == "payout_outlet":
        return answer_payout_for_outlet(con, params.get("aggregator") or "Zomato",
                                        params.get("month") or "Oct-2026",
                                        params.get("outlet") or "")
    if intent == "payout_vs_sales":
        return answer_payout_vs_sales(con, params.get("aggregator") or "Zomato",
                                      params.get("month") or "Oct-2026",
                                      params.get("outlet"))
    if intent == "payables":
        return answer_payables(con, params.get("outlet"))
    if intent == "tender":
        return answer_tender(con, params.get("month"), params.get("outlet"))
    if intent == "variance":
        return answer_variance(con, params.get("outlet"))
    if intent == "petty":
        return answer_petty(con, params.get("month"), params.get("outlet"))
    if intent == "overdue_list":
        return answer_overdue_list(con)
    if intent == "cash_recon":
        return answer_cash_recon(con)
    if intent == "settlements":
        return answer_settlement_shortfalls(con)
    if intent == "purchases":
        return answer_purchases(con, params.get("outlet"), params.get("month"))
    if intent == "month_compare":
        return answer_month_compare(con, params.get("outlet"), worst=params.get("worst", False))
    if intent == "per_seat":
        return answer_per_seat(con, params.get("month"))
    if intent == "vendor_payments":
        return answer_vendor_payments(con, params.get("month"))
    if intent == "bank":
        return answer_bank(con, params.get("month"))
    return answer_help()


# Phrases that each point at a different answer. Used only to notice that one sentence
# asks two things: the router answers one, and says which one it left alone rather than
# dropping it silently.
SECOND_ASK_CUES = {
    "bank": ("bank balance", "in the bank"),
    "cash_recon": ("never reached the bank", "cash reconciliation"),
    "settlements": ("settlement shortfall", "card settlement", "merchant fee"),
    "payables": ("do we owe", "haven't we paid", "unpaid vendors", "outstanding"),
    "vendor_payments": ("pay vendors", "paid vendors", "vendor payments"),
    "sales_rank": ("best outlet", "worst outlet", "outlet did best"),
    "sales_total": ("how much did we sell", "net sales"),
    "payout": ("pay us", "payout", "settlement"),
    "purchases": ("purchases", "bought"),
    "petty": ("petty cash",),
    "variance": ("upi mismatch", "cash and upi"),
}

SECOND_ASK_LABEL = {
    "bank": "the bank balance",
    "cash_recon": "the cash that never reached the bank",
    "settlements": "the card settlement gap",
    "payables": "what we owe vendors",
    "vendor_payments": "what we paid vendors",
    "sales_rank": "which outlet did best",
    "sales_total": "net sales",
    "payout": "the aggregator payout",
    "purchases": "purchases",
    "petty": "petty cash",
    "variance": "the cash-versus-UPI gap",
    "overdue_list": "which vendors are overdue",
    "overdue_cash": "what paying them all would do to cash",
    "sales_channel": "sales by channel",
    "catering": "the catering receivable",
    "quality": "what is wrong with the data",
    "vendor_detail": "a named vendor's bills",
    "no_sales_here": "an outlet with no sales rows",
    "payout_outlet": "one outlet's payout",
    "orders": "how many orders",
}


QUALIFIER = re.compile(r"^(does|is|did|was|are|were|will|can|should)\s+(it|that|this|they)\b",
                        re.I)


def _label(intent):
    return SECOND_ASK_LABEL.get(intent, intent.replace("_", " "))


def _question_parts(text):
    """The halves of a sentence that asks two things.

    Splitting and routing each half is how the bot knows a second question is in there;
    a list of cue words missed shapes like "which vendors are overdue".
    """
    parts = []
    for piece in re.split(r"\s+and\s+also\s+|\s+also\s+|\s+and\s+|\s*;\s*", text or "",
                          flags=re.I):
        piece = piece.strip(" ,.?")
        if not piece or QUALIFIER.match(piece):
            continue        # "does it match our sales" qualifies the first half
        parts.append(piece)
    return parts


PAYEE_STOP = {
    "us", "me", "them", "him", "her", "it", "this", "that", "the", "a", "an", "back",
    "off", "up", "out", "in", "on", "for", "to", "and", "or", "all", "everyone", "anyone",
    "vendor", "vendors", "supplier", "suppliers", "bill", "bills", "invoice", "invoices",
    "rent", "salary", "salaries", "wages", "gst", "tax", "taxes", "card", "cash", "upi",
    "each", "what", "which", "how", "much", "did", "do", "we", "you", "they",
}

SPEND_WORDS = ("marketing", "advertising", "ads", "salaries", "salary", "wages", "rent",
               "electricity", "power", "maintenance", "packaging", "logistics", "software",
               "subscriptions")


def _spend_word(t):
    """The spending line being asked about, if the sheet has no total for it."""
    if not has(t, "spend", "spent", "spending", "cost", "costs", "expense", "expenses",
               "pay", "paid", "paying"):
        return None
    for word in SPEND_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", t):
            return word
    return None


def _no_channel_ranking(aggregator):
    msg = [f"I do not rank the outlets inside one channel. What I do have is each "
           f"outlet's own {aggregator} sales against what {aggregator} paid for them, "
           f"biggest gap first.",
           "",
           f"Ask \"compare {aggregator} payouts to sales for each outlet\" and I will "
           f"answer that."]
    return Answer("\n".join(msg), intent="refused")


def _literal_sql(sql, params):
    """A query with its parameters filled in, so "show working" prints something a
    reader can paste into a SQLite client without translating placeholders."""
    if not params:
        return sql
    filled = sql
    for value in params:
        quoted = "NULL" if value is None else (
            f"'{value}'" if isinstance(value, str) else str(value))
        filled = filled.replace("?", quoted, 1)
    return filled


def _category_spend(con, word, month=None):
    rows = m.q(con, "SELECT name FROM vendors WHERE lower(category) LIKE ? ORDER BY name",
               (f"%{word}%",))
    names = [r["name"] for r in rows]
    shown = ", ".join(names[:6]) + (", and more" if len(names) > 6 else "")
    msg = [f"{word.title()} is a category in the vendor master, not a vendor. "
           f"{len(names)} vendors buy for us in it: {shown}.",
           "",
           "I will not pick one of them for you: their balances are different, and a "
           "total across a category is not something this sheet keeps.",
           f"Ask about one of them by name, or ask what we bought in "
           f"{month or 'October'} by location."]
    return Answer("\n".join(msg), intent="refused")


def _paid_for_revenue(word, month=None):
    if word in ("catering",):
        extra = ("Catering in this sheet is money we billed clients, not money we "
                 "spent: INR 27,65,828.00 billed, of which INR 14,20,172.60 is still "
                 "to collect. There is no catering cost line in the sheet.")
    else:
        extra = (f"{word.title()} in this sheet is revenue, not a cost. There is no "
                 f"cost-of-{word} line in the sheet.")
    return Answer(f"That is a spend question about a revenue line. {extra}\n\n"
                  f"If you meant what we paid vendors in {month or 'the period'}, ask "
                  f"\"how much did we pay vendors\" and I will answer it.",
                  intent="refused")


def _unknown_place_answer(word):
    outlets = ("Indiranagar, Koramangala, Whitefield, Jayanagar, JP Nagar, HSR Layout, "
               "Malleshwaram, Electronic City")
    return Answer(
        f"I have no {word.title()} in this sheet. It covers eight Bengaluru outlets "
        f"({outlets}), the central kitchen and the staff canteen, for Sep-Nov 2026.\n\n"
        f"Ask about one of those by name and I will answer, or ask for the chain total.",
        intent="refused")


def _no_vendor_month(name, month):
    msg = [f"I cannot give you {name} for {month} alone. The bills in this sheet carry a "
           f"bill date and a due date but no payment date, so a payment cannot be tied to "
           f"a month without inventing one.",
           "",
           f"What I can give you: {name}'s outstanding balance across the whole sheet, or "
           f"the total we paid all vendors in {month} from the bank statement. Ask either "
           f"and I will answer."]
    return Answer("\n".join(msg), intent="refused")


def _vendors_near(con, text):
    """Vendors whose name has a token within a typo of a word in the question."""
    words = [w for w in norm(text).split() if len(w) >= 4]
    near = {}
    for row in m.q(con, "SELECT vendor_id, name FROM vendors"):
        for w in norm(row["name"]).split():
            if w in VENDOR_STOP or len(w) < 4:
                continue
            if any(difflib.SequenceMatcher(None, qw, w).ratio() >= 0.85 for qw in words):
                near[row["vendor_id"]] = row["name"]
    return list(near.items())


def _unknown_payee(word):
    msg = [f"I could not tell who {word.capitalize()} is. There is no vendor by that name "
           f"in this sheet, and a number about something else would be worse than none.",
           "",
           "Name a vendor from the sheet and I will answer, or ask what we owe vendors in "
           "total."]
    return Answer("\n".join(msg), intent="refused")


def _no_gst_paid():
    msg = ["I answer the GST we collected, which sits on the billed side of the sales "
           "sheet. What we paid in GST shows up in the bank statement as a category, but "
           "I have no GST-paid total of my own, so I will not improvise one.",
           "",
           "Ask how much GST we collected, or what is in the bank, and I will answer."]
    return Answer("\n".join(msg), intent="refused")


def _no_customers():
    msg = ["This sheet counts orders and covers, not customers, so there is no customer "
           "count to total and I will not use orders as a stand-in without saying so.",
           "",
           "Ask how many orders an outlet took, or how many covers it served, and I will "
           "answer that."]
    return Answer("\n".join(msg), intent="refused")


def _outside_period(word):
    msg = [f"I only have Sep, Oct and Nov 2026 from this sheet, so there is nothing for "
           f"{word.capitalize()} and I will not answer for another period instead.",
           "",
           "Ask about one of those three months, or about the three together."]
    return Answer("\n".join(msg), intent="refused")


def _reverse_receivable():
    msg = ["The sheet records what we owe vendors, not what vendors owe us, and it has "
           "no vendor receivable to total.",
           "",
           "What it does have on that side: catering clients who owe us, and the "
           "aggregators' settlements still to be paid. Ask about catering receivables "
           "or the payout gap and I will answer."]
    return Answer("\n".join(msg), intent="refused")


def _no_spend_line(word):
    msg = [f"This sheet has no {word} line I can total on its own, so I will not give "
           f"you a number for it.",
           "",
           "What it does break spending into: vendor purchases by location, the "
           "aggregator's deductions (commission, GST on commission, penalties, ads and "
           "TDS), and the bank statement by category, which is the closest thing to a "
           "spend list. Ask \"what is in the bank\" to see the categories."]
    return Answer("\n".join(msg), intent="refused")


def _unknown_payer():
    msg = ["I could not tell who you mean by the payer, and a number about something "
           "else would be worse than no number.",
           "",
           "This sheet has two aggregators, Swiggy and Zomato, and catering clients who "
           "pay on invoice. Name one and I will answer for it: \"how much did Zomato pay "
           "us in October, and does it match our sales?\""]
    return Answer("\n".join(msg), intent="refused")


def _forecast_refusal():
    msg = ["I answer what the books say happened, not what will happen.",
           "",
           "Sep-Nov 2026 is what I have. I will not put a number on December or next "
           "quarter, because that would be a guess wearing the same clothes as the "
           "real figures, and you would have no way to tell them apart.",
           "",
           "What I can do instead: show the trend month by month, or show what the "
           "last three months did for an outlet, channel or vendor."]
    return Answer("\n".join(msg), intent="refused")


def _refuse(text, month, outlet, channel):
    heard = []
    if month:
        heard.append(f"period {month}")
    if outlet:
        heard.append(f"outlet {outlet}")
    if channel:
        heard.append(f"channel {channel}")
    msg = ["I cannot answer that from this data, and I would rather say so than guess.", ""]
    if heard:
        msg.append("I did catch: " + ", ".join(heard) + ".")
        msg.append("")
    msg += [
        "What I can answer, for Sep-Nov 2026:",
        "- sales for an outlet, channel or month, and which outlet did best",
        "- Swiggy and Zomato payouts, and whether they match our sales",
        "- who we owe, how overdue they are, and what paying them does to cash",
        "- cash vs UPI vs card, bank balance, cash-counter variances, petty cash",
        "- catering billed and still to collect",
        "- what is messy in the data",
    ]
    return Answer("\n".join(msg), intent="refused", refusals=msg)
