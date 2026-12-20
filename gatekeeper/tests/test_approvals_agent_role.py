"""approvals.py: `approve` reads no session role (#4679). Refusing a worker, verifier or land session's approval (#3104) is
gatekeeper-hooks' approve_guard.py, tested in engineering/tests/test_approve_guard.py; a person or CI that runs `approve`
records it whatever their environment holds."""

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


@pytest.mark.parametrize("role", [None, "lead", "worker", "verifier", "land"])
def test_approve_records_the_same_whatever_the_agent_role(
    role: str | None,
    monkeypatch: pytest.MonkeyPatch,
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    posted = _stub_pr(monkeypatch)
    if role is None:
        monkeypatch.delenv("AGENT_ROLE", raising=False)
    else:
        monkeypatch.setenv("AGENT_ROLE", role)
    code = approvals.main(["approve", "merge", "7", "--head", HEAD])
    capsys.readouterr()
    assert code == 0
    assert len(posted) == 1
    assert f"Approved: merge\nBy: owner\nHead: {HEAD}" in posted[0]
    assert hub[HEAD][0]["state"] == "success"
