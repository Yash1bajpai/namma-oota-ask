# The demo recordings

There are two, same six questions, same answers.

`demo-live.mp4` is recorded against the deployed site,
https://namma-oota-ask.onrender.com, so what you see is the live build. It was captured
by driving the deployed page in a browser and screenshotting each answer; the page's own
rendered text was saved alongside and then checked against the engine, six for six, so
no figure on screen is there without the code producing it. This is the one to watch.

`demo.mp4` is the same run against localhost, kept because it is the one `record.py` and
`verify.py` produce reproducibly on any machine.

---

# The local recording

`demo.mp4` is a recording of the web chat answering six questions in a row, in the
order below. It is produced by `record.py`, which drives the real app in headless
Chrome over the DevTools protocol and captures a frame after each answer; ffmpeg
stitches the frames into a video. Nothing is mocked: the frames are the app running
against `db/namma.db`.

    python3 demo/record.py
    python3 demo/verify.py      # every figure on screen must match what the engine returns
    ffmpeg -f concat -safe 0 -i list.txt -vf "fps=25,scale=1000:-2" -c:v libx264 demo.mp4

`record.py` also saves what the page rendered for each answer (`frames/answers.json`).
`verify.py` re-runs the same six questions through the engine and fails if any headline
or table cell on screen is not what the code returns, so the recording cannot drift from
the build it was made from.

Questions asked, in order:

1. How much did Zomato pay us in October, and does it match our sales?
   One date basis throughout: net order value less deductions equals payout expected,
   and expected less banked equals still to arrive.
2. Which vendors haven't we paid, and how much do we owe them?
   Every vendor with a balance, not a top-N.
3. Which outlet did best last month?
4. and for Indiranagar?            (follow-up: the same question, one thing changed)
5. How much cash never reached the bank?
   Cash collected, less petty cash, less the shortfall the cashiers recorded, against
   what was banked, with the residual stated as unexplained.
6. show working                    (prints the SQL behind the last answer)

The three questions the brief asks for are 1, 2 and 3. The rest show the two bonus
items (follow-ups, traceability) and the one thing added on top of the brief.
