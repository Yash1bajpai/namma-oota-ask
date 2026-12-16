"""A small web chat for the books. Standard library only, no build step.

    python3 src/web.py            # http://localhost:8000

This is the same engine the Telegram adapter calls; it exists so the bot can be
tried without a phone.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics as m  # noqa: E402
import qa  # noqa: E402
import telegram_webhook  # noqa: E402

SESSIONS: dict[str, qa.Session] = {}
LAST: dict[str, qa.Answer] = {}

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Namma Oota Kitchens - ask the books</title>
<style>
  :root { --ink:#16181d; --muted:#6b7280; --line:#e5e7eb; --accent:#0f766e; --bg:#f7f7f5; }
  * { box-sizing:border-box; }
  body { margin:0; font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
         background:var(--bg); color:var(--ink); }
  .wrap { max-width:860px; margin:0 auto; padding:28px 20px 120px; }
  header h1 { font-size:20px; margin:0 0 4px; letter-spacing:-0.01em; }
  header p { margin:0 0 24px; color:var(--muted); font-size:14px; }
  .msg { margin:18px 0; }
  .q { display:flex; justify-content:flex-end; }
  .q div { background:#0f766e; color:#fff; padding:10px 14px; border-radius:14px 14px 4px 14px;
           max-width:80%; }
  .a { background:#fff; border:1px solid var(--line); border-radius:14px 14px 14px 4px;
       padding:14px 16px; max-width:92%; }
  .a h3 { font-size:15px; margin:0 0 10px; font-weight:600; }
  table { border-collapse:collapse; width:100%; font-size:14px; margin:6px 0 10px; }
  th, td { text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); }
  th { color:var(--muted); font-weight:500; font-size:12px; text-transform:uppercase;
       letter-spacing:.04em; }
  td.n, th.n { text-align:right; font-variant-numeric:tabular-nums; }
  .note { color:var(--muted); font-size:13px; margin:8px 0 0; }
  .work { margin-top:10px; }
  .work button { font:inherit; font-size:13px; color:var(--accent); background:none;
                 border:none; padding:0; cursor:pointer; }
  .work pre, .a > pre { background:#f3f4f6; padding:12px; border-radius:8px; overflow-x:auto;
              font-size:12px; margin:8px 0 0; white-space:pre-wrap; }
  .chips { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 0; }
  .chips button { font:inherit; font-size:13px; padding:7px 11px; border-radius:999px;
                  border:1px solid var(--line); background:#fff; color:var(--ink); cursor:pointer; }
  .chips button:hover { border-color:var(--accent); color:var(--accent); }
  form { position:fixed; left:0; right:0; bottom:0; background:var(--bg);
         border-top:1px solid var(--line); padding:14px 20px; }
  .bar { max-width:860px; margin:0 auto; display:flex; gap:10px; }
  input[type=text] { flex:1; font:inherit; padding:12px 14px; border:1px solid var(--line);
                     border-radius:12px; background:#fff; }
  input[type=text]:focus { outline:2px solid var(--accent); outline-offset:-1px; }
  button.send { font:inherit; padding:12px 18px; border-radius:12px; border:0;
                background:var(--accent); color:#fff; cursor:pointer; }
</style></head>
<body><div class="wrap">
<header>
  <h1>Namma Oota Kitchens &mdash; ask the books</h1>
  <p>8 Bengaluru outlets, Sep&ndash;Nov 2026. Every answer comes from SQL over the sheet;
     ask &ldquo;show working&rdquo; to see the queries behind it.</p>
</header>
<div id="log"></div>
<div class="chips" id="chips">
  <button>How much did Zomato pay us in October, and does it match our sales?</button>
  <button>Which vendors haven't we paid, and how much do we owe them?</button>
  <button>Which outlet did best last month?</button>
  <button>Which vendors are overdue, and what happens to cash if we pay them all this week?</button>
  <button>Compare Zomato payouts to sales for each outlet in October</button>
</div>
</div>
<form id="f"><div class="bar">
  <input id="q" type="text" autocomplete="off" placeholder="Ask about sales, payouts, vendors, cash...">
  <button class="send" type="submit">Ask</button>
</div></form>
<script>
const log = document.getElementById('log');
let sid = localStorage.getItem('sid');
if (!sid) { sid = Math.random().toString(36).slice(2); localStorage.setItem('sid', sid); }

function esc(s){ return String(s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
function moneyish(v){ return /^[\\-\\d,]+(\\.\\d+)?$/.test(String(v)) || String(v).endsWith('%'); }

function renderTable(cols, rows){
  if (!rows.length) return '';
  let h = '<table><thead><tr>' + cols.map(c => '<th>'+esc(c)+'</th>').join('') + '</tr></thead><tbody>';
  for (const r of rows) {
    h += '<tr>' + r.map((c,i) => '<td class="'+(moneyish(c)?'n':'')+'">'+esc(c)+'</td>').join('') + '</tr>';
  }
  return h + '</tbody></table>';
}

function addAnswer(a){
  const d = document.createElement('div');
  d.className = 'msg a';
  let h = '';
  const lines = a.text.split('\\n');
  h += '<h3>' + esc(lines[0]) + '</h3>';
  const rest = lines.slice(1).filter(l => l.trim());
  if (rest.length) h += rest.map(l => '<p class="note">' + esc(l) + '</p>').join('');
  if (a.intent === 'working') {
    // the working text fences its SQL for the bot; the page puts all of it in one <pre>
    d.innerHTML = '<pre>' + esc(a.text.replace(/^```.*$/gm, '').trim()) + '</pre>';
    log.appendChild(d);
    d.scrollIntoView({behavior:'smooth', block:'end'});
    return;
  }
  h += renderTable(a.columns, a.rows);
  if (a.notes && a.notes.length)
    h += a.notes.map(n => '<p class="note">' + esc(n) + '</p>').join('');
  if (a.working) {
    h += '<div class="work"><button>show working</button><pre style="display:none">'
       + esc(a.working) + '</pre></div>';
  }
  d.innerHTML = h;
  const btn = d.querySelector('.work button');
  if (btn) btn.onclick = () => {
    const pre = d.querySelector('.work pre');
    pre.style.display = pre.style.display === 'none' ? 'block' : 'none';
  };
  log.appendChild(d);
  d.scrollIntoView({behavior:'smooth', block:'end'});
}

async function ask(text){
  if (!text.trim()) return;
  document.getElementById('chips').style.display = 'none';
  const q = document.createElement('div');
  q.className = 'msg q'; q.innerHTML = '<div>' + esc(text) + '</div>';
  log.appendChild(q);
  const res = await fetch('/ask', {method:'POST', headers:{'content-type':'application/json'},
                                  body: JSON.stringify({q: text, sid})});
  addAnswer(await res.json());
}

document.getElementById('f').onsubmit = e => {
  e.preventDefault();
  const el = document.getElementById('q');
  ask(el.value); el.value = '';
};
for (const b of document.querySelectorAll('#chips button')) {
  b.onclick = () => { ask(b.textContent); document.getElementById('chips').style.display='none'; };
}
</script></body></html>
"""


def answer_payload(question, sid):
    session = SESSIONS.setdefault(sid, qa.Session())
    con = m.connect()          # one read-only connection per request: the server is threaded
    try:
        answer = qa.route(con, question, session, LAST.get(sid))
    finally:
        con.close()
    LAST[sid] = answer
    working = ""
    if answer.result:
        working = answer.result.sql.strip()
        if answer.result.params:
            working += "\n\n-- parameters: " + str(answer.result.params)
        working += f"\n\n-- rows returned: {len(answer.result.rows)}"
    return {
        "text": answer.text,
        "columns": answer.columns,
        "rows": [[str(c) for c in row] for row in answer.rows],
        "notes": list(getattr(answer.result, "notes", []) or []),
        "intent": answer.intent,
        "working": working,
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if self.path == "/health":
            return self._send(200, json.dumps({"ok": True}))
        self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if self.path.split("?", 1)[0].startswith(telegram_webhook.PREFIX):
            length = int(self.headers.get("content-length", 0))
            raw = self.rfile.read(length)
            status, payload = telegram_webhook.handle_request(self.path, self.headers, raw)
            return self._send(status, json.dumps(payload))
        if self.path != "/ask":
            return self._send(404, json.dumps({"error": "not found"}))
        length = int(self.headers.get("content-length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        self._send(200, json.dumps(answer_payload(payload.get("q", ""), payload.get("sid", "web"))))


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"listening on http://localhost:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
