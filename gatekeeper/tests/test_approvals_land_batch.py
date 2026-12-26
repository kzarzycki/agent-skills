"""`land` on a batch against a bare origin and a stubbed GitHub, and the local signed squash; split out of
test_approvals.py to keep each file under `timeouts.file_budget` (#4979)."""

import os
import re
import shlex
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (  # noqa: F401
    APP,
    GITHUB_RULE,
    HEAD,
    HEAD_PROOF,
    LOOP,
    NAME,
    OUTSIDE,
    OWNED,
    REF,
    REPO,
    SCRIPTS,
    SIGNED_LAND,
    add,
    approvals,
    approved,
    at,
    carried_pull,
    carrying,
    gate,
    held,
    landed_note,
    landing,
    lands,
    lock_commit,
    merge,
    pull,
    put_policy,
    run,
    sh,
    specced,
    status,
    verdict_on,
    verified,
)
from approvals_repos import git_in


def test_land_squashes_with_githubs_default_body_a_session_line_included(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    """land passes no `--body`, so GitHub's squash default writes it, a cloud session's link line kept."""
    link = "Claude-Session: https://claude.ai/code/session_01AbCdEf"
    lands["open"](7, {"7.txt": "7\n"}, messages=(f"Add 7\n\nWhy 7.\n\n{link}",))
    code, lines = lands["land"]()
    assert code == 0, lines
    merges = [args for args in lands["calls"] if args[:2] == ("pr", "merge")]
    assert merges and all("--body" not in args for args in merges)
    assert lands["bodies"] == {7: "GitHub's default body"}


def test_land_merges_three_verified_prs_with_no_gate_run(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1872: with no merge queue, land merges every PR whose verifier record is satisfied, in one batch, and runs
    no gate command: not the batch's, not the new tip's, and it publishes no pass on main."""
    monkeypatch.setattr(approvals, "run_steps", lambda *_a, **_k: pytest.fail("land ran the gate"))
    for number in (9, 7, 8):
        lands["open"](number, {f"{number}.txt": f"{number}\n"})
    code, lines = lands["land"]()
    assert code == 0, lines
    assert (lands["runs"](), lands["merged"]()) == (0, ["7", "8", "9"])
    # each PR's tree is the base with it and those before it merged
    for number, back in ((7, "~2"), (8, "~1"), (9, "")):
        assert landed_note(lands, number) == {
            "Base": lands["main"](),
            "Tree": lands["main"](f"{back}^{{tree}}"),
            "Gate": approvals.NO_GATE,
            "Batch": "#7, #8, #9",
        }
    assert [s for s in hub.get(lands["main"](), []) if s["context"] == approvals.PUBLISHED] == []
    assert lands["lock"]() == ""
    assert NAME not in git_in(lands["work"], "worktree", "list")


def test_with_head_proof_land_refuses_a_head_without_its_status_and_lands_it_once_there(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    """The refusal names the command that records the proof; a status on an older head, or naming another tree,
    proves nothing about this one."""
    put_policy(lands["work"], add(GITHUB_RULE, "loop", HEAD_PROOF))
    older = lands["open"](7, {"7.txt": "7\n"})
    hub[older] = [
        status("gate-ui", f"Tree {approvals.tree_of(older)} on {older[:12]}: GATE_UI_TESTS=smoke")
    ]
    work = lands["work"]
    (work / "7.txt").write_text("seven\n")
    git_in(work, "commit", "-qam", "PR 7, again")
    head = git_in(work, "rev-parse", "HEAD").strip()
    git_in(work, "push", "-q", "origin", f"{head}:refs/heads/pr7", f"{head}:refs/pull/7/head")
    lands["pulls"][7].update(headRefOid=head, reviews={"nodes": [verdict_on(head)]})
    hub[head] = [
        status("gate-ui", f"Tree {approvals.tree_of(older)} on {head[:12]}: GATE_UI_TESTS=smoke")
    ]
    code, lines = lands["land"]("7")
    assert (code, lands["runs"](), lands["merged"]()) == (1, 0, [])
    assert lines == [
        (
            f"PR #7: its head {head} has no green `gate-ui` status for its tree (.gatekeeper.yml `head_proof`): run"
            " `approvals.py local-ci --record --head-proof` on a clean checkout of it, with the tier set in"
            " GATE_UI_TESTS"
        )
    ]
    hub[head].insert(
        0, status("gate-ui", f"Tree {approvals.tree_of(head)} on {head[:12]}: GATE_UI_TESTS=smoke")
    )
    assert lands["land"]("7")[0] == 0
    assert lands["merged"]() == ["7"]


# --- land.head_proof.test_paths: a product change brings an end-to-end test (#5306) ---

E2E_PROOF = HEAD_PROOF + '  test_paths: ["tests/e2e/**", "**/*UITests/**"]\n'
NO_TEST = "adds or changes no end-to-end test"
NOT_NAMED = "names none of"
NO_STATUS = "has no green `gate-ui` status"


def change(path: str, status: str = "modified", changes: int = 3, **more: Any) -> dict[str, Any]:
    return {"filename": path, "status": status, "changes": changes, **more}


PRODUCT = change("src/app.py")
LOGIN = change("tests/e2e/test_login.py")
REFACTOR = "Behaviour change: no (test_login)\n"


def e2e_land(
    lands: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    changes: list[dict[str, Any]] | None,
    ran: str | None = "GATE_UI_TESTS=test_login",
    *,
    policy: str = E2E_PROOF,
    says: str = "",
    satisfied: str = "yes",
) -> str:
    """PR #7 with these REST `changes`, a head proof that `ran` this and a verdict that `says` this, landed: "" when it
    merged, else the refusal, which `check merge` gives too."""
    put_policy(lands["work"], add(GITHUB_RULE, "loop", policy))
    head = lands["open"](7, {"7.txt": "7\n"})
    review = verdict_on(head, satisfied=satisfied)
    review["body"] += says
    pr = lands["pulls"][7]
    pr["reviews"] = {"nodes": [review]}
    if changes is not None:
        pr["changes"] = changes
    if ran is not None:
        description = f"Tree {approvals.tree_of(head)} on {head[:12]}: {ran}"[: approvals.DESCRIBED]
        hub[head] = [status("gate-ui", description)]
    gaps = approvals.late_gaps(pr, (lands["work"] / ".gatekeeper.yml").read_text())
    code, lines = lands["land"]("7")
    assert lands["merged"]() == ([] if gaps else ["7"]), lines
    assert code == (1 if gaps else 0)
    if gaps:
        assert gaps == lines
    return "\n".join(gaps)


@pytest.mark.parametrize(
    "test",
    [
        LOGIN,
        change("tests/e2e/test_login.py", "added"),
        change("tests/e2e/test_login.py", "renamed", 2, previous_filename="tests/e2e/test_old.py"),
        change("app/AppUITests/test_login.swift", "added"),
        change("AppUITests/test_login.swift", "added"),
    ],
    ids=["modified", "added", "renamed and edited", "second glob", "`**/` at the root"],
)
def test_a_product_change_with_the_end_to_end_test_that_ran_on_its_head_lands(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], test: dict[str, Any]
) -> None:
    assert e2e_land(lands, hub, [PRODUCT, test]) == ""


@pytest.mark.parametrize(
    "others",
    [
        [],
        [change("tests/e2e/test_login.py", "removed")],
        [change("tests/e2e/test_login.py", "renamed", 0, previous_filename="tests/e2e/test_a.py")],
        [change("tests/unit/test_login.py", "added")],
        [change("docs/login.md")],
    ],
    ids=["no test", "deleted only", "renamed only", "a unit test", "docs"],
)
def test_a_product_change_without_an_added_or_changed_end_to_end_test_is_refused(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], others: list[dict[str, Any]]
) -> None:
    refusal = e2e_land(lands, hub, [PRODUCT, *others])
    assert NO_TEST in refusal and "`src/app.py`" in refusal


@pytest.mark.parametrize(
    "changes",
    [
        [change("src/guide.md", "renamed", 0, previous_filename="src/app.py")],
        [change("tests/e2e/app.py", "renamed", 0, previous_filename="src/app.py")],
    ],
)
def test_product_code_moved_into_an_exempt_or_test_folder_is_still_a_product_change(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], changes: list[dict[str, Any]]
) -> None:
    assert NO_TEST in e2e_land(lands, hub, changes)


@pytest.mark.parametrize(
    ("ran", "refused"),
    [
        (None, NO_STATUS),
        ("default", NO_STATUS),
        ("GATE_UI_TESTS=test_logout", NOT_NAMED),
        ("GATE_UI_TESTS=test_login_admin", NOT_NAMED),
        ("GATE_UI_TESTS=re-test_login", NOT_NAMED),
        ("test_login=smoke", NOT_NAMED),
        ("GATE_UI_TESTS=tests/e2e/test_login.py::test_ok", ""),
        ("GATE_UI_TESTS=test_a,test_login", ""),
        ("GATE_UI_TESTS=" + "x" * 62, NOT_NAMED),  # one character short of GitHub's limit
        ("GATE_UI_TESTS=" + "x" * 63, ""),  # at it: the name may have been cut off
    ],
)
def test_the_head_proof_names_the_changed_end_to_end_test(
    lands: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    ran: str | None,
    refused: str,
) -> None:
    refusal = e2e_land(lands, hub, [PRODUCT, LOGIN], ran)
    assert refused in refusal and bool(refusal) == bool(refused)


@pytest.mark.parametrize(
    "changes",
    [
        [change("README.md"), change("docs/a.png"), change("uv.lock"), change(".github/w.yml")],
        [LOGIN],
        [change("tests/e2e/test_login.py", "removed")],
        [LOGIN, change("guide/a.md")],
    ],
    ids=["exempt only", "tests only", "a deleted test only", "both"],
)
def test_a_pr_of_exempt_files_and_tests_alone_needs_no_end_to_end_test_of_its_own(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], changes: list[dict[str, Any]]
) -> None:
    assert e2e_land(lands, hub, changes, "GATE_UI_TESTS=smoke") == ""


def test_a_default_head_proof_is_refused_on_an_exempt_pr_too(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    refusal = e2e_land(lands, hub, [change("README.md")], "default")
    assert NO_STATUS in refusal and refusal.endswith("a status saying `default` names none")


def test_a_default_head_proof_lands_an_exempt_pr_where_no_env_could_name_a_test(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    no_env = 'head_proof:\n  status: gate-ui\n  env: []\n  test_paths: ["tests/e2e/**"]\n'
    assert e2e_land(lands, hub, [change("README.md")], "default", policy=no_env) == ""


@pytest.mark.parametrize(
    ("exempt", "path", "lands_it"),
    [
        ("[vendor/**]", "vendor/x.py", True),
        ("[vendor/**]", "README.md", False),
        ("[]", "README.md", False),
    ],
)
def test_exempt_paths_replaces_the_default_list(
    lands: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    exempt: str,
    path: str,
    lands_it: bool,
) -> None:
    policy = E2E_PROOF + f"  exempt_paths: {exempt}\n"
    refusal = e2e_land(lands, hub, [change(path)], policy=policy)
    assert (refusal == "") == lands_it and (lands_it or NO_TEST in refusal)


@pytest.mark.parametrize(
    ("says", "ran", "refused"),
    [
        (REFACTOR, "GATE_UI_TESTS=test_login", ""),
        ("Behaviour change: no (`test_login`).\n", "GATE_UI_TESTS=test_login", ""),
        (REFACTOR, "GATE_UI_TESTS=test_logout", NOT_NAMED),
        (REFACTOR, "default", NO_STATUS),
        (REFACTOR, None, NO_STATUS),
        ("", "GATE_UI_TESTS=test_login", NO_TEST),
        ("Behaviour change: no\n", "GATE_UI_TESTS=test_login", NO_TEST),
        ("Behaviour change: yes (test_login)\n", "GATE_UI_TESTS=test_login", NO_TEST),
        # quoted above the closing block, it is no verdict line
        ("\nRisk: low\n", "GATE_UI_TESTS=test_login", NO_TEST),
    ],
)
def test_a_refactor_lands_on_the_covering_test_its_verdict_and_its_head_proof_both_name(
    lands: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    says: str,
    ran: str | None,
    refused: str,
) -> None:
    says = REFACTOR + says if says.startswith("\n") else says
    refusal = e2e_land(lands, hub, [PRODUCT], ran, says=says)
    assert refused in refusal and bool(refusal) == bool(refused)


def test_only_the_newest_satisfied_verdict_on_the_head_itself_attests_a_refactor() -> None:
    def review(commit: str, number: int, says: str = "", **kwargs: Any) -> dict[str, Any]:
        found = verdict_on(commit, heading=f"Verifier (claude), pass {number}", **kwargs)
        return found | {"body": found["body"] + says}

    def attested(*reviews: dict[str, Any]) -> str | None:
        return approvals.unchanged_behaviour(pull(reviews=reviews))

    old, clean = "b" * 40, "0 blocker, 0 major, 0 minor"
    assert attested(review(HEAD, 1, REFACTOR)) == "test_login"
    assert attested(review(old, 1, REFACTOR)) is None
    assert attested(review(HEAD, 1, REFACTOR), review(HEAD, 2)) is None
    assert attested(review(HEAD, 1), review(HEAD, 2, REFACTOR)) == "test_login"
    assert attested(review(HEAD, 1, REFACTOR, counts=clean, satisfied="no")) is None
    assert attested(review(HEAD, 1, REFACTOR, counts="0 blocker, 1 major, 0 minor")) is None
    other = review(HEAD, 1, "Behaviour change: no (test_logout)\n")
    other["body"] = other["body"].replace("(claude)", "(codex)")
    assert attested(review(HEAD, 1, REFACTOR), other) is None  # two families, two tests
    assert attested() is None


def test_a_file_list_github_cannot_give_whole_is_refused(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_number: int) -> list[dict[str, Any]]:
        raise ValueError

    monkeypatch.setattr(approvals, "pr_changes", refuse)
    assert "GitHub can't give every file" in e2e_land(lands, hub, None)
    pr = lands["pulls"][7]
    proof = {"status": "gate-ui", "env": ["E"], "test_paths": ["tests/e2e/**"]}
    pr["changes"], pr["files"]["totalCount"] = [LOGIN], 2
    assert "GitHub can't give every file" in approvals.e2e_tests(pr, proof)
    pr["changes"] = [LOGIN] * approvals.REST_FILE_CAP
    assert "GitHub can't give every file" in approvals.e2e_tests(pr, proof)


@pytest.mark.parametrize("extra", ["", "  test_paths: []\n", "  exempt_paths: [docs/**]\n"])
def test_without_test_paths_the_head_proof_alone_is_asked_as_before(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], extra: str
) -> None:
    """No file list is read (the fake GitHub refuses one) and a `default` run still proves the head."""
    assert e2e_land(lands, hub, None, "default", policy=HEAD_PROOF + extra) == ""


def test_a_held_lock_waits_naming_its_age_and_a_stale_one_is_broken(lands: dict[str, Any]) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    held = lock_commit(lands, 10 * 60)
    code, lines = lands["land"]("7")
    assert code == approvals.WAITING
    assert lines[0].startswith(
        f"another land holds the landing lock {NAME} (pid 1), taken 10 minutes ago ("
    )
    assert (lands["lock"](), lands["merged"]()) == (held, [])
    lock_commit(lands, 3 * 60 * 60)
    code, lines = lands["land"]("7")
    assert (code, lines[0]) == (
        0,
        f"the landing lock {NAME} is 3 hours old, past 2 hours: broken as stale",
    )
    assert (lands["lock"](), lands["merged"]()) == ("", ["7"])


def test_a_low_risk_pr_carrying_approved_merge_is_a_candidate_like_any_other(
    lands: dict[str, Any],
) -> None:
    lands["open"](7, {"7.txt": "7\n"}, labels=OWNED)
    assert lands["land"]("7")[0] == 0
    assert lands["merged"]() == ["7"]


def test_a_pr_with_no_loop_trail_is_never_a_candidate_under_required_false(
    lands: dict[str, Any],
) -> None:
    put_policy(lands["work"], add(GITHUB_RULE, "loop", "required: false\n"))
    lands["open"](7, {"7.txt": "7\n"}, reviews=())
    lands["pulls"][7]["closingIssuesReferences"]["nodes"] = [specced(1, "kind:bug")]
    lands["open"](8, {"8.txt": "8\n"})
    code, lines = lands["land"]()
    assert code == 0 and OUTSIDE in lines
    assert lands["merged"]() == ["8"]
    assert lands["land"]("7") == (1, [OUTSIDE])


def test_a_conflicting_pr_is_skipped_with_one_comment_per_head(lands: dict[str, Any]) -> None:
    lands["open"](7, {"app.py": "value = 7\n"})
    head = lands["open"](8, {"app.py": "value = 8\n"})
    code, lines = lands["land"]()
    assert code == 1
    assert "PR #8 conflicts with main plus #7 merged before it: skipped" in lines
    assert lands["merged"]() == ["7"]
    assert lands["land"]()[0] == 1  # alone on the new main it still conflicts, and says it no more
    [(number, body)] = [
        (n, body) for n, body in lands["raw"] if body.startswith(approvals.CONFLICTS)
    ]
    assert (number, approvals.machine(body).splitlines()[1]) == (8, f"Head: {head}")
    assert "It conflicts with main plus #7 merged before it: merge origin/main in" in body


CHECK_SCRIPT = """import os, pathlib, subprocess, sys
pathlib.Path(sys.argv[1]).open("a").write(f"{os.environ['LAND_HEAD']} {os.environ['LAND_BASE']}\\n")
files = subprocess.run(["git", "ls-tree", "--name-only", os.environ["LAND_HEAD"]], capture_output=True, text=True)
pathlib.Path("check.cache").write_text("left behind\\n")
if os.environ["STALE"] in files.stdout.split():
    print("forked before the restructuring: old.txt is back")
    sys.exit(1)
"""


def pre_land(lands: dict[str, Any], configured: bool = True) -> Path:
    """main holds `check.py`, which refuses a head whose tree holds the file `STALE` names and leaves a file behind,
    and .gatekeeper.yml's `pre_land` runs it with `STALE=old.txt`, unless not `configured`; the log of its runs, one
    `<LAND_HEAD> <LAND_BASE>` line each."""
    work, runs = lands["work"], lands["work"].parent / "pre_land.log"
    git_in(work, "switch", "-q", "--detach", "origin/main")
    (work / "check.py").write_text(CHECK_SCRIPT)
    git_in(work, "add", "check.py")
    git_in(work, "commit", "-qm", "the pre-land check")
    git_in(work, "push", "-q", "origin", "HEAD:main")
    git_in(work, "fetch", "-q", "origin")
    if configured:
        put_policy(
            work,
            add(
                GITHUB_RULE,
                "loop",
                f"pre_land: {shlex.join(['STALE=old.txt', sys.executable, 'check.py', str(runs)])}\n",
            ),
        )
    return runs


def test_a_host_that_forbids_the_pre_land_check_refuses_land_up_front(
    lands: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = pre_land(lands)
    policy = tmp_path / "host-commands"
    policy.write_text("check.py  # the host takes no pre-land check\n")
    monkeypatch.setenv("AGENT_HOST_COMMANDS", str(policy))
    lands["open"](7, {"7.txt": "7\n"})
    code, lines = lands["land"]()
    # before any step: no check ran, nothing merged, and the reason is the place, not a machine fault
    assert code == 1 and not runs.exists() and lands["merged"]() == []
    said = "\n".join(lines)
    assert "this host can't land: run land from a cloud session or a host that can take it" in said
    assert "machine fault" not in said and "no gate record" not in said


def test_a_pr_the_pre_land_check_refuses_is_left_out_with_one_comment_and_stays_ready(
    lands: dict[str, Any],
) -> None:
    runs = pre_land(lands)
    base = lands["main"]()
    fine = lands["open"](7, {"7.txt": "7\n"})
    old = lands["open"](8, {"old.txt": "old\n"})
    # the heads are on origin only, as a PR's are, so the check reads one only once land fetched it
    work = lands["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    for ref in ("pr7", "pr8"):  # the push's remote-tracking refs
        git_in(work, "update-ref", "-d", f"refs/remotes/origin/{ref}")
    git_in(work, "reflog", "expire", "--expire=now", "--all")
    git_in(work, "gc", "-q", "--prune=now")
    code, lines = lands["land"]()
    assert code == 1, lines
    # no gate runs, and what the check left in the worktree never reaches the batch
    assert (lands["runs"](), lands["merged"]()) == (0, ["7"])
    assert runs.read_text().splitlines() == [f"{fine} {base}", f"{old} {base}"]
    command = shlex.join(["STALE=old.txt", sys.executable, "check.py", str(runs)])
    assert (
        f"PR #8: `{command}` refused it against main at {base}, exiting 1: left out of this batch"
        in lines
    )
    assert landed_note(lands, 7)["Batch"] == "#7"
    # not red: neither evicted nor back to draft, and the same head refused again says it no more
    assert lands["land"]()[0] == 1
    assert not lands["pulls"][8]["isDraft"]
    assert not [call for call in lands["calls"] if call[:2] == ("pr", "ready")]
    [(number, body)] = [
        (n, body) for n, body in lands["comments"] if body.startswith(approvals.PRE_LAND)
    ]
    assert (number, body.splitlines()[1]) == (8, f"Head: {old}")
    assert "forked before the restructuring: old.txt is back\n" in body
    assert lands["land"]("8")[0] == 1
    # a new head refused is said again
    said = lands["pulls"][8]["comments"]
    for ref in ("refs/heads/pr8", "refs/pull/8/head"):  # a force-push
        git_in(lands["origin"], "update-ref", "-d", ref)
    newer = lands["open"](8, {"old.txt": "older\n"})
    lands["pulls"][8]["comments"] = said
    assert lands["land"]("8")[0] == 1
    assert [
        body.splitlines()[1]
        for n, body in lands["comments"]
        if n == 8 and body.startswith(approvals.PRE_LAND)
    ] == [f"Head: {old}", f"Head: {newer}"]


def test_a_pr_editing_the_pre_land_check_is_judged_by_the_bases_version(
    lands: dict[str, Any],
) -> None:
    runs = pre_land(lands)
    lands["open"](7, {"old.txt": "old\n", "check.py": "import sys\nsys.exit(0)\n"})
    assert lands["land"]()[0] == 1
    assert lands["merged"]() == []
    assert len(runs.read_text().splitlines()) == 1


def test_without_pre_land_no_check_runs(lands: dict[str, Any]) -> None:
    runs = pre_land(lands, configured=False)
    lands["open"](7, {"old.txt": "old\n"})
    assert lands["land"]()[0] == 0
    assert lands["merged"]() == ["7"]
    assert not runs.exists()


def test_check_merge_reports_what_the_pre_land_check_refuses(
    lands: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """#2063: check merge runs land's `pre_land` (pre_land_run) once nothing else holds the merge, so it never calls
    clear a PR land leaves out; a refusal is a wait, as land keeps the PR ready, and it posts no comment."""
    runs = pre_land(lands)
    base = lands["main"]()
    fine = lands["open"](7, {"7.txt": "7\n"})
    old = lands["open"](8, {"old.txt": "old\n"})
    command = shlex.join(["STALE=old.txt", sys.executable, "check.py", str(runs)])
    assert approvals.main(["check", "merge", "7"]) == 0
    capsys.readouterr()
    assert approvals.main(["check", "merge", "8"]) == approvals.WAITING
    lines = capsys.readouterr().out.splitlines()
    at = lines.index(
        f"PR #8: `{command}` refuses it against main at {base}, exiting 1: land leaves it out"
    )
    assert lines[at + 1] == "  forked before the restructuring: old.txt is back"
    assert runs.read_text().splitlines() == [f"{fine} {base}", f"{old} {base}"]
    assert not [body for _, body in lands["comments"] if body.startswith(approvals.PRE_LAND)]
    # land agrees: it leaves out the PR check merge held
    assert lands["land"]()[0] == 1
    assert lands["merged"]() == ["7"]


def test_check_merge_says_pre_land_has_not_run_while_something_else_holds(
    lands: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    runs = pre_land(lands)
    lands["open"](8, {"old.txt": "old\n"})
    lands["pulls"][8]["reviews"]["nodes"] = []  # no verdict: a proof is missing
    command = shlex.join(["STALE=old.txt", sys.executable, "check.py", str(runs)])
    assert approvals.main(["check", "merge", "8"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert (
        f"PR #8: pre_land not run: `{command}`; land will still run it once nothing else holds the merge, and may refuse the PR then"
        in lines
    )
    assert not runs.exists()


def refuse_cross_repository(lands: dict[str, Any], mp: pytest.MonkeyPatch) -> str:
    lands["pulls"][7]["isCrossRepository"] = True
    return "PR #7 comes from another repository: land merges only branches of this one"


def refuse_merge_method(lands: dict[str, Any], mp: pytest.MonkeyPatch) -> str:
    def refused(_pull: dict[str, Any], _loop: str | None) -> str:
        raise approvals.Refused("PR #7: merge method refused")

    mp.setattr(approvals, "merge_method", refused)
    return "PR #7: merge method refused"


def refuse_head_proof(lands: dict[str, Any], mp: pytest.MonkeyPatch) -> str:
    mp.setattr(approvals, "head_proof", lambda _loop: {"status": "local-ci", "env": []})
    mp.setattr(approvals, "proved", lambda _head, _status: False)
    return "has no green `local-ci` status for its tree"


def refuse_unsignable(lands: dict[str, Any], mp: pytest.MonkeyPatch) -> str:
    said = "PR #7: cannot sign the squash"
    mp.setattr(approvals, "signed", lambda _loop: ("main", Path("signers")))
    mp.setattr(approvals, "unsignable", lambda _pull, _branch, _signers: said)
    return said


def refuse_inexact_revert(lands: dict[str, Any], mp: pytest.MonkeyPatch) -> str:
    # the PR keeps its review and every other proof: the claim alone is what refuses it
    said = "PR #7 is not an exact revert of #1: it changes `7.txt`, which #1 did not. It needs every proof of any PR"
    mp.setattr(approvals, "reverts", lambda _pull: (None, [said]))
    return said


@pytest.mark.parametrize(
    "refuse",
    [
        refuse_cross_repository,
        refuse_merge_method,
        refuse_head_proof,
        refuse_unsignable,
        refuse_inexact_revert,
    ],
)
def test_check_merge_and_land_agree_on_a_head_and_land_says_why(
    lands: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    refuse: Callable[[dict[str, Any], pytest.MonkeyPatch], str],
) -> None:
    """#3014: both run the same proof_gaps rules on a head: whatever refuses it in one refuses it in the other with the
    same line, so `land` never refuses what `check merge` called clear, and the refusal says why."""
    lands["open"](7, {"7.txt": "7\n"})
    said = refuse(lands, monkeypatch)
    assert approvals.main(["check", "merge", "7"]) == 1
    checked_lines = capsys.readouterr().out.splitlines()
    code, landed_lines = lands["land"]("7")
    assert code == 1
    assert any(said in line for line in checked_lines), checked_lines
    assert any(said in line for line in landed_lines), landed_lines
    assert lands["merged"]() == []


def test_check_merge_and_land_both_pass_a_head_with_every_proof(
    lands: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    assert approvals.main(["check", "merge", "7"]) == 0
    capsys.readouterr()
    assert lands["land"]("7")[0] == 0
    assert lands["merged"]() == ["7"]


def test_a_land_refusal_that_prints_nothing_still_says_why(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#3014: whichever step refuses, `land` exiting 1 never exits silent: it names the PR and its recorded cause."""
    lands["open"](7, {"7.txt": "7\n"})
    silent = approvals.Verdict((1, False), outcome=("refused", "proof"))
    monkeypatch.setattr(approvals, "landable", lambda *_a, **_k: silent)
    code, lines = lands["land"]("7")
    assert code == 1
    assert any(
        line.startswith("PR #7: land refused it (refused: proof) and no step printed why")
        for line in lines
    ), lines


def test_a_named_pr_left_out_with_no_line_still_gets_a_reason(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#3014: `outcome` is the last place a refusal is made; a named PR it finds neither exiting nor marked says why."""
    approvals.OUTCOMES.clear()
    named = [{"number": 9, "headRefOid": "a" * 40, "url": ""}]
    assert approvals.outcome(named, {}, 0, set()) == (1, False)
    out = capsys.readouterr().out
    assert "PR #9: left out of this land, and no step said why: run `check merge 9`" in out
    approvals.OUTCOMES.clear()


def test_check_merge_without_a_working_tree_says_pre_land_is_not_run(
    lands: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = pre_land(lands)
    lands["open"](8, {"old.txt": "old\n"})
    monkeypatch.setattr(approvals, "policy_ref", lambda _root: "refs/remotes/origin/main")
    assert approvals.main(["check", "merge", "8"]) == approvals.WAITING
    lines = capsys.readouterr().out.splitlines()
    assert any(
        line.startswith("PR #8: pre_land not run:") and "no working tree" in line for line in lines
    ), lines
    assert not runs.exists()


def configure_pre_land(lands: dict[str, Any], command: list[str]) -> None:
    put_policy(lands["work"], add(GITHUB_RULE, "loop", f"pre_land: {shlex.join(command)}\n"))


def test_a_pre_land_refusal_too_long_for_a_comment_posts_its_end(lands: dict[str, Any]) -> None:
    configure_pre_land(
        lands,
        [sys.executable, "-c", "print('x' * 70000); print('the reason'); raise SystemExit(1)"],
    )
    lands["open"](7, {"7.txt": "7\n"})
    assert lands["land"]()[0] == 1
    [body] = [body for _, body in lands["comments"] if body.startswith(approvals.PRE_LAND)]
    assert "x\nthe reason\n````\n" in body
    assert len(body) <= 65536


def test_a_pre_land_whose_command_is_not_there_is_refused_naming_it(
    lands: dict[str, Any],
) -> None:
    configure_pre_land(lands, ["misee", "run", "pre-land"])
    lands["open"](7, {"7.txt": "7\n"})
    code, lines = lands["land"]()
    assert code == 1
    assert any("can't run: [Errno 2] No such file or directory: 'misee'" in line for line in lines)


def test_a_head_missing_from_origin_is_not_judged_by_pre_land(lands: dict[str, Any]) -> None:
    runs = pre_land(lands)
    head = lands["open"](7, {"7.txt": "7\n"})
    work = lands["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    for ref in ("refs/heads/pr7", "refs/pull/7/head"):
        git_in(lands["origin"], "update-ref", "-d", ref)
    git_in(work, "update-ref", "-d", "refs/remotes/origin/pr7")
    for repo in (work, lands["origin"]):
        git_in(repo, "reflog", "expire", "--expire=now", "--all")
        git_in(repo, "gc", "-q", "--prune=now")
    code, lines = lands["land"]()
    assert code == 1
    assert f"PR #7: its head {head} is not on origin: push it, then land again" in lines
    assert not runs.exists()
    assert not [body for _, body in lands["comments"] if body.startswith(approvals.PRE_LAND)]


def test_a_pre_land_with_a_shell_operator_is_refused() -> None:
    with pytest.raises(
        approvals.Refused,
        match=r"\.gatekeeper\.yml's `land\.pre_land` is 'a && b': variables to set",
    ):
        approvals.command_line("a && b", "pre_land")


def test_land_marks_a_named_draft_ready_and_waits_for_the_required_checks_it_starts(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check", approvals.APPROVALS})
    lands["open"](7, {"7.txt": "7\n"})
    lands["pulls"][7]["isDraft"] = True
    assert lands["land"]() == (0, [])  # no PR named: a draft is no candidate
    code, lines = lands["land"]("7")
    assert (code, lines) == (
        approvals.WAITING,
        ["PR #7 is ready now", "PR #7: CI starts on ready, so its required checks are pending"],
    )
    # ready, `check` green and `loop:approvals` not waited for: it lands, with no gate run
    assert lands["land"]("7")[0] == 0
    assert (lands["runs"](), lands["merged"]()) == (0, ["7"])


def test_the_lock_is_taken_broken_and_released_past_a_pre_push_hook_that_fails(
    lands: dict[str, Any],
) -> None:
    # the lock commit holds the base's own tree, so a project's pre-push checks have nothing of it to check
    lands["open"](7, {"7.txt": "7\n"})
    lock_commit(lands, 3 * 60 * 60)
    hook = lands["work"] / ".git/hooks/pre-push"
    hook.write_text("#!/bin/sh\necho the hook ran >&2\nexit 1\n")
    hook.chmod(0o755)
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert (lands["lock"](), lands["merged"]()) == ("", ["7"])


def test_the_lock_is_released_when_land_fails(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})

    def broken(*_args: Any) -> Any:
        raise RuntimeError("GitHub went away")

    monkeypatch.setattr(approvals, "merges", broken)
    with pytest.raises(RuntimeError):
        lands["land"]("7")
    assert lands["lock"]() == ""
    assert git_in(lands["work"], "worktree", "list").count("\n") == 1


def test_a_pr_missing_a_proof_is_never_readied_nor_merged(lands: dict[str, Any]) -> None:
    lands["open"](7, {"7.txt": "7\n"}, reviews=())
    lands["pulls"][7]["isDraft"] = True
    assert lands["land"]("7")[0] == 1
    assert (lands["calls"], lands["runs"]()) == ([], 0)


def test_a_high_risk_pr_without_the_owners_go_waits_and_never_merges(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    lands["open"](7, {".github/ci.yml": "on: push\n"})
    lands["pulls"][7]["files"] = {"nodes": [{"path": ".github/ci.yml"}]}
    lands["open"](8, {"8.txt": "8\n"})
    code, lines = lands["land"]("7", "--all")
    assert code == approvals.WAITING
    assert any(line.startswith("PR #7 waits for an approver's go on its head") for line in lines)
    assert lands["merged"]() == ["8"]


def test_a_pr_whose_required_check_is_red_is_no_candidate(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    lands["open"](7, {"7.txt": "7\n"}, checks=(("check", "FAILURE"),))
    lands["open"](8, {"8.txt": "8\n"})
    assert lands["land"]("7", "--all")[0] == 1
    assert lands["merged"]() == ["8"]


def test_two_lands_from_one_free_tip_in_the_same_second_one_wins_and_the_other_waits(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # one identity and one commit second: the lock commit's nonce alone tells the two lands' commits apart, else the
    # loser's push of the same commit would succeed as a no-op
    lands["open"](7, {"7.txt": "7\n"})
    earlier: list[str] = []
    assert approvals.locked("main", earlier)
    assert approvals.unlock("main", earlier[-1]).returncode == 0
    free = git_in(lands["origin"], "rev-parse", REF).strip()
    now = f"@{int(datetime.now(UTC).timestamp())} +0000"
    monkeypatch.setenv("GIT_COMMITTER_DATE", now)
    monkeypatch.setenv("GIT_AUTHOR_DATE", now)
    winner: list[str] = []
    real = approvals.git

    def git(*args: str) -> str:
        out = real(*args)
        if (
            args[:1] == ("log",) and not winner
        ):  # this land has read the free tip; another takes it first
            winner.append("")
            assert approvals.locked("main", winner)
        return out

    monkeypatch.setattr(approvals, "git", git)
    code, lines = lands["land"]("7")
    assert (code, lands["merged"]()) == (approvals.WAITING, [])
    assert lands["lock"]() == winner[-1]
    assert git_in(lands["origin"], "rev-parse", f"{winner[-1]}^").strip() == free
    assert lines[-1].startswith(
        f"another land holds the landing lock {NAME} (pid {os.getpid()}, beats), taken 0 minutes ago ("
    )


def test_a_land_that_lost_one_race_and_took_the_lock_on_its_retry_releases_that_take(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # another land takes and releases the lock between this one's read and its push: its retry from the new free tip
    # wins, and its release is of that commit, not of the first one origin never took
    lands["open"](7, {"7.txt": "7\n"})
    other: list[str] = []
    real = approvals.git

    def git(*args: str) -> str:
        out = real(*args)
        if args[:2] == ("rev-parse", f"refs/remotes/origin/{NAME}") and not other:
            other.append("")
            assert approvals.locked("main", other)
            assert approvals.unlock("main", other[-1]).returncode == 0
        return out

    tip = lock_commit(lands, 60)
    git_in(
        lands["work"], "push", "-q", "origin", f"{approvals.lock_commit(approvals.FREE, tip)}:{REF}"
    )
    monkeypatch.setattr(approvals, "git", git)
    assert lands["land"]("7")[0] == 0
    assert (lands["lock"](), lands["merged"]()) == ("", ["7"])
    assert (
        len(lands["tips"]()) == 7
    )  # theirs taken and released, then ours, moved to name its PR before merging


def test_the_batch_starts_from_the_base_as_origin_has_it_when_the_lock_is_taken(
    lands: dict[str, Any],
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    # main moves on origin, to a tree of its own, after this checkout last fetched it
    work, tip = lands["work"], lands["main"]()
    (work / "elsewhere.txt").write_text("elsewhere\n")
    git_in(work, "add", "elsewhere.txt")
    git_in(work, "commit", "-qm", "elsewhere")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    moved = git_in(work, "rev-parse", "HEAD").strip()
    git_in(work, "update-ref", "refs/remotes/origin/main", tip)
    assert lands["land"]("7")[0] == 0
    # the batch is made from the moved base, and no gate runs on it
    assert (lands["runs"](), lands["main"]("~1")) == (0, moved)


def test_a_release_moves_the_lock_to_a_free_child_of_ours_and_its_history_only_grows(
    lands: dict[str, Any],
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    assert lands["land"]("7")[0] == 0
    first = git_in(lands["origin"], "rev-parse", REF).strip()
    lands["open"](8, {"8.txt": "8\n"})
    assert lands["land"]("8")[0] == 0
    second = git_in(lands["origin"], "rev-parse", REF).strip()
    git_in(lands["origin"], "merge-base", "--is-ancestor", first, second)
    empty = git_in(lands["origin"], "hash-object", "-t", "tree", os.devnull).strip()
    assert git_in(lands["origin"], "log", "--format=%T", REF).split() == [empty] * 6
    tips = [line.split("\0") for line in lands["tips"]()]
    # each land takes the lock, moves it to name the last PR it merges (#901), then frees it
    assert [subject for _, subject in tips] == [
        f"{approvals.FREE} [skip ci]",
        f"{approvals.HELD} [skip ci]",
        f"{approvals.HELD} [skip ci]",
        f"{approvals.FREE} [skip ci]",
        f"{approvals.HELD} [skip ci]",
        f"{approvals.HELD} [skip ci]",
    ]
    # each commit's parent is the one below it, and the first lock commit has none
    commits = [ids.split() for ids, _ in tips]
    assert [rest for _, *rest in commits] == [[c[0]] for c in commits[1:]] + [[]]
    body = git_in(lands["origin"], "log", "-1", "--format=%b", f"{REF}~1").strip()
    assert re.fullmatch(rf"pid {os.getpid()}, PR #8, beats, nonce [0-9a-f]{{16}}", body)
    assert lands["lock"]() == ""


def test_a_stale_lock_is_broken_and_taken_in_one_push_and_its_holders_release_then_leaves_it(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old: list[str] = []
    monkeypatch.setenv(
        "GIT_COMMITTER_DATE", f"@{int(datetime.now(UTC).timestamp()) - 3 * 60 * 60} +0000"
    )
    assert approvals.locked("main", old)
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    pushes: list[str] = []
    run = subprocess.run

    def counted(args: Any, *rest: Any, **kw: Any) -> Any:
        if isinstance(args, list) and args[:2] == ["git", "push"]:
            pushes.append(args[-1])
        return run(args, *rest, **kw)

    monkeypatch.setattr(approvals.subprocess, "run", counted)
    new: list[str] = []
    assert approvals.locked("main", new)
    assert (
        capsys.readouterr().out
        == f"the landing lock {NAME} is 3 hours old, past 2 hours: broken as stale\n"
    )
    assert pushes == [f"{new[-1]}:{REF}"]
    assert git_in(lands["origin"], "rev-parse", f"{new[-1]}^").strip() == old[-1]
    released = approvals.unlock("main", old[-1])
    assert released.returncode != 0
    assert "stale info" in released.stderr
    assert lands["lock"]() == new[-1]


def test_origin_refuses_a_delete_or_rewrite_of_the_lock_so_no_land_ever_pushed_one(
    lands: dict[str, Any],
) -> None:
    # the fixture's pre-receive hook is what every land test pushes the lock past: it is no hook that passes everything
    lands["open"](7, {"7.txt": "7\n"})
    assert lands["land"]("7")[0] == 0
    tip = git_in(lands["origin"], "rev-parse", REF).strip()
    for refspec in (f":{REF}", f"+{tip}~1:{REF}"):
        pushed = subprocess.run(
            ["git", "-C", str(lands["work"]), "push", "-q", "origin", refspec],
            capture_output=True,
            text=True,
            check=False,
        )
        assert pushed.returncode != 0 and "refused: " in pushed.stderr, pushed.stderr
    assert git_in(lands["origin"], "rev-parse", REF).strip() == tip


def test_origin_refusing_the_locks_push_is_refused_naming_its_reason(
    lands: dict[str, Any],
) -> None:
    # a refusal of a push from the tip read again is origin's, not another land's race: no wait clears it
    lands["open"](7, {"7.txt": "7\n"})
    hook = lands["origin"] / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho no pushes to the lock >&2\nexit 1\n")
    with pytest.raises(
        approvals.Refused, match=f"origin refused the landing lock {NAME}: .*no pushes to the lock"
    ):
        approvals.locked("main", [])
    assert lands["tips"]() == []


def test_a_land_waits_on_the_previous_versions_lock_and_never_writes_it(
    lands: dict[str, Any],
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    theirs = lands["main"]()
    git_in(lands["origin"], "update-ref", approvals.LEGACY, theirs)
    code, lines = lands["land"]("7")
    assert (code, lands["merged"](), lands["tips"]()) == (approvals.WAITING, [], [])
    assert lines == [
        f"a land of the previous version holds the landing lock {approvals.LEGACY}: land --wait waits for it"
    ]
    assert git_in(lands["origin"], "rev-parse", approvals.LEGACY).strip() == theirs
    git_in(lands["origin"], "update-ref", "-d", approvals.LEGACY)
    assert lands["land"]("7")[0] == 0


def test_a_stale_lock_of_the_previous_version_is_passed_over_and_left_in_place(
    lands: dict[str, Any],
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    when = f"@{int(datetime.now(UTC).timestamp()) - approvals.CEILING - 60} +0000"
    tree = git_in(lands["work"], "hash-object", "-t", "tree", "-w", os.devnull).strip()
    theirs = subprocess.run(
        ["git", "commit-tree", "-m", "landing lock", tree],
        cwd=lands["work"],
        env={**os.environ, "GIT_COMMITTER_DATE": when},
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    git_in(lands["work"], "push", "-q", "origin", f"{theirs}:{approvals.LEGACY}")
    assert lands["land"]("7")[0] == 0
    assert git_in(lands["origin"], "rev-parse", approvals.LEGACY).strip() == theirs


def test_a_previous_version_lock_released_after_it_was_listed_lets_the_land_go_on(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    git_in(lands["origin"], "update-ref", approvals.LEGACY, lands["main"]())
    real = approvals.git

    def released_after_listing(*args: str) -> str:
        out = real(*args)
        if args[:2] == ("ls-remote", "origin") and approvals.LEGACY in out:
            git_in(lands["origin"], "update-ref", "-d", approvals.LEGACY)
        return out

    monkeypatch.setattr(approvals, "git", released_after_listing)
    assert lands["land"]("7")[0] == 0


def test_a_failed_fetch_of_a_previous_version_lock_still_there_is_refused_not_waited_on(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    git_in(lands["origin"], "update-ref", approvals.LEGACY, lands["main"]())
    real = approvals.git

    def failing_fetch(*args: str) -> str:
        if args[:3] == ("fetch", "-q", "origin") and args[3].startswith(f"+{approvals.LEGACY}:"):
            raise subprocess.CalledProcessError(128, ["git", *args], stderr="transport failed")
        return real(*args)

    monkeypatch.setattr(approvals, "git", failing_fetch)
    code, lines = lands["land"]("7")
    assert code == 1 and "transport failed" in "\n".join(lines)
    assert lands["merged"]() == []


def test_the_batch_starts_from_the_base_origin_has_once_the_lock_is_taken(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Origin's base moves after any earlier fetch but before the lock is taken: the batch is merged onto the moved
    base, and no gate runs on it."""
    lands["open"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "required_checks", lambda _base: set())
    work = lands["work"]
    fetched = git_in(work, "rev-parse", "refs/remotes/origin/main").strip()
    real = approvals.locked
    moved: list[str] = []

    def move_then_lock(base: str, held: list[str], pr: int | None = None) -> bool:
        (work / "elsewhere.txt").write_text("elsewhere\n")
        git_in(work, "add", "elsewhere.txt")
        git_in(work, "commit", "-qm", "origin moves before the lock is taken")
        git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
        moved.append(git_in(work, "rev-parse", "HEAD").strip())
        git_in(work, "update-ref", "refs/remotes/origin/main", fetched)
        return real(base, held, pr)

    monkeypatch.setattr(approvals, "locked", move_then_lock)
    assert lands["land"]("7")[0] == 0
    assert (lands["runs"](), lands["main"]("~1")) == (0, moved[0])


def stop_this_thread(sig: int) -> None:
    """Stop this process with `sig` as a stop reaches the land, whose CLI runs one thread: to the whole process
    (os.kill) in a serial run, as in CI, and to the thread running the test in a pytest-xdist worker
    (PYTEST_XDIST_WORKER set). A signal sent to the whole process goes to any thread that doesn't block it, and an
    xdist worker runs a second one (execnet's, started with `_thread`, so `threading` doesn't count it), which would
    take a stop the land holds blocked while it releases its lock."""
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        os.kill(os.getpid(), sig)
    else:
        signal.pthread_kill(threading.get_ident(), sig)


@pytest.mark.parametrize("worker, sent", [("", "process"), ("gw0", "thread")])
def test_a_test_stop_goes_to_the_process_serially_and_to_the_test_thread_in_an_xdist_worker(
    monkeypatch: pytest.MonkeyPatch, worker: str, sent: str
) -> None:
    calls: list[tuple[str, int, int]] = []
    monkeypatch.setenv("PYTEST_XDIST_WORKER", worker)
    monkeypatch.setattr(os, "kill", lambda pid, sig: calls.append(("process", pid, sig)))
    monkeypatch.setattr(signal, "pthread_kill", lambda tid, sig: calls.append(("thread", tid, sig)))
    stop_this_thread(signal.SIGTERM)
    target = os.getpid() if sent == "process" else threading.get_ident()
    assert calls == [(sent, target, signal.SIGTERM)]


@pytest.fixture
def stoppable() -> Iterator[None]:
    """SIGTERM and SIGHUP at their defaults for the test, since a runner started under nohup passes SIGHUP ignored."""
    before = {sig: signal.signal(sig, signal.SIG_DFL) for sig in approvals.STOPS}
    yield
    for sig, handler in before.items():
        signal.signal(sig, handler)


@pytest.mark.usefixtures("stoppable")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_a_land_stopped_by_sigterm_or_sighup_releases_its_lock_and_exits_128_plus_the_signal(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch, sig: signal.Signals
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    held: list[str] = []

    def stopped(*_args: Any) -> None:
        held.append(lands["lock"]())
        stop_this_thread(sig)

    monkeypatch.setattr(approvals, "merges", stopped)
    before = {s: signal.getsignal(s) for s in approvals.STOPS}
    with pytest.raises(SystemExit) as stop:
        lands["land"]("7")
    assert held[0], "the land held no lock when it was stopped"
    assert (stop.value.code, lands["lock"]()) == (128 + sig, "")
    assert {s: signal.getsignal(s) for s in approvals.STOPS} == before, (
        "the land left its handlers behind"
    )


@pytest.mark.usefixtures("stoppable")
@pytest.mark.parametrize("when", ["before taking", "taking", "releasing", "releasing first"])
def test_a_stop_while_the_lock_is_pushed_still_releases_it(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    when: str,
) -> None:
    # before taking: the stop arrives before the lock's push runs, so origin has no lock to release. taking: as the
    # push reaches origin, before locked() returns. releasing: a second stop arrives as the release is pushed, as
    # `uv run` forwards the signal Python already got. releasing first: the land's only stop arrives there
    lands["open"](7, {"7.txt": "7\n"})
    run = subprocess.run

    def pushing(args: Any, *rest: Any, **kw: Any) -> Any:
        target = args[-1] if isinstance(args, list) and args[:2] == ["git", "push"] else ""
        state = (
            git_in(lands["work"], "log", "-1", "--format=%s", target.split(":")[0])
            if target.endswith(f":{REF}")
            else ""
        )
        taking, releasing = state.startswith(approvals.HELD), state.startswith(approvals.FREE)
        if (when == "before taking" and taking) or (when.startswith("releasing") and releasing):
            stop_this_thread(signal.SIGTERM)
        done = run(args, *rest, **kw)
        if when == "taking" and taking:
            stop_this_thread(signal.SIGTERM)
        return done

    monkeypatch.setattr(approvals.subprocess, "run", pushing)
    if when == "releasing":
        monkeypatch.setattr(approvals, "merges", lambda *_: stop_this_thread(signal.SIGTERM))
    with pytest.raises(SystemExit) as stop:
        lands["land"]("7")
    assert (stop.value.code, lands["lock"]()) == (143, "")
    assert "was not released" not in capsys.readouterr().out


def test_the_release_push_runs_outside_the_lands_process_group(
    lands: dict[str, Any], tmp_path: Path
) -> None:
    # ssh and gh as the credential helper unblock SIGTERM and SIGHUP, so a group stop would end them mid-release
    groups = tmp_path / "groups.log"
    receive = tmp_path / "receive-pack"
    receive.write_text(f'#!/bin/sh\nps -o pgid= -p $$ >> "{groups}"\nexec git-receive-pack "$@"\n')
    receive.chmod(0o755)
    git_in(lands["work"], "config", "remote.origin.receivepack", str(receive))
    lands["open"](7, {"7.txt": "7\n"})
    groups.unlink()
    assert (lands["land"]("7")[0], lands["lock"]()) == (0, "")
    pushes = [int(g) for g in groups.read_text().split()]
    assert pushes[0] == os.getpgrp(), (
        "the lock's take ran outside the land's group, so the test proves nothing"
    )
    assert pushes[-1] != os.getpgrp(), "the release push ran in the land's process group"


@pytest.mark.usefixtures("stoppable")
def test_a_second_stop_while_the_batch_worktree_is_removed_leaves_no_worktree(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # uv run forwards the first stop again while the unwinding removes the batch worktree; stopped() ignores it
    lands["open"](7, {"7.txt": "7\n"})
    removed: list[str] = []
    run = subprocess.run

    def removing(args: Any, *rest: Any, **kw: Any) -> Any:
        if isinstance(args, list) and args[:3] == ["git", "worktree", "remove"]:
            removed.append(args[-1])
            stop_this_thread(signal.SIGTERM)
        return run(args, *rest, **kw)

    monkeypatch.setattr(approvals.subprocess, "run", removing)
    monkeypatch.setattr(approvals, "merges", lambda *_: stop_this_thread(signal.SIGTERM))
    with pytest.raises(SystemExit) as stop:
        lands["land"]("7")
    assert (stop.value.code, lands["lock"]()) == (143, "")
    assert removed, "the land never removed its batch worktree"
    assert not Path(removed[0]).exists(), (
        f"the batch worktree {Path(removed[0]).name} was left behind"
    )


def test_a_land_that_inherits_sighup_ignored_outlives_a_hangup(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    merges = approvals.merges

    def hangup(*args: Any) -> Any:
        stop_this_thread(signal.SIGHUP)
        return merges(*args)

    monkeypatch.setattr(approvals, "merges", hangup)
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        assert (lands["land"]("7")[0], lands["lock"]()) == (0, "")
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)
    assert lands["merged"]() == ["7"]


def test_a_lock_another_land_took_meanwhile_stays_theirs(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    theirs: list[str] = []

    def broken_and_taken(*_args: Any) -> None:
        theirs.append(lock_commit(lands, 0))

    monkeypatch.setattr(approvals, "merges", broken_and_taken)
    _, lines = lands["land"]("7")
    assert lands["lock"]() == theirs[0]
    assert lines[-1] == (
        f"the landing lock {NAME} was already taken by another land: nothing to release"
    )


def test_breaking_a_stale_lock_leaves_one_another_land_took_first(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    lock_commit(lands, 3 * 60 * 60)
    fresh: list[str] = []
    real = approvals.git

    def git(*args: str) -> str:
        out = real(*args)
        if (
            args[:1] == ("log",) and not fresh
        ):  # this land has read the stale tip; another breaks and takes it first
            fresh.append(lock_commit(lands, 60))
        return out

    monkeypatch.setattr(approvals, "git", git)
    code, lines = lands["land"]("7")
    assert (code, lands["lock"](), lands["merged"]()) == (approvals.WAITING, fresh[0], [])
    assert lines[-1].startswith(
        f"another land holds the landing lock {NAME} (pid 1), taken 1 minutes ago ("
    )


def refusing(monkeypatch: pytest.MonkeyPatch, refuse: Callable[[tuple[str, ...]], bool]) -> None:
    """GitHub refuses `gh pr merge` where `refuse(args)` says so."""
    fake = approvals.github.gh

    def gh(*args: str, data: str | None = None) -> str:
        if args[:2] == ("pr", "merge") and refuse(args):
            raise subprocess.CalledProcessError(1, args, stderr="Required status check is expected")
        return fake(*args, data=data)

    monkeypatch.setattr(approvals.github, "gh", gh)


def test_a_merge_github_refuses_stops_the_rest_and_the_partial_base_is_not_gated(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in (7, 8, 9):
        lands["open"](number, {f"{number}.txt": f"{number}\n"})
    refusing(monkeypatch, lambda args: args[2] == "8")
    code, _ = lands["land"]()
    assert (code, lands["merged"]()) == (1, ["7"])
    tip, tree = lands["main"](), lands["main"]("^{tree}")
    assert lands["runs"]() == 0
    assert landed_note(lands, 7)["Tree"] == tree
    assert [s for s in hub.get(tip, []) if s["context"] == approvals.PUBLISHED] == []


def test_a_merge_github_leaves_unmerged_stops_the_rest(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`gh pr merge` exits 0 having only queued #8: it gets no `Landed`, and #9 waits for the next land."""
    for number in (7, 8, 9):
        lands["open"](number, {f"{number}.txt": f"{number}\n"})
    fake = approvals.github.gh

    def gh(*args: str, data: str | None = None) -> str:
        if args[:3] == ("pr", "merge", "8"):
            return ""
        return fake(*args, data=data)

    monkeypatch.setattr(approvals.github, "gh", gh)
    code, lines = lands["land"]()
    assert (code, lands["merged"]()) == (1, ["7"])
    assert any("PR #8: the merge was refused" in line and "not merged" in line for line in lines)
    assert [n for n, body in lands["comments"] if body.startswith("Landed\n")] == [7]


def test_a_base_that_moved_during_the_merges_is_not_gated(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    work, moved = lands["work"], []

    def merged_by_hand(_args: tuple[str, ...]) -> bool:
        if not moved:
            git_in(work, "switch", "-q", "--detach", "origin/main")
            (work / "red.txt").write_text("red\n")
            git_in(work, "add", "red.txt")
            git_in(work, "commit", "-qm", "merged by hand")
            moved.append(git_in(work, "push", "-q", "origin", "HEAD:main"))
        return False

    refusing(monkeypatch, merged_by_hand)
    code, lines = lands["land"]("7")
    assert (code, lands["merged"](), lands["runs"]()) == (0, ["7"], 0), lines
    assert [s for s in hub.get(lands["main"](), []) if s["context"] == "gate"] == []


def test_a_refused_batch_lands_on_the_next_land_and_neither_runs_a_gate(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    lands["open"](8, {"8.txt": "8\n"})
    refused: list[str] = []
    refusing(monkeypatch, lambda args: not refused and not refused.append(args[2]))
    assert lands["land"]()[0] == 1
    # the refused head keeps only the `land` statuses (the success before its merge call, the error after the
    # refusal): no gate result was published
    assert (
        lands["runs"](),
        lands["merged"](),
        [s["context"] for ss in hub.values() for s in ss],
    ) == (0, [], ["land", "land"])
    assert lands["land"]()[0] == 0
    assert (lands["runs"](), lands["merged"]()) == (0, ["7", "8"])


def test_land_on_a_merged_pr_says_so_and_on_a_closed_one_refuses(lands: dict[str, Any]) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    lands["pulls"][7]["state"] = "MERGED"
    assert lands["land"]("7") == (0, ["PR #7 is merged"])
    lands["pulls"][7]["state"] = "CLOSED"
    assert lands["land"]("7") == (1, ["PR #7 is closed: nothing to land"])
    assert (lands["lock"](), lands["runs"]()) == ("", 0)


def test_the_gate_keys_are_ignored_with_one_line_each(capsys: pytest.CaptureFixture[str]) -> None:
    """#1872: a policy still setting a key that drove land's gate parses, says once that it is ignored, and reads as
    one without it."""
    loop = add(
        LOOP,
        "land",
        "gate_on: cloud\ncloud_gate_timeout_seconds: 2400\nhost_gate: false\nbatch_wait_seconds: 5\n",
    )
    approvals.DEPRECATED.clear()
    read = approvals.settings(loop)
    assert read["land"] == {"batch_wait_seconds": 5}
    assert capsys.readouterr().err.splitlines() == [
        f"ignored: .gatekeeper.yml's `land.{key}` does nothing, since land runs no gate (#1872): remove it"
        for key in ("gate_on", "cloud_gate_timeout_seconds", "host_gate")
    ]


@pytest.mark.parametrize(
    ("section", "setting", "gone"),
    [
        ("carry_over_main", "except:\n  - mise.toml\n", "carry_over_main"),
        ("loop", "ci: false\n", "loop.ci"),
        ("loop", "batch_queue: true\n", "loop.batch_queue"),
    ],
    ids=["carry_over_main", "ci", "batch_queue"],
)
def test_a_policy_naming_a_removed_setting_is_refused_naming_it_in_a_strict_read(
    section: str, setting: str, gone: str
) -> None:
    """#654: the settings of the retired landing paths are refused by `check setup`'s strict read of the working
    tree, so a project that still sets one learns it is gone (#3428)."""
    with pytest.raises(approvals.Gone, match=f"\\.gatekeeper\\.yml's `{gone}` is gone \\(#654\\)"):
        approvals.settings(add(LOOP, section, setting), strict=True)


@pytest.mark.parametrize(
    ("section", "setting", "gone"),
    [
        ("carry_over_main", "except:\n  - mise.toml\n", "carry_over_main"),
        ("loop", "ci: false\n", "loop.ci"),
        ("loop", "batch_queue: true\n", "loop.batch_queue"),
    ],
    ids=["carry_over_main", "ci", "batch_queue"],
)
def test_a_policy_naming_a_removed_setting_reads_without_it_saying_so_once(
    section: str,
    setting: str,
    gone: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#3428: the default read, every loop step's of the base, drops a removed key or skips a removed section with one
    `ignored:` line per run, so a PR that deletes it runs under the meaning it lands with."""
    monkeypatch.setattr(approvals, "DEPRECATED", set())
    loop = add(LOOP, section, setting)
    assert approvals.settings(loop) == approvals.settings(LOOP)
    approvals.settings(loop)
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and err[0].startswith(
        f"ignored: .gatekeeper.yml's `{gone}` is gone (#654): "
    ), err


def test_a_policy_with_opt_out_is_refused_naming_required_in_a_strict_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#3183: `loop.opt_out` is renamed `land.require_trail`, inverted, with no deprecation period: `check setup` refuses
    it in the working tree, and the base's copy reads as without it, the default `required: true` (#3428)."""
    with pytest.raises(
        approvals.Gone, match=r"`loop.opt_out` is gone \(#3183\).*`required: false`"
    ):
        approvals.settings(add(LOOP, "loop", "opt_out: true\n"), strict=True)
    monkeypatch.setattr(approvals, "DEPRECATED", set())
    assert approvals.opted_out(add(LOOP, "loop", "opt_out: true\n")) is False
    assert "ignored: .gatekeeper.yml's `loop.opt_out` is gone (#3183)" in capsys.readouterr().err
    assert approvals.opted_out(add(LOOP, "loop", "required: false\n")) is True
    assert approvals.opted_out(add(LOOP, "loop", "required: true\n")) is False
    assert approvals.opted_out(LOOP) is False  # the default holds a PR with no loop trail


def test_a_diff_setting_that_hides_paths_does_not_let_an_edited_merge_carry(
    carrying: Callable[..., dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`diff.relative` and `diff.ignoreSubmodules` hide part of a plain diff: the remerge proof (catch_up) reads the
    whole one, so a merge that added a root file still needs its own verdict from a subdirectory."""
    case = carrying({"other.txt": "main moved\n"}, extra={"extra.txt": "in neither parent\n"})
    root = Path.cwd()
    sh("git", "config", "diff.relative", "true", cwd=root)
    sh("git", "config", "diff.ignoreSubmodules", "all", cwd=root)
    (root / "sub").mkdir()
    monkeypatch.chdir(root / "sub")
    assert merge(carried_pull(case), [approved(1, "area:web")], LOOP) == [
        (
            f"PR #7: the newest verifier review is on {case['head']}, not on the head {case['merge']}:"
            " every commit after a verdict needs a verdict of its own"
        )
    ]


REFUSED_CASE = (
    "PR #7: the newest verifier review is on {head}, not on the head {merge}:"
    " every commit after a verdict needs a verdict of its own"
)


def test_a_text_conversion_driver_does_not_let_an_edited_merge_carry(
    carrying: Callable[..., dict[str, str]],
) -> None:
    """A `textconv` driver that makes two versions of a file read alike must not hide an edit made in the merge."""
    case = carrying({"other.txt": "main moved\n"}, resolve={"mise.toml": "[tools]\nedited = 1\n"})
    root = Path.cwd()
    (root / ".gitattributes").write_text("mise.toml diff=normalized\n")
    sh("git", "config", "diff.normalized.textconv", "true", cwd=root)
    assert merge(carried_pull(case), [approved(1, "area:web")], LOOP) == [
        REFUSED_CASE.format(**case)
    ]


def test_a_gitlink_added_in_the_merge_is_not_hidden_by_ignore_submodules(
    carrying: Callable[..., dict[str, str]],
) -> None:
    """`diff.ignoreSubmodules=all` hides a gitlink a merge adds: the remerge proof reads it anyway."""
    case = carrying({"other.txt": "main moved\n"}, gitlink="a" * 40)
    sh("git", "config", "diff.ignoreSubmodules", "all", cwd=Path.cwd())
    assert merge(carried_pull(case), [approved(1, "area:web")], LOOP) == [
        REFUSED_CASE.format(**case)
    ]


def test_a_pr_commit_between_two_clean_merges_carries_nothing(
    carrying: Callable[..., dict[str, str]],
) -> None:
    """A clean merge on top hides no PR commit under it: the first-parent walk meets that commit first. Every merge's
    base side descends from the one before, so only the intervening commit can refuse the walk."""
    first = carrying({"other.txt": "main moved\n"})
    second = carrying(
        {"more.txt": "main moved again\n"},
        onto=first["merge"],
        main=first["base"],
        then={"app.py": APP.replace("line 2\n", "line 2!\n")},
    )
    third = carrying(
        {"third.txt": "main moved a third time\n"}, onto=second["merge"], main=second["base"]
    )
    pr = carried_pull(first)
    pr.update(headRefOid=third["merge"], baseRefOid=third["base"])
    assert merge(pr, [approved(1, "area:web")], LOOP)[0].startswith(
        "PR #7: the newest verifier review is on"
    )


def test_a_policy_with_a_removed_setting_keeps_its_run_budget(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#3428: the run's budget reads past a removed setting, as every policy read does, so the policy's own
    `timeouts.run` holds rather than the unreadable-policy default."""
    monkeypatch.setattr(approvals, "DEPRECATED", set())
    loop = add(add(LOOP, "loop", "ci: false\n"), "timeouts", "test: 60s\nrun: 90m\n")
    monkeypatch.setattr(approvals, "project", lambda: (None, loop))
    assert approvals.run_budget() == 5400
    err = capsys.readouterr().err
    assert "ignored: .gatekeeper.yml's `loop.ci` is gone (#654)" in err
    assert "can't be read" not in err


def test_the_engineering_loop_skill_names_no_retired_landing_path() -> None:
    """#654: the loop's skill folder, its docs and its scripts, says nothing of the queue, the carried-verdict section
    or the batch key."""
    folder = SCRIPTS.parents[3] / "loop" / "skills" / "engineering-loop"
    hits = [
        f"{path.relative_to(folder)}: {word}"
        for path in sorted(folder.rglob("*"))
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix in {".md", ".py", ".yml"}
        for word in ("check queue", "batch_queue", "carry_over_main")
        if word in path.read_text()
    ]
    assert hits == []


def test_the_queue_verbs_are_gone() -> None:
    with pytest.raises(SystemExit):
        approvals.main(["check", "queue", "7", "--head", HEAD])
    with pytest.raises(SystemExit):
        approvals.main(
            ["batch", "7", "--merge", HEAD, "--batch", HEAD, "--exit", "0", "--log", "x"]
        )


@pytest.fixture
def signing(landing: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    """`landing` in a real checkout whose `origin` names the PR's repo and reaches a local bare repo: `main` and the
    PR's branch `feature` (also `refs/pull/7/head`) one commit ahead, an SSH signing key, and an allowed signers file
    `signers` holding it. The PR's head and verdict are the real commit; .gatekeeper.yml has the `land` table."""
    remote = tmp_path.parent / f"{tmp_path.name}-remote.git"
    sh("git", "init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    git = lambda *args: sh("git", "-c", "commit.gpgsign=false", *args, cwd=tmp_path)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "Lander")
    git("config", "user.email", "lander@example.com")
    git("remote", "add", "origin", REPO)
    git("config", f"url.{remote.as_uri()}.insteadOf", REPO)
    loop = tmp_path / ".gatekeeper.yml"
    loop.write_text(add(loop.read_text(), "land", SIGNED_LAND))
    git("add", ".gatekeeper.yml")
    git("commit", "-qm", "base")
    git("push", "-q", "origin", "main")
    git("switch", "-qc", "feature")
    (tmp_path / "app.py").write_text("print('feature')\n")
    git("add", "app.py")
    git("commit", "-qm", "feature")
    git("push", "-q", "origin", "feature", "HEAD:refs/pull/7/head")
    git("switch", "-q", "main")
    key = tmp_path.parent / f"{tmp_path.name}-key"
    sh("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "lander", "-f", str(key), cwd=tmp_path)
    git("config", "gpg.format", "ssh")
    git("config", "user.signingkey", str(key))
    (tmp_path / "signers").write_text(f"lander@example.com {key.with_suffix('.pub').read_text()}")
    head = git("rev-parse", "feature")
    landing["pull"].update(
        headRefOid=head, reviews={"nodes": [verdict_on(head, "0 blocker, 0 major, 0 minor")]}
    )
    return {"git": git, "remote": remote, "base": git("rev-parse", "main"), "head": head}


def signed_land(
    landing: dict[str, Any], capsys: pytest.CaptureFixture[str], onto: tuple[str, str] | None = None
) -> tuple[int, list[str], list[tuple[str, ...]]]:
    """land's signed merge of the PR, as it runs it: refused by unsignable() before anything moves, else
    signed_squash(); (exit, lines, gh pr calls)."""
    try:
        signed = approvals.signed(approvals.project()[1])
        assert signed
        if why := approvals.unsignable(landing["pull"], *signed):
            raise approvals.Refused(why)
        commit = approvals.signed_squash(landing["pull"], signed[1], onto)
        print(f"PR #7 landed in main as {commit}, signed by a key in {signed[1]}")
        code = 0
    except approvals.Refused as exc:
        print(exc)
        code = 1
    return code, capsys.readouterr().out.splitlines(), landing["calls"]


def remote_ref(signing: dict[str, Any], ref: str) -> str:
    return sh("git", "rev-parse", ref, cwd=signing["remote"])


def test_a_hosts_global_git_config_cannot_take_over_a_tests_signing(
    signing: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host whose global config signs with a failing program still signs with the key `signing` made (#400)."""
    home = tmp_path.parent / f"{tmp_path.name}-home"
    home.mkdir()
    (home / ".gitconfig").write_text('[gpg "ssh"]\n\tprogram = false\n[commit]\n\tgpgsign = true\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    signing["git"]("commit", "-q", "-S", "--allow-empty", "-m", "signed")
    verified = subprocess.run(
        ["git", "-c", "gpg.ssh.allowedSignersFile=signers", "verify-commit", "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert 'Good "git" signature for lander@example.com' in verified.stderr


def test_land_with_the_line_squashes_signs_and_pushes_the_pr_branch_then_main(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, calls = signed_land(landing, capsys)
    commit = remote_ref(signing, "main")
    assert (code, out, calls) == (
        0,
        [f"PR #7 landed in main as {commit}, signed by a key in signers"],
        [],  # never `gh pr merge`: GitHub's squash would carry GitHub's signature
    )
    git = signing["git"]
    assert (
        remote_ref(signing, "feature") == commit
    )  # GitHub marks the PR merged: its head is in main
    assert git("rev-parse", f"{commit}^") == signing["base"]  # one commit on main's old tip
    assert git("rev-parse", f"{commit}^{{tree}}") == git("rev-parse", f"{signing['head']}^{{tree}}")
    assert git("log", "-1", "--format=%s", commit) == "Feature (#7)"
    git("-c", "gpg.ssh.allowedSignersFile=signers", "verify-commit", commit)


def refused_untouched(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> list[str]:
    code, out, calls = signed_land(landing, capsys)
    assert (code, calls) == (1, [])
    assert remote_ref(signing, "feature") == signing["head"]
    return out


def test_land_with_the_line_refuses_a_checkout_that_signs_nothing(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    signing["git"]("config", "--unset", "user.signingkey")
    assert refused_untouched(landing, signing, capsys) == [
        "this checkout signs no commits with an SSH key: set `gpg.format ssh` and `user.signingkey`"
    ]
    assert remote_ref(signing, "main") == signing["base"]


def test_land_with_the_line_refuses_a_signature_the_allowed_signers_lack(
    landing: dict[str, Any],
    signing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    other = tmp_path.parent / f"{tmp_path.name}-other"
    sh("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other), cwd=tmp_path)
    (tmp_path / "signers").write_text(f"lander@example.com {other.with_suffix('.pub').read_text()}")
    [line] = refused_untouched(landing, signing, capsys)
    assert line.startswith("PR #7: the squash is not signed by a key in signers: ")
    assert remote_ref(signing, "main") == signing["base"]


def test_land_with_the_line_refuses_a_pr_from_another_repository(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    landing["pull"]["isCrossRepository"] = True
    assert refused_untouched(landing, signing, capsys) == [
        (
            "PR #7 comes from another repository: its branch isn't ours to push, push it to"
            " kzarzycki/scratch-gate-revert first"
        )
    ]


def test_land_with_the_line_refuses_a_pr_missing_the_base_head(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    git = signing["git"]
    git("commit", "-q", "--allow-empty", "-m", "landed meanwhile")
    git("push", "-q", "origin", "main")
    tip = git("rev-parse", "main")
    assert refused_untouched(landing, signing, capsys) == [
        (
            f"PR #7 does not contain main's head {tip}: merge origin/main in, rerun the gates, get a verdict on the"
            " merge, then land again"
        )
    ]
    assert remote_ref(signing, "main") == tip


def test_land_with_the_line_moves_neither_branch_when_the_base_moves_during_the_push(
    landing: dict[str, Any],
    signing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another PR lands between the squash and its push: the base keeps that commit, and the PR's branch its head."""
    git, real = signing["git"], approvals.git
    moved = []

    def landing_meanwhile(*args: str) -> str:
        if args[0] == "push" and not moved:
            tree = git("rev-parse", f"{signing['base']}^{{tree}}")
            moved.append(git("commit-tree", "-p", signing["base"], "-m", "another landing", tree))
            git("push", "-q", "origin", f"{moved[0]}:refs/heads/main")
        return real(*args)

    monkeypatch.setattr(approvals, "git", landing_meanwhile)
    [line] = refused_untouched(landing, signing, capsys)
    assert line.startswith(
        f"PR #7: main refused the squash, so feature is back at {signing['head']}: "
    )
    assert remote_ref(signing, "main") == moved[0]


def test_land_with_the_line_refuses_another_base_and_a_line_it_cannot_read(
    landing: dict[str, Any],
    signing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    landing["pull"]["baseRefName"] = "release"
    assert refused_untouched(landing, signing, capsys) == [
        "PR #7 targets release, but the policy lands signed squashes only to main"
    ]
    loop = tmp_path / ".gatekeeper.yml"
    loop.write_text(loop.read_text().replace("  allowed_signers: signers\n", ""))
    signing["git"]("commit", "-qam", "no signers")  # the policy is main's (#1047)
    signing["git"]("push", "-q", "origin", "main")
    assert refused_untouched(landing, signing, capsys) == [
        ".gatekeeper.yml's `land` lacks `allowed_signers`"
    ]


def test_a_batch_squash_lands_the_gated_tree_on_the_commit_before_it(
    landing: dict[str, Any], signing: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """In land's batch the squash holds the tree gated with the PR, on the base's tip the batch merged onto; a base
    that moved since is refused, since the squash would drop what landed meanwhile."""
    git = signing["git"]
    tree = git("rev-parse", f"{signing['head']}^{{tree}}")
    assert signed_land(landing, capsys, ("c" * 40, tree))[:2] == (
        1,
        [
            f"PR #7: main moved to {signing['base']} since the batch was merged onto {'c' * 40}: land again"
        ],
    )
    code, _, _ = signed_land(landing, capsys, (signing["base"], tree))
    commit = remote_ref(signing, "main")
    assert (code, git("rev-parse", f"{commit}^"), git("rev-parse", f"{commit}^{{tree}}")) == (
        0,
        signing["base"],
        tree,
    )
