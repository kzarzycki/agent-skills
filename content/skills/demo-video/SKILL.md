---
name: demo-video
description: Use when asked to make a recorded demo video for a talk, workshop, presentation or internal show-and-tell, showing a web app or an agent workflow doing one real piece of work end to end, especially when parts of it are slow (agents working, builds, background jobs) or happen in several tabs or on a phone.
metadata:
  requires: "ffmpeg uv"
---

# Demo video

A demo video for a talk shows one real piece of work end to end, in the real UI, so the
audience sees how it works rather than a description of it. It is made from a storyboard,
recorded headless while the work really happens, with captions, a visible cursor and every
wait fast-forwarded under a badge, then the still stretches are cut. For a short recording
posted on a PR as evidence of a change, use the `demo` skill instead.

## 1. Brief and subject

- Write a brief first, in the project's folder: audience, length, where it plays (a call's
  screen share, a projector), the voice of the captions, and the status with the next step, so
  the work restarts after a break. The video is silent: captions carry it, and the presenter
  talks over it live.
- Pick a subject small enough to finish within an hour, real enough to have one genuine
  decision in it (something the app or the agent has to ask about), and with edge cases a
  checker can find. A toy repo or a demo tenant keeps client and private data off screen.
- Write the trigger in the presenter's own words: the request as they'd really type it, not a
  scripted prompt that names the internals.

## 2. Storyboard

One beat per thing the viewer should take away, each with a still and a one-line caption:

- A **real** still is a screenshot of the screen as it is now. A **mock** still is a drawn
  wireframe of a screen that doesn't exist yet; mark it, and replace it with the real screen
  in the recording.
- A caption says what happens and why it matters, in the presenter's voice: plain, one line,
  no adjectives.
- Give the whole a target length. The parts that don't depend on the run (search, settings,
  history) are their own beats, recorded separately.

Rehearse the run on a throwaway copy before the real take. Rehearsals find the selectors, the
first-visit popups, the steps that take long and the ones the app does differently than you
expected.

## 3. Record

Use `scripts/recorder.py`. It runs a headless Chromium with the presenter's logins, so nothing
appears on their screen, screenshots the active tab for each frame and draws on top: a browser
frame with tabs and the address bar, the cursor moving to each element, a ring on each click,
the caption as a lower third, a "▶▶ 10×" badge while a wait is fast-forwarded, and a phone
bezel for steps done on a phone. Frames go to ffmpeg at 30 fps, 1920×1080, H.264.

A terminal beat (a command and its output) is a VHS tape instead, as in the `demo` skill's
CLI recorder: `Set Width 1920`, `Set Height 1080`, a plain prompt set under `Hide`, and a
typed `# ...` line as the caption (zsh needs `setopt interactivecomments`). Wait on the
prompt coming back, `Wait@3m /^\$\s*$/`, not on output text that may have scrolled away,
and answer every interactive question in the tape, so the take can't stop on a prompt that
would publish something (a "create a GitHub repo?" question).

A page video (Playwright's `recordVideo`) doesn't do this: headless it has no cursor, no tabs,
no address bar, and a link opened in a new tab is a different file, so a viewer can't follow
where a click went.

```sh
uv run --with playwright --with pillow python scripts/recorder.py auth /tmp/x/auth.json app.example.com,github.com cdp=http://127.0.0.1:<port>
uv run --with playwright --with pillow python scripts/recorder.py scenarios.py <scenario> /tmp/x/auth.json take1.mp4 base=https://app.example.com key=value
```

- `auth` copies the cookies and local storage of the named domains from a running browser over
  CDP into a file only you can read. `cdp=` is required: name the port of the browser that
  holds the logins, since another browser on the machine answers on another port. Log in there
  first: a page without its login records as a 404 or a login page.
- A second account (a reviewer, an admin) is its own take with its own auth file: log in as
  them in the browser, copy, log back in. The takes are joined in step 4. The file is a set of live sessions: keep it in a temp folder, never in a
  repo, and delete it when the recording is done.
- `scenarios.py` is the project's file, next to its storyboard. It defines `run_<name>(r, **kw)`
  functions, optional `prewarm(ctx)` (dismiss first-visit popups off camera, before frame one),
  optional `BASE` (the app's URL) and optional `COMMANDS` for director mode.
- `DEMO_HIDE="Row a|Row b"` hides list rows with exactly that text, before the page paints
  them: other clients' projects, unrelated sessions.
- Playwright's Chromium must be installed once: `uv run --with playwright playwright install chromium`.

### Pick the driver by what you know in advance

| On screen | Driver |
|---|---|
| A fixed path through state that already exists | a scripted scenario |
| A real run whose next step you can't know (an agent asks, a check fails, a report is thin) | `director` |
| A beat that changes state or shows a cached result (sends, resolves, recomputes) | a scripted scenario, with fresh state set up through the app's API before each take |
| Both: a state change whose steps you can't know | `director`, with fresh state set up before the take |

A scripted scenario, with a wait that follows the app instead of a timer:

```python
from recorder import soft


def run_ticket(r, ticket):
    r.open(f"/tickets/{ticket}")
    r.caption("I raise the issue on the table")
    r.click(r.page.get_by_role("button", name="Raise issue"))
    r.type("Row counts dropped 40% since Monday", enter=True)
    r.caption("Lineage recomputes in the background")
    # Record real time, played 10x faster under the badge, until the API says it's done (max 20 min).
    r.live(
        1200,
        speed=10,
        until=lambda: r.api(f"/api/tickets/{ticket}").get("lineage") == "ready",
        every=1.5,
    )
    r.live(3)  # real speed again, so the viewer sees the result land
    # cosmetic: skip it rather than lose the take
    soft(lambda: r.click(r.page.get_by_text("Show lineage")))
    r.hold(3)
    r.caption(None)
    r.hold(1)
```

The recorder's verbs: `open`, `click` (`new_tab=True` Ctrl- or Cmd-clicks into a new tab), `type`,
`scroll`, `hold`, `live`, `move`, `to_page`, `switch_tab`, `new_tab` (types the address),
`phone_open`, `tap`, `phone_close`, `caption`, `api`. `r.api(path)` reads the app's API with
the same cookies, so a wait ends on the real event. An app whose API wants a bearer token from
local storage answers it with 401 and the wait runs to its limit: check `r.api` in rehearsal,
or wait on the page instead, `until=lambda: r.page.get_by_text("Ready").count() > 0`.

To land near a target length, pick the speed from the rehearsal: a wait of 5 minutes that
should take 30 s on screen plays at `speed=10`.

Keep the waits in, fast-forwarded with the badge, rather than cut out: the viewer sees the work
happen and that time passed. A wait where nothing on the page moves is a still, and step 4
cuts it to 1.5 s with its badge; when how long it took matters, say it in the caption
("lineage takes about 5 minutes").

### Director mode: a real run

```sh
uv run --with playwright --with pillow python scripts/recorder.py scenarios.py director /tmp/x/auth.json run.mp4 ctl=/tmp/x/ctl start=/ speed=10
```

It records the active tab, fast-forwarded, and runs each line appended to the control file, one
at a time. Start it in the background, watch the run through the app's API, and append the
next step when the run gets there:

```sh
echo 'caption The agent asks one question, as a card in my inbox' >> /tmp/x/ctl
echo 'open /inbox' >> /tmp/x/ctl
```

Built in: `caption <text|->`, `speed <n>`, `hold <s>`, `scroll <dy>`, `tab <i>`,
`newtab <url>`, `goto <url>`, `hover <href part>`, `open <href part>` (hover, then Ctrl- or Cmd-click
into a new tab), `click <selector>`, `type <text>`, `enter`, `quit`. The app's own steps
(answer a card, open a panel) go in the scenarios file's `COMMANDS = {"answer": fn(r, arg)}`.
A step whose element never shows is skipped after Playwright's 30 s timeout and the recording
goes on; the still it leaves is cut later.

When the run does something you didn't plan (an extra question, a report without links),
follow it on camera: ask the follow-up, show the answer. That is the demo.

### What the recorder does is real

The recorder is logged in as the presenter, so its clicks are theirs: opening a page marks it
read, answering a card answers it, a merge button merges. Before a take, get the presenter's go
for every action in it that can't be undone (merge, send, publish, delete), the same as without
a camera.

## 4. Cut and assemble

```sh
uv run python scripts/cut.py take1.mp4 take1_cut.mp4 8   # still stretches over 8 s keep their first 1.5 s
ffmpeg -i run_cut.mp4 -i terminal.mp4 -filter_complex \
  "[0:v]fps=30,scale=1920:1080,setsar=1[a];[1:v]fps=30,scale=1920:1080,setsar=1[b];[a][b]concat=n=2:v=1:a=0[v]" \
  -map "[v]" -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -movflags +faststart demo.mp4
ffmpeg -i demo.mp4 -vf fps=1/10,scale=480:-1,tile=6x4 sheet.png
```

- Join with the `concat` filter, each input brought to 30 fps and 1080p first. The concat
  demuxer (`-f concat`) silently drops a clip whose frame rate differs (a VHS tape is 25 fps),
  with exit 0; `-c copy` breaks on takes whose encoder settings differ even slightly.
- A `min_still` under about 8 s also cuts the holds a viewer needs to read a screen.
- Look at every frame of the contact sheet: each beat is there in order, text is readable, and
  no token, other client's name or unrelated tab is on screen.
- Write the video to the project's output folder, kept out of git.

## 5. Honest on camera

- Keep the misses of the real run in, with a caption that says what went wrong and what fixes
  it. An audience of engineers trusts a run with a visible miss more than a clean one.
- Fast-forward always carries its badge; a mock still is labelled as one.

## 6. After the take

- Rewrite the storyboard and the run-of-show to what the recording shows: the real ids and
  links of what was created, the real length, what changed from the plan.
- File each miss the run showed as a follow-up for after the talk.
- Delete the auth file, and update the brief's status with the next step.

## Common mistakes

| Mistake | What happens | Instead |
|---|---|---|
| A scripted path for a real run | The run takes another turn, the script clicks what isn't there | `director`, steps appended as the run gets there |
| Fixed sleeps for slow steps | Waits too short break the take, too long bore the viewer | `live(..., until=<API check>)`, fast-forwarded |
| Recording in the presenter's visible browser | It takes focus from what they're doing | headless, with copied cookies |
| Auth file in the project folder | Live sessions end up in git | temp folder, deleted after |
| Retaking a beat on used state | Comments already sent, cards already answered: the take shows nothing | set up fresh state through the API per take |
| Captions added afterwards as subtitles | They drift from the action | `caption()` at the moment it happens |
| Popups on first visit | A "what's new" dialog in frame one | dismiss them in `prewarm` |
| Joining with the concat demuxer (`-f concat`) | A clip at another frame rate (a 25 fps VHS tape) is dropped, with exit 0 | the `concat` filter, each input at 30 fps first (step 4) |
| Recording a tape on a busy machine (load average far above the core count) | VHS drops frames and plays the rest at the set rate, so a `Sleep 7s` hold shows for a second | check `uptime` before a take; compare the raw clip's length with the tape's `Sleep` total and re-record when it is much shorter |
| A site behind Cloudflare (claude.ai) in a headless take | "Just a moment..." or "Performing security verification" instead of the page, more often after a few runs | `auth` saves the cookie browser's user agent and the take reuses it; if the check still shows, record that page in the logged-in browser's background tab and join it as its own clip |
| A tape that waits on output text | The text scrolls off the last line and the wait times out | wait on the prompt coming back, `/^\$\s*$/` |
| A command that waits on a shared lock (a host gate slot, another run's lock) | The take hangs on other people's work | time each command in rehearsal; record one that finishes on its own |
| A caption naming what isn't on screen | An item sits under "Other…", or the list shows "no sessions" | check the contact sheet against every caption, and open the submenu or pick a row with content |
| A local page or file in the address bar | The video shows a path with a user or workspace name | serve or copy it from a neutral folder (`/tmp/<name>`) before a public post |
