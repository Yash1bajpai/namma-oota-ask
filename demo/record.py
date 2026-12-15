"""Record the web chat answering questions, as a screen recording.

Drives the real app in headless Chrome over CDP, captures a frame after each
step, then ffmpeg turns the frames into an mp4. No mocked-up screenshots: this
is the app running.
"""
from __future__ import annotations

import base64
import json
import re
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websocket  # websocket-client

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "demo" / "frames"
PORT = 8011

QUESTIONS = [
    "How much did Zomato pay us in October, and does it match our sales?",
    "Which vendors haven't we paid, and how much do we owe them?",
    "Which outlet did best last month?",
    "and for Indiranagar?",
    "How much cash never reached the bank?",
    "show working",
]


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.id = 0

    def call(self, method, **params):
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.id:
                return msg.get("result", {})

    def js(self, expr):
        return self.call("Runtime.evaluate", expression=expr, awaitPromise=True,
                         returnByValue=True)


def wait_for(url, tries=60):
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            time.sleep(0.25)
    return False


def main():
    FRAMES.mkdir(parents=True, exist_ok=True)
    for old in FRAMES.glob("*.png"):
        old.unlink()

    env = dict(os.environ, PORT=str(PORT))
    server = subprocess.Popen([sys.executable, str(ROOT / "src" / "web.py")], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    chrome = subprocess.Popen([
        "google-chrome", "--headless=new", "--remote-debugging-port=9222",
        "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--remote-allow-origins=*",
        "--window-size=1000,1500", "--force-device-scale-factor=1",
        "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_for(f"http://localhost:{PORT}/health"):
            raise SystemExit("web app did not start")
        time.sleep(1.5)
        targets = json.loads(urllib.request.urlopen("http://localhost:9222/json").read())
        page = next(t for t in targets if t["type"] == "page")
        cdp = CDP(page["webSocketDebuggerUrl"])
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Emulation.setDeviceMetricsOverride", width=1000, height=1500,
                 deviceScaleFactor=1, mobile=False)
        cdp.call("Page.navigate", url=f"http://localhost:{PORT}/")
        time.sleep(2.5)

        def shot(name):
            data = cdp.call("Page.captureScreenshot", format="png")["data"]
            (FRAMES / name).write_bytes(base64.b64decode(data))
            print("frame", name)

        captured = []
        shot("00-start.png")
        for i, q in enumerate(QUESTIONS, start=1):
            cdp.js(f"ask({json.dumps(q)})")
            time.sleep(3.0 if i == 1 else 2.0)
            slug = re.sub(r"[^a-z0-9]+", "_", q.lower())[:32].strip("_")
            shot(f"{i:02d}-{slug}.png")
            # keep what the page actually rendered, so it can be checked against the engine
            dom = cdp.js("document.getElementById('log').lastElementChild.innerText")
            captured.append({"question": q,
                             "dom_text": (dom.get("result") or {}).get("value", "")})
        (FRAMES / "answers.json").write_text(json.dumps(captured, indent=2))
        cdp.js("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(0.8)
        shot(f"{len(QUESTIONS)+1:02d}-end.png")
    finally:
        chrome.terminate()
        server.terminate()
        chrome.wait(timeout=10)
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
