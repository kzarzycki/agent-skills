"""gatekeeper.py: REST-only handling of legacy timestamp-approved epics (#5848).

GitHub's REST API exposes no `lastEditedAt` or body-edit event on issues — only `updated_at`, which
moves on comments, labels, and sub-issue links as well as body edits. Without a body-edit signal,
REST-only MUST keep refusing legacy timestamp approvals (`as written` / `as edited`) rather than
weakening tamper detection, while emitting actionable diagnostics and continuing to accept hash-based
(`sha256`) approvals across non-body updates."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import (  # writers: the fixture the cases run under
    AS_WRITTEN,
    LABELED,
    WRITTEN,
    approvals,
    issue,
    loop_md,
    pull,
    record,
    writers,  # noqa: F401
)

pytestmark = pytest.mark.usefixtures("writers")

POLICY_SUB_ISSUE = loop_md("spec:\n  auto:\n    - bug\n    - sub-issue\n")
EDITED = "2026-10-02T14:35:27Z"
AS_EDITED = "as edited 2026-10-02 14:35:27 UTC"
COMMENTED_AFTER_LABEL = "2026-10-03T10:00:00Z"
BEFORE_LABEL = "2026-10-01T10:00:00Z"


def rest_shaped(node: dict[str, Any], *, updated_at: str = WRITTEN) -> dict[str, Any]:
    """Strip GraphQL's `lastEditedAt` key and attach REST's `updatedAt`."""
    return {k: v for k, v in node.items() if k != "lastEditedAt"} | {"updatedAt": updated_at}


def labeled_by(actor: str, at: str, name: str = "approved:spec") -> dict[str, Any]:
    return {
        "nodes": [
            {
                "__typename": "LabeledEvent",
                "createdAt": at,
                "actor": {"__typename": "User", "login": actor},
                "label": {"name": name},
            }
        ]
    }


def legacy_epic(
    *,
    body: str = "the epic spec",
    spec_ref: str = AS_WRITTEN,
    last_edited_at: str | None = None,
    timeline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    epic = issue(
        9,
        "kind:enhancement",
        "epic",
        "approved:spec",
        body=body,
        comments=(record("spec", "owner", spec=spec_ref),),
    )
    epic["lastEditedAt"] = last_edited_at
    if timeline is not None:
        epic["timelineItems"] = timeline
    return epic


def sub_issue(
    parent: dict[str, Any],
    *labels: str,
    number: int = 10,
) -> dict[str, Any]:
    child = issue(number, "size:S", "area:web", *labels, body="child task")
    return {**child, "parent": parent, "author": {"login": "worker"}}


def test_versions_and_last_change_distinguish_absent_vs_none_last_edited_at() -> None:
    gql_unedited = {"body": "spec", "createdAt": WRITTEN, "lastEditedAt": None}
    gql_edited = {"body": "spec", "createdAt": WRITTEN, "lastEditedAt": EDITED}
    rest_only = {"body": "spec", "createdAt": WRITTEN, "updatedAt": COMMENTED_AFTER_LABEL}
    rest_no_updated = {"body": "spec", "createdAt": WRITTEN}

    assert AS_WRITTEN in approvals.versions(gql_unedited, "spec")
    assert approvals.last_change(gql_unedited) == WRITTEN

    assert AS_EDITED in approvals.versions(gql_edited, "spec")
    assert approvals.last_change(gql_edited) == EDITED

    assert AS_WRITTEN not in approvals.versions(rest_only, "spec")
    assert AS_EDITED not in approvals.versions(rest_only, "spec")
    assert approvals.texted(rest_only) in approvals.versions(rest_only, "spec")
    assert approvals.last_change(rest_only) == COMMENTED_AFTER_LABEL

    assert AS_WRITTEN not in approvals.versions(rest_no_updated, "spec")
    assert approvals.last_change(rest_no_updated) == WRITTEN


def test_sub_issue_under_legacy_epic_passes_with_graphql_and_refuses_with_actionable_msg_over_rest() -> (
    None
):
    gql_parent = legacy_epic(last_edited_at=None, timeline=labeled_by("octocat", LABELED))
    assert approvals.proofs("build", pull(), [sub_issue(gql_parent)], POLICY_SUB_ISSUE) == []

    # Under REST, a later comment/label/sub-issue link moves updatedAt past approval.
    rest_parent = rest_shaped(gql_parent, updated_at=COMMENTED_AFTER_LABEL)
    parent_reasons = approvals.parent_gaps(sub_issue(rest_parent))
    assert any(
        "its parent #9 has no `Approved: spec` record by an approver for its current text:" in line
        and "GitHub's REST API can't date" in line
        and "`approve spec 9`" in line
        and "GraphQL" in line
        for line in parent_reasons
    )
    gaps = approvals.proofs("build", pull(), [sub_issue(rest_parent)], POLICY_SUB_ISSUE)
    assert any("approved:spec" in line and "REST API gives no edit time" in line for line in gaps)


@pytest.mark.parametrize("spec_ref", [AS_WRITTEN, AS_EDITED])
def test_security_invariant_body_edited_after_legacy_epic_approval_is_always_refused_over_rest(
    spec_ref: str,
) -> None:
    # Even if an attacker or editor modifies the epic body after a legacy timestamp approval,
    # REST-only MUST refuse both the direct epic and any sub-issue depending on it.
    edited_epic = legacy_epic(
        body="the epic spec\nwith unapproved scope added later",
        spec_ref=spec_ref,
        last_edited_at=EDITED,
        timeline=labeled_by("octocat", LABELED),
    )
    rest_parent = rest_shaped(edited_epic, updated_at=COMMENTED_AFTER_LABEL)

    assert approvals.proofs("build", pull(), [rest_parent], POLICY_SUB_ISSUE) != []
    assert approvals.proofs("build", pull(), [sub_issue(rest_parent)], POLICY_SUB_ISSUE) != []
    assert (
        approvals.proofs("build", pull(), [sub_issue(rest_parent, "kind:bug")], POLICY_SUB_ISSUE)
        != []
    )


def test_stale_label_on_rest_legacy_epic_handles_updated_before_vs_after_label_and_no_timeline() -> (
    None
):
    # Safe case: updatedAt strictly precedes the owner's LabeledEvent.
    unchanged_since_label = rest_shaped(
        legacy_epic(timeline=labeled_by("octocat", LABELED)),
        updated_at=BEFORE_LABEL,
    )
    assert approvals.stale_label(unchanged_since_label, "spec") is None
    assert (
        approvals.proofs(
            "build", pull(), [sub_issue(unchanged_since_label, "kind:bug")], POLICY_SUB_ISSUE
        )
        == []
    )

    # Unsafe / ambiguous case: updatedAt moved after the owner's LabeledEvent.
    updated_after_label = rest_shaped(
        legacy_epic(timeline=labeled_by("octocat", LABELED)),
        updated_at=COMMENTED_AFTER_LABEL,
    )
    msg_with_label = approvals.stale_label(updated_after_label, "spec")
    assert msg_with_label == (
        "#9: the approver's `approved:spec` can't be dated after the spec's last edit, since"
        f" GitHub's REST API gives no edit time and the spec changed at {COMMENTED_AFTER_LABEL},"
        " after it: an approver records it with `approve spec 9`, or the check runs where GraphQL"
        " answers"
    )

    # Owner record present, but no LabeledEvent in timeline: no dangling "after it".
    no_timeline = rest_shaped(legacy_epic(), updated_at=COMMENTED_AFTER_LABEL)
    msg_no_timeline = approvals.stale_label(no_timeline, "spec")
    assert msg_no_timeline == (
        "#9: the approver's `approved:spec` can't be dated after the spec's last edit, since"
        " GitHub's REST API gives no edit time and the spec's last update was at"
        f" {COMMENTED_AFTER_LABEL}: an approver records it with `approve spec 9`, or the check"
        " runs where GraphQL answers"
    )
    assert "after it" not in msg_no_timeline


def test_sha256_epic_approval_passes_over_rest_even_after_epic_updates() -> None:
    # Migrating the epic approval to the sha256 form resolves REST-only false refusals permanently.
    epic_body = "the epic spec"
    sha_ref = approvals.texted({"body": epic_body})
    hashed_epic = rest_shaped(
        legacy_epic(
            body=epic_body,
            spec_ref=sha_ref,
            timeline=labeled_by("octocat", LABELED),
        ),
        updated_at=COMMENTED_AFTER_LABEL,
    )
    assert approvals.proofs("build", pull(), [sub_issue(hashed_epic)], POLICY_SUB_ISSUE) == []

    # And editing the body still voids the sha256 approval over REST.
    tampered = {**hashed_epic, "body": f"{epic_body}\n+ sneak edit"}
    assert approvals.proofs("build", pull(), [sub_issue(tampered)], POLICY_SUB_ISSUE) != []
