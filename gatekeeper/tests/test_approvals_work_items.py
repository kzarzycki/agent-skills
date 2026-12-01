"""`check build` advises when the lead's session doesn't name its issues in `inherit.work_items` (#3226)."""

from __future__ import annotations

import io
import json
import urllib.request
from pathlib import Path

import pytest
from approvals_harness import approvals, approved, loop_md, pull

LINK = "https://example.test/c/lead-session"
REPO = pull()["baseRepository"]["nameWithOwner"]
# the harness stubs session_labels for every test (approvals_harness, pushed); these test the real one
READ_LABELS = approvals.session_labels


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
    assert READ_LABELS(LINK) is None
    tokens.write_text(json.dumps({"https://example.test": {"token": "t", "expires_at": 0}}))
    answer = json.dumps({"labels": {"inherit.work_items": "o/r#1"}}).encode()
    monkeypatch.setattr(
        approvals.urllib.request, "urlopen", lambda request, timeout: io.BytesIO(answer)
    )
    assert (
        READ_LABELS(LINK) is None
    )  # expired, though the server would answer: refreshing would write ~/.omnigent


def test_labels_are_read_with_a_live_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    tokens = tmp_path / "auth_tokens.json"
    tokens.write_text(json.dumps({"https://example.test": {"token": "t", "expires_at": 4e9}}))
    monkeypatch.setattr(approvals, "OMNIGENT_TOKENS", tokens)
    asked = []

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        asked.append((request.full_url, request.get_header("Authorization")))
        return io.BytesIO(json.dumps({"labels": {"inherit.work_items": "o/r#1"}}).encode())

    monkeypatch.setattr(approvals.urllib.request, "urlopen", urlopen)
    assert READ_LABELS(LINK) == {"inherit.work_items": "o/r#1"}
    assert asked == [("https://example.test/v1/sessions/lead-session", "Bearer t")]


def test_check_build_prints_the_line_and_still_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "project", lambda: (None, loop_md("")))
    monkeypatch.setattr(approvals, "adopted", lambda issues, loop: issues)
    monkeypatch.setattr(approvals, "closing_issues", lambda pr: [approved(1)])
    monkeypatch.setattr(approvals, "claim", lambda pull, issues: [])
    monkeypatch.setattr(approvals, "owner_record", lambda pull: [])
    monkeypatch.setattr(approvals, "held_claims", lambda issues, loop: [])
    monkeypatch.setattr(approvals, "session_labels", lambda link: {})
    assert approvals.checked("build", pull(body="Closes #1\n")) == 0
    assert f"{REPO}#1" in capsys.readouterr().out
