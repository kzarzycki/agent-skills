"""approvals.py: `approve` reads no role of its caller (#4679). Refusing a worker, verifier or land approval (#3104) is
guards' approve_guard.py, tested in guards/tests/test_approve_guard.py; a person or CI that runs `approve` records it
whatever their environment holds. That gatekeeper names no runner's role variable is tests/test_skill_layers.py's
guard (#4683)."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import HEAD, approvals, loop_md, pull

ALL = loop_md(
    "risk:\n  levels:\n    - name: low\n    - name: high\n      label: risk:high\n      when: {paths: [.github/**]}\n      merge: go\n"
)


def _stub_pr(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    pr = pull(files=(".github/ci.yml",))
    posted: list[str] = []
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "comment", lambda _n, body: posted.append(body))
    monkeypatch.setattr(approvals, "base_policy", lambda _base, _loop: ALL)
    monkeypatch.setattr(approvals, "project", lambda: ("", ALL))
    return posted


def test_approve_records_the_owners_approval(
    monkeypatch: pytest.MonkeyPatch,
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    posted = _stub_pr(monkeypatch)
    code = approvals.main(["approve", "merge", "7", "--head", HEAD])
    capsys.readouterr()
    assert code == 0
    assert len(posted) == 1
    assert f"Approved: merge\nBy: owner\nHead: {HEAD}" in posted[0]
    assert hub[HEAD][0]["state"] == "success"
