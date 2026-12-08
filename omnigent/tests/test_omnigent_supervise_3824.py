"""#3824: the supervisor's approved:spec watch raises only an issue the loop may build (`check build`'s assignee rule,
and for an unassigned issue its author), treats an issue a PR or a lead's brief names as in progress, and raises each
issue once until its state changes. Logins are fake: ``loop-bot`` runs the loop, ``teammate`` is anyone else."""

import json
import re
from pathlib import Path

import pytest
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import acts, fleet, omnigent_agent, run
from test_omnigent_supervise_3195 import LOOP_LOGIN, RepoGitHub, _issue, _pr, loop_account

SPEC = ("approved:spec",)


def raised(og) -> list[int]:
    """The issue numbers the manager was told to dispatch, in order."""
    return [
        int(n) for text in acts(og, "approved:spec") for n in re.findall(r"issue #(\d+) has", text)
    ]


def test_approved_spec_raises_only_what_the_loop_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(1, labels=SPEC, assignees=("teammate",)),  # the loop opened it, a teammate holds it
        _issue(2, labels=SPEC, author="teammate"),  # unassigned, a teammate's spec
        _issue(3, labels=SPEC, author="teammate", assignees=(LOOP_LOGIN,)),  # handed to the loop
        _issue(4, labels=SPEC),  # the loop's own, unassigned
        _issue(5, labels=SPEC, assignees=(LOOP_LOGIN, "teammate")),  # shared: not the loop's alone
    ]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [3, 4]


def test_approved_spec_digest_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(11, labels=SPEC, author="teammate"),
        _issue(12, labels=SPEC, assignees=("teammate",)),
    ]
    run(og, registry, monkeypatch, 3)
    lines = [line for line in capsys.readouterr().err.splitlines() if "skipped" in line]
    assert len(lines) == 1, lines
    assert "o/r: 2 approved:spec issue(s) skipped" in lines[0] and "#11, #12" in lines[0]
    assert raised(og) == []


@pytest.mark.parametrize(
    "body", ["Part of #21.", "Follows up on o/r#21", "See https://github.com/o/r/issues/21"]
)
def test_approved_spec_body_reference_is_in_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(21, labels=SPEC), _issue(22, labels=SPEC)]
    gh.pulls = [_pr(601, "Build the watch", body=body)]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [22]


def test_approved_spec_lead_brief_is_in_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)  # lead `a`'s registry line names its report and its brief
    (tmp_path / "a.md.brief").write_text("Task: build the spec in issue #31.\n")
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(31, labels=SPEC), _issue(32, labels=SPEC)]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [32]


def test_approved_spec_raised_once_across_restart_and_again_after_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        omnigent_agent, "POST_SECONDS", 0.0
    )  # each segment's acts go out in its own post
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(41, labels=SPEC)]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [41]

    og.inbox.clear()  # a restart reads the state file: nothing new
    run(og, registry, monkeypatch, 2)
    assert raised(og) == []

    gh.pulls = [_pr(701, "Closes #41", body="Closes #41")]  # a build started
    run(og, registry, monkeypatch, 2)
    assert raised(og) == []

    gh.pulls = []  # and stopped, the issue still open and approved: its state changed, so it is raised again
    run(og, registry, monkeypatch, 2)
    assert raised(og) == [41]
    memo = json.loads(registry.with_suffix(".state.json").read_text())["approved_specs"]["o/r"]
    assert memo["told"] == [41] and memo["raises"] == 2


def test_approved_spec_counts_an_issue_told_before_counts_were_kept() -> None:
    """A memo written before ``raises`` existed: an issue it told under an id with no count that goes in progress and
    stops gets an id with one."""
    memo = {"told": [51]}
    row = _issue(51, labels=SPEC)
    assert (
        omnigent_agent.approved_specs("o/r", memo, issues=[row], open_prs=[], active_issues={51})
        == []
    )
    again = omnigent_agent.approved_specs("o/r", memo, issues=[row], open_prs=[])
    assert [eid for eid, _ in again] == ["approved-spec:o/r#51:1"]


def test_approved_spec_reopened_gets_a_fresh_event_id() -> None:
    """An issue raised, closed and reopened still approved is raised under an id its first raise didn't settle."""
    memo: dict = {}
    row = _issue(71, labels=SPEC)
    first = omnigent_agent.approved_specs("o/r", memo, issues=[row], open_prs=[])
    assert omnigent_agent.approved_specs("o/r", memo, issues=[], open_prs=[]) == []  # closed
    again = omnigent_agent.approved_specs("o/r", memo, issues=[row], open_prs=[])  # reopened
    assert [eid for eid, _ in first] == ["approved-spec:o/r#71:1"]
    assert [eid for eid, _ in again] == ["approved-spec:o/r#71:2"]


def test_approved_spec_ids_never_repeat() -> None:
    """Every raise in a repo gets an id no earlier raise had, whatever happened to the issue in between."""
    memo: dict = {}
    ids = []
    for n, active in [(1, set()), (1, {1}), (1, set()), (2, set()), (1, {1}), (1, set())]:
        ids += [
            eid
            for eid, _ in omnigent_agent.approved_specs(
                "o/r", memo, issues=[_issue(n, labels=SPEC)], open_prs=[], active_issues=active
            )
        ]
    assert ids == [
        "approved-spec:o/r#1:1",
        "approved-spec:o/r#1:2",
        "approved-spec:o/r#2:3",
        "approved-spec:o/r#1:4",
    ]


@pytest.mark.parametrize("missing", ["module", "account"])
def test_approved_spec_without_gatekeeper_raises_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    if missing == "module":
        monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: None)
    else:
        loop_account(monkeypatch, None)
    gh.issues = [_issue(61, labels=SPEC)]
    run(og, registry, monkeypatch, 2)
    assert raised(og) == []
    err = capsys.readouterr().err
    assert "o/r: approved:spec issues not read" in err
    assert ("gatekeeper package" if missing == "module" else "names none") in err
