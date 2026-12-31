"""A `land` that waited for its batch lists origin's gate records again, since one may have come meanwhile (#5747)."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals, git_in, lands  # noqa: F401
from test_approvals_batch_wait import Clock, check, checks_required, clock, policy  # noqa: F401


def test_a_record_pushed_during_the_batch_wait_is_listed_after_it(
    lands: dict[str, Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy(lands, "land:\n  batch_wait_seconds: 600")
    lands["open"](7, {"7.txt": "7\n"})
    head = lands["open"](8, {"8.txt": "8\n"})
    check(lands, 8, "PENDING")
    tree = approvals.tree_of(head)
    ref = approvals.RECORD_REF.format(approvals.record_name(tree, "true"))

    def tick(_now: float) -> None:
        git_in(lands["work"], "push", "-q", "origin", f"{head}:{ref}")
        check(lands, 8, "SUCCESS")

    clock.tick = tick
    seen: list[list[str]] = []
    real = approvals.landable

    def landable(pull: dict[str, Any], *args: Any) -> Any:
        if pull["number"] == 8:
            seen.append([ref for _, ref in approvals.record_listing(f"{tree}-*")])
        return real(pull, *args)

    monkeypatch.setattr(approvals, "landable", landable)
    code, lines = lands["land"]()
    assert code == 0, lines
    assert seen[0] == [] and seen[-1] == [ref]
