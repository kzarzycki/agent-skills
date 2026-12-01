"""The recorder renders a scenario to an MP4 of the expected size and length, and cut.py removes still stretches."""

from __future__ import annotations

import importlib.util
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


def load_cut():
    spec = importlib.util.spec_from_file_location("cut", SCRIPTS / "cut.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def test_recorder_renders_a_scenario_at_1080p(tmp_path: Path) -> None:
    pytest.importorskip("playwright")
    pytest.importorskip("PIL")
    page = tmp_path / "page.html"
    page.write_text(
        "<title>Demo</title><h1>Hello</h1><button id=b onclick=\"this.textContent='Clicked'\">Click me</button>"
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
