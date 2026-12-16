"""Telegram adapter: the same engine, reachable from a phone.

The token is read from the environment and never written anywhere:

    export TELEGRAM_BOT_TOKEN='...'      # from @BotFather, kept out of the repo
    python3 src/telegram_bot.py

Long polling, no webhook, so it runs anywhere with an outbound connection.
"""
from __future__ import annotations

import html
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics as m  # noqa: E402
import qa  # noqa: E402

API = "https://api.telegram.org/bot{token}/{method}"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()

SESSIONS: dict[int, qa.Session] = {}
LAST: dict[int, qa.Answer] = {}


def _segments(text):
    """Split answer text into plain parts and fenced code parts.

    SQL goes inside a fence so it renders as a code block: in plain text Telegram
    auto-links "o.name" (".name" is a real TLD) and wraps the query mid-line, which
    breaks the one thing the feature exists for, a query you can copy and run.
    """
    parts, buf, in_code = [], [], False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if in_code:
                parts.append(("code", "\n".join(buf)))
            elif buf:
                parts.append(("text", "\n".join(buf)))
            buf, in_code = [], not in_code
            continue
        buf.append(line)
    if buf:
        parts.append(("code" if in_code else "text", "\n".join(buf)))
    return parts


def render(answer: qa.Answer) -> str:
    """Telegram has no tables, so tables and SQL go in monospace blocks."""
    out, headline_done = [], False
    for kind, body in _segments(answer.text):
        if kind == "code":
            out.append("<pre>" + html.escape(body) + "</pre>")
            continue
        lines = [l for l in body.splitlines() if l.strip()]
        if not lines:
            continue
        if not headline_done:
            out.append(f"<b>{html.escape(lines[0])}</b>")
            headline_done = True
            lines = lines[1:]
        if lines:
            out.append("\n".join(html.escape(l) for l in lines))
    if answer.columns and answer.rows and len(answer.columns) > 3:
        # A wide table is unreadable in a phone-width monospace block: every row wraps
        # mid-line and the totals scroll away. Wide answers become cards instead, one
        # vendor or outlet per two short lines, bounded so the message stays readable.
        out.append(html.escape("\n".join(_cards(answer))))
    elif answer.columns and answer.rows:
        widths = [len(str(c)) for c in answer.columns]
        for row in answer.rows:
            for i, cell in enumerate(row):
                if i < len(widths):
                    widths[i] = max(widths[i], len(str(cell)))
        def fmt(row):
            cells = []
            for i, cell in enumerate(row):
                text = str(cell)
                cells.append(text.rjust(widths[i]) if i else text.ljust(widths[i]))
            return " | ".join(cells)
        table = [fmt(answer.columns)] + [fmt(r) for r in answer.rows]
        out.append("<pre>" + html.escape("\n".join(table)) + "</pre>")
    notes = list(getattr(answer.result, "notes", []) or [])
    for note in notes:
        out.append(f"<i>{html.escape(note)}</i>")
    if answer.result:
        out.append("Ask <b>show working</b> to see the query behind this.")
    return "\n\n".join(out)


CARD_MAX = 10         # cards shown before the message names the remainder


def _cards(answer) -> list[str]:
    """Wide tables as two-line cards: a name, then its figures on one short line."""
    cols = [str(c) for c in answer.columns]
    lines = []
    for i, row in enumerate(answer.rows[:CARD_MAX], start=1):
        cells = list(row)
        # A leading rank column is the card's number already, so the title is the name
        # after it: "1. 1 / Outlet Koramangala" was the shape that got this wrong.
        if len(cells) > 1 and str(cells[0]).strip().isdigit():
            title, rest_cols, rest_vals = cells[1], cols[2:], cells[2:]
        else:
            title, rest_cols, rest_vals = cells[0], cols[1:], cells[1:]
        lines.append(f"{i}. {title}")
        rest = [f"{col} {val}" for col, val in zip(rest_cols, rest_vals)
                if str(val).strip() not in ("", "-")]
        if rest:
            lines.append("   " + " \u00b7 ".join(rest))
    if len(answer.rows) > CARD_MAX:
        lines.append(f"...and {len(answer.rows) - CARD_MAX} more. Ask \"top "
                     f"{len(answer.rows)}\" with the same question to list them all.")
    return lines


LIMIT = 3900          # Telegram rejects anything over 4096 characters


def split_message(text, limit=LIMIT):
    """Break a long answer into messages Telegram will accept.

    A table sits inside <pre>...</pre>, and a message with an unclosed tag is
    rejected, so a split inside the table closes the block and reopens it in the
    next message. That keeps a long vendor list readable instead of failing.
    """
    if len(text) <= limit:
        return [text]
    parts, chunk, in_pre = [], [], False
    for line in text.split("\n"):
        extra = len(line) + 1 + (len("</pre>") if in_pre else 0)
        if sum(len(x) + 1 for x in chunk) + extra > limit and chunk:
            body = "\n".join(chunk)
            if in_pre:
                body += "</pre>"
            parts.append(body)
            chunk = ["<pre>"] if in_pre else []
        chunk.append(line)
        if "<pre>" in line:
            in_pre = True
        if "</pre>" in line:
            in_pre = False
    if chunk:
        parts.append("\n".join(chunk))
    return parts


def send(token, chat_id, text):
    for part in split_message(text):
        resp = requests.post(API.format(token=token, method="sendMessage"),
                             json={"chat_id": chat_id, "text": part, "parse_mode": "HTML",
                                   "disable_web_page_preview": True}, timeout=30)
        if resp.status_code != 200:
            print("send failed:", resp.status_code, resp.text[:200])


def run(token):
    print("polling; Ctrl-C to stop")
    offset = None
    con = m.connect()
    while True:
        try:
            resp = requests.get(API.format(token=token, method="getUpdates"),
                                params={"timeout": 30, "offset": offset}, timeout=40)
            payload = resp.json()
        except Exception as exc:                      # network hiccup: wait and retry
            print("poll failed:", exc)
            time.sleep(3)
            continue
        for update in payload.get("result", []):
            offset = update["update_id"] + 1
            message = update.get("message") or {}
            chat_id = (message.get("chat") or {}).get("id")
            if not chat_id:
                continue
            if "voice" in message or "audio" in message:
                send(token, chat_id, "I can only read text for now. Type the question and "
                                     "I will answer it.")
                continue
            text = message.get("text", "")
            if text.startswith("/start") or text.startswith("/help"):
                send(token, chat_id, render(qa.answer_help()))
                continue
            session = SESSIONS.setdefault(chat_id, qa.Session())
            answer = qa.route(con, text, session, LAST.get(chat_id))
            LAST[chat_id] = answer
            send(token, chat_id, render(answer))


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Put it in the environment, "
                         "never in a file in this repo.")
    if os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip():
        # Telegram rejects getUpdates while a webhook is registered, so polling here
        # would only fail in a loop. The web server serves the webhook instead.
        raise SystemExit("TELEGRAM_WEBHOOK_SECRET is set: run src/web.py, which serves "
                         "the webhook, instead of polling.")
    run(TOKEN)
