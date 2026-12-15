"""Telegram webhook adapter: the same engine as the polling bot, pushed instead.

A webhook handler has one job under time pressure. Telegram wants its POST
answered quickly, and a free-tier host may still be booting when the update
arrives. So the handler checks the secret, hands the update to a background
thread, and returns 200. The answer is computed and sent from that thread. If
the cold start is slow, the reviewer waits; the delivery is not counted as
failed and nothing is retried on top of it.

Registering the webhook is a one-time command, deliberately not part of
startup:

    export TELEGRAM_BOT_TOKEN='...'          # from @BotFather, never in the repo
    export TELEGRAM_WEBHOOK_SECRET='...'     # any long random string you choose
    curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
         -d "url=https://<host>/telegram/$TELEGRAM_WEBHOOK_SECRET" \
         -d "secret_token=$TELEGRAM_WEBHOOK_SECRET" \
         -d 'allowed_updates=["message"]' -d drop_pending_updates=true

The secret travels in the URL path and in the X-Telegram-Bot-Api-Secret-Token
header; both are checked, and a mismatch is refused. Telegram only allows
A-Za-z0-9_- in a secret_token, so keep it to those characters.
"""
from __future__ import annotations

import hmac
import json
import os
import sys
import threading
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics as m  # noqa: E402
import qa  # noqa: E402
import telegram_bot as tb  # noqa: E402

TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
SECRET_ENV = "TELEGRAM_WEBHOOK_SECRET"
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"
PREFIX = "/telegram/"

NO_TEXT = "I can only read text for now. Type the question and I will answer it."

# Per chat, exactly like the polling adapter: a follow-up such as "and for
# Indiranagar?" means whatever the same chat asked a moment ago.
SESSIONS: dict[int, qa.Session] = {}
LAST: dict[int, qa.Answer] = {}

_THREADS: list[threading.Thread] = []


def reset():
    """Drop remembered conversations. Used by the tests."""
    SESSIONS.clear()
    LAST.clear()


# ------------------------------------------------------------------ the work


def chat_id_of(update):
    message = update.get("message") or {}
    return (message.get("chat") or {}).get("id")


def replies_for(update, con):
    """The messages to send back for one update, in order. Empty means ignore."""
    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if not chat_id:
        return []
    text = (message.get("text") or "").strip()
    if not text:
        return [NO_TEXT]
    if text.startswith("/start") or text.startswith("/help"):
        return [tb.render(qa.answer_help())]
    session = SESSIONS.setdefault(chat_id, qa.Session())
    answer = qa.route(con, text, session, LAST.get(chat_id))
    LAST[chat_id] = answer
    return [tb.render(answer)]


def default_sender(token, chat_id, text):
    try:
        resp = requests.post(tb.API.format(token=token, method="sendMessage"),
                             json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": True}, timeout=30)
        if resp.status_code != 200:
            print("send failed:", resp.status_code, resp.text[:200])
    except requests.RequestException as exc:      # a reply that fails to send is logged
        print("send failed:", exc)                # and never takes the handler down


def deliver(token, chat_id, texts, sender=None):
    sender = sender or default_sender
    for text in texts:
        for part in tb.split_message(text):
            sender(token, chat_id, part)


def handle_update(update, token, sender=None):
    """Runs off the request thread: answer, then send."""
    chat_id = chat_id_of(update)
    if chat_id is None:
        return
    con = m.connect()          # its own connection: this is a different thread
    try:
        texts = replies_for(update, con)
    except Exception as exc:                      # never leave a reviewer without a reply
        print("answer failed:", exc)
        texts = ["Sorry - that one broke. Try asking it another way."]
    finally:
        con.close()
    deliver(token, chat_id, texts, sender)


def drain(timeout=60):
    """Wait for the background replies. Used by the tests and on shutdown."""
    for thread in list(_THREADS):
        thread.join(timeout)
        if not thread.is_alive():
            _THREADS.remove(thread)


# ------------------------------------------------------------------ the door


def _header(headers, name):
    if headers is None:
        return ""
    try:
        value = headers.get(name)
    except AttributeError:
        value = None
    if value:
        return value
    for key, val in getattr(headers, "items", lambda: [])():
        if key.lower() == name.lower():
            return val
    return ""


def _same(given, expected):
    return hmac.compare_digest(str(given).encode(), str(expected).encode())


def handle_request(path, headers, body, token=None, expected_secret=None,
                   sender=None, wait=False):
    """Check the secret, start the work, return at once. (status, payload)."""
    expected = (expected_secret if expected_secret is not None
                else os.environ.get(SECRET_ENV, "")).strip()
    if not expected:
        return 403, {"ok": False, "error": "webhook secret is not configured"}

    route = str(path or "").split("?", 1)[0]
    given_path = route[len(PREFIX):] if route.startswith(PREFIX) else ""
    if not (_same(given_path, expected) and _same(_header(headers, SECRET_HEADER), expected)):
        return 403, {"ok": False, "error": "forbidden"}

    try:
        update = json.loads(body or b"{}")
    except (ValueError, TypeError):
        return 400, {"ok": False, "error": "body is not json"}
    if not isinstance(update, dict):
        return 400, {"ok": False, "error": "body is not an update"}

    bot_token = token if token is not None else os.environ.get(TOKEN_ENV, "").strip()
    if wait:
        handle_update(update, bot_token, sender)
    else:
        thread = threading.Thread(target=handle_update, args=(update, bot_token, sender),
                                  daemon=True)
        thread.start()
        _THREADS.append(thread)
    return 200, {"ok": True}
