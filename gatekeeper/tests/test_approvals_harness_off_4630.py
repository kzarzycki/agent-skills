"""gatekeeper.py: a verdict from a harness the account switched off is not the other family's (#4630)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_approvals_kin_3618 import _merge_proofs


def _account(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".agents").mkdir(exist_ok=True)
    (tmp_path / ".agents" / "loop.yml").write_text(text)


def test_agy_verdict_independent_until_the_account_switches_agy_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gemini = "agy/gemini-4-hydrogen-medium/med"
    _account(monkeypatch, tmp_path, "agents: {}\n")
    assert _merge_proofs("codex/terra-6.1/med", gemini, monkeypatch) == []
    _account(monkeypatch, tmp_path, "harnesses: {agy: off}\n")
    found = _merge_proofs("codex/terra-6.1/med", gemini, monkeypatch)
    assert any("verifier.same_family: never" in line for line in found)


def test_the_cloud_and_local_claude_switches_are_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cloud, local = "claude-cloud/sonnet-5.5/high", "claude/sonnet-5.5/high"
    _account(monkeypatch, tmp_path, "harnesses: {claude-cloud: off}\n")
    assert _merge_proofs("codex/terra-6.1/med", local, monkeypatch) == []
    assert any(
        "verifier.same_family: never" in line
        for line in _merge_proofs("codex/terra-6.1/med", cloud, monkeypatch)
    )
    _account(monkeypatch, tmp_path, "harnesses: {claude: off}\n")
    assert _merge_proofs("codex/terra-6.1/med", cloud, monkeypatch) == []
    assert any(
        "verifier.same_family: never" in line
        for line in _merge_proofs("codex/terra-6.1/med", local, monkeypatch)
    )


def test_the_machine_file_switches_a_harness_off_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _account(monkeypatch, tmp_path, "agents: {}\n")
    (tmp_path / ".agents" / "loop.local.yml").write_text("harnesses: {agy: off}\n")
    found = _merge_proofs("codex/terra-6.1/med", "agy/gemini-4-hydrogen-medium/med", monkeypatch)
    assert any("verifier.same_family: never" in line for line in found)


def test_switching_agy_off_leaves_other_harnesses_independent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _account(monkeypatch, tmp_path, "harnesses: {agy: off}\n")
    assert _merge_proofs("cc/sonnet-5.5/high", "codex/terra-6.1/med", monkeypatch) == []
