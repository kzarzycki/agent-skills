"""`batch-run`: one combined run proves several waiting PRs that land together (#5658), against a bare origin and a
stubbed GitHub."""

import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (  # noqa: F401
    GITHUB_RULE,
    add,
    approvals,
    landed_note,
    lands,
    put_policy,
    verdict_on,
)
from approvals_repos import git_in
from test_approvals import real_refs

# a step or the selector: logs `<name> <tests>`, the tests being one per file the run's commit changes since the base
# (the selector) or `all` (a step), and fails on a tree holding `red.txt`
STEP = """import os, pathlib, subprocess, sys
name, log = sys.argv[1], pathlib.Path(sys.argv[2])
tests = "all"
if name == "affected":
    diff = ["git", "diff", "--name-only", os.environ["GATE_BASE"], "HEAD"]
    tests = " ".join(subprocess.check_output(diff, text=True).split())
with log.open("a") as out:
    out.write(f"{name} {tests}\\n")
sys.exit(1 if pathlib.Path("red.txt").exists() else 0)
"""


def policy(mode: str, script: Path, log: Path) -> str:
    run = f"{sys.executable} {script}"
    if mode == "affected":
        return f"changed: {run} affected {log}\n"
    return (
        "steps:\n"
        f"- {{name: unit, command: '{run} unit {log}', where: any}}\n"
        f"- {{name: app, command: '{run} app {log}', where: host}}\n"
    )


@pytest.fixture(params=["affected", "steps"])
def batch(
    request: pytest.FixtureRequest,
    lands: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> dict[str, Any]:
    """`lands` with the policy committed on origin's main, as a combined run's worktree reads it, its checks being a
    `checks.changed` selector or an `any` and a `host` step. Pass records are real refs on origin."""
    real_refs(monkeypatch)
    monkeypatch.setattr(
        approvals,
        "open_heads",
        lambda: [pr["headRefOid"] for pr in lands["pulls"].values() if pr["state"] == "OPEN"],
    )
    script, log = tmp_path / "step.py", tmp_path / "steps.log"
    script.write_text(STEP)
    work = lands["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    put_policy(work, add(GITHUB_RULE, "checks", policy(request.param, script, log)))
    git_in(work, "add", ".gatekeeper.yml")
    git_in(work, "commit", "-qm", "policy")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    git_in(work, "fetch", "-q", "origin")
    monkeypatch.delenv(approvals.WORKING_TREE_POLICY)
    monkeypatch.delenv(approvals.CLOUD, raising=False)

    def command(*argv: str) -> tuple[int, str]:
        code = approvals.main(list(argv))
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    def ran() -> list[str]:
        """What ran since the last call."""
        lines = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return lines

    def open_prs(*numbers: int, files: dict[int, dict[str, str]] | None = None) -> list[str]:
        return [
            lands["open"](number, (files or {}).get(number, {f"{number}.txt": f"{number}\n"}))
            for number in numbers
        ]

    def records() -> list[str]:
        return git_in(
            lands["origin"],
            "for-each-ref",
            "--format=%(refname)",
            "refs/loop/gate",
            "refs/loop/batch",
        ).split()

    return lands | {
        "mode": request.param,
        "command": command,
        "ran": ran,
        "open_prs": open_prs,
        "records": records,
    }


def expected(batch: dict[str, Any], *numbers: int) -> list[str]:
    if batch["mode"] == "steps":
        return ["unit all", "app all"]
    return ["affected " + " ".join(f"{number}.txt" for number in numbers)]


def test_batch_run_of_five_prs_runs_what_one_pr_holding_the_five_changes_runs(
    batch: dict[str, Any],
) -> None:
    numbers = (1, 2, 3, 4, 5)
    batch["open_prs"](*numbers)
    code, out = batch["command"]("batch-run", "1", "2", "3", "4", "5")
    assert code == 0, out
    five = batch["ran"]()
    # one PR holding the same five changes is the same tree, so forget the records to see what it runs by itself
    for ref in batch["records"]():
        git_in(batch["origin"], "update-ref", "-d", ref)
    shutil.rmtree(batch["work"] / ".git" / "approvals" / "local-ci")
    batch["open"](9, {f"{number}.txt": f"{number}\n" for number in numbers})
    code, out = batch["command"]("batch-run", "9")
    assert code == 0, out
    assert batch["ran"]() == five == expected(batch, *numbers)


def test_batch_run_lands_two_prs_with_no_record_of_their_own_each_with_its_merge(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8)
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, []), out
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 0, out
    batch["ran"]()
    (batch["origin"] / "hooks" / "pre-receive").unlink()  # GitHub lets land delete the names
    before = batch["main"]()
    code, out = batch["command"]("land", "7", "8")
    assert code == 0, out
    assert batch["merged"]() == ["7", "8"]
    assert git_in(batch["origin"], "rev-list", "--count", f"{before}..main").strip() == "2"
    # nothing runs again at land, and the member names go with the landed heads
    assert batch["ran"]() == []
    assert [ref for ref in batch["records"]() if ref.startswith("refs/loop/batch/")] == []


def test_batch_run_record_is_refused_without_every_member_naming_the_missing_one(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    for named, missing in (("7", "#8"), ("8", "#7")):
        code, out = batch["command"]("land", named)
        assert (code, batch["merged"]()) == (1, []), out
        assert f"missing {missing}" in out


def test_batch_run_record_is_refused_once_a_member_head_moves(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", batch["pulls"][8]["headRefOid"])
    (work / "8.txt").write_text("again\n")
    git_in(work, "commit", "-qam", "PR 8, again")
    head = git_in(work, "rev-parse", "HEAD").strip()
    git_in(work, "push", "-q", "origin", f"{head}:refs/heads/pr8", f"{head}:refs/pull/8/head")
    batch["pulls"][8].update(headRefOid=head, reviews={"nodes": [verdict_on(head)]})
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, []), out
    assert f"no pass record on its head {head[:12]}" in out
    assert "#8 (its head moved from" in out


def test_batch_run_member_already_on_the_base_is_not_missing(batch: dict[str, Any]) -> None:
    """A squash leaves no ancestry, so the merged PR at the recorded head is what counts."""
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    batch["pulls"][7]["state"] = "OPEN"
    head = batch["pulls"][7]["headRefOid"]
    origin = batch["origin"]
    tip = batch["main"]()
    tree = git_in(origin, "merge-tree", "--write-tree", tip, head).split()[0]
    squash = git_in(
        origin,
        *("-c", "user.name=g", "-c", "user.email=g@example.com"),
        *("commit-tree", tree, "-p", tip, "-m", "PR 7 (#7)"),
    ).strip()
    git_in(origin, "update-ref", "refs/heads/main", squash, tip)
    batch["pulls"][7]["state"] = "MERGED"
    code, out = batch["command"]("land", "8")
    assert (code, batch["merged"]()) == (0, ["8"]), out


def test_batch_run_leaves_out_a_conflicting_pr_by_name_and_records_the_rest(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8, 9, files={8: {"7.txt": "other\n"}})
    # named highest first: still merged in number order, `land`'s, so #8 is the one left out
    code, out = batch["command"]("batch-run", "9", "8", "7", "7")
    assert code == 1, out
    assert "PR #8 conflicts with main" in out and "7.txt" in out
    assert batch["ran"]() == expected(batch, 7, 9)
    code, out = batch["command"]("land", "7", "9")
    assert (code, batch["merged"]()) == (0, ["7", "9"]), out


def test_batch_run_red_writes_no_record_for_the_combination_and_halves_isolate_the_bad_pr(
    batch: dict[str, Any],
) -> None:
    heads = batch["open_prs"](1, 2, 3, 4, files={3: {"red.txt": "red\n"}})
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    code, out = batch["command"]("batch-run", "1", "2", "3", "4")
    assert code == 1, out
    assert "PR #3 is red" in out
    assert "recorded #1, #2" in out and "recorded #4" in out
    named = [ref for ref in batch["records"]() if ref.startswith("refs/loop/batch/")]
    assert sorted(ref.rsplit("/", 1)[1].split("-")[0] for ref in named) == sorted(
        [heads[0], heads[1], heads[3]]
    )
    # every record pushed is of a green combination: none of a tree holding the red file
    for ref in batch["records"]():
        assert "red.txt" not in git_in(batch["origin"], "ls-tree", "--name-only", ref).split()
    code, out = batch["command"]("land", "1", "2", "3", "4")
    assert (code, batch["merged"]()) == (1, ["1", "2", "4"]), out


def test_batch_run_red_alone_writes_nothing(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, files={7: {"red.txt": "red\n"}})
    code, out = batch["command"]("batch-run", "7")
    assert (code, batch["records"]()) == (1, []), out


def test_batch_run_leaves_the_checkout_as_it_was(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, 8)
    work = batch["work"]
    before = (git_in(work, "rev-parse", "HEAD"), git_in(work, "status", "--porcelain"))
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    assert (git_in(work, "rev-parse", "HEAD"), git_in(work, "status", "--porcelain")) == before
    assert "approvals/landing" not in git_in(work, "worktree", "list")


def push_to_base(batch: dict[str, Any], name: str, text: str) -> None:
    work = batch["work"]
    git_in(work, "fetch", "-q", "origin")
    git_in(work, "switch", "-q", "--detach", "origin/main")
    (work / name).write_text(text)
    git_in(work, "add", name)
    git_in(work, "commit", "-qm", f"base: {name}")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")


def test_batch_run_record_holds_after_an_unrelated_base_move(batch: dict[str, Any]) -> None:
    """The moved-base rule a head's own record has: the record stays."""
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    push_to_base(batch, "other.txt", "other\n")
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out


def test_batch_run_member_conflicting_at_land_strands_the_others(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    push_to_base(batch, "8.txt", "the base's\n")
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, []), out
    assert "PR #8 conflicts with main" in out and "missing #8" in out


def test_batch_run_member_refused_by_pre_land_strands_the_others(
    batch: dict[str, Any], tmp_path: Path
) -> None:
    check = tmp_path / "pre.py"
    check.write_text(
        "import os, subprocess, sys\n"
        "files = subprocess.check_output(['git', 'diff', '--name-only', os.environ['LAND_BASE'],"
        " os.environ['LAND_HEAD']], text=True)\n"
        "sys.exit('8.txt' in files.split())\n"
    )
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    policy_file = work / ".gatekeeper.yml"
    policy_file.write_text(
        add(policy_file.read_text(), "land", f"pre_land: {sys.executable} {check}\n")
    )
    git_in(work, "commit", "-qam", "pre_land")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    batch["open_prs"](7, 8, 9)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    assert batch["command"]("batch-run", "9")[0] == 0
    code, out = batch["command"]("land", "7", "8", "9")
    # the PR with its own run still lands, on a tree merged again without the stranded one
    assert (code, batch["merged"]()) == (1, ["9"]), out
    assert "missing #8" in out
    note = landed_note(batch, 9)
    assert (note["Batch"], note["Tree"]) == ("#9", batch["main"]("^{tree}"))


def test_batch_run_again_completes_a_run_that_stopped_before_naming_its_members(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    batch["open_prs"](7, 8)
    name = approvals.publish_members

    def crash(commit: str, members: list[tuple[int, str]]) -> None:
        name(commit, members[:1])
        raise KeyboardInterrupt

    monkeypatch.setattr(approvals, "publish_members", crash)
    with pytest.raises(KeyboardInterrupt):
        batch["command"]("batch-run", "7", "8")
    assert "approvals/landing" not in git_in(batch["work"], "worktree", "list")
    batch["ran"]()
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, []), out
    monkeypatch.setattr(approvals, "publish_members", name)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    assert batch["ran"]() == []
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out


def test_batch_run_names_members_on_branches_where_the_proxy_refuses_other_refs(
    batch: dict[str, Any],
) -> None:
    hook = batch["origin"] / "hooks" / "pre-receive"
    hook.write_text(
        '#!/bin/sh\nwhile read old new ref; do case "$ref" in refs/loop/*) exit 1 ;; esac; done\n'
    )
    batch["open_prs"](7, 8)
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 0, out
    assert len(git_in(batch["origin"], "for-each-ref", "refs/heads/loop-batch").splitlines()) == 2
    hook.unlink()
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out
    assert git_in(batch["origin"], "for-each-ref", "refs/heads/loop-batch") == ""


def test_batch_run_stops_on_a_machine_fault_without_halving(batch: dict[str, Any]) -> None:
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    policy_file = work / ".gatekeeper.yml"
    policy_file.write_text(add(policy_file.read_text(), "checks", "not_ready_exit: 1\n"))
    git_in(work, "commit", "-qam", "machine exit")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    batch["open_prs"](7, 8, files={8: {"red.txt": "red\n"}})
    code, out = batch["command"]("batch-run", "7", "8")
    assert (code, batch["records"]()) == (1, []), out
    assert "machine fault" in out
    assert len(batch["ran"]()) == 1


def test_batch_run_in_a_cloud_session_leaves_a_host_step_and_a_host_finishes(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    if batch["mode"] != "steps":
        pytest.skip("only a step has a place")
    batch["open_prs"](7, 8)
    monkeypatch.setenv(approvals.CLOUD, "true")
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 1 and "incomplete" in out, out
    assert batch["ran"]() == ["unit all"]
    monkeypatch.delenv(approvals.CLOUD)
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, []), out
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 0, out
    assert batch["ran"]() == ["app all"]
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out


def test_batch_run_members_are_read_only_off_clean_merges_onto_the_base(
    batch: dict[str, Any],
) -> None:
    """A commit naming a member it does not hold as git merges it counts for nothing."""
    first, second = batch["open_prs"](7, 8)
    work = batch["work"]
    git_in(work, "fetch", "-q", "origin")
    tip = batch["main"]()
    good, held, _ = approvals.combine([(7, first), (8, second)], tip)
    # the tip's dates, so the same heads make the same commit on any host at any time
    dated = git_in(work, "log", "-1", "--format=%aI %cI", tip)
    assert git_in(work, "log", "-1", "--format=%aI %cI", good) == dated
    assert approvals.combination(good, "main") == (tip, [(7, first), (8, second)]) and held
    forged = git_in(
        work,
        *("commit-tree", f"{tip}^{{tree}}", "-p", tip, "-p", first),
        *("-m", "Combined run: merge PR #7"),
    ).strip()
    unnamed = git_in(
        work, "commit-tree", f"{first}^{{tree}}", "-p", tip, "-p", first, "-m", "merge"
    ).strip()
    assert [approvals.combination(commit, "main") for commit in (forged, unnamed, tip)] == [
        None,
        None,
        None,
    ]


def test_batch_run_record_counts_for_no_land_of_one_pr_alone(batch: dict[str, Any]) -> None:
    """`auto-land` reads a head with no batch, so a combined run never counts there."""
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    assert not approvals.head_recorded(batch["pulls"][7])


def test_batch_run_member_ref_of_a_head_the_commit_does_not_hold_counts_for_nothing(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8, 9)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    named = next(ref for ref in batch["records"]() if ref.startswith("refs/loop/batch/"))
    head = batch["pulls"][9]["headRefOid"]
    git_in(batch["origin"], "update-ref", f"refs/loop/batch/{head}-{named[-12:]}", named)
    assert approvals.combinations(head, "main") == []


def test_batch_run_judges_a_pr_that_joins_during_the_wait(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7")[0] == 0
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    policy_file = work / ".gatekeeper.yml"
    policy_file.write_text(add(policy_file.read_text(), "land", "batch_wait_seconds: 1\n"))
    git_in(work, "commit", "-qam", "wait")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    joining = batch["pulls"][8]
    joining["state"] = "CLOSED"  # not a candidate until the wait

    def wait(_seconds: int, _pulls: Any, _issues: Any, candidates: list[Any], *_rest: Any) -> str:
        joining["state"] = "OPEN"
        candidates.append(joining)
        return ""

    monkeypatch.setattr(approvals, "batch_wait", wait)
    _, out = batch["command"]("land")
    assert batch["merged"]() == ["7"], out
    assert "PR #8: not landed: no pass record" in out


def test_batch_run_installs_the_pinned_packs_and_takes_the_base_origin_has(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    batch["open_prs"](7)
    installed: list[Path] = []
    monkeypatch.setattr(approvals, "ensure_batch_packs", installed.append)
    origin = batch["origin"]
    tip = batch["main"]()
    moved = git_in(
        origin,
        *("-c", "user.name=g", "-c", "user.email=g@example.com"),
        *("commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", "moved elsewhere"),
    ).strip()
    git_in(origin, "update-ref", "refs/heads/main", moved, tip)
    code, out = batch["command"]("batch-run", "7")
    assert code == 0, out
    assert f"on main {moved[:12]}" in out and len(installed) == 1


def test_batch_run_refuses_a_closed_pr_and_two_bases(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, 8)
    batch["pulls"][8]["baseRefName"] = "release"
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 1 and "one base at a time" in out, out
    batch["pulls"][8]["state"] = "CLOSED"
    code, out = batch["command"]("batch-run", "8")
    assert code == 1 and "is closed" in out, out
    assert batch["records"]() == []


def test_batch_run_record_is_refused_though_the_moved_member_has_a_new_record_of_its_own(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", batch["pulls"][8]["headRefOid"])
    (work / "8.txt").write_text("again\n")
    git_in(work, "commit", "-qam", "PR 8, again")
    head = git_in(work, "rev-parse", "HEAD").strip()
    git_in(work, "push", "-q", "origin", f"{head}:refs/heads/pr8", f"{head}:refs/pull/8/head")
    batch["pulls"][8].update(headRefOid=head, reviews={"nodes": [verdict_on(head)]})
    assert batch["command"]("batch-run", "8")[0] == 0
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (1, ["8"]), out
    assert "#8 (its head moved from" in out


def test_batch_run_member_whose_head_reached_the_base_another_way_is_not_missing(
    batch: dict[str, Any],
) -> None:
    """As a stacked PR leaves it: the base holds the commit, and its own PR was closed, not merged. The base's merge
    base with the combined commit moved too, so the record is still read as keyed by the tip it was run against."""
    first, _ = batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    origin, tip = batch["origin"], batch["main"]()
    tree = git_in(origin, "merge-tree", "--write-tree", tip, first).split()[0]
    merge = git_in(
        origin,
        *("-c", "user.name=g", "-c", "user.email=g@example.com"),
        *("commit-tree", tree, "-p", tip, "-p", first, "-m", "Merge the stack"),
    ).strip()
    git_in(origin, "update-ref", "refs/heads/main", merge, tip)
    batch["pulls"][7]["state"] = "CLOSED"
    code, out = batch["command"]("land", "8")
    assert (code, batch["merged"]()) == (0, ["8"]), out


def test_batch_run_stranded_pr_is_left_out_before_it_can_block_another(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8, 9, files={9: {"7.txt": "nine's\n"}})
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    assert batch["command"]("batch-run", "9")[0] == 0
    code, out = batch["command"]("land", "7", "9")
    assert (code, batch["merged"]()) == (1, ["9"]), out
    assert "conflicts" not in out


def test_batch_run_member_merged_into_another_branch_is_still_missing(
    batch: dict[str, Any],
) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    batch["pulls"][7].update(state="MERGED", baseRefName="release")
    code, out = batch["command"]("land", "8")
    assert (code, batch["merged"]()) == (1, []), out
    assert "missing #7" in out


# a `--depth 1` clone holding the base alone, or one that holds every member head too, each cut at its tip
@pytest.mark.parametrize("branches", ["--single-branch", "--no-single-branch"])
def test_batch_run_in_a_shallow_clone_deepens_to_a_member_forked_far_behind_the_base(
    batch: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, branches: str
) -> None:
    """`HEAD` reaching the base says nothing about a member head forked before the clone's depth (#5665)."""
    batch["open_prs"](7)
    origin, tip = batch["origin"], batch["main"]()
    for number in range(60):
        tip = git_in(
            origin,
            *("-c", "user.name=g", "-c", "user.email=g@example.com"),
            *("commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", f"base {number}"),
        ).strip()
    git_in(origin, "update-ref", "refs/heads/main", tip)
    git_in(batch["work"], "fetch", "-q", "origin")
    batch["open_prs"](8)
    clone = tmp_path / "shallow"
    git_in(tmp_path, "clone", "-q", "--depth=1", branches, f"file://{origin}", str(clone))
    monkeypatch.chdir(clone)
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 0, out
    assert "--deepen" in out and "unrelated histories" not in out
    assert "recorded #7, #8" in out
    assert batch["ran"]() == expected(batch, 7, 8)
    monkeypatch.chdir(batch["work"])
    code, out = batch["command"]("land", "7", "8")
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out


def test_batch_run_in_a_full_clone_deepens_nothing(batch: dict[str, Any]) -> None:
    batch["open_prs"](7, 8)
    code, out = batch["command"]("batch-run", "7", "8")
    assert code == 0, out
    assert "shallow clone" not in out


def test_batch_run_deepens_until_the_member_heads_meet_each_other(
    batch: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each head can reach the base's tip, through one parent of a merge, while the two still share nothing here."""
    origin = batch["origin"]

    def commit(name: str, *parents: str) -> str:
        said = [arg for parent in parents for arg in ("-p", parent)]
        return git_in(
            origin,
            *("-c", "user.name=g", "-c", "user.email=g@example.com"),
            *("commit-tree", f"{batch['main']()}^{{tree}}", *said, "-m", name),
        ).strip()

    root = commit("root", batch["main"]())
    sides = [commit(side, root) for side in ("left", "right")]
    heads = [commit(f"head {number}", side) for number, side in enumerate(sides)]
    git_in(origin, "update-ref", "refs/heads/main", commit("merge", *sides))
    for number, head in enumerate(heads, 1):
        git_in(origin, "update-ref", f"refs/heads/pr{number}", head)
        git_in(origin, "update-ref", f"refs/pull/{number}/head", head)
    clone = tmp_path / "shallow"
    git_in(
        tmp_path, "clone", "-q", "--depth=2", "--no-single-branch", f"file://{origin}", str(clone)
    )
    monkeypatch.chdir(clone)
    assert not approvals.related(*heads)
    approvals.deepened_for_batch("main", batch["main"](), list(enumerate(heads, 1)))
    assert approvals.related(*heads)
