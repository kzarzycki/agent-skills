"""approvals.py land: after a landing, its changed files go to the engineering-loop's `cloud_verifier.py env-sync
--landed` against the base the PR merged into, and what it says is printed (#989). Which script is active, an opt-out
and an incubating template are env-sync's to judge, since the gatekeeper reads no .agents/loop.yml (#4755):
loop/tests/test_cloud_verifier_env_sync.py holds them."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals

FAKE = """import json, sys
open(sys.argv[0] + ".called", "w").write(json.dumps(sys.argv[1:]))
print("environment setup is stale: dev (env_1); apply it with: cloud_verifier.py env-sync --apply")
sys.exit(1)
"""
MODERN = ".agents/scripts/cloud-setup.sh"


@pytest.fixture
def landed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """land_ended on a PR whose `files` are given; `git` records its fetches (`fetch_fails` makes them fail);
    `called()` is the argv env-sync got, None when it was not run."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "cloud_verifier.py").write_text(FAKE)
    fetched: list[list[str]] = []
    fetch_fails = {"on": False}
    monkeypatch.setattr(approvals, "installed_scripts", lambda skill: folder)
    monkeypatch.setattr(approvals, "forge", lambda *a, **k: "origin")
    monkeypatch.setattr(approvals, "default_branch", lambda: "main")
    monkeypatch.setattr(approvals, "land_event", lambda *a, **k: None)
    real_run, real_popen = approvals.subprocess.run, approvals.subprocess.Popen

    def run(args, *a, **kw):
        if args[:2] == ["git", "fetch"]:
            fetched.append(args)
            return subprocess.CompletedProcess(args, int(fetch_fails["on"]), "", "")
        if args[:2] == ["git", "show"]:
            raise AssertionError(f"the gatekeeper reads no file of the base for this check: {args}")
        return real_run(args, *a, **kw)

    def popen(args, *a, **kw):  # land_ended's delayed ref clear: not started here
        return None if kw.get("start_new_session") else real_popen(args, *a, **kw)

    monkeypatch.setattr(approvals.subprocess, "run", run)
    monkeypatch.setattr(approvals.subprocess, "Popen", popen)
    approvals.landed_ok.clear()

    def pull(*paths: str, total: int | None = None, base: str = "main") -> dict[str, Any]:
        return {
            "number": 7,
            "headRefName": "claude/x",
            "baseRefName": base,
            "files": {"nodes": [{"path": p} for p in paths], "totalCount": total or len(paths)},
        }

    def called() -> list[str] | None:
        mark = folder / "cloud_verifier.py.called"
        return json.loads(mark.read_text()) if mark.exists() else None

    return {
        "pull": pull,
        "called": called,
        "fetched": fetched,
        "fetch_fails": fetch_fails,
        "folder": folder,
    }


def test_a_landing_hands_its_files_to_env_sync_and_prints_what_it_says(landed, capsys) -> None:
    approvals.land_ended(landed["pull"]("README.md", MODERN))
    assert "PR #7: environment setup is stale" in capsys.readouterr().out
    assert landed["called"]() == [
        "env-sync",
        "--base",
        "origin/main",
        "--landed",
        "README.md",
        MODERN,
    ]


def test_env_sync_saying_nothing_prints_nothing(landed, capsys) -> None:
    """A landing env-sync finds no setup script in (or an opted-out one): it exits 0 silently, and so does land."""
    (landed["folder"] / "cloud_verifier.py").write_text(
        "import json, sys\nopen(sys.argv[0] + '.called', 'w').write(json.dumps(sys.argv[1:]))\n"
    )
    approvals.land_ended(landed["pull"]("README.md", "src/app.py"))
    assert landed["called"]() is not None
    assert capsys.readouterr().out == ""


def test_the_check_reads_the_base_the_pr_merged_into_after_fetching_it(landed) -> None:
    """F1: a landing into a branch other than the default fetches that branch and names it, so a stale
    tracking ref is never what the environment is compared with."""
    approvals.land_ended(landed["pull"](MODERN, base="release"))
    assert landed["fetched"] == [
        ["git", "fetch", "-q", "origin", "+refs/heads/release:refs/remotes/origin/release"]
    ]
    assert landed["called"]()[1:3] == ["--base", "origin/release"]


def test_a_base_that_cannot_be_fetched_is_said_and_not_checked(landed, capsys) -> None:
    landed["fetch_fails"]["on"] = True
    approvals.land_ended(landed["pull"](MODERN))
    assert landed["called"]() is None
    assert "main could not be fetched" in capsys.readouterr().out


def test_a_file_list_the_forge_cut_short_is_passed_as_such(landed) -> None:
    """F4: 100 files listed of 101 changed, none of them the script: the script may be the one left out."""
    approvals.land_ended(landed["pull"]("a.py", total=101))
    assert landed["called"]() == [
        "env-sync",
        "--base",
        "origin/main",
        "--landed-incomplete",
        "--landed",
        "a.py",
    ]


def test_a_failed_check_never_fails_the_landing(landed, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        approvals, "installed_scripts", lambda skill: (_ for _ in ()).throw(OSError("boom"))
    )
    approvals.land_ended(landed["pull"]("ci/vm.sh"))  # raises inside: reported, not raised
    assert "setup-script check failed" in capsys.readouterr().err


def test_without_the_loop_installed_nothing_is_checked_or_said(landed, monkeypatch, capsys) -> None:
    monkeypatch.setattr(approvals, "installed_scripts", lambda skill: None)
    approvals.land_ended(landed["pull"](MODERN))
    assert landed["fetched"] == [] and capsys.readouterr().out == ""


def test_setup_env_check_preserves_multiline_diff_output(landed, capsys) -> None:
    """#4309: multi-line unified diff output from env-sync is printed with newlines intact."""
    (landed["folder"] / "cloud_verifier.py").write_text(
        "import json, sys\n"
        'open(sys.argv[0] + ".called", "w").write(json.dumps(sys.argv[1:]))\n'
        'print(".agents/scripts/cloud-setup.sh changed:\\n--- live:dev (env_1)\\n+++ origin/main:.agents/scripts/cloud-setup.sh\\n-echo old\\n+echo new\\nenvironment setup is stale: dev (env_1)")\n'
        "sys.exit(1)\n"
    )
    approvals.land_ended(landed["pull"](MODERN))
    out = capsys.readouterr().out
    assert f"PR #7: {MODERN} changed:\n--- live:dev (env_1)\n" in out
    assert "-echo old\n+echo new\n" in out
