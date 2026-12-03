"""The recorder renders a scenario to an MP4 of the expected size and length, and cut.py removes still stretches."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def probe(path: Path, entry: str) -> str:
    return subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            entry,
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def load(name):
    """Load a skill script as a module without writing bytecode into the skill folder."""
    sys.dont_write_bytecode, was = True, sys.dont_write_bytecode
    try:
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = was
    return mod


def load_cut():
    return load("cut")


def test_cut_keeps_the_head_of_a_long_still_and_leaves_short_ones(tmp_path: Path) -> None:
    src, out = tmp_path / "in.mp4", tmp_path / "out.mp4"
    # 3 s moving, 12 s still, 3 s moving, 4 s still at the end (under min_still, so kept)
    graph = (
        "testsrc=d=3:s=320x240:r=30[a];color=c=gray:d=12:s=320x240:r=30[b];"
        "testsrc=d=3:s=320x240:r=30[c];color=c=blue:d=4:s=320x240:r=30[d];[a][b][c][d]concat=n=4[v]"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
    )
    removed = load_cut().cut(str(src), str(out), 8, 1.5)
    assert removed == pytest.approx(10.5, abs=0.2)
    assert float(probe(out, "format=duration")) == pytest.approx(11.5, abs=0.2)
    assert probe(out, "stream=avg_frame_rate") == "30/1"
    # a still shorter than `keep` (the 4 s one, keep 5) is left alone, never cut backwards
    assert load_cut().cut(str(src), str(tmp_path / "short.mp4"), 1, 5) == pytest.approx(
        7.0, abs=0.2
    )
    # two takes at different frame rates join as SKILL.md step 4 says: none is dropped
    other = tmp_path / "other.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=d=11.5:s=320x240:r=25",
            "-pix_fmt",
            "yuv420p",
            str(other),
        ],
        check=True,
    )
    joined = tmp_path / "joined.mp4"
    graph = "[0:v]fps=30,scale=1920:1080,setsar=1[a];[1:v]fps=30,scale=1920:1080,setsar=1[b];[a][b]concat=n=2:v=1:a=0[v]"
    run = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(out),
            "-i",
            str(other),
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            str(joined),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert float(probe(joined, "format=duration")) == pytest.approx(23.0, abs=0.3)


def test_recorder_renders_a_scenario_at_1080p(tmp_path: Path) -> None:
    pytest.importorskip("playwright")
    pytest.importorskip("PIL")
    page = tmp_path / "page.html"
    page.write_text(
        "<title>Demo</title><body style='background:rgb(200,30,30)'>"
        "<button id=b onclick=\"this.textContent='Clicked'\">Click me</button></body>"
    )
    scenarios = tmp_path / "scenarios.py"
    scenarios.write_text(
        "def run_smoke(r, url):\n"
        "    r.open(url, settle=0.2)\n"
        "    r.caption('A caption')\n"
        "    r.click(r.page.locator('#b'), settle=0.5)\n"
        "    r.live(2, speed=4)\n"
        "    r.hold(1)\n"
    )
    auth = tmp_path / "auth.json"
    auth.write_text('{"cookies": [], "origins": []}')
    out = tmp_path / "out.mp4"
    run = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "recorder.py"),
            str(scenarios),
            "smoke",
            str(auth),
            str(out),
            f"url={page.as_uri()}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if "Executable doesn't exist" in run.stderr:
        pytest.skip("Playwright's Chromium is not installed")
    assert run.returncode == 0, run.stderr
    assert probe(out, "stream=width,height") == "1920,1080"
    assert 2.0 < float(probe(out, "format=duration")) < 6.0
    # the page itself is in the picture, not a blank placeholder: a pixel mid-page is the page's red
    png = tmp_path / "frame.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-sseof", "-1", "-i", str(out), "-frames:v", "1", str(png)],
        check=True,
    )
    from PIL import Image

    r, g, b = Image.open(png).convert("RGB").getpixel((1200, 700))
    assert r > 150 and g < 90 and b < 90, (r, g, b)


def load_recorder():
    pytest.importorskip("playwright")
    pytest.importorskip("PIL")
    return load("recorder")


def test_auth_keeps_only_the_named_domains_and_their_subdomains() -> None:
    state = {
        "cookies": [
            {"domain": d}
            for d in (".example.com", "app.example.com", "notexample.com", "x.com", "box.com")
        ],
        "origins": [
            {"origin": o}
            for o in ("https://app.example.com", "https://dropbox.com", "https://x.com:8443")
        ],
    }
    kept = load_recorder().keep_only(state, "example.com, x.com,")
    assert [c["domain"] for c in kept["cookies"]] == [".example.com", "app.example.com", "x.com"]
    assert [o["origin"] for o in kept["origins"]] == [
        "https://app.example.com",
        "https://x.com:8443",
    ]
    with pytest.raises(SystemExit):
        load_recorder().keep_only(state, " , .")


def test_a_phone_only_take_records(tmp_path: Path) -> None:
    pytest.importorskip("playwright")
    pytest.importorskip("PIL")
    page = tmp_path / "page.html"
    page.write_text("<title>Phone</title><h1>Inbox</h1>")
    scenarios = tmp_path / "scenarios.py"
    scenarios.write_text(
        "def run_phone(r, url):\n    r.phone_open(url)\n    r.hold(0.5)\n    r.phone_close()\n"
    )
    auth = tmp_path / "auth.json"
    auth.write_text('{"cookies": [], "origins": []}')
    out = tmp_path / "phone.mp4"
    run = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "recorder.py"),
            str(scenarios),
            "phone",
            str(auth),
            str(out),
            f"url={page.as_uri()}",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    if "Executable doesn't exist" in run.stderr:
        pytest.skip("Playwright's Chromium is not installed")
    assert run.returncode == 0, run.stderr
    assert float(probe(out, "format=duration")) > 2.0


def test_cut_keeps_the_head_of_a_still_that_runs_to_the_end(tmp_path: Path) -> None:
    src, out = tmp_path / "in.mp4", tmp_path / "out.mp4"
    # 3 s moving, then a 12 s still to the end of the clip: freezedetect gives no freeze_end
    graph = "testsrc=d=3:s=320x240:r=30[a];color=c=gray:d=12:s=320x240:r=30[b];[a][b]concat=n=2[v]"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
    )
    removed = load_cut().cut(str(src), str(out), 8, 1.5)
    assert removed == pytest.approx(10.5, abs=0.2)
    assert float(probe(out, "format=duration")) == pytest.approx(4.5, abs=0.2)


class _Resp:
    def __init__(self, ok, body):
        self.ok, self._body = ok, body

    def json(self):
        import json

        return json.loads(self._body)


def _api_recorder(resp):
    rec = load_recorder()
    r = object.__new__(rec.Recorder)
    r.base = "http://app.test"
    r.ctx = type("C", (), {"request": type("Q", (), {"get": lambda self, url: resp})()})()
    return r


def test_api_returns_empty_on_a_200_that_is_not_json() -> None:
    assert _api_recorder(_Resp(True, "<!doctype html><html></html>")).api("/api/typo") == {}
    assert _api_recorder(_Resp(False, "{}")).api("/api/x") == {}
    assert _api_recorder(_Resp(True, '{"a": 1}')).api("/api/x") == {"a": 1}


def test_copy_auth_writes_a_file_only_the_owner_can_read(tmp_path: Path, monkeypatch) -> None:
    rec = load_recorder()

    class Browser:
        def __init__(self):
            state = {"cookies": [], "origins": []}
            self.contexts = [type("X", (), {"storage_state": lambda self: state})()]

        def new_browser_cdp_session(self):
            return type("S", (), {"send": lambda self, m: {"userAgent": "UA"}})()

    class PW:
        chromium = type("Ch", (), {"connect_over_cdp": lambda self, cdp: Browser()})()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(rec, "sync_playwright", lambda: PW())
    out = tmp_path / "auth.json"
    old = os.umask(0)  # a permissive umask must not widen the file
    try:
        rec.copy_auth(str(out), "example.com", "http://cdp")
    finally:
        os.umask(old)
    assert out.stat().st_mode & 0o777 == 0o600
