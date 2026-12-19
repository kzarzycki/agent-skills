"""#3970: the approved:spec watch leaves an issue to the registered lead whose session, or one in its tree, recorded
its spec approval or holds its claim (the record's `Session:` line), and one the lead's report names. Logins and
session ids are fake."""

import re
from pathlib import Path

import pytest
from test_omnigent_agent import ending, no_model, no_sleep, told  # noqa: F401
from test_omnigent_queue_rejects import Fleet, acts, omnigent_agent, run
from test_omnigent_supervise_3195 import RepoGitHub, _issue

SPEC = ("approved:spec",)
LEAD, WORKER, OUTSIDER = "a" * 32, "b" * 32, "c" * 32
QUIET = [told("brief", 9000), ending("STILL WORKING: waiting on CI\nWaits: CI", 8000)]


def record(first: str, session: str = "", *details: str) -> dict:
    """A gatekeeper record as its comment carries it: the heading, then the folded details."""
    lines = [*details, *([f"Session: https://omnigent.test/c/{session}"] if session else [])]
    body = (
        f"{first}\nA record.\n\n<details><summary>Details</summary>\n\n"
        + "\n".join(lines)
        + "\n\n</details>\n"
    )
    return {"body": body}


def approved(session: str = "") -> dict:
    return record("Approved: spec", session, "By: owner", "Spec: sha256 0123")


def fleet(tmp_path: Path) -> tuple[Path, Fleet]:
    """Lead ``LEAD`` followed in the registry, ``WORKER`` its child, ``OUTSIDER`` in no lead's tree."""
    registry = tmp_path / "registry"
    registry.write_text(f"{LEAD}={tmp_path / 'lead.md'}\tfollow\n")
    og = Fleet(**{LEAD: list(QUIET), WORKER: list(QUIET), OUTSIDER: list(QUIET)})
    og.snaps[WORKER] = {"parent_session_id": LEAD}
    og.snaps[OUTSIDER] = {"parent_session_id": "d" * 32}
    return registry, og


def raised(og: Fleet) -> list[int]:
    return [int(n) for t in acts(og, "approved:spec") for n in re.findall(r"issue #(\d+) has", t)]


def test_an_issue_a_lead_or_its_child_approved_is_left_to_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(n, labels=SPEC) for n in (1, 2, 3, 4)]
    gh.pr_comments = {
        1: [approved(LEAD)],
        2: [approved(WORKER)],
        3: [approved(OUTSIDER)],
        4: [approved()],
    }
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [3, 4]


def test_the_newest_approval_decides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A spec edited and approved again by someone outside the lead's tree is no longer the lead's."""
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(5, labels=SPEC), _issue(6, labels=SPEC)]
    gh.pr_comments = {
        5: [approved(LEAD), approved(OUTSIDER)],
        6: [approved(OUTSIDER), approved(LEAD)],
    }
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [5]


def test_a_lead_held_claim_is_left_to_it_until_released(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(7, labels=SPEC), _issue(8, labels=SPEC), _issue(9, labels=SPEC)]
    gh.pr_comments = {
        7: [approved(OUTSIDER), record("Assigned: @loop-bot", WORKER, "By: claim")],
        8: [
            record("Assigned: @loop-bot", OUTSIDER, "By: claim"),
            record("Handover: @loop-bot", LEAD, "By: claim"),
        ],
        9: [
            record("Assigned: @loop-bot", LEAD, "By: claim"),
            record("Released: @loop-bot", "", "By: claim"),
        ],
    }
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [9]


def test_an_issue_the_leads_report_names_is_left_to_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    (tmp_path / "lead.md").write_text("## Queue\n\n1. #11: build next.\n")
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(11, labels=SPEC), _issue(12, labels=SPEC)]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [12]


def test_an_archived_leads_approval_marks_no_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lead archived since it approved builds nothing more, so its issue is raised for dispatch."""
    registry, og = fleet(tmp_path)
    og.snaps[LEAD] = {"archived": True}
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(13, labels=SPEC)]
    gh.pr_comments = {13: [approved(LEAD)]}
    # One poll: the one that finds it archived, before its registry row is dropped.
    run(og, registry, monkeypatch, 1)
    assert raised(og) == [13]


class FailingComments(RepoGitHub):
    """``RepoGitHub`` whose comment reads for the issues in ``failing`` answer HTTP 502."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(monkeypatch)
        self.failing: set[int] = set()

    def gh(self, *args: str, timeout: float = 0) -> str:
        path = next((a for a in args if a.startswith("repos/")), "")
        if any(path.startswith(f"repos/o/r/issues/{n}/comments") for n in self.failing):
            raise omnigent_agent.Fail(f"GET {path}: HTTP 502")
        return super().gh(*args, timeout=timeout)


def test_with_no_active_lead_the_records_are_still_read_so_an_outage_holds_an_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A registry of a direct thread only: a claim or another server's approval (#4721) can still hold an issue, so
    its records are read, and an issue whose read fails waits for a later poll while the rest are raised."""
    registry, og = fleet(tmp_path)
    registry.write_text(f"{LEAD}={tmp_path / 'lead.md'}\tdirect\n")
    og.unlisted = 99
    gh = FailingComments(monkeypatch)
    gh.failing = {1}
    gh.issues = [_issue(1, labels=SPEC), _issue(2, labels=SPEC)]
    gh.pr_comments = {2: [approved(OUTSIDER)]}
    run(og, registry, monkeypatch, 1)
    assert raised(og) == [2]


@pytest.mark.parametrize("recovers", [False, True], ids=["down", "recovers"])
def test_an_issue_whose_records_cannot_be_read_waits_and_the_rest_are_raised(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    recovers: bool,
) -> None:
    """Issue #1's comments answer HTTP 502 on the first poll and, unless it recovers, on every poll after. The
    watch's raises are read from the supervisor's routing lines, since a raise on a later poll waits in its batch."""
    registry, og = fleet(tmp_path)
    gh = FailingComments(monkeypatch)
    gh.failing = {1}
    gh.issues = [_issue(1, labels=SPEC), _issue(2, labels=SPEC)]
    gh.pr_comments = {1: [approved(OUTSIDER)], 2: [approved(OUTSIDER)]}

    def between(poll: int) -> None:
        if recovers:
            gh.failing = set()

    run(og, registry, monkeypatch, 3, between)
    out = capsys.readouterr()
    routed = re.findall(r"approved-spec:o/r#(\d+):\d+: rule: act", out.out)
    assert routed == (["2", "1"] if recovers else ["2"])
    assert "o/r: #1 not raised yet, its owner not read: GET repos/o/r/issues/1/comments" in out.err


def test_a_failed_session_listing_is_not_repeated_for_each_issue_that_needs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account-wide listing serves one poll, a failure too: three issues that need it cost the poll what one
    does, and each waits while the unmarked one is raised."""
    lists = {}
    for named in (1, 3):
        (tmp_path / str(named)).mkdir()
        registry, og = fleet(tmp_path / str(named))
        og.unlisted = 99
        gh = RepoGitHub(monkeypatch)
        gh.issues = [_issue(n, labels=SPEC) for n in range(1, named + 2)]
        gh.pr_comments = {n: [approved(OUTSIDER)] for n in range(1, named + 1)}
        run(og, registry, monkeypatch, 1)
        assert raised(og) == [named + 1]
        lists[named] = 99 - og.unlisted
    assert lists[3] == lists[1]
