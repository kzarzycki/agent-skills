"""`record verdict` and `approve merge` judge the PR once: the hand-over to Mergify takes the answer the status refresh
got (#5747), and judges again only where there is none or the PR moved."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, lands  # noqa: F401
from test_approvals_cloud_queue import cloud_queue  # noqa: F401
from test_approvals_github_queue import labels_of, queue  # noqa: F401
from test_approvals_mergify_handover import go, report, reviewed, risky  # noqa: F401
from test_approvals_mergify_queue import land_statuses, mergify  # noqa: F401

Hub = dict[str, list[dict[str, Any]]]


@pytest.fixture
def judged(reviewed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Each `check merge` evaluation, by its PR, on a base that requires the gate's own status."""
    seen: list[int] = []
    real = approvals.checked

    def checked(point: str, pull: dict[str, Any], *args: Any, **kwargs: Any) -> int:
        assert point == "merge"
        assert approvals._RECORD_LISTING_CACHE.get() is not None  # one listing of origin for it all
        seen.append(pull["number"])
        return real(point, pull, *args, **kwargs)

    monkeypatch.setattr(approvals, "checked", checked)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"loop:approvals"})
    return seen


def test_a_verdict_that_completes_the_proofs_is_judged_once_and_queued(
    reviewed: dict[str, Any],
    judged: list[int],
    hub: Hub,
    tmp_path: Path,
) -> None:
    head = risky(reviewed, 7, reviews=())
    assert go(7, head) == 0
    assert judged == [7]
    judged.clear()
    assert approvals.main(["record", "verdict", "7", str(report(tmp_path, head))]) == 0
    assert judged == [7]
    assert land_statuses(hub, head) == [("success", f"Queued for Mergify at {head}")]


def test_a_verdict_that_leaves_a_gap_is_judged_once_and_says_the_gap(
    reviewed: dict[str, Any],
    judged: list[int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    head = risky(reviewed, 7)
    assert approvals.main(["record", "verdict", "7", str(report(tmp_path, head))]) == 0
    assert judged == [7]
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "PR #7 is not queued: what is missing is above"
    assert any("waits for an approver's go" in line for line in lines[:-1] if "`" not in line[:12])
    assert "loop:queued" not in labels_of(reviewed, 7)


def test_a_reused_answer_prints_what_the_gate_did_and_no_pass_line(
    reviewed: dict[str, Any],
    judged: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reviewed["opened"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "flag", lambda *_a: ["a line flag returns"])
    monkeypatch.setattr(approvals, "landing", lambda *_a, **_k: (0, False))
    approvals.hand_over(7)
    assert judged == [7]
    status, *rest = capsys.readouterr().out.splitlines()
    assert status.endswith(": PR #7: every proof holds")  # the status's own description
    assert rest == ["a line flag returns"]


def test_a_refused_status_still_hands_its_answer_over(
    reviewed: dict[str, Any],
    judged: list[int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = risky(reviewed, 7)

    def refused(*_: Any, **__: Any) -> None:
        raise OSError("no route")

    monkeypatch.setattr(approvals, "post_own", refused)
    assert approvals.main(["record", "verdict", "7", str(report(tmp_path, head))]) == 0
    assert judged == [7]


@pytest.mark.parametrize("why", ["head moved", "base moved", "nothing judged"])
def test_an_answer_that_is_not_this_heads_is_not_reused(
    reviewed: dict[str, Any],
    judged: list[int],
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    risky(reviewed, 7)
    if why == "nothing judged":  # the base neither requires nor carries the gate's own statuses
        monkeypatch.setattr(approvals, "required_checks", lambda _base: {"land"})
    else:
        real, field = approvals.post_own, "headRefOid" if why == "head moved" else "baseRefName"

        def moved(pull: dict[str, Any], *args: Any) -> bool:
            answer: bool = real(pull, *args)
            old = reviewed["pulls"][7]
            reviewed["pulls"][7] = {**old, field: "0" * 40 if field == "headRefOid" else "other"}
            return answer

        monkeypatch.setattr(approvals, "post_own", moved)
        # judged again under the PR as it is now, whatever that says
        monkeypatch.setattr(
            approvals, "policy_from", lambda _base: approvals.contextlib.nullcontext()
        )
    with approvals.contextlib.suppress(approvals.Refused, approvals.subprocess.CalledProcessError):
        approvals.hand_over(7)
    assert judged == ([7] if why == "nothing judged" else [7, 7])
