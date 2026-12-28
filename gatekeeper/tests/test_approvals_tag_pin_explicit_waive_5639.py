"""gatekeeper.py: an explicit `waive:` on a `verifier: tag-pin` lane replaces its default waivers (#5639)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from approvals_harness import approvals, writers  # noqa: F401
from test_approvals_bot_waive import NO_ISSUE, _no_evidence
from test_approvals_tag_pin_subset_5479 import (
    BLOB_A,
    BLOB_A_EXTRA,
    ENG_A_EXTRA,
    ENG_A_SKILL,
    OLD_COMMIT,
    OLD_TAG,
    TAG,
    TAGGED,
    TAGGED_TWO_SKILLS,
    TAMPERED,
    _lock,
    _manifest,
    _renovate_tag_pin_policy,
    _setup_subset_bump,
)


@pytest.mark.parametrize(
    ("waive", "waived"),
    [
        (None, {"issue", "evidence"}),
        ("[]", set()),
        ("[issue]", {"issue"}),
        ("[evidence]", {"evidence"}),
    ],
    ids=["omitted", "empty", "issue", "evidence"],
)
def test_explicit_waive_replaces_the_tag_pin_default(
    monkeypatch: pytest.MonkeyPatch, waive: str | None, waived: set[str]
) -> None:
    """On a proven pin the lane owes each body check it did not waive, and still needs no verifier review."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=[
            {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
            {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
        ],
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    loop = _renovate_tag_pin_policy(waive=waive)

    assert approvals.pin_target(pr) == TAG
    assert approvals.bot_waives(pr, loop) == waived
    assert approvals.exempting(pr, loop) is not None
    found, _ = approvals.gated("merge", pr, None, loop)
    assert (NO_ISSUE in found) == ("issue" not in waived)
    assert (_no_evidence() in found) == ("evidence" not in waived)
