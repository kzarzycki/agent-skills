"""#3600: the gatekeeper's "not installed" lines name AGENT_SKILLS_CHECKOUT=1 only when the pack checkout it runs from
was skipped (#2485), the same decision its resolver makes; an installed copy, or a checkout opted in, says nothing."""

import sys
from pathlib import Path

import pytest
from approvals_harness import approvals

NOTE = "AGENT_SKILLS_CHECKOUT=1"
# the harness stubs approvals.board in every test_approvals module (board_risks); the real one, taken at import
REAL_BOARD = approvals.board


def place(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, checkout: bool) -> None:
    """Run the module as if it sat in `tmp_path`'s pack checkout (or a plain install there), with no skill anywhere."""
    root = tmp_path / "root"
    script = root / "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py"
    script.parent.mkdir(parents=True)
    if checkout:
        (root / ".git").mkdir()
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    monkeypatch.setattr(approvals, "__file__", str(script))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("AGENT_SKILLS_CHECKOUT", raising=False)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.delitem(sys.modules, "board", raising=False)


@pytest.mark.parametrize("checkout", [True, False], ids=["checkout", "installed"])
def test_the_board_refusal_names_the_variable_only_in_a_skipped_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, checkout: bool
) -> None:
    place(monkeypatch, tmp_path, checkout)
    with pytest.raises(OSError) as refused:
        REAL_BOARD()
    assert (NOTE in str(refused.value)) is checkout


@pytest.mark.parametrize("checkout", [True, False], ids=["checkout", "installed"])
def test_worker_archival_names_the_variable_only_in_a_skipped_checkout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    checkout: bool,
) -> None:
    place(monkeypatch, tmp_path, checkout)
    approvals.archive_workers(5)
    out = capsys.readouterr().out
    assert "omnigent_agent.py is not installed" in out
    assert (NOTE in out) is checkout


def test_a_checkout_opted_in_or_the_ci_workspace_gets_no_note(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    place(monkeypatch, tmp_path, True)
    assert NOTE in approvals.checkout_note()
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "root"))
    assert approvals.checkout_note() == ""
    monkeypatch.delenv("GITHUB_WORKSPACE")
    monkeypatch.setenv("AGENT_SKILLS_CHECKOUT", "1")
    assert approvals.checkout_note() == ""


@pytest.mark.parametrize("checkout", [True, False], ids=["checkout", "installed"])
def test_the_setup_script_check_names_the_variable_only_in_a_skipped_checkout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    checkout: bool,
) -> None:
    place(monkeypatch, tmp_path, checkout)
    monkeypatch.setattr(approvals, "default_branch", lambda: "main")
    monkeypatch.setattr(approvals, "forge", lambda *a, **k: "origin")
    monkeypatch.setattr(approvals, "active_setup_script", lambda ref: "ci/vm.sh")
    monkeypatch.setattr(
        approvals.subprocess,
        "run",
        lambda args, *a, **k: approvals.subprocess.CompletedProcess(args, 0, "", ""),
    )
    pull = {"number": 5, "files": {"nodes": [{"path": "ci/vm.sh"}], "totalCount": 1}}
    approvals.setup_env_check(pull)
    out = capsys.readouterr().out
    assert "the engineering-loop skill is not installed" in out
    assert (NOTE in out) is checkout
