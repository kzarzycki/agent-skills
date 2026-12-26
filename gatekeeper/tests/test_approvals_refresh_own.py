"""approvals.py: a proof recorded after a push leaves the gate's own statuses (`loop:approvals`, `gatekeeper`) current,
so `land` needs no rerun of the project's workflow (#2163), and `land` waits, bounded, for that workflow where this
account may not write them (#2238). A status quotes `check merge`'s first stdout line, which is its reason."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    git_in,
    lands,  # noqa: F401
    status,
    verdict_on,
)
from test_approvals_github_queue import queue  # noqa: F401
from test_approvals_mergify_handover import go, report, risky
from test_approvals_mergify_queue import mergify  # noqa: F401

# the functions the autouse fixtures replace, captured at import, before any test runs
REAL_REFRESH, REAL_REQUIRED = approvals.refresh_recorded, approvals.required_checks
OWN = ("gatekeeper", "loop:approvals")
PROXY_403 = "gh: Write access to this GitHub API path is not permitted. (HTTP 403)"
Hub = dict[str, list[dict[str, Any]]]


def newest(hub: Hub, head: str) -> dict[str, tuple[str, str]]:
    """Each of the gate's own statuses on `head`, as (state, description)."""
    found: dict[str, tuple[str, str]] = {}
    for each in hub.get(head, []):  # newest first
        if each["context"] in OWN:
            found.setdefault(each["context"], (each["state"], each["description"]))
    return found


def stale(hub: Hub, head: str, state: str = "pending") -> None:
    """What the workflow's run on the push left there, before the proof."""
    hub[head] = [status(name, "from before the proof", state=state) for name in OWN]


@pytest.fixture
def own(lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """`lands` on a base that requires `loop:approvals`, where a posted review lands on the PR, `current` is the
    branch's PR, and `opened` opens one touching `.github/**`, which waits for the owner's go."""
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"loop:approvals"})
    lands["opened"] = lands["open"]
    lands["current"] = 7

    def post_review(number: int, review: dict[str, Any]) -> None:
        lands["pulls"][number]["reviews"]["nodes"].append(
            {**verdict_on(review["commit_id"]), "body": review["body"]}
        )

    monkeypatch.setattr(approvals, "post_review", post_review)
    monkeypatch.setattr(approvals, "diff_lines", lambda _base, _head: {})
    monkeypatch.setattr(approvals, "current_pr", lambda: lands["current"])
    return lands


@pytest.fixture
def refused(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every status write is refused, as a cloud session's proxy refuses it; the contexts tried."""
    tried: list[str] = []

    def post(_head: str, context: str, _description: str, _state: str = "success") -> None:
        tried.append(context)
        raise subprocess.CalledProcessError(1, "gh", stderr=PROXY_403)

    monkeypatch.setattr(approvals, "post_status", post)
    return tried


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The time land's wait reads, which only its own sleeps move; `clock[1:]` are those sleeps."""
    ticks = [1000.0]

    def sleep(seconds: float) -> None:
        ticks[0] += seconds
        ticks.append(seconds)

    # the gatekeeper's own `time`, not the module every thread shares
    own_time = {**vars(time), "monotonic": lambda: ticks[0], "sleep": sleep}
    monkeypatch.setattr(approvals, "time", SimpleNamespace(**own_time))
    return ticks


def recorded(head: str) -> None:
    REAL_REFRESH(head)


def test_a_head_that_moved_lands_after_its_proofs_with_no_rerun(
    own: dict[str, Any], hub: Hub, tmp_path: Path
) -> None:
    first, work = risky(own, 7, reviews=()), own["work"]
    assert go(7, first) == 0
    (work / "more.txt").write_text("more\n")
    git_in(work, "add", "more.txt")
    git_in(work, "commit", "-q", "-m", "more")
    head = git_in(work, "rev-parse", "HEAD").strip()
    assert head != first
    git_in(work, "push", "-q", "origin", f"{head}:refs/heads/pr7", f"{head}:refs/pull/7/head")
    own["pulls"][7]["headRefOid"] = head  # a new head no verdict or go covers
    stale(hub, head)
    recorded(head)
    assert {state for state, _ in newest(hub, head).values()} == {"failure"}
    assert approvals.main(["record", "verdict", "7", str(report(tmp_path, head))]) == 0
    found = newest(hub, head)
    assert set(found) == set(OWN)
    for state, said in found.values():
        assert state == "pending" and "waits for an approver's go on its head" in said
    assert go(7, head) == 0
    assert {state for state, _ in newest(hub, head).values()} == {"success"}
    code, lines = own["land"]("7")
    assert code == 0, lines
    assert own["merged"]() == ["7"]


def test_a_withdrawn_go_takes_the_green_status_back(own: dict[str, Any], hub: Hub) -> None:
    head = risky(own, 7)
    assert go(7, head) == 0
    assert newest(hub, head)["loop:approvals"][0] == "success"
    assert approvals.main(["approve", "merge", "7", "--head", head, "--withdraw"]) == 0
    assert newest(hub, head)["loop:approvals"][0] == "pending"


def test_a_status_the_workflow_wrote_meanwhile_is_kept(
    own: dict[str, Any], hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head)
    checked = approvals.checked

    def slow(*args: Any, **kwargs: Any) -> int:
        hub[head].insert(0, status("loop:approvals", "the workflow's own answer", state="success"))
        checked(*args, **kwargs)
        return approvals.WAITING

    monkeypatch.setattr(approvals, "checked", slow)
    assert approvals.refresh_own(7)
    assert newest(hub, head)["loop:approvals"] == ("success", "the workflow's own answer")
    assert newest(hub, head)["gatekeeper"][0] == "pending"


@pytest.mark.parametrize("fields", [{"isDraft": True}, {"state": "CLOSED"}])
def test_a_draft_or_closed_pr_gets_no_status(
    own: dict[str, Any], hub: Hub, fields: dict[str, Any]
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    own["pulls"][7].update(fields)
    assert approvals.refresh_own(7)
    assert newest(hub, head) == {}


def test_a_base_that_neither_requires_nor_carries_them_gets_no_status(
    own: dict[str, Any], hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"land"})
    head = own["open"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "checked", None)  # nor is it judged
    assert approvals.refresh_own(7)
    assert newest(hub, head) == {}


def test_a_recorded_check_refreshes_a_stale_status_and_comments_nothing(
    own: dict[str, Any], hub: Hub
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head, "failure")
    recorded(head)
    assert {state for state, _ in newest(hub, head).values()} == {"success"}
    assert own["comments"] == []


def test_a_recorded_check_leaves_a_green_head_and_another_head_alone(
    own: dict[str, Any], hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "checked", None)
    recorded("0" * 40)  # the branch has unpushed commits: the PR's head is not the one recorded
    stale(hub, head, "success")
    recorded(head)
    own["current"] = None
    recorded(head)
    assert own["comments"] == [] and len(hub[head]) == 2


def test_a_recorded_check_whose_status_is_refused_comments_once_for_the_workflow(
    own: dict[str, Any], hub: Hub, refused: list[str]
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head)
    recorded(head)
    recorded(head)
    assert [body.strip() for _, body in own["comments"]] == [f"Local check passed\nHead: {head}"]


def test_a_prs_own_code_never_writes_its_status(
    own: dict[str, Any], hub: Hub, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head)

    def drifted(*_: Any, **__: Any) -> None:
        raise approvals.Refused("gatekeeper.py differs from origin/main's")

    monkeypatch.setattr(approvals, "judge_with_base", drifted)
    assert not approvals.refresh_own(7)
    assert {state for state, _ in newest(hub, head).values()} == {"pending"}
    assert "was not refreshed: gatekeeper.py differs" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["local-ci", "--record"], ["affected-tests", "--record"]])
@pytest.mark.parametrize("code", [0, 1])
def test_the_recording_verbs_refresh_after_a_pass_only(
    own: dict[str, Any], monkeypatch: pytest.MonkeyPatch, argv: list[str], code: int
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(approvals, "refresh_recorded", seen.append)
    monkeypatch.setattr(approvals, "refuse_changes", lambda: None)
    monkeypatch.setattr(approvals, "leads_its_session", lambda: True)
    monkeypatch.setattr(approvals, "local_ci", lambda *_a, **_k: code)
    monkeypatch.setattr(approvals, "affected_tests", lambda *_a, **_k: code)
    assert approvals.main(argv) == code
    assert seen == ([] if code else [git_in(own["work"], "rev-parse", "HEAD").strip()])


@pytest.mark.parametrize("code", [0, 1])
def test_a_check_recorded_on_a_pr_refreshes_that_pr_after_a_pass_only(
    own: dict[str, Any], hub: Hub, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head)
    monkeypatch.setattr(approvals, "leads_its_session", lambda: True)
    monkeypatch.setattr(approvals, "local_ci", lambda *_a, **_k: code)
    assert approvals.main(["record", "checks", "7"]) == code
    assert newest(hub, head)["loop:approvals"][0] == ("pending" if code else "success")


def test_land_waits_for_the_workflow_where_it_may_not_write_the_status(
    own: dict[str, Any],
    hub: Hub,
    refused: list[str],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2238: the status turns green on land's second read, after a stale failure, and the first land merges."""
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head, "failure")
    sleep = approvals.time.sleep

    def answered(seconds: float) -> None:
        sleep(seconds)
        hub[head].insert(0, status("loop:approvals", "every proof holds"))

    monkeypatch.setattr(approvals.time, "sleep", answered)
    code, lines = own["land"]("7")
    assert code == 0, lines
    assert own["merged"]() == ["7"] and clock[1:] == [approvals.OWN_POLL]


def test_land_refuses_by_name_a_required_status_that_stays_red(
    own: dict[str, Any], hub: Hub, refused: list[str], clock: list[float]
) -> None:
    head = own["open"](7, {"7.txt": "7\n"})
    stale(hub, head, "failure")
    code, lines = own["land"]("7")
    assert code == 1 and own["merged"]() == []
    assert any("requires `loop:approvals`, which is failure on" in line for line in lines), lines
    assert sum(clock[1:]) == approvals.OWN_WAIT


def test_the_github_queue_takes_a_head_whose_status_was_stale(
    queue: dict[str, Any], hub: Hub
) -> None:
    queue["rules"].add("loop:approvals")
    head = queue["opened"](7)
    stale(hub, head)
    code, lines = queue["land"]("7")
    assert code == 0, lines
    assert queue["enqueued"] == [(7, head)]
    assert newest(hub, head)["loop:approvals"][0] == "success"


def test_the_github_queue_is_not_asked_while_the_status_stays_red(
    queue: dict[str, Any], hub: Hub, refused: list[str], clock: list[float]
) -> None:
    queue["rules"].add("loop:approvals")
    stale(hub, queue["opened"](7), "failure")
    code, lines = queue["land"]("7")
    assert code == 1 and queue["enqueued"] == []
    assert any("requires `loop:approvals`, which is failure on" in line for line in lines), lines


def test_a_hand_over_to_mergify_makes_the_status_green_and_waits_for_nothing(
    mergify: dict[str, Any], hub: Hub, clock: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"loop:approvals"})
    head = mergify["opened"](7)
    stale(hub, head)
    code, lines = mergify["land"]("7")
    assert code == 0, lines
    assert newest(hub, head)["loop:approvals"][0] == "success" and clock[1:] == []


def test_a_refused_status_holds_no_hand_over_to_mergify(
    mergify: dict[str, Any],
    hub: Hub,
    refused: list[str],
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"loop:approvals"})
    stale(hub, mergify["opened"](7))
    code, lines = mergify["land"]("7")
    assert code == 0, lines
    assert clock[1:] == [] and "loop:approvals" in refused


def test_the_first_line_is_the_missing_proof_not_the_plans_note(
    own: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A private repo on the free plan: the note that GitHub enforces no rules is no reason, so it goes to stderr."""
    own["open"](7, {"7.txt": "7\n"}, reviews=())
    fake = approvals.github.gh

    def gh(*args: str, data: str | None = None) -> str:
        if "/rules/branches/" in " ".join(args):
            raise subprocess.CalledProcessError(
                1, "gh", stderr="gh: Upgrade to GitHub Pro or make this public (HTTP 403)"
            )
        if args[0] == "api" and args[1].endswith("/branches/main"):
            return ""
        return fake(*args, data=data)

    monkeypatch.setattr(approvals.github, "gh", gh)
    monkeypatch.setattr(approvals, "required_checks", REAL_REQUIRED)

    def rest_pull(number: int) -> dict[str, Any]:
        approvals.required_checks(
            "main"
        )  # as the REST read of a PR does, before any proof is judged
        return own["pulls"][number]

    monkeypatch.setattr(approvals, "pull_request", rest_pull)
    capsys.readouterr()
    assert approvals.main(["check", "merge", "7"]) == 1
    out, err = capsys.readouterr()
    assert "enforces no rules" in err and "enforces no rules" not in out
    assert "verifier" in out.splitlines()[0]


def test_a_red_base_is_the_first_line_before_the_advice(
    own: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    own["open"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "red_base", lambda *_: (["some advice"], ["main is red"]))
    assert approvals.main(["check", "merge", "7"]) == 1
    assert capsys.readouterr().out.splitlines() == ["main is red", "some advice"]
