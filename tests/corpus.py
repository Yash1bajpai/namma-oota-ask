"""An adversarial corpus: how people actually type.

Every case here is something a reviewer, an owner or a hurried person might send. Each
one records what the engine should do with it: which answer, what it must contain, and
what it must not claim. The point is not that the bot answers everything. It is that it
never answers a different question than the one asked, and that when the sheet cannot
tell you, it says so.

Two lists. CASES are single questions. FOLLOWS are a question, then a follow-up in the
same conversation, which is where the router has to remember or refuse.

    python3 tests/corpus.py          # readable table
    python3 tests/test_corpus.py     # the same cases as a test
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

# (question, accepted intents, must contain, must not contain, what this is testing)
CASES = [
    # ---------------------------------------------------------------- dates
    ("how much did we sell in October", ("sales_total",), ("1,63,75,119.00",), (), "month, capitalised"),
    ("how much did we sell in october", ("sales_total",), ("1,63,75,119.00",), (), "month, lower case"),
    ("how much did we sell in Oct", ("sales_total",), ("1,63,75,119.00",), (), "month, abbreviated"),
    ("how much did we sell in Oct-2026", ("sales_total",), ("1,63,75,119.00",), (), "month, sheet format"),
    ("how much did we sell in sept", ("sales_total",), ("1,45,78,649.00",), (), "month, Sept"),
    ("how much did we sell in September", ("sales_total",), ("1,45,78,649.00",), (), "month, September"),
    ("how much did we sell in Nov", ("sales_total",), ("1,45,88,351.00",), (), "month, abbreviated Nov"),
    ("how much did we sell last month", ("sales_total",), ("1,45,88,351.00",), (), "last month"),
    ("how much did we sell this month", ("sales_total",), ("1,45,88,351.00",), (), "this month"),
    ("how much did we sell in the last three months", ("sales_total",), ("4,55,42,119.00",), (), "whole period"),
    ("how much did we sell in the past 3 months", ("sales_total",), ("4,55,42,119.00",), (), "whole period, other phrasing"),
    ("total sales over the three months", ("sales_total",), ("4,55,42,119.00",), (), "whole period, no month"),
    ("how much did we sell in December", ("refused",), ("Sep, Oct and Nov",), ("4,55,42,119.00",), "a month the sheet does not cover"),
    ("how much did we sell in August", ("refused",), ("Sep, Oct and Nov",), ("4,55,42,119.00",), "a month before the sheet"),
    ("how much did we sell in january", ("refused",), (), (), "a month after the sheet"),
    ("how much did we sell in octobr", ("sales_total",), ("Oct-2026",), (), "month typo"),
    ("how much did we sell in novembr", ("sales_total",), ("Nov-2026",), (), "month typo"),
    ("how much did we sell in septmber", ("sales_total",), ("Sep-2026",), (), "month typo"),

    # -------------------------------------------------------------- numbers
    ("Which outlet did best last month show top 15 ?", ("sales_rank",), ("only 8 outlets",), (), "top 15 when 8 exist"),
    ("top 3 outlets last month", ("sales_rank",), ("top 3 of 8",), (), "top 3 of 8"),
    ("all outlets last month", ("sales_rank", "sales_total"), (), (), "all outlets"),
    ("the worst 2 outlets last month", ("sales_rank",), ("Electronic City",), (), "worst 2"),
    ("top 1 outlet last month", ("sales_rank",), ("Koramangala",), (), "top 1"),
    ("top 10 vendors we owe", ("payables",), ("top 10 of 41",), (), "top 10 of 41 vendors"),
    ("top 100 outlets last month", ("sales_rank",), ("only 8 outlets",), (), "top 100 when 8 exist"),

    # ---------------------------------------------------------------- typos
    ("how much did we sell at indiranagr in october", ("sales_total",), ("Indiranagar",), (), "outlet typo"),
    ("how much did we sell at koramangla in october", ("sales_total",), ("Koramangala",), (), "outlet typo"),
    ("how much did we sell at whitefeild in october", ("sales_total",), ("Whitefield",), (), "outlet typo"),
    ("how much did we sell at jayanagr in october", ("sales_total",), ("Jayanagar",), (), "outlet typo"),
    ("how much did we sell at malleswaram in october", ("sales_total",), ("Malleshwaram",), (), "outlet spelling variant"),
    ("how much did we sell at jp nagr in october", ("sales_total",), ("JP Nagar",), (), "outlet typo, two words"),
    ("how much did we sell at hsr layot in october", ("sales_total",), ("HSR Layout",), (), "outlet typo, two words"),
    ("how much did we sell at electronic cty in october", ("sales_total",), ("Electronic City",), (), "outlet typo, two words"),
    ("how much did swigy pay us in october", ("payout",), ("Swiggy",), (), "channel typo"),
    ("how much did zomatoo pay us in october", ("payout",), ("Zomato",), (), "channel typo"),
    ("how much did we take on takeawy in october", ("tender", "sales_total"), (), (), "channel typo"),
    ("how much did we sell on din in october", ("tender", "sales_total", "sales_channel"), (), (), "channel typo"),

    # ------------------------------------------------------------- synonyms
    ("how much did zomato settle with us in october", ("payout",), ("24,20,192.77",), (), "settle = pay"),
    ("how much did we receive from swiggy in october", ("payout",), ("Swiggy",), (), "receive = pay"),
    ("how much was credited from zomato in october", ("payout",), ("Zomato",), (), "credited = pay"),
    ("how much did zomato transfer to us in october", ("payout",), ("Zomato",), (), "transfer = pay"),
    ("how much did zomato remit in october", ("payout",), ("Zomato",), (), "remit = pay"),
    ("what do we owe vendors", ("payables",), ("42,11,215.50",), (), "owe = payables"),
    ("what is outstanding to vendors", ("payables",), ("42,11,215.50",), (), "outstanding = payables"),
    ("which vendor bills are pending", ("payables",), ("42,11,215.50",), (), "pending = payables"),
    ("what is due to vendors", ("payables",), ("42,11,215.50",), (), "due = payables"),
    ("what is our revenue in october", ("sales_total",), ("1,63,75,119.00",), (), "revenue = sales"),
    ("what was turnover last month", ("sales_total",), ("1,45,88,351.00",), (), "turnover = sales"),
    ("what were our takings in october", ("sales_total", "refused"), (), (), "takings = sales"),
    ("how much did the aggregators pay us in october", ("payout",), ("Swiggy and Zomato",), (), "both aggregators"),

    # ------------------------------------------------------- filler, no verb
    ("hey can you tell me how much zomato paid us in october", ("payout",), ("24,20,192.77",), (), "politeness"),
    ("please tell me which outlet did best last month", ("sales_rank",), ("Koramangala",), (), "politeness"),
    ("quick question how much cash is in the bank", ("bank",), ("1,91,65,031.95",), (), "filler"),
    ("just wondering what we owe vendors", ("payables",), ("42,11,215.50",), (), "filler"),
    ("i need to know the bank balance", ("bank",), ("1,91,65,031.95",), (), "filler"),
    ("zomato october", ("payout",), ("24,20,192.77",), (), "no verb at all"),
    ("october zomato", ("payout",), ("24,20,192.77",), (), "no verb at all, reversed"),
    ("vendors unpaid", ("payables",), ("42,11,215.50",), (), "no verb at all"),
    ("october sales", ("sales_total",), ("1,63,75,119.00",), (), "no verb at all"),
    ("cash never banked", ("cash_recon",), ("1,65,295.00",), (), "no verb at all"),
    ("swiggy settlement october", ("payout",), ("Swiggy",), (), "no verb at all"),
    ("catering receivable", ("catering",), ("14,20,172.60",), (), "no verb at all"),

    # ------------------------------------------------------------ multi-part
    ("what is the bank balance and how much did zomato pay us in october", ("payout", "bank"),
     ("also asks about",), (), "two questions in one sentence"),
    ("how much do we owe vendors and how much cash is in the bank", ("payables", "bank"),
     ("also asks about",), (), "two questions in one sentence"),
    ("which outlet did best and what do we owe vendors", ("sales_rank", "payables"),
     ("also asks about",), (), "two questions in one sentence"),

    # ------------------------------------------------------------- out of scope
    ("what will our sales be in december", ("refused",), (), (), "forecast"),
    ("forecast next month revenue", ("refused",), (), (), "forecast"),
    ("should we open a new outlet", ("refused",), (), (), "advice, not data"),
    ("who is our best employee", ("refused",), (), (), "not in the sheet"),
    ("what is the weather in bengaluru", ("refused",), (), (), "not in the sheet"),
    ("how many customers did we serve", ("refused", "sales_rank"), (), (), "covers, not customers"),
    ("which vendor owes us money", ("refused",), ("what we owe vendors",), (), "a split the sheet does not have"),
    ("how much did we spend on marketing", ("refused",), ("no marketing line",), (), "not in the sheet"),
    ("how much did we spend on rent", ("refused",), ("no rent line",), (), "no spend metric"),
    ("what is our profit for october", ("refused", "sales_total", "vendor_payments"), (), (), "profit is not in the sheet"),
    ("how much did we sell in mumbai", ("refused", "sales_total"), (), (), "an outlet that does not exist"),
    ("what is our gst liability", ("refused", "tender"), (), (), "GST collected is not a liability answer"),
    ("compare october to december", ("refused",), (), (), "a month with no data"),

    # ------------------------------------------------------ round two: harder
    ("how much money came in from zomato last month", ("payout",), ("Zomato",), (), "money came in = payout"),
    ("how much is zomato yet to pay us", ("aggregator_outstanding",), ("11,18,173.11",), (),
     "outstanding from an aggregator"),
    ("what did swiggy owe us at the end of october", ("aggregator_outstanding",), ("Swiggy",), (),
     "outstanding from an aggregator"),
    ("how much gst did we collect in october", ("tender",), ("GST",), (), "GST collected"),
    ("how much cash do we have", ("bank",), ("1,91,65,031.95",), (), "cash = bank balance"),
    ("what is the balance in the current account", ("bank",), ("1,91,65,031.95",), (), "bank, other phrasing"),
    ("how many bills are unpaid", ("payables",), ("41 vendors",), (), "count of unpaid vendors"),
    ("what is the oldest unpaid bill", ("payables", "overdue_list"), (), (), "oldest due"),
    ("unpaid bills over 30 days", ("overdue_list", "payables"), (), (), "ageing"),
    ("how much did we sell at blr02 in october", ("sales_total",), ("Indiranagar",), (), "outlet by code"),
    ("revenue at ck in october", ("no_sales_here", "sales_total"), (), (), "central kitchen has no sales"),
    ("sales for oct", ("sales_total",), ("Oct-2026",), (), "month with no preposition"),
    ("zomato payout", ("payout",), ("Zomato",), (), "no month at all"),
    ("swiggy vs zomato in october", ("payout", "payout_vs_sales"), (), (), "both aggregators, compared"),
    ("which outlet sells the most on swiggy", ("sales_rank", "sales_channel", "refused"), (), (), "ranking within a channel"),
    ("compare the outlets", ("sales_rank",), (), (), "compare, no month"),
    ("what is the average order value", ("refused", "sales_total"), (), (), "not a metric the bot has"),
    ("which outlet is losing money", ("refused",), (), (), "no profit and loss in the sheet"),
    ("what is our biggest expense", ("refused",), (), (), "no expense ranking"),
    ("how many outlets do we have", ("refused", "sales_rank"), (), (), "a count, not a metric"),
    ("list the vendors", ("payables", "refused"), (), (), "a list request"),
    ("how much did we pay in gst", ("refused", "tender", "vendor_payments"), (), (), "GST paid, not collected"),
    ("when was the last settlement", ("refused", "payout"), (), (), "a date, not a total"),
    ("how much money is owed to us", ("catering", "refused"), (), (), "receivables, two kinds"),
    ("cash position", ("bank", "refused"), (), (), "two words, no verb"),
    ("did we pay rent in october", ("refused",), (), (), "a spend line we do not have"),
    ("how much did the canteen spend", ("no_sales_here", "purchases", "petty"), (), (), "staff canteen is a cost centre"),
    ("tell me about indiranagar", ("sales_total", "refused"), (), (), "open-ended, one outlet"),
    ("what is wrong with the data", ("quality",), (), (), "data quality"),
    ("how many days of sales do we have", ("refused", "quality", "sales_total"), (), (), "a count of rows"),

    # --------------------------------------- round three: the reviewer's own probes
    ("indira nagar zomato payout", ("payout_outlet", "payout"), ("Indiranagar",),
     ("0.00 reached the bank",), "an outlet and an aggregator, no month"),
    ("which outlet did best last mnth", ("sales_rank",), ("Nov-2026",), (), "misspelt 'month'"),
    ("how much did we spend on rent", ("refused",), ("no rent line",), ("4,55,42,119.00",),
     "a spend line the sheet does not have"),
    ("how much did we spend on marketing", ("refused",), ("no marketing line",),
     ("4,55,42,119.00",), "a spend line the sheet does not have"),
    ("how much did we pay ramesh in october", ("refused",), ("could not tell",),
     ("1,63,75,119.00",), "a payee the bot does not know"),
    ("sales in december", ("refused",), ("Sep, Oct and Nov",), ("4,55,42,119.00",),
     "december, short phrasing"),
    ("what is our bank balance and which vendors are overdue", ("bank", "overdue_list"),
     ("also asks about",), (), "two questions in one, second half dropped"),
    ("show me sales for october and also petty cash", ("sales_total", "petty"),
     ("also asks about",), (), "two questions in one, second half dropped"),
    ("how much did zomato pay us in october and which outlet did best",
     ("payout", "sales_rank"), ("also asks about",), (), "two questions in one, third answer given"),

    # -------------------------------------------- round four: the final sweep
    ("how much cash was never deposited", ("cash_recon",), ("1,65,295.00",), (), "never deposited"),
    ("how much commission did zomato charge us", ("payout",), ("60,96,978.67",),
     ("0.00 reached the bank",), "no month must not print a zero in the bank"),
    ("what percentage of sales came from swiggy", ("sales_channel",), ("Share",), (),
     "a share of sales"),
    ("how much did we sell on credit", ("tender",), ("On credit",), (), "credit sales"),
    ("compare october and november sales", ("month_compare",), (), (), "two months named"),
    ("is our data complete", ("quality",), (), (), "is the data any good"),
    ("how many orders did we take in october", ("orders",), ("33,610", "248 outlet-days"), (),
     "an order count, every number formatted the same way"),
    ("how many orders at indiranagar in october", ("orders",), ("5,246",), ("33,610",),
     "an order count narrowed by outlet"),
    ("how many orders came through swiggy in october", ("orders",), ("8,588",), (),
     "an order count narrowed by channel"),
    ("total orders over the three months", ("orders",), ("94,884",), (), "order count, whole period"),
    ("what did zomato pay in oct", ("payout",), ("24,20,192.77",), (), "month abbreviated to three letters"),
    ("which outlet had the lowest sales last month", ("sales_rank",), ("Electronic City",), (),
     "lowest instead of worst"),
    ("how much money did swiggy send us in october", ("payout",), ("Swiggy",), (), "sent us = pay"),

    # ------------------------------- round five: the reviewer's second pass, all real
    ("cash vs upi split for central kitchen", ("tender", "refused", "no_sales_here"), (), (),
     "a split for a cost centre with no rows must not crash"),
    ("central kitchen sales in October", ("no_sales_here",), ("36,85,675.70",),
     ("73,71,351.40",), "the headline must not count its own Total row"),
    ("canteen sales in October", ("no_sales_here",), ("15,95,842.00",), ("31,91,684.00",),
     "the same, for the staff canteen"),
    ("which vendors did we not pay", ("payables",), ("42,11,215.50",), ("65,81,937.80",),
     "not pay is what we owe, not what we paid"),
    ("who did we not pay", ("payables",), ("42,11,215.50",), (), "not pay, no vendor word"),
    ("how much do we owe ramesh", ("refused",), ("could not tell",), (), "an unknown vendor in an owe question"),
    ("how much did we owe malnd", ("vendor_detail", "payables", "refused"), ("Malnad",), (),
     "a misspelt vendor name"),
    ("which outlet did best last mo", ("sales_rank",), ("Nov-2026",), (), "last mo"),
    ("which outlet did best prev month", ("sales_rank",), ("Nov-2026",), (), "prev month"),
    ("which outlt did best last month", ("sales_rank",), ("Koramangala",), (), "misspelt outlet"),
    ("how much did we sell in the last 3 months", ("sales_total",), ("4,55,42,119.00",),
     ("top 3 of",), "a period, not a row count"),
    # ------------------- round six: Qwen's pass, every item reproduced by the reviewer
    ("How much did Zomato pay us in October, and does it match our sales?", ("payout",),
     ("24,20,192.77", "28,83,611.00", "Does it match our sales"), (),
     "the brief's first question, answered whole"),
    ("how much did we spend on dairy", ("refused",), ("category", "Dairy"), ("0.00 outstanding",),
     "a category word is not a vendor name"),
    ("what did we buy in october", ("purchases",), ("Oct-2026",), ("1,63,75,119.00",),
     "buy is not sell"),
    ("how much did we pay for catering", ("refused",), ("revenue",), (), "a spend question about a revenue line"),
    ("how much did we pay to ramesh", ("refused",), ("could not tell",), (), "pay to <name>"),
    ("cash sales in october", ("tender",), ("Cash",), ("Net sales for Oct-2026: INR 1,63,75,119.00",),
     "cash sales is the tender split, not the sales total"),
    ("gst payable", ("refused",), ("GST",), ("42,11,215.50",), "gst payable is not in the sheet"),
    ("how much did we sell in mumbai", ("refused",), ("Mumbai",), ("4,55,42,119.00",),
     "an unknown place is not everywhere"),
    ("how much did we sell in bangalore", ("sales_total",), ("4,55,42,119.00",), (),
     "the chain itself is not an unknown place"),
    ("which outlet did best lst month", ("sales_rank",), ("Nov-2026",), (), "misspelt last"),
    ("sales in decembr", ("refused",), ("December",), ("4,55,42,119.00",),
     "misspelt month outside the sheet"),
    ("swiggy and zomato payouts in october", ("payout_compare", "payout"), ("Swiggy", "Zomato"), (),
     "both aggregators named, both answered"),
    ("what is our bank balance and who is our best employee", ("bank",), ("also asks",), (),
     "the half it cannot answer is named"),
    ("sales done in october", ("sales_total",), ("1,63,75,119.00",), ("Dine-in",),
     "done in is not dine in"),
    ("how much profit did we make", ("refused",), (), ("Net sales",), "profit is not in the sheet"),
    ("what is our food cost", ("refused",), (), ("Net sales",), "food cost is not in the sheet"),
    ("how much do we owe malnad in october", ("refused",), ("no payment date",), (),
     "owe plus a month refuses like pay plus a month"),
    ("compare zomato payouts to sales for indiranagar in october", ("payout_vs_sales",),
     ("Indiranagar",), (), "the comparison honours the outlet"),
    ("indira nagar zomato october", ("payout_outlet",), ("Indiranagar",), (),
     "an outlet and an aggregator and a month is that outlet's payout"),
    ("how much did we sell in the last 3 mnths", ("sales_total",), ("4,55,42,119.00",), (),
     "a misspelt months is still a period"),
    ("how much did the canteen spend", ("no_sales_here",), ("cost centre",), (), "a cost centre buys"),
    ("how did Koramangala do in September", ("sales_total",), ("Koramangala",), (),
     "how did X do is sales, with an outlet"),
    ("sales by channel at indiranagar in october", ("sales_channel",), ("Indiranagar",), (),
     "a channel split names the outlet it filtered by"),
    ("how much did we pay Malnad in October", ("refused",), ("no payment date",), (),
     "a per-month vendor payment the sheet cannot answer"),
    ("how many orders did we take in october", ("orders",), ("248 outlet-days",), (),
     "outlet-days are days, not rows"),
]

# (first question, follow-up, accepted intents, must contain, must not contain, label)
FOLLOWS = [
    ("How much did Zomato pay us in October, and does it match our sales?", "and for Indiranagar?",
     ("payout_outlet",), ("3,53,972.64", "14.6% of the chain"), (), "narrow a payout to an outlet"),
    ("How much did Zomato pay us in October?", "and on Swiggy?", ("payout",), ("21,60,244.89",), (),
     "narrow a payout to the other aggregator"),
    ("How much did Zomato pay us in October?", "what about November?", ("payout",), ("Nov-2026",), (),
     "change the month"),
    ("Which outlet did best last month?", "and for Indiranagar?", ("sales_total",), ("23,48,949.00",), (),
     "narrow a ranking to an outlet"),
    ("How much did we sell in October?", "and on Swiggy?", ("sales_total",), ("Swiggy",), (),
     "narrow sales to a channel"),
    ("How much cash never reached the bank?", "and for Indiranagar?", ("cannot_narrow",),
     ("cannot be split",), (), "a metric with no outlet split says so"),
    ("what is the bank balance", "what about the bank balance?", ("bank",), ("1,91,65,031.95",), (),
     "a follow-up that repeats the question"),
    ("How much Zomato pay us in October?", "how much do we owe vendors?", ("payables",),
     ("42,11,215.50",), (), "a follow-up that changes subject"),
    ("Which outlet did best last month?", "what about the worst one?", ("sales_rank",), (), (),
     "a follow-up that flips the ranking"),
    ("How much did Zomato pay us in October?", "what about december?", ("refused",), (), (),
     "a follow-up to a month with no data"),
    ("how many orders did we take in october", "and for Indiranagar?", ("orders",), ("5,246",), (),
     "narrow an order count by outlet"),

    # ------------------- round six: follow-ups that used to hijack the last intent
    ("How much did Zomato pay us in October?", "what about the bank balance in november",
     ("bank",), ("1,91,65,031.95",), (), "a metric named in a follow-up beats the last one"),
    ("Which outlet did best last month?", "October bank balance", ("bank",),
     ("end of Oct-2026",), ("Best outlet",), "a named metric beats the last intent"),
    ("How much did Zomato pay us in October for Indiranagar?", "and for whitefield?",
     ("payout_outlet",), ("Whitefield",), (), "another outlet after a per-outlet payout"),
    ("Which outlet did best last month?", "koramangla sales", ("sales_total",),
     ("Koramangala",), (), "a misspelt outlet and a topic in one short message"),
    ("what is the bank balance", "show working", ("working",), ("Query 2 of 2", "```sql"), (),
     "show working prints every query behind the answer, in a copyable block"),
]


def haystack(answer):
    """Everything the reader sees: the headline, the columns and every cell."""
    parts = [answer.text]
    parts += [str(c) for c in answer.columns]
    for row in answer.rows:
        parts += [str(cell) for cell in row]
    return " ".join(parts)


def run():
    import metrics as m
    import qa

    con = m.connect()
    rows, passed = [], 0
    for question, intents, must, must_not, label in CASES:
        try:
            answer = qa.route(con, question, qa.Session(), None)
        except Exception as exc:                 # a traceback is the worst answer of all
            rows.append((False, label, question, type(exc).__name__, str(exc)[:90]))
            continue
        text = haystack(answer)
        ok = (answer.intent in intents and all(s in text for s in must)
              and not any(s in text for s in must_not))
        passed += bool(ok)
        rows.append((ok, label, question, answer.intent, text.splitlines()[0][:96]))
    for base, follow, intents, must, must_not, label in FOLLOWS:
        session = qa.Session()
        try:
            first = qa.route(con, base, session, None)
            answer = qa.route(con, follow, session, first)
        except Exception as exc:
            rows.append((False, label, f"{base} -> {follow}", type(exc).__name__,
                         str(exc)[:90]))
            continue
        text = haystack(answer)
        ok = (answer.intent in intents and all(s in text for s in must)
              and not any(s in text for s in must_not))
        passed += bool(ok)
        rows.append((ok, label, f"{base} -> {follow}", answer.intent, text.splitlines()[0][:96]))
    return rows, passed


if __name__ == "__main__":
    rows, passed = run()
    width = max(len(r[1]) for r in rows)
    for ok, label, question, intent, answer in rows:
        print(f"{'ok  ' if ok else 'FAIL'} {label:<{width}} {question[:56]:<56} -> {intent:<14} {answer[:78]}")
    print(f"\n{passed}/{len(rows)} pass")
