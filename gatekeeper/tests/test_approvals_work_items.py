"""`check build` advises when the lead's session doesn't name its issues in `inherit.work_items` (#3226)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from approvals_harness import approvals, approved, pull

LINK = "https://example.test/c/lead-session"
REPO = pull()["baseRepository"]["nameWithOwner"]


@pytest.fixture(autouse=True)
def lead(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", LINK)


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (None, []),  # no login, an expired one, or no server, as in a cloud VM
        ({"inherit.work_items": f"{REPO}#1 {REPO}#7"}, []),
        ({"inherit.work_items": f"{REPO}#7"}, [f"{REPO}#1"]),
        ({}, [f"{REPO}#1"]),
    ],
)
def test_a_line_names_each_issue_the_label_misses(
    monkeypatch: pytest.MonkeyPatch, labels: dict[str, str] | None, expected: list[str]
) -> None:
    monkeypatch.setattr(approvals, "session_labels", lambda link: labels if link == LINK else None)
    lines = approvals.work_items_gap(pull(), [approved(1)])
    assert len(lines) == len(expected)
    for ref in expected:
        assert ref in lines[0] and LINK in lines[0]


def test_labels_are_read_with_the_host_login_and_nothing_without_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tokens = tmp_path / "auth_tokens.json"
    monkeypatch.setattr(approvals, "OMNIGENT_TOKENS", tokens)
    assert approvals.session_labels(LINK) is None
    tokens.write_text(json.dumps({"https://example.test": {"token": "t", "expires_at": 0}}))
    assert approvals.session_labels(LINK) is None  # expired: refreshing would write ~/.omnigent
