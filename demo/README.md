# The demo recording

`demo.mp4` is a recording of the web chat answering six questions in a row, in the
order below. It was produced by `record.py`, which drives the real app in headless
Chrome over the DevTools protocol and captures a frame after each answer, then ffmpeg
stitches the frames into a video. Nothing is mocked: the frames are the app running
against `db/namma.db`.

    python3 demo/record.py
    ffmpeg -f concat -safe 0 -i list.txt -vf "fps=25,scale=1000:-2" -c:v libx264 demo.mp4

Questions asked, in order:

1. How much did Zomato pay us in October, and does it match our sales?
2. Which vendors haven't we paid, and how much do we owe them?
3. Which outlet did best last month?
4. and for Indiranagar?          (a follow-up: same question, one thing changed)
5. Compare Zomato payouts to sales for each outlet in October
6. show working                 (prints the SQL behind the last answer)

The three questions the brief asks for are 1, 2 and 3. The rest show the two bonus
items: follow-ups that remember the last question, and every number being traceable.
