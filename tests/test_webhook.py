"""The webhook adapter must answer Telegram fast, then answer the question.

Two things can go wrong and both are silent in production. A slow handler makes
Telegram count the delivery as failed and retry on top of the original, so the
first thing tested is that 200 comes back before the engine has run. And a
webhook that ignores the secret is an open door, so a wrong path or a wrong
header has to be refused.

The replies themselves are the same ones the polling bot sends, so they are
checked against the sheet's own figures, including a follow-up that only makes
sense because the chat asked something a moment earlier.

Run:  python3 tests/test_webhook.py
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import telegram_bot as tb  # noqa: E402
import telegram_webhook as tw  # noqa: E402
import web  # noqa: E402

SECRET = "test-secret-abc123"
CHAT = 741852963


def update(text, chat_id=CHAT, update_id=1, **message):
    body = {"message_id": update_id, "date": 1766000000,
            "chat": {"id": chat_id, "type": "private"}, "from": {"id": chat_id}}
    if text is not None:
        body["text"] = text
    body.update(message)
    return {"update_id": update_id, "message": body}


class Recorder:
    def __init__(self, delay=0.0):
        self.sent = []
        self.delay = delay

    def __call__(self, token, chat_id, text):
        if self.delay:
            time.sleep(self.delay)
        self.sent.append((chat_id, text))

    @property
    def texts(self):
        return [text for _, text in self.sent]


def post(update_dict, path="/telegram/" + SECRET, header=SECRET):
    headers = {"content-type": "application/json"}
    if header is not None:
        headers[tw.SECRET_HEADER] = header
    return tw.handle_request(path, headers, json.dumps(update_dict).encode(),
                             token="test-token", expected_secret=SECRET,
                             sender=Recorder(), wait=True)


class TheDoor(unittest.TestCase):
    def test_a_wrong_header_is_refused(self):
        status, _ = post(update("hello"), header="not-the-secret")
        self.assertEqual(status, 403)

    def test_a_missing_header_is_refused(self):
        status, _ = post(update("hello"), header=None)
        self.assertEqual(status, 403)

    def test_a_wrong_path_is_refused(self):
        status, _ = post(update("hello"), path="/telegram/wrong")
        self.assertEqual(status, 403)

    def test_an_unconfigured_secret_refuses_everything(self):
        status, payload = tw.handle_request("/telegram/" + SECRET, {}, b"{}",
                                            token="t", expected_secret="")
        self.assertEqual(status, 403)
        self.assertIn("not configured", payload["error"])

    def test_a_body_that_is_not_json_is_rejected(self):
        status, _ = tw.handle_request("/telegram/" + SECRET, {tw.SECRET_HEADER: SECRET},
                                      b"<xml/>", token="t", expected_secret=SECRET, wait=True)
        self.assertEqual(status, 400)

    def test_an_update_with_no_message_is_acknowledged_and_ignored(self):
        recorder = Recorder()
        status, _ = tw.handle_request("/telegram/" + SECRET, {tw.SECRET_HEADER: SECRET},
                                      b'{"update_id": 9}', token="t",
                                      expected_secret=SECRET, sender=recorder, wait=True)
        self.assertEqual(status, 200)
        self.assertEqual(recorder.sent, [])


class Speed(unittest.TestCase):
    def setUp(self):
        tw.reset()

    def test_200_comes_back_before_the_answer_is_sent(self):
        """The whole point: the handler must not wait for the engine or the network."""
        recorder = Recorder(delay=1.0)
        started = time.monotonic()
        status, _ = tw.handle_request(
            "/telegram/" + SECRET, {tw.SECRET_HEADER: SECRET},
            json.dumps(update("Which outlet did best last month?")).encode(),
            token="t", expected_secret=SECRET, sender=recorder, wait=False)
        elapsed = time.monotonic() - started
        self.assertEqual(status, 200)
        self.assertLess(elapsed, 0.35, f"handler took {elapsed:.2f}s - Telegram would retry")
        self.assertEqual(recorder.sent, [], "the reply must be sent off the request thread")
        tw.drain(timeout=10)
        self.assertEqual(len(recorder.sent), 1)
        self.assertIn("Koramangala", recorder.texts[0])


class TheAnswers(unittest.TestCase):
    def setUp(self):
        tw.reset()
        self.recorder = Recorder()

    def ask(self, text, chat_id=CHAT, update_id=1, **message):
        before = len(self.recorder.sent)
        status, _ = tw.handle_request(
            "/telegram/" + SECRET, {tw.SECRET_HEADER: SECRET},
            json.dumps(update(text, chat_id=chat_id, update_id=update_id, **message)).encode(),
            token="t", expected_secret=SECRET, sender=self.recorder, wait=True)
        self.assertEqual(status, 200)
        return self.recorder.texts[before:]      # only what this question produced

    def test_zomato_october(self):
        texts = self.ask("How much did Zomato pay us in October, and does it match our sales?")
        self.assertIn("INR 24,20,192.77 expected", texts[0])
        self.assertIn("INR 23,00,066.65 reached the bank", texts[0])

    def test_vendors_unpaid(self):
        texts = self.ask("Which vendors haven't we paid, and how much do we owe them?")
        self.assertIn("41 vendors", texts[0])
        self.assertIn("INR 42,11,215.50 outstanding", texts[0])

    def test_best_outlet_last_month(self):
        texts = self.ask("Which outlet did best last month?")
        self.assertIn("Best outlet in Nov-2026: Koramangala at INR 24,01,319.00", texts[0])

    def test_a_follow_up_uses_this_chats_memory(self):
        self.ask("Which outlet did best last month?")
        texts = self.ask("and for Indiranagar?", update_id=2)
        self.assertIn("Net sales for Indiranagar Nov-2026: INR 23,48,949.00", texts[0])

    def test_the_live_failure_sequence_through_the_adapter(self):
        """Exactly what his recording showed on 16 Dec: a Zomato payout question, then
        "and for Indiranagar?" over the webhook. The second answer must be the outlet's
        own slice, not the chain-wide answer again."""
        self.ask("How much did Zomato pay us in October, and does it match our sales?")
        texts = self.ask("and for Indiranagar?", update_id=2)
        self.assertIn("3,53,972.64", texts[0])
        self.assertIn("14.6% of the chain", texts[0])
        self.assertNotIn("40 settlements", texts[0])

    def test_a_follow_up_in_a_different_chat_gets_no_free_context(self):
        """Memory is per chat: a stranger's bare follow-up must not inherit anyone's."""
        self.ask("Which outlet did best last month?")
        texts = self.ask("and for Indiranagar?", chat_id=999, update_id=2)
        self.assertIn("cannot answer that", texts[0])

    def test_a_long_answer_is_split_into_telegram_sized_messages(self):
        """Splitting still works: anything longer than one message comes back in parts."""
        parts = tb.split_message("a line of an answer\n" * 400)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), 4096)

    def test_the_vendor_answer_fits_one_message(self):
        texts = self.ask("Which vendors haven't we paid, and how much do we owe them?")
        self.assertEqual(len(texts), 1)
        self.assertLessEqual(len(texts[0]), 4096)
        self.assertIn("42,11,215.50", texts[0])

    def test_a_voice_note_gets_a_plain_reply(self):
        texts = self.ask(None, voice={"file_id": "abc", "duration": 3})
        self.assertEqual(len(texts), 1)
        self.assertIn("only read text", texts[0])

    def test_start_returns_the_help(self):
        texts = self.ask("/start")
        self.assertIn("Ask", texts[0])
        self.assertGreater(len(texts[0]), 100)


class ThroughTheServer(unittest.TestCase):
    """The same door, reached over HTTP, so the wiring in src/web.py is covered."""

    @classmethod
    def setUpClass(cls):
        os.environ["TELEGRAM_WEBHOOK_SECRET"] = SECRET
        cls.sent = []
        cls._real_sender = tw.default_sender
        tw.default_sender = lambda token, chat_id, text: cls.sent.append((chat_id, text))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        tw.default_sender = cls._real_sender
        os.environ.pop("TELEGRAM_WEBHOOK_SECRET", None)

    def setUp(self):
        tw.reset()
        self.sent.clear()

    def _post(self, body, path="/telegram/" + SECRET, header=SECRET):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"content-type": "application/json"}
        if header is not None:
            headers[tw.SECRET_HEADER] = header
        con.request("POST", path, body=body, headers=headers)
        resp = con.getresponse()
        payload = resp.read()
        con.close()
        return resp.status, payload

    def test_the_route_answers_and_sends(self):
        status, _ = self._post(json.dumps(update("Which outlet did best last month?")).encode())
        self.assertEqual(status, 200)
        tw.drain(timeout=20)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Koramangala", self.sent[0][1])

    def test_the_route_refuses_a_stranger(self):
        status, _ = self._post(json.dumps(update("hello")).encode(), header="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(self.sent, [])

    def test_ask_still_works(self):
        status, payload = self._post(json.dumps({"q": "Which outlet did best last month?",
                                                 "sid": "t1"}).encode(), path="/ask")
        self.assertEqual(status, 200)
        self.assertIn("Koramangala", json.loads(payload)["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
