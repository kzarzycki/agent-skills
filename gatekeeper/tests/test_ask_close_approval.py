"""#5286: `ask.py close --approval` closes the asks a recorded approval answers, `list --adapter` reads no label."""

from __future__ import annotations

import pytest
from test_ask_github_store import ask, forge, run  # noqa: F401


def opened(capsys: pytest.CaptureFixture[str], ask_id: str, kind: str, check: str = "") -> None:
    extra = ["--done-check", check] if check else []
    assert run(capsys, "open", "--kind", kind, "--ref", "7", "--id", ask_id, *extra)[0] == 0


def test_a_recorded_approval_closes_the_asks_it_answers(forge, capsys) -> None:  # noqa: F811
    opened(capsys, "spec", "approval", "github_approval")
    opened(capsys, "bare", "approval")
    opened(capsys, "plan", "approval", "github_approval:plan")
    opened(capsys, "which", "decision")
    code, found, _ = run(capsys, "close", "--approval", "spec", "--ref", "7")
    assert code == 0
    assert [a["id"] for a in found["closed"]] == ["spec", "bare"]
    assert [a["id"] for a in found["open"]] == ["plan", "which"]
    assert forge.items[7]["labels"] == {"needs-owner"}
    run(capsys, "close", "--approval", "plan", "--ref", "7")
    run(capsys, "close", "which", "--ref", "7")
    assert forge.items[7]["labels"] == set()


@pytest.mark.parametrize(
    "args", [["--approval", "spec"], ["x", "--approval", "spec", "--ref", "7"], []]
)
def test_close_needs_an_id_or_an_approval_and_its_item(forge, capsys, args) -> None:  # noqa: F811
    assert run(capsys, "close", *args)[0] == 1


def test_list_adapter_reads_no_built_in_store(forge, capsys, monkeypatch) -> None:  # noqa: F811
    opened(capsys, "which", "decision")
    monkeypatch.setattr(ask.gk.github, "gh", lambda *_a, **_k: pytest.fail("GitHub was read"))
    assert run(capsys, "list", "--adapter")[:2] == (0, [])


def test_open_takes_a_repo_with_no_checkout(forge, capsys, monkeypatch, tmp_path) -> None:  # noqa: F811
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GH_REPO", "")
    code, found, _ = run(
        capsys, "open", "--kind", "decision", "--ref", "o/r#7", "--repo", "o/r", "--id", "x"
    )
    assert (code, found["blocked_ref"]) == (0, "o/r#7")
