# Namma Oota Kitchens - ask the books

A question-answering bot over the restaurant chain's finance pack for Sep-Nov 2026.
You type a question the way an owner would ("how much did Zomato pay us in October,
and does it match our sales?") and it answers with a number, the table behind it, and
the query it ran.

It is not a report generator. Nothing is pre-computed and served from a template: every
answer is built when the question is asked, from the same sheet they supplied.

## Live

https://namma-oota-ask.onrender.com - free Render web service, Singapore region, built
from this repo. Ask it the three questions from the brief.

https://t.me/nammaootabot - the same engine over Telegram, on the same host, answering
the same questions. Send it anything from the brief.

The first load can take up to a minute while the free instance wakes, and it is instant
after that. That is the free tier sleeping when idle, not a fault. The bot behaves the
same way: its first reply after a quiet spell can take up to a minute, so give it that
before asking again.

## Try it

```bash
python3 src/ingest.py        # load data/*.csv into db/namma.db (about 1 second)
python3 tests/test_reconcile.py   # 18 checks against their own Summary tab
python3 src/web.py           # web chat on http://localhost:8000
python3 src/cli.py "which outlet did best last month"
```

Live, one process, no build step. Any host that runs a Python app will do; on Render,
`render.yaml` and the `Procfile` are already there:

    python3 src/ingest.py && python3 src/web.py     # PORT comes from the environment
    GET /health                                     # returns {"ok": true}

Or with Docker:

    docker build -t namma-oota-ask . && docker run -p 8000:8000 namma-oota-ask

Telegram, same engine:

```bash
export TELEGRAM_BOT_TOKEN='...'    # from @BotFather; never stored in this repo
python3 src/telegram_bot.py
```

The live copy runs in webhook mode: the same web service answers Telegram's POST at
`/telegram/<secret>`, checks the secret in the path and in the header Telegram sends with
it, acknowledges at once, and answers from a background thread. A slow cold start then
delays a reply instead of failing the delivery. `src/telegram_bot.py` still polls if you
would rather run it that way; polling needs no public URL, just a process that stays up.

Two things worth knowing either way: Telegram rejects any message over 4,096 characters,
so a long answer (the full vendor list is over 4,000) is split across messages with the
table's tags kept balanced; and Telegram holds undelivered updates for up to 24 hours, so
a question asked while the process is asleep is answered late rather than lost. Both are
covered in `tests/test_telegram.py`.

The bot and the web chat are Python 3.10+ standard library only. The Telegram adapter
needs `requests`, and the demo recorder needs `websocket-client`; nothing else. No API
keys, and no model call at answer time.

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

1. **`src/metrics.py` is where every number is produced.** Each metric is one SQL
   statement over the loaded tables, and it returns that statement with the result.
   Where a headline total is a sum of rows, the sum is computed by the query itself
   (a window function), not in Python afterwards.
2. **Every answer that contains a figure carries the query behind it.** Type
   `show working` and the bot prints the SQL, its parameters and the row count; paste it
   into any SQLite client against `db/namma.db` and you get the same number.
   `tests/test_working.py` runs every metric's own query and fails if the headline
   figure is not in what that query returns, which is what stops a hand-written number
   drifting away from its data.
3. **Their Summary tab is the referee.** `tests/test_reconcile.py` recomputes their own
   summary by calling the bot's metric functions, not by writing its own queries, and
   fails if anything differs by more than one paisa.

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

## The answer key: 18 checks, all passing

`python3 tests/test_reconcile.py` compares the recomputed books against the client's
own Summary tab, calling the bot's own metric functions. Current output: 18 checks,
all passing.

| check | result |
|---|---|
| Net sales, 8 outlets x 3 months | exact |
| Net sales total by month | exact |
| Net sales, 5 channels x 3 months | exact |
| Sales bridge: gross less discounts less loyalty = net | exact |
| Purchases by location: bills, invoiced, paid, balance (10 locations) | exact |
| Purchases total | exact |
| Vendor payables outstanding | 42,11,215.50 |
| Catering receivable | 14,20,172.60 |
| Aggregator payouts not yet received | 11,18,173.11 |
| Aggregator short receipts | 15,710.00 |
| Every settlement has exactly one bank match | 208 of 208 |
| Bank closing balance | 1,91,65,031.95 |
| Vendor payments out of the bank vs bills marked paid | exact (65,81,937.80) |
| Cash reconciliation: collected, petty, recorded shortfall, banked, residual | 1,65,295.00 unexplained, and the bridge adds up |
| UPI and card settlement shortfalls | bridge adds up; card gap implies 2.72% |
| Bank statement running balance, every one of 2,087 lines | consistent |
| Aggregator net order value vs our own POS sales | exact, to the rupee |

`python3 tests/test_working.py` adds a check on every metric: the figure in the answer
must appear in what that metric's own query returns.

Two of those had to be worked out rather than read off a column, and both then tied out
to the paisa, which is the real evidence the reading is right:

- **Payouts not yet received** and **short receipts** are one matching problem, solved
  at settlement level: each of the 208 settlements is paired with the bank credit that
  paid it, exact amounts first and then the nearest credit within 10% of the value (a
  credit that arrived light). A settlement with no credit left is "never arrived"; a
  settlement whose credit is lower is "arrived short". That gives 18 settlements never
  paid (11,18,173.11, including the 2 and 3 December payouts that fall after the
  statement closes) and 7 settlements that arrived light (15,710.00). No threshold and
  no date-level subtraction is involved.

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
| Misspelt outlet names (`Indira Nagar`, `Malleswaram`, `Kormangala`) | 12 | normalised; the raw text is kept in `cash_upi_variance.outlet_raw` and `petty_cash.outlet_raw` |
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
- "how much did we pay vendors in October" - what actually left the bank. Only the
  period total reconciles against the bills, because bills carry no payment date, and
  the answer says so
- "how much cash never reached the bank" - cash collected at the counters, less petty
  cash, less the shortfall the cashiers already recorded, against what was banked, with
  the residual stated as unexplained (1,65,295.00)
- "what is the card settlement shortfall" - card and UPI settled against the POS, with
  the card gap expressed as an implied 2.72% merchant fee rather than called explained
- "purchases by location" - what each outlet and the central kitchen bought
- "how many orders did we take in October" - the count, narrowed by outlet, channel or
  month the same way sales are, with the average order value beside it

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

Follow-ups narrow rather than repeat. "And for Indiranagar?" after a Zomato payout
answer comes back with that outlet's own share of the settlements, on the same basis as
the chain figure, so the eight outlets add up to it to the paisa. Naming an outlet, a
channel or a month is honoured the same way. Where a figure has no such split in the
sheet (cash never reaching the bank, settlement gaps), the bot says so plainly instead
of handing back the whole-chain number as if it were the outlet's, because that answer
would look like a narrowing and not be one.

## Questions people actually type

`tests/corpus.py` is 141 questions written the way people write them, not the way a
spec writes them: the month spelled three ways and misspelt once, outlets with a letter
missing, "receive" and "credited" and "transfer" where the sheet says pay, a question
with no verb at all ("zomato october"), two questions in one sentence, a forecast, a
question about a month the sheet does not cover, and "show me the top 15" when the sheet
has eight outlets.

Each case records the answer it should get, what that answer must contain, and what it
must not claim. They run as a test, so a routing change that breaks one fails the suite
rather than turning up in a recording. All 141 pass. Where the honest answer is "this
sheet cannot tell you", the corpus requires the bot to say that instead of picking the
nearest metric that happens to match a word.

A sentence that asks two things gets the first answered and the second named, because a
half answer with no sign that half is missing is worse than a refusal: "what is our bank
balance and which vendors are overdue" answers the balance and says the overdue list is
a separate question. Two questions that are really one sentence, like "cash and UPI
mismatch at Whitefield", still route whole.

## Files

```
src/ingest.py       CSV -> SQLite, with the cleaning rules above
src/schema.sql      the tables
src/metrics.py      every number the bot can say, one SQL statement each
src/qa.py           question -> intent + filters -> metric -> answer
src/web.py          web chat and the Telegram webhook route (stdlib http.server)
src/telegram_bot.py Telegram adapter, long polling, token from the environment
src/telegram_webhook.py  Telegram webhook adapter, the mode the live copy uses
src/cli.py          ask one question from the shell
Dockerfile          image build, database built at build time
Procfile            web: python3 src/ingest.py && python3 src/web.py
render.yaml         the same thing for Render
tests/              18 reconciliation, 2 working-query, 14 routing, 4 Telegram,
                    19 webhook, 141 adversarial questions in corpus.py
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
