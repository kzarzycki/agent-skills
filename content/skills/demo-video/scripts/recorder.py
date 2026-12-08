"""Record a web walk-through as an MP4 that looks like a browser on a screen.

A headless Chromium carries the logins copied from your browser (into a temp auth file, never
into a repo), so nothing appears on your screen. A scenario drives it. Each step screenshots
the active tab and draws a browser frame (tabs, address bar), the mouse cursor, click rings,
a caption and a fast-forward badge on top. Frames go to ffmpeg at 30 fps as H.264, 1920x1080.

Usage:
  recorder.py auth <auth.json> <domain,domain> cdp=<http://127.0.0.1:PORT>
  recorder.py <scenarios.py> <scenario> <auth.json> <out.mp4> [key=value ...]

<scenarios.py> defines run_<scenario>(r, **kw) functions; `director` is built in (see direct()).
Optional hooks in it: prewarm(ctx), run before recording; COMMANDS = {"name": fn(r, arg)},
extra director commands.
"""

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from playwright.sync_api import sync_playwright

S = 1.5  # device scale: 1280 css px -> 1920 video px
VW, VH = 1280, 648  # page viewport, css px
TAB_H, BAR_H = 40, 32  # browser frame, css px
W, H = int(VW * S), 1080
CH = int((TAB_H + BAR_H) * S)
FPS = 30
PH = 900
PW = round(PH * 390 / 844)
PX = (W - PW) // 2
PY = 40  # phone screen in the video
HIDE = [t for t in os.environ.get("DEMO_HIDE", "").split("|") if t]
ICONS = {}


def font(px):
    for path in (
        "/System/Library/Fonts/SFNS.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(path):
            return ImageFont.truetype(path, int(px * S))
    return ImageFont.load_default(int(px * S))


def _cursor_sprite():
    pts = [(0, 0), (0, 17), (4.5, 13), (7.5, 20), (10, 19), (7, 12.5), (12.5, 12.5)]
    m = 3
    im = Image.new("RGBA", (int(16 * S) + 2 * m, int(23 * S) + 2 * m))
    ImageDraw.Draw(im).polygon(
        [(x * S + m, y * S + m) for x, y in pts],
        fill=(0, 0, 0, 255),
        outline=(255, 255, 255, 255),
        width=3,
    )
    return im, m


# Hides rows whose text is in DEMO_HIDE ("a|b|c") before the page paints them.
HIDE_JS = """(texts) => { const hide = () => { for (const el of document.querySelectorAll('a,button,span,div')) {
  if (el.children.length === 0 && texts.includes(el.textContent.trim())) {
    const row = el.closest('li,[role=treeitem],[role=row]') || el.parentElement; row.style.display = 'none'; } } };
  new MutationObserver(hide).observe(document, {subtree: true, childList: true}); hide(); }"""


def hide_rows(ctx):
    if HIDE:
        ctx.add_init_script(
            f"document.addEventListener('DOMContentLoaded', () => ({HIDE_JS})({json.dumps(HIDE)}))"
        )


def soft(fn):
    """A cosmetic step: a missing element must not abort a live run. Returns fn()'s value or None."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - any failure of a cosmetic step is skipped, by design
        print("soft step skipped:", str(e).splitlines()[0], file=sys.stderr)


class Tab:
    def __init__(self, page):
        self.page, self.title, self.url, self.icon, self.omnibox = page, "New Tab", "", None, None


class Recorder:
    def __init__(self, ctx, out, auth=None, base=""):
        self.ctx, self.auth, self.base = ctx, auth, base.rstrip("/")
        self.tabs, self.active = [], 0
        self.phone, self.phone_ctx, self.last_img = None, None, None
        self.cursor = (W * 0.6, H * 0.6)
        self.caption_text, self.badge = None, None
        self.emitted, self.t_out = 0, 0.0
        self.sprite, self.sprite_m = _cursor_sprite()
        self._chrome_key, self._chrome = None, None
        self.ff = subprocess.Popen(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{W}x{H}",
                "-r",
                str(FPS),
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                out,
            ],
            stdin=subprocess.PIPE,
        )

    # ---- tabs -------------------------------------------------------------
    @property
    def page(self):
        return self.tabs[self.active].page

    def _tab_geom(self):
        n = max(1, len(self.tabs))
        tw = min(220, (VW - 76 - 40) / n)
        return [(76 + i * tw, tw) for i in range(n)], 76 + n * tw + 6

    def _refresh_tab(self, t):
        try:
            t.title, t.url = t.page.title() or t.title, t.page.url
        except Exception:  # noqa: BLE001 - a tab mid-navigation keeps its last title
            return
        if t.icon is None and t.url.startswith("http"):
            host = re.sub(r"^https?://([^/]+).*", r"\1", t.url)
            t.icon = ICONS.get(host) or self._fetch_icon(t, host)

    def _fetch_icon(self, t, host):
        try:
            href = t.page.evaluate(
                "()=>{const l=[...document.querySelectorAll('link[rel~=icon]')].find(l=>!/svg/.test(l.type||l.href));return l?l.href:location.origin+'/favicon.ico'}"
            )
            im = Image.open(io.BytesIO(self.ctx.request.get(href).body())).convert("RGBA")
        except Exception:  # noqa: BLE001 - no usable favicon: draw a letter
            im = Image.new("RGBA", (32, 32))
            d = ImageDraw.Draw(im)
            d.ellipse((0, 0, 31, 31), fill=(120, 90, 200, 255))
            d.text((16, 16), host[:1].upper(), fill="white", anchor="mm", font=font(13))
        ICONS[host] = im = im.resize((int(16 * S), int(16 * S)))
        return im

    def chrome(self):
        key = tuple((t.title, t.icon is not None, t.omnibox) for t in self.tabs) + (
            self.active,
            self.tabs[self.active].url if self.tabs else "",
        )
        if key == self._chrome_key:
            return self._chrome
        im = Image.new("RGB", (W, CH), (222, 225, 230))
        d = ImageDraw.Draw(im)
        for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
            x = (16 + i * 20) * S
            y = TAB_H / 2 * S
            d.ellipse((x - 6 * S, y - 6 * S, x + 6 * S, y + 6 * S), fill=c)
        geom, plus_x = self._tab_geom()
        f = font(12)
        for i, (t, (x, tw)) in enumerate(zip(self.tabs, geom)):
            x0, x1, y0 = x * S, (x + tw - 2) * S, 8 * S
            if i == self.active:
                d.rounded_rectangle(
                    (x0, y0, x1, TAB_H * S + 10), radius=int(8 * S), fill=(255, 255, 255)
                )
            elif i + 1 != self.active and i + 1 < len(self.tabs):
                d.line(
                    ((x + tw - 1) * S, 16 * S, (x + tw - 1) * S, 32 * S),
                    fill=(170, 174, 180),
                    width=2,
                )
            if t.icon is not None:
                im.paste(t.icon, (int(x0 + 10 * S), int(16 * S)), t.icon)
            title = t.title
            while f.getlength(title) > (tw - 52) * S and len(title) > 1:
                title = title.rstrip("…")[:-1] + "…"
            d.text(
                (x0 + 32 * S, 24 * S),
                title,
                fill=(32, 33, 36) if i == self.active else (80, 84, 90),
                font=f,
                anchor="lm",
            )
            d.text((x1 - 14 * S, 24 * S), "×", fill=(95, 99, 104), font=font(13), anchor="mm")
        d.text((plus_x * S + 10 * S, 24 * S), "+", fill=(60, 64, 67), font=font(18), anchor="mm")
        y = TAB_H * S
        d.rectangle((0, y, W, CH), fill=(255, 255, 255))
        for i, g in enumerate("←→↻"):
            d.text(
                ((18 + i * 26) * S, y + BAR_H / 2 * S),
                g,
                fill=(95, 99, 104),
                font=font(15),
                anchor="mm",
            )
        d.rounded_rectangle(
            (96 * S, y + 4 * S, (VW - 60) * S, y + (BAR_H - 4) * S),
            radius=int(12 * S),
            fill=(241, 243, 244),
        )
        t = self.tabs[self.active] if self.tabs else None
        url = (
            t.omnibox
            if t and t.omnibox is not None
            else (re.sub(r"^https://", "", t.url) if t else "")
        )
        d.text((112 * S, y + BAR_H / 2 * S), url, fill=(32, 33, 36), font=font(13), anchor="lm")
        d.line((0, CH - 1, W, CH - 1), fill=(218, 220, 224), width=2)
        self._chrome_key, self._chrome = key, im
        return im

    # ---- frames -----------------------------------------------------------
    def shot(self):
        if self.phone:
            return Image.open(io.BytesIO(self.phone.screenshot())).convert("RGB")
        if not self.tabs:  # a phone-only take: nothing behind the phone yet
            return Image.new("RGB", (W, H - CH), (255, 255, 255))
        t = self.tabs[self.active]
        self._refresh_tab(t)
        if t.url in ("", "about:blank"):
            return Image.new("RGB", (W, H - CH), (255, 255, 255))
        return Image.open(io.BytesIO(self.page.screenshot())).convert("RGB").resize((W, H - CH))

    def compose(self, shot, cursor=None, ring=None):
        if self.phone:
            img = self.backdrop.copy()
            screen = shot.resize((PW, PH))
            mask = Image.new("L", (PW, PH))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, PW, PH), radius=60, fill=255)
            d = ImageDraw.Draw(img, "RGBA")
            d.rounded_rectangle(
                (PX - 16, PY - 16, PX + PW + 16, PY + PH + 16), radius=76, fill=(18, 18, 22)
            )
            img.paste(screen, (PX, PY), mask)
        else:
            img = Image.new("RGB", (W, H))
            img.paste(self.chrome(), (0, 0))
            img.paste(shot, (0, CH))
            d = ImageDraw.Draw(img, "RGBA")
        if ring:
            (rx, ry), k = ring
            r = (8 + 18 * k) * S
            d.ellipse(
                (rx - r, ry - r, rx + r, ry + r),
                outline=(124, 58, 237, int(230 * (1 - k))),
                width=int(3 * S),
            )
        if self.badge:
            f = font(15)
            tw = f.getlength(self.badge)
            x1, y0 = W - 24 * S, CH + 16 * S
            d.rounded_rectangle(
                (x1 - tw - 28 * S, y0, x1, y0 + 30 * S), radius=int(15 * S), fill=(17, 17, 27, 210)
            )
            d.text((x1 - 14 * S, y0 + 15 * S), self.badge, fill="white", font=f, anchor="rm")
        if self.caption_text:
            f = font(19)
            lines = self.caption_text.split("\n")
            tw = max(f.getlength(l) for l in lines)
            lh = 28 * S
            x0, y1 = (W - tw) / 2 - 22 * S, H - 26 * S
            y0 = y1 - lh * len(lines) - 18 * S
            d.rounded_rectangle((x0, y0, W - x0, y1), radius=int(12 * S), fill=(17, 17, 27, 225))
            for i, l in enumerate(lines):
                d.text((W / 2, y0 + 9 * S + lh * (i + 0.5)), l, fill="white", font=f, anchor="mm")
        if not self.phone:
            cx, cy = cursor or self.cursor
            img.paste(self.sprite, (int(cx) - self.sprite_m, int(cy) - self.sprite_m), self.sprite)
        return img

    def emit(self, img, dur):
        self.last_img = img
        self.t_out += dur
        n = round(self.t_out * FPS) - self.emitted
        if n > 0:
            b = img.tobytes()
            for _ in range(n):
                self.ff.stdin.write(b)
            self.emitted += n

    # ---- actions ----------------------------------------------------------
    def caption(self, text=None):
        self.caption_text = text

    def hold(self, sec):
        self.emit(self.compose(self.shot()), sec)

    def live(self, sec, speed=1.0, until=None, every=0.0):
        """Record real time for up to `sec` s, played `speed` times faster under a badge; stop when until() is true."""
        self.badge = f"▶▶  {speed:g}×" if speed > 1 else None
        t0 = last = time.monotonic()
        try:
            while time.monotonic() - t0 < sec and not (until and until()):
                shot = self.shot()
                if every:
                    time.sleep(max(0.0, every - (time.monotonic() - last)))
                now = time.monotonic()
                self.emit(self.compose(shot), (now - last) / speed)
                last = now
        finally:
            self.badge = None

    def move(self, x, y, ms=650):
        shot = self.shot()
        (x0, y0), n = self.cursor, max(1, int(ms / 1000 * FPS))
        for i in range(1, n + 1):
            k = i / n
            k = k * k * (3 - 2 * k)
            self.cursor = (x0 + (x - x0) * k, y0 + (y - y0) * k)
            self.emit(self.compose(shot), 1 / FPS)
        if y >= CH:
            self.page.mouse.move(x / S, (y - CH) / S)

    def to_page(self, locator, ms=650):
        locator.scroll_into_view_if_needed()
        b = locator.bounding_box()
        self.move((b["x"] + min(b["width"] / 2, 60)) * S, (b["y"] + b["height"] / 2) * S + CH, ms)

    def ring(self):
        shot = self.shot()
        for i in range(9):
            self.emit(self.compose(shot, ring=(self.cursor, i / 8)), 1 / FPS)

    def click(self, locator, settle=1.2, new_tab=False):
        """Move to the element, ring, click. new_tab=True Ctrl/Cmd-clicks a link into a new tab."""
        self.to_page(locator)
        self.ring()
        x, y = self.cursor[0] / S, (self.cursor[1] - CH) / S
        if new_tab:
            with self.ctx.expect_page() as pi:
                self.page.keyboard.down("ControlOrMeta")
                try:
                    self.page.mouse.click(x, y)
                finally:
                    self.page.keyboard.up("ControlOrMeta")
            self._add(pi.value)
            pi.value.wait_for_load_state()
        else:
            self.page.mouse.click(x, y)
        self.live(settle)

    def type(self, text, enter=False, chunk=3):
        for i in range(0, len(text), chunk):
            t0 = time.monotonic()
            self.page.keyboard.type(text[i : i + chunk], delay=12)
            self.emit(self.compose(self.shot()), time.monotonic() - t0)
        if enter:
            self.page.keyboard.press("Enter")
        self.live(0.6)

    def scroll(self, dy, steps=12):
        for _ in range(steps):
            self.page.mouse.wheel(0, dy / steps)
            self.emit(self.compose(self.shot()), 0.06)
        self.live(0.4)

    def _add(self, page):
        page.set_viewport_size({"width": VW, "height": VH})
        self.tabs.append(Tab(page))
        self.active = len(self.tabs) - 1
        page.bring_to_front()

    def open(self, url, settle=3):
        """First tab of a take: open url without the typing animation."""
        pg = self.ctx.new_page()
        pg.goto(self.url(url))
        self._add(pg)
        pg.wait_for_timeout(settle * 1000)
        return pg

    def switch_tab(self, i):
        (x, tw) = self._tab_geom()[0][i]
        self.move((x + tw / 2) * S, 24 * S)
        self.ring()
        self.active = i
        self.page.bring_to_front()
        self.live(0.6)

    def new_tab(self, url, typed=None):
        """Click +, type the address, load it."""
        url = self.url(url)
        _, plus_x = self._tab_geom()
        self.move(plus_x * S + 10 * S, 24 * S)
        self.ring()
        page = self.ctx.new_page()
        self._add(page)
        t = self.tabs[-1]
        shown = typed or re.sub(r"^https://", "", url)
        blank = Image.new("RGB", (W, H - CH), "white")
        for i in range(0, len(shown) + 1, 2):
            t.omnibox = shown[:i]
            self.emit(self.compose(blank), 0.04)
        t.omnibox = shown
        self.emit(self.compose(blank), 0.4)
        page.goto(url)
        t.omnibox = None
        self.live(2.5)

    # ---- phone ------------------------------------------------------------
    def phone_open(self, url):
        """Switch the picture to a phone-sized page in a bezel, in front of the dimmed desktop."""
        if self.last_img is None:
            self.last_img = self.compose(self.shot())
        self.backdrop = ImageEnhance.Brightness(
            self.last_img.filter(ImageFilter.GaussianBlur(12))
        ).enhance(0.45)
        if not self.phone_ctx:
            self.phone_ctx = self.ctx.browser.new_context(
                storage_state=self.auth,
                viewport={"width": 390, "height": 844},
                device_scale_factor=2,
                is_mobile=True,
                has_touch=True,
            )
            hide_rows(self.phone_ctx)
        self.phone = self.phone_ctx.new_page()
        self.phone.goto(self.url(url))
        self.phone.wait_for_timeout(3000)
        self.hold(1.5)

    def tap(self, locator, settle=1.5):
        locator.scroll_into_view_if_needed()
        self.live(0.3)
        b = locator.bounding_box()
        k = PW / 390
        x, y = PX + (b["x"] + min(b["width"] / 2, 60)) * k, PY + (b["y"] + b["height"] / 2) * k
        shot = self.shot()
        for i in range(9):
            self.emit(self.compose(shot, ring=((x, y), i / 8)), 1 / FPS)
        locator.tap()
        self.live(settle)

    def phone_close(self):
        self.phone.close()
        self.phone = None
        self.hold(0.5)

    # ---- the app's API, with the same cookies ------------------------------
    def url(self, path):
        return path if path.startswith("http") else self.base + path

    def api(self, path):
        r = self.ctx.request.get(self.url(path))
        if not r.ok:
            return {}
        try:
            return r.json()
        except ValueError:  # a 200 that is not JSON, e.g. an app's index.html for an unknown path
            return {}

    def close(self):
        self.ff.stdin.close()
        if self.ff.wait():
            raise RuntimeError(f"ffmpeg exited {self.ff.returncode}")


# ---- director: a real run whose next step is not known in advance ---------------


def _link(r, arg):
    return r.page.locator(f'a[href*="{arg}"]').last


BUILTIN = {
    "caption": lambda r, a: r.caption(None if a == "-" else a),
    "hold": lambda r, a: r.live(float(a)),
    "scroll": lambda r, a: r.scroll(float(a)),
    "tab": lambda r, a: r.switch_tab(int(a)),
    "newtab": lambda r, a: r.new_tab(a),
    "goto": lambda r, a: (r.page.goto(r.url(a)), r.live(2.5)),
    "hover": lambda r, a: (r.to_page(_link(r, a)), r.live(2.5)),
    "open": lambda r, a: (
        r.to_page(_link(r, a)),
        r.live(1.5),
        r.click(_link(r, a), settle=3, new_tab=True),
    ),
    "click": lambda r, a: r.click(r.page.locator(a).first),
    "type": lambda r, a: r.type(a),
    "enter": lambda r, a: (r.page.keyboard.press("Enter"), r.live(1)),
}


def direct(r, ctl, commands=None, speed=10.0):
    """Keep recording the active tab, fast-forwarded by `speed`, and run each line appended to the
    file `ctl`, one at a time, so whoever watches the run decides the next step.
    Built in: caption <text|->, speed <n>, hold <s>, scroll <dy>, tab <i>, newtab <url>, goto <url>,
    hover <href part>, open <href part> (Cmd-click into a new tab), click <selector>, type <text>,
    enter, quit. `commands` adds or overrides: {"name": fn(r, arg)}."""
    cmds = {**BUILTIN, **(commands or {})}
    done = 0
    open(ctl, "a").close()

    def pending():
        return [l for l in open(ctl).read().splitlines() if l.strip()][done:]

    while True:
        r.live(7200, speed=speed, until=lambda: bool(pending()), every=1.0)
        for line in pending():
            done += 1
            cmd, _, arg = line.strip().partition(" ")
            print(time.strftime("%H:%M:%S"), "run:", line.strip(), file=sys.stderr, flush=True)
            if cmd == "quit":
                r.caption(None)
                r.hold(1)
                return
            if cmd == "speed":
                speed = soft(lambda a=arg: max(1.0, float(a))) or speed
            elif cmd in cmds:
                soft(lambda fn=cmds[cmd], a=arg: fn(r, a))
            else:
                print("unknown command:", cmd, file=sys.stderr)


def run_director(r, ctl, start="/", speed="10", **_):
    r.open(start)
    direct(r, ctl, getattr(r.scenarios, "COMMANDS", None), float(speed))


# ---- entry ------------------------------------------------------------------------


def keep_only(state, domains):
    """The storage state's cookies and origins of `domains` and their subdomains only."""
    keep = [d for d in (d.strip().lstrip(".") for d in domains.split(",")) if d]
    if not keep:
        raise SystemExit("name at least one domain")

    def ours(host):
        host = host.lstrip(".")
        return any(host == k or host.endswith("." + k) for k in keep)

    return {
        "cookies": [c for c in state["cookies"] if ours(c["domain"])],
        "origins": [o for o in state["origins"] if ours(urlsplit(o["origin"]).hostname or "")],
    }


def copy_auth(out, domains, cdp):
    """Copy the cookies and local storage of `domains` from the browser whose CDP endpoint is `cdp`."""
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(cdp)
        st = keep_only(b.contexts[0].storage_state(), domains)
        # Cloudflare binds its clearance cookie to the browser's user agent; the take reuses it.
        st["userAgent"] = b.new_browser_cdp_session().send("Browser.getVersion")["userAgent"]
    with os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(st, f)


def main():
    sys.modules.setdefault(
        "recorder", sys.modules[__name__]
    )  # scenarios import this module, not a copy
    if sys.argv[1] == "auth":
        kw = dict(a.split("=", 1) for a in sys.argv[4:])
        return copy_auth(sys.argv[2], sys.argv[3], **kw)
    path, scenario, auth, out = sys.argv[1:5]
    kw = dict(a.split("=", 1) for a in sys.argv[5:])
    spec = importlib.util.spec_from_file_location("scenarios", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, "run_" + scenario, None) or globals()["run_" + scenario]
    with sync_playwright() as p:
        # Sites behind Cloudflare (claude.ai) answer a headless browser with "Just a moment...".
        # The cookie source's user agent keeps its clearance cookie valid; no automation flag either.
        with open(auth) as fh:
            state = json.load(fh)
        ua = state.pop("userAgent", None)
        b = p.chromium.launch(args=["--disable-blink-features=AutomationControlled"])
        if not ua:
            probe = b.new_page()
            ua = probe.evaluate("navigator.userAgent").replace("HeadlessChrome", "Chrome")
            probe.close()
        ctx = b.new_context(
            storage_state=state,
            user_agent=ua,
            viewport={"width": VW, "height": VH},
            device_scale_factor=S,
            color_scheme="light",
        )
        hide_rows(ctx)
        if hasattr(mod, "prewarm"):
            mod.prewarm(ctx)
        r = Recorder(ctx, out, state, kw.pop("base", getattr(mod, "BASE", "")))
        r.scenarios = mod
        try:
            fn(r, **kw)
        finally:
            r.close()
            b.close()
    print(f"{out}: {r.t_out:.1f} s")


if __name__ == "__main__":
    main()
