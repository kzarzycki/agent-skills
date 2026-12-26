"""#5284: ask.py's local-ticket store, which calls no forge."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASK = ROOT / "gatekeeper/skills/gatekeeper/scripts/ask.py"
TICKET = ".scratch/feature/issues/01-add-thing.md"
BODY = "# 01: Add thing\n\n**Status:** ready-for-agent\n"


def load() -> Any:
    spec = importlib.util.spec_from_file_location("ask_under_test_local", ASK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ask = load()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / ".gatekeeper.yml").write_text("tracker: local\n")
    ticket = work / TICKET
    ticket.parent.mkdir(parents=True)
    ticket.write_text(BODY)
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def no_forge(*args: str, data: str | None = None) -> str:
        raise AssertionError(f"the local store called gh {args}")

    monkeypatch.setattr(ask.gk.github, "gh", no_forge)
    return work


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, Any, str]:
    code = ask.main(list(args))
    out, err = capsys.readouterr()
    return code, json.loads(out) if out else None, err


def test_open_list_close_round_trip(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, opened, _ = run(
        capsys, "open", "--kind", "decision", "--ref", TICKET, "--question", "a or b?\n```\n"
    )
    assert code == 0 and opened["blocked_ref"] == TICKET and opened["urgency"] == "normal"
    text = (repo / TICKET).read_text()
    assert text.startswith(BODY) and "\n```yaml\nasks:\n" in text
    assert run(capsys, "list")[1] == [opened]

    code, closed, _ = run(capsys, "close", opened["id"], "--note", "a")
    assert code == 0 and closed["note"] == "a" and closed["closed"]
    assert run(capsys, "list")[1] == []
    assert (repo / TICKET).read_text().count("asks:") == 1


def test_an_empty_asks_block_holds_none(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / TICKET).write_text(BODY + "\n```yaml\nasks:\n```\n")
    assert run(capsys, "list")[:2] == (0, [])


def test_a_closed_id_is_never_reused(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "open", "--kind", "decision", "--ref", TICKET, "--id", "one")
    run(capsys, "close", "one", "--ref", TICKET)
    code, _, err = run(capsys, "open", "--kind", "decision", "--ref", TICKET, "--id", "one")
    assert code == 1 and "new ask" in err


def test_check_closes_on_an_existing_path(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "open", "--kind", "owner_step", "--ref", TICKET, "--done-check", "path_exists:done")
    code, found, _ = run(capsys, "check")
    assert code == 3 and len(found["open"]) == 1 and not found["closed"]
    (repo / "done").write_text("")
    code, found, _ = run(capsys, "check")
    assert code == 0 and found["closed"][0]["note"] == "done exists" and not found["open"]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--kind", "owner_step", "--done-check", "rm -rf /"], "no done_check"),
        (["--kind", "owner_step", "--done-check", "path_exists:../x"], "no done_check"),
        (["--kind", "owner_step", "--done-check", "github_secret:X"], "local tracker"),
        (["--kind", "decision", "--done-check", "path_exists:x"], "takes no done_check"),
    ],
)
def test_refused_done_checks(
    repo: Path, capsys: pytest.CaptureFixture[str], args: list[str], said: str
) -> None:
    code, _, err = run(capsys, "open", "--ref", TICKET, *args)
    assert code == 1 and said in err and (repo / TICKET).read_text() == BODY


def test_a_ref_outside_the_checkout_is_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo.parent / "outside.md").write_text("x\n")
    code, _, err = run(capsys, "open", "--kind", "decision", "--ref", "../outside.md")
    assert code == 1 and "no ticket file" in err
