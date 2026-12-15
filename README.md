# Namma Oota Kitchens - ask the books

A question-answering bot over the restaurant chain's finance pack for Sep-Nov 2026.
You type a question the way an owner would ("how much did Zomato pay us in October,
and does it match our sales?") and it answers with a number, the table behind it, and
the query it ran.

It is not a report generator. Nothing is pre-computed and served from a template: every
answer is built when the question is asked, from the same sheet they supplied.

## Try it

```bash
python3 src/ingest.py        # load data/*.csv into db/namma.db (about 1 second)
python3 tests/test_reconcile.py   # 13 checks against their own Summary tab
python3 src/web.py           # web chat on http://localhost:8000
python3 src/cli.py "which outlet did best last month"
```

Telegram, same engine:

```bash
export TELEGRAM_BOT_TOKEN='...'    # from @BotFather; never stored in this repo
python3 src/telegram_bot.py
```

Python 3.10+, standard library only. No API keys, no model calls at answer time.

## The data

They supplied it, so it is used exactly as given. `data/` is a straight copy of the
Google Sheet linked from the assignment document ("Restaurant chain dummy data Sep-Nov
2026", 13 tabs), converted to CSV with no edits:

| tab | rows | what it is |
|---|---|---|
| Daily sales | 2,946 | one row per outlet x channel x day |
| Aggregator payouts | 208 | weekly Swiggy / Zomato settlements |
| Bank statement | 2,087 | current account, 1 Sep - 30 Nov |
| Purchase invoices | 150 | bills from 100 vendors (50 active) |
| Catering invoices | 34 | corporate and event orders |
| Petty cash | 218 | counter purchases by cashiers |
| Cash-UPI variance | 159 | days the closing count did not match the POS |
| Vendors / payables / outlets / bank accounts | 100 / 50 / 9 / 4 | master data |

Nothing is generated, and no number is invented. The only work is cleaning and typing.

## How a number is produced, and how you check it

Every figure follows one path, and there is no other path:

```
question -> intent + filters -> one SQL query -> rows -> formatted answer
```

Three things make that checkable:

1. **`src/metrics.py` is the only place arithmetic happens.** Every metric is a single
   SQL statement over the loaded tables. No pandas, no Python sums, nothing that could
   drift from the query shown.
2. **Every answer carries its query.** Type `show working` after any answer and the bot
   prints the SQL, the parameters and the row count. Paste it into any SQLite client
   against `db/namma.db` and you get the same number.
3. **Their Summary tab is the referee.** `tests/test_reconcile.py` recomputes their own
   summary from the raw tabs and fails if anything differs by more than one paisa.

Worked example - "how much did Zomato pay us in October":

```
payouts WHERE aggregator = 'Zomato' AND payout_date LIKE '2026-10%'
        -> SUM(payout_expected) = 24,20,192.77  across 16 settlement rows
bank_statement WHERE category = 'aggregator_receipt' AND party = 'Zomato'
             AND txn_date LIKE '2026-10%'
        -> SUM(deposit) = 23,00,066.65
daily_sales WHERE channel = 'Zomato' AND month = 'Oct-2026'
        -> SUM(net_sales) = 28,83,611.00
```

Those three numbers are different on purpose, and the answer explains why instead of
picking one silently. Our sales are daily; their settlements are weekly runs that
straddle month ends; the money lands a few days after the settlement date.

## The answer key: 13 checks, all passing

`python3 tests/test_reconcile.py` compares the recomputed books against the client's
own Summary tab. Current output:

| check | result |
|---|---|
| Net sales by outlet x month (8 outlets x 3 months + total) | exact |
| Net sales by channel x month (5 channels + total) | exact |
| Purchases by location (invoices, total, paid, balance - 10 locations) | exact |
| Vendor payables outstanding | 42,11,215.50 |
| Catering receivable | 14,20,172.60 |
| Aggregator payouts not yet received | 11,18,173.11 |
| Aggregator short receipts | 15,710.00 |
| Bank closing balance | 1,91,65,031.95 |
| Bank statement running balance, every one of 2,087 lines | consistent |
| Aggregator net order value vs our own POS sales | exact, to the rupee |
| Vendor payments out of the bank vs bills marked paid | exact (65,81,937.80) |

Two of those had to be worked out rather than read off a column, and both then tied out
to the paisa, which is the real evidence the reading is right:

- **Payouts not yet received** = total expected payouts - aggregator credits in the bank
  - short receipts = 1,28,83,046.04 - 1,17,49,162.93 - 15,710.00 = **11,18,173.11**.
  It includes the 2 and 3 December settlements (paid after the statement closes) and two
  settlements that never arrived at all: 63,764.27 on 1 October and 55,161.85 on 8 October.
- **Short receipts** = per settlement date, expected minus credited, where a credit did
  arrive but arrived light. Seven dates, 15,710.00 in total.

The cross-sheet check is worth pointing at: the aggregator sheets cover 1 Sep to 29 Nov
(their last settlement week ends on the 29th), and inside that window their net order
value equals our POS net sales to the rupee, for both Swiggy and Zomato. Two systems,
same money.

## Where the data is messy, and what I did about it

Their Readme warns that it is raw. These are the specific things, counted:

| what | count | what the loader does |
|---|---|---|
| Purchase-invoice dates in 4 formats in one column (`01-Sep-2026`, `01 Sep 2026`, `01-09-2026`, `01/09/26`) | 40 of 150 | parses all four, day-first |
| Vendor names on bills that differ from the vendor master (`Shree Balaji` vs `Shree Balaji Cleaning Supplies Co.`) | 49 | joins on `Vendor ID`, never on name |
| Petty cash rows carrying an outlet code (`BLR01`) instead of a name | 15 | mapped through the outlet master |
| Misspelt outlet names (`Indira Nagar`, `Malleswaram`, `Kormangala`) | 12 | normalised, raw value kept in `outlet_raw` |
| Bills with no vendor GSTIN | 26 | kept, reported |
| Bills marked Paid with no payment reference | 65 | kept, reported |
| Bank narrations cut short (`NEFT CR-RAGHAVENDRA RICE TRADE`) | many | classified by prefix plus MID or party name |

Day-first is not a guess: the column contains `17-09-2026` and `24/09/26`, which cannot
be month-first.

Assumptions, stated plainly:

1. `Net sales` is the figure that ties to their Summary tab, so it is what "sales" means
   everywhere in the bot. Gross, discounts, GST and total billed are reported alongside.
2. Amounts are INR, treated as exact. No rounding is applied anywhere; the answer key
   comparisons use a one-paisa tolerance.
3. "Last month" means November 2026, because the data ends on 30 November.
4. A vendor is "overdue" if its due date is before 30 Nov 2026 and it still has a
   balance. That is the same rule that reproduces their ageing buckets.
5. Catering receivable = catering invoiced minus NEFT receipts from clients in the bank.
   Aggregator credits are excluded from that sum.
6. Voice notes are not supported. The brief mentions them; transcription would need a
   paid API, so the bot answers text only and says so when a voice note arrives.

## What it answers

The three questions they said they will ask, the two bonus ones, and follow-ups:

- "How much did Zomato pay us in October, and does it match our sales?"
- "Which vendors haven't we paid, and how much do we owe them?"
- "Which outlet did best last month?"
- "Compare Zomato payouts to sales for each outlet in October. Which gap is biggest?"
- "Which vendors are overdue, and what happens to cash if we pay them all this week?"
- "and for Indiranagar?", "what about September?", "show working"

Added on top of the brief, because these are what an owner asks next:

- "which month was best" - month by month, so a bad month is visible without a chart
- "sales per seat" - net sales over the seats in the outlet master, the only fair way to
  compare a 90-seat dining room with a 12-seat takeaway counter
- "how much did we pay vendors in October" - what actually left the bank, next to what
  the accounts team marked as paid on the bills (they agree to the rupee)

It refuses two kinds of question on purpose:

- **Anything outside the books.** "Who is our best employee" gets "I cannot answer that
  from this data" plus a list of what it can answer. A wrong number delivered
  confidently is worse than no number.
- **Forecasts.** "What will December sales be" is refused explicitly: the bot will not
  dress a guess up as a figure, because you would have no way to tell the two apart.

`src/qa.py` is a small deterministic router: it reads the question for an intent, a
period, an outlet, a channel or a vendor, then calls one metric. That is a deliberate
choice over an LLM over SQL: the numbers have to match the sheet first, and a router can
be read, tested and defended line by line.

## Files

```
src/ingest.py       CSV -> SQLite, with the cleaning rules above
src/schema.sql      the tables
src/metrics.py      every number the bot can say, one SQL statement each
src/qa.py           question -> intent + filters -> metric -> answer
src/web.py          web chat (stdlib http.server)
src/telegram_bot.py Telegram adapter, token from the environment
src/cli.py          ask one question from the shell
tests/              13 reconciliation checks, 7 routing checks
data/               their tabs, unedited
```

## How AI tools were used

Built with an AI coding agent. The split that mattered: the agent wrote the loader, the
metric layer, the router and the tests; every metric was then checked against the
client's own Summary tab before it was allowed into an answer, and the checks are in the
repo so they can be re-run rather than taken on trust. The reconciliation test came
first, not last - the question engine was only built once the numbers matched to the
paisa.

## What I would do next

- Rate-limit and log the bot, so an answer can be traced to a person and a time.
- Read from the sheet directly instead of a CSV copy, so a new month needs no export.
- Add a "why is this number different from last week" diff for month-end review.
