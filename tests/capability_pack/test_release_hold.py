"""#4808: while `.release-hold` is on main, `release.yml`'s `gate` cuts no release, a hand-run one included."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from capability_pack import release_lines as lines
from capability_pack.release_lines import HOLD_FILE, Decision, release_hold

ROOT = Path(__file__).parents[2]
REPO = "o/r"
SHA = "a" * 40


def test_release_hold_names_the_issue_in_the_file(tmp_path):
    (tmp_path / HOLD_FILE).write_text("#4753 part 2 pending\n")
    assert release_hold(tmp_path) == Decision(
        False, ".release-hold is on main: #4753 part 2 pending"
    )


def test_release_hold_reads_only_the_first_line_and_still_holds_when_empty(tmp_path):
    (tmp_path / HOLD_FILE).write_text("\n  #4755 part 2 pending  \nmore\n")
    assert release_hold(tmp_path).reason == ".release-hold is on main: #4755 part 2 pending"
    (tmp_path / HOLD_FILE).write_text("")
    assert release_hold(tmp_path) == Decision(False, ".release-hold is on main: names no issue")


def test_release_hold_decides_nothing_without_the_file(tmp_path):
    assert release_hold(tmp_path) is None
    (tmp_path / HOLD_FILE).mkdir()  # only a file holds
    assert release_hold(tmp_path) is None


def test_release_hold_command_writes_go_false_and_one_line(tmp_path, monkeypatch, capsys):
    out, summary = tmp_path / "out", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    (tmp_path / HOLD_FILE).write_text("#4753 part 2 pending\n")
    assert lines.main(["hold", "--root", str(tmp_path)]) == 0
    line = "release held: .release-hold is on main: #4753 part 2 pending\n"
    assert capsys.readouterr().out == line
    assert out.read_text() == "go=false\nsha=\n"
    assert summary.read_text() == line


def test_release_hold_command_is_silent_without_the_file(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert lines.main(["hold", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out == ""
    assert not out.exists()


# The workflow's own `decide` step, run by bash as the runner runs it: `uv` runs this interpreter on this checkout's
# module, `gh` answers with no open PR, and the step's working directory is main's checkout, the hold file in it or not.
def _decide_script() -> str:
    doc = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    (step,) = [s for s in doc["jobs"]["gate"]["steps"] if s.get("id") == "decide"]
    return step["run"]


def _decide(
    tmp_path: Path, event: str, *, held: str | None
) -> tuple[subprocess.CompletedProcess, dict]:
    main = tmp_path / "main"
    main.mkdir()
    if held is not None:
        (main / HOLD_FILE).write_text(held)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {
        "uv": f'[ "$1" = run ] && shift && [ "$1" = python ] && shift && exec "{sys.executable}" "$@"\nexit 99\n',
        "gh": 'echo "$*" >> "$GH_LOG"; echo "[]"\n',
    }.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/sh\n{body}")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    out = tmp_path / "out"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(ROOT / "vendoring/skills/vendoring/scripts"),
        "GITHUB_OUTPUT": str(out),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GH_LOG": str(tmp_path / "gh.log"),
        "GH_TOKEN": "x",
        "REPO": REPO,
        "EVENT": event,
        "TESTED": "true",
        "RUN_JSON": json.dumps(
            {
                "id": 10,
                "conclusion": "success",
                "event": "push",
                "head_branch": "main",
                "head_sha": SHA,
                "head_repository": {"full_name": REPO},
            }
        ),
    }
    done = subprocess.run(
        ["bash", "-e", "-c", _decide_script()],
        cwd=main,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    outputs = (
        dict(row.split("=", 1) for row in out.read_text().splitlines()) if out.exists() else {}
    )
    return done, outputs


@pytest.mark.parametrize("event", ["workflow_run", "workflow_dispatch"])
def test_release_hold_stops_the_decide_step_on_either_event(tmp_path, event):
    done, outputs = _decide(tmp_path, event, held="#4753 part 2 pending\n")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "release held: .release-hold is on main: #4753 part 2 pending\n"
    assert outputs == {"go": "false", "sha": ""}
    assert not (tmp_path / "gh.log").exists()  # decided before anything else is asked


@pytest.mark.parametrize(("event", "sha"), [("workflow_run", SHA), ("workflow_dispatch", "main")])
def test_release_hold_absent_leaves_the_decide_step_as_today(tmp_path, event, sha):
    done, outputs = _decide(tmp_path, event, held=None)
    assert done.returncode == 0, done.stderr
    assert "held" not in done.stdout
    assert outputs == {"go": "true", "sha": sha}
    assert "pulls?state=open" in (tmp_path / "gh.log").read_text()
