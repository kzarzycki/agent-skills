"""`check setup` flags a GitHub consumer repo missing a `loop-refs.yml` workflow (#4152)."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals, gatekeeper_md
from test_approvals_setup_check import POLICY, repo_with, run_setup

LOOP_REFS_FLOW = ".github/workflows/loop-refs.yml"
SHIPPED = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "loop-refs.yml"


def test_check_setup_warns_when_loop_refs_workflow_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_with(tmp_path, monkeypatch, {POLICY: gatekeeper_md("spec:\n  auto: true\n")})
    code, out = run_setup(capsys)
    assert code == 0
    assert "loop-refs.yml" in out
    assert "refs/loop/" in out

    (repo / LOOP_REFS_FLOW).parent.mkdir(parents=True, exist_ok=True)
    (repo / LOOP_REFS_FLOW).write_text(SHIPPED.read_text())
    code, out = run_setup(capsys)
    assert code == 0
    assert "loop-refs.yml" not in out


def test_check_setup_skips_loop_refs_warning_for_non_github_forge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_with(
        tmp_path,
        monkeypatch,
        {POLICY: gatekeeper_md("adapters:\n  forge: custom\n")},
    )
    assert approvals.loop_refs_workflow_gap(tmp_path, "adapters:\n  forge: custom\n") is None
    code, out = run_setup(capsys)
    assert code == 0
    assert "loop-refs.yml" not in out
