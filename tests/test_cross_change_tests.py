"""tools/cross_change_tests.py: what a Mergify batch runs (R6): the unkeyed checks, the tests a PR's diff and the rest
of the merge both reach, the own tests of a PR with no record (the floor), and a refusal when that is nothing on a
merge a PR of which has no record."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from approvals_harness import approvals, git_in
from test_approvals_select import (  # noqa: F401  (the fixture, by name)
    SELECT,
    base_of_work,
    head_of,
    worker,
)

from tools import affected_tests as a
from tools import cross_change_tests as c

# the tests each file reaches: only `x2.py` and `y2.py` reach one test both
REACH = {
    "x.py": {"t_x"},
    "y.py": {"t_y"},
    "z.py": {"t_z"},
    "x2.py": {"t_x", "t_both"},
    "y2.py": {"t_y", "t_both"},
}


def git(*args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def commit(name: str) -> None:
    Path(name).write_text("1\n")
    git("add", ".")
    git("commit", "-qm", name)


def draft(*prs: tuple[int, str]) -> tuple[str, dict[int, str]]:
    """main with one file, then Mergify's draft on it: one `Merge of PR <n>` commit per PR (its file), as the batch
    drafts of this repo are built. Returns the base tip and each PR's head."""
    if not Path(".git").exists():  # else the repo `project` made, on its seed
        git("init", "-q", "-b", "main")
        commit("seed.py")
    tip = git("rev-parse", "HEAD")
    heads = {}
    for number, name in prs:
        git("checkout", "-q", "-b", f"pr-{number}", tip)
        commit(name)
        heads[number] = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "-m", f"Merge of PR {number}", f"pr-{number}")
    return tip, heads


def fake_targets(files, base=None):
    return sorted(set().union(*(REACH.get(f, set()) for f in files or ())))


@pytest.fixture
def mapped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(a, "load_map", lambda: ("a" * 40, object()))
    monkeypatch.setattr(a, "targets", fake_targets)


def records(*held: str):
    return lambda head, point: (
        head in held,
        "recorded: …" if head in held else "no record of the gate",
    )


def test_every_pr_recorded_and_no_test_reached_twice_selects_only_the_unkeyed_checks(
    mapped, capsys
) -> None:
    tip, heads = draft((1, "x.py"), (2, "y.py"))
    assert c.select(tip, records(*heads.values()), lambda: ["sh live.sh"]) == (["sh live.sh"], [])
    err = capsys.readouterr().err
    assert "cross-change: PR #1 (head " in err and "record found" in err
    assert "cross-change: map of aaaaaaaaaaaa: 0 tests" in err


def test_a_pr_with_no_record_adds_its_own_affected_tests(mapped, capsys) -> None:
    tip, heads = draft((1, "x.py"), (2, "y.py"))
    assert c.select(tip, records(heads[1]), list) == ([], ["t_y"])
    assert (
        "PR #2: no record, so its own 1 affected tests run too (the floor)"
        in capsys.readouterr().err
    )


def test_a_queue_run_that_runs_nothing_on_a_tree_with_no_records_is_refused_with_its_reason(
    mapped,
) -> None:
    """Neither PR has a record, and no test reaches their files (`a.txt`, `b.txt`), so the floor adds nothing."""
    tip, _ = draft((1, "a.txt"), (2, "b.txt"))
    with pytest.raises(
        c.Refused, match=r"nothing to run, and #1, #2 has no record for its head's tree"
    ):
        c.select(tip, records(), list)


def test_the_refusal_fails_the_command_and_says_why(mapped, monkeypatch, capsys) -> None:
    tip, _ = draft((1, "a.txt"))
    monkeypatch.setattr(c.select, "__defaults__", (records(), list))
    assert c.main([tip]) == 1
    assert "cross-change: refused: nothing to run, and #1 has no record" in capsys.readouterr().err


def test_an_empty_set_passes_when_every_pr_has_a_record(mapped, capsys) -> None:
    tip, heads = draft((1, "x.py"))
    assert c.select(tip, records(*heads.values()), list) == ([], [])
    assert "every PR has a record" in capsys.readouterr().err


def test_a_test_both_prs_reach_runs(mapped) -> None:
    tip, heads = draft((1, "x2.py"), (2, "y2.py"))
    assert c.select(tip, records(*heads.values()), list) == ([], ["t_both"])


def test_the_bases_new_commits_count_as_the_rest(mapped) -> None:
    git("init", "-q", "-b", "main")
    commit("seed.py")
    point = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "pr", point)
    commit("x2.py")
    head = git("rev-parse", "HEAD")
    git("checkout", "-q", "main")
    commit("y2.py")  # main moved since the PR's branch point
    tip = git("rev-parse", "HEAD")
    git("merge", "-q", "--no-ff", "-m", "Merge of PR 7", "pr")
    assert c.select(tip, records(head), list) == ([], ["t_both"])


def test_without_a_map_it_falls_back_to_the_batchs_affected_tests_and_says_why(
    mapped, monkeypatch, capsys
) -> None:
    tip, heads = draft((1, "x.py"), (2, "y.py"))
    monkeypatch.setattr(a, "load_map", lambda: None)
    assert c.select(tip, records(*heads.values()), list) == ([], ["t_x", "t_y"])
    assert (
        "cross-change: fallback to the batch's affected tests: no per-test map at"
        in capsys.readouterr().err
    )


def test_an_empty_map_falls_back_to_the_batchs_affected_tests_and_says_so(
    mapped, monkeypatch, capsys
) -> None:
    """`load_map()` is `(sha, None)` for a map that measures no file: the cache the queue restores may be one (#1400)."""
    tip, heads = draft((1, "x.py"), (2, "y.py"))
    monkeypatch.setattr(a, "load_map", lambda: ("abcdef0123456789", None))
    assert c.select(tip, records(*heads.values()), list) == ([], ["t_x", "t_y"])
    assert "the per-test map of abcdef012345 is empty" in capsys.readouterr().err


def test_commits_that_are_not_merges_fall_back_too(mapped, capsys) -> None:
    git("init", "-q", "-b", "main")
    commit("seed.py")
    tip = git("rev-parse", "HEAD")
    commit("x.py")
    assert c.select(tip, records(), list) == ([], ["t_x"])
    assert "the commits don't split into PRs (" in capsys.readouterr().err


def test_a_fallback_that_selects_nothing_is_refused_too(mapped) -> None:
    git("init", "-q", "-b", "main")
    commit("seed.py")
    tip = git("rev-parse", "HEAD")
    commit("other.py")
    with pytest.raises(c.Refused, match="no PR's record can be read"):
        c.select(tip, records(), list)


def test_a_pr_head_that_reaches_no_test_passes_where_a_queue_batch_is_refused(
    mapped, capsys
) -> None:
    git("init", "-q", "-b", "main")
    commit("seed.py")
    tip = git("rev-parse", "HEAD")
    commit("other.py")
    assert c.select(tip, records(), list, pr_head=True) == ([], [])
    assert "a PR head that reaches no test" in capsys.readouterr().err
    assert c.main(["--pr-head", tip]) == 0
    with pytest.raises(c.Refused, match="no PR's record can be read"):
        c.select(tip, records(), list)  # the queue's run, with no flag, still refuses


@pytest.fixture
def pr_on_origin(mapped, tmp_path):
    """A one-commit PR whose subject ends `(#<n>)` and whose head is `refs/pull/<n>/head` on origin, as GitHub keeps it."""
    origin = tmp_path.parent / f"{tmp_path.name}-origin.git"
    git("init", "-q", "--bare", "-b", "main", str(origin))
    git("init", "-q", "-b", "main")
    commit("seed.py")
    git("remote", "add", "origin", str(origin))
    tip = git("rev-parse", "HEAD")

    def pr(number: int, name: str) -> str:
        git("checkout", "-q", "-b", f"pr{number}", tip)
        Path(name).write_text("1\n")
        git("add", ".")
        git("commit", "-qm", f"change (#{number})")
        git("push", "-q", "origin", f"pr{number}:refs/pull/{number}/head")
        return git("rev-parse", "HEAD")

    return tip, pr


def test_a_recorded_one_commit_pr_head_still_selects_its_tests_when_its_subject_names_it(
    pr_on_origin,
) -> None:
    """`--pr-head` never reads a head as a squash-queue batch, so the PR's own record doesn't empty its selection (#4064)."""
    tip, pr = pr_on_origin
    head = pr(4065, "x.py")
    assert c.select(tip, records(head), list, pr_head=True) == ([], ["t_x"])


def test_an_unrecorded_one_commit_pr_head_reaching_no_test_passes_when_its_subject_names_it(
    pr_on_origin,
) -> None:
    tip, pr = pr_on_origin
    pr(4066, "docs.md")
    assert c.select(tip, records(), list, pr_head=True) == ([], [])


def test_the_flag_never_splits_a_batch_but_the_queue_run_still_refuses_it(mapped) -> None:
    """`--pr-head` runs on one PR's head, so it reads no batch (#4064); the queue's run, without it, splits and refuses."""
    tip, _ = draft((1, "a.txt"), (2, "b.txt"))
    assert c.select(tip, records(), list, pr_head=True) == ([], [])
    with pytest.raises(c.Refused, match="has no record for its head's tree"):
        c.select(tip, records(), list)


def test_the_command_writes_the_unkeyed_checks_and_prints_the_targets(
    mapped, monkeypatch, capsys
) -> None:
    tip, heads = draft((1, "x.py"), (2, "y.py"))
    monkeypatch.setattr(c.select, "__defaults__", (records(heads[1]), lambda: ["sh live.sh"]))
    out = Path("unkeyed")
    assert c.main(["--unkeyed-out", str(out), tip]) == 0
    assert out.read_text() == "sh live.sh\n"
    assert capsys.readouterr().out == "t_y\n"


def push_record(head: str, command: str, env: dict[str, str]) -> None:
    """A pass record of `command` on `head`'s tree pushed to origin the way `local-ci --record` publishes one: the
    branch `loop-gate/<tree>-<key>`, its commit holding the tree, the head as parent, the described line and Env."""
    g = c.gatekeeper()
    tree = git("rev-parse", f"{head}^{{tree}}")
    message = f"{g.described(tree, head, command)}\n\nEnv: {json.dumps(env, sort_keys=True)}"
    record = git("commit-tree", tree, "-p", head, "-m", message)
    git("push", "-q", "origin", f"{record}:{g.RECORD_BRANCH.format(g.record_name(tree, command))}")


def set_checks(**given: object) -> None:
    """Set `checks:` keys of the working tree's .gatekeeper.yml (None drops one), keeping the rest of the file."""
    path = Path(".gatekeeper.yml")
    policy = yaml.safe_load(path.read_text()) if path.exists() else {}
    checks = policy.setdefault("checks", {})
    for key, value in given.items():
        if value is None:
            checks.pop(key, None)
        else:
            checks[key] = value
    path.write_text(yaml.safe_dump(policy, sort_keys=False))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A clone of a bare origin whose main holds a .gatekeeper.yml (`checks.gate: mise run check-land`, `checks.affected:
    mise run check-fast`), as this repo's does; the real gatekeeper reads it."""
    origin = tmp_path / "origin.git"
    git("init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(a, "load_map", lambda: ("a" * 40, object()))
    monkeypatch.setattr(a, "targets", fake_targets)
    git("init", "-q", "-b", "main")
    set_checks(gate="mise run check-land", affected="mise run check-fast")
    git("remote", "add", "origin", str(origin))
    commit("seed.py")
    git("push", "-q", "-u", "origin", "main")
    git("remote", "set-head", "origin", "main")


def test_only_a_record_of_the_affected_tests_command_drops_a_prs_own_tests(project, capsys) -> None:
    """#1 has a record of `checks.affected`'s command against its branch point, #2 only one of the `gate`
    (another command, which proves no test), #3 none: only #1's own tests leave the batch."""
    tip, heads = draft((1, "x.py"), (2, "y.py"), (3, "z.py"))
    for head in heads.values():
        git("push", "-q", "origin", f"{head}:refs/heads/pr-{head[:7]}")
    push_record(heads[1], f"GATE_BASE={tip} mise run check-fast (narrowed)", {"GATE_BASE": tip})
    push_record(heads[2], "mise run check-land", {})
    assert c.select(tip, unkeyed=list) == ([], ["t_y", "t_z"])
    err = capsys.readouterr().err
    assert (
        f"PR #1 (head {heads[1][:12]}): record found: recorded: Tree " in err
        and f"narrowed vs {tip[:12]}" in err
    )
    assert (
        f"PR #2 (head {heads[2][:12]}): record none: no record of `GATE_BASE={tip} mise run check-fast"
        in err
    )


def test_without_an_affected_tests_line_no_pr_has_a_record(project) -> None:
    tip, heads = draft((1, "x.py"))
    set_checks(affected=None)
    commit("loop-line-gone.py")
    git("push", "-q", "origin", "main")
    push_record(heads[1], f"GATE_BASE={tip} mise run check-fast (narrowed)", {"GATE_BASE": tip})
    assert c.recorded(heads[1], tip) == (
        False,
        ".gatekeeper.yml has no `checks.affected`, so no record of a PR's tests exists",
    )


def test_a_gate_steps_record_is_no_record_of_the_affected_tests_command(project) -> None:
    """With two `checks.steps` steps that are not `on_demand`, the narrowed gate never runs (each step narrows by its
    `paths`), so a step's pass on the head proves no run of the `checks.affected` command (#4060)."""
    set_checks(
        gate=None,
        steps=[
            {"name": "fast", "command": "mise run check-fast", "where": "any"},
            {"name": "slow", "command": "mise run check-slow", "where": "any"},
        ],
    )
    commit("steps.py")
    git("push", "-q", "origin", "main")
    tip, heads = draft((1, "x.py"))
    push_record(heads[1], "mise run check-fast", {})
    assert c.recorded(heads[1], tip) == (
        False,
        (
            "the gate's `checks.steps` hold two or more steps without `on_demand`, so the `checks.affected`"
            " command never runs as the gate"
        ),
    )


def test_a_gatekeeper_that_fails_to_answer_is_no_record(monkeypatch) -> None:
    def broken():
        raise RuntimeError("no gatekeeper")

    monkeypatch.setattr(c, "gatekeeper", broken)
    with pytest.raises(RuntimeError):
        c.unkeyed_checks()
    assert c.recorded("h1", "p1") == (False, "the record could not be read: no gatekeeper")

    def unreachable():
        raise RuntimeError("origin unreachable")

    monkeypatch.undo()
    monkeypatch.setattr(c.gatekeeper(), "narrowing", unreachable)
    assert c.recorded("h1", "p1") == (False, "the record could not be read: origin unreachable")


def test_the_unkeyed_checks_are_the_gate_steps_select_unkeyed_lists(monkeypatch) -> None:
    steps = [
        {"command": "sh live.sh", "unkeyed": True},
        {"command": "mise run lint", "unkeyed": False},
    ]
    monkeypatch.setattr(c.gatekeeper(), "gate_plan", lambda: steps)
    assert c.unkeyed_checks() == ["sh live.sh"]


@pytest.fixture
def worker_head(project, monkeypatch):
    """A worker's head on a branch off main, with `checks.affected` set by `affected(<command>)`; the
    gatekeeper reads no PR (no forge here) and writes no commit status."""
    g = c.gatekeeper()
    monkeypatch.setattr(g, "open_pulls", list)
    monkeypatch.setattr(g, "shown", lambda *_args, **_kwargs: None)
    monkeypatch.setenv("GATE_SLOTS", "off")
    monkeypatch.delenv("GATE_BASE", raising=False)

    def affected(command: str) -> tuple[str, str]:
        set_checks(affected=command)
        commit("loop-line.py")
        git("push", "-q", "origin", "main")
        point = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "work")
        commit("x.py")
        return point, git("rev-parse", "HEAD")

    return g, affected


def narrowed_words(point: str, command: str) -> list[str]:
    return [f"GATE_BASE={point}", *command.split(), "(narrowed)"]


def test_a_passing_affected_tests_run_records_what_gate_record_and_the_floor_read(
    worker_head,
) -> None:
    g, affected = worker_head
    point, head = affected("true")
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "true")]) == 1
    assert c.recorded(head, point)[0] is False
    assert g.main(["affected-tests", "--record"]) == 0
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "true")]) == 0
    found, line = c.recorded(head, point)
    assert found, line
    assert line.startswith("recorded: Tree ") and f"narrowed vs {point[:12]}" in line
    # the floor takes it: the PR's own tests leave a batch it is in
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "Merge of PR 1", "work")
    assert c.select(point, unkeyed=list) == ([], [])


def test_a_failing_affected_tests_run_records_nothing(worker_head) -> None:
    g, affected = worker_head
    point, head = affected("false")
    assert g.main(["affected-tests", "--record"]) == 1
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "false")]) == 1
    assert c.recorded(head, point)[0] is False


def test_a_base_git_cant_resolve_records_against_the_merge_base(worker_head, capsys) -> None:
    """#2217: an all-zeros base (a new branch's push) selects against the merge base, so the record is the branch
    point's, the one the floor reads."""
    g, affected = worker_head
    point, head = affected("true")
    assert g.main(["affected-tests", "--record", "--base", "0" * 40]) == 0
    assert "it selects against the merge base" in capsys.readouterr().err
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "true")]) == 0


def test_without_record_a_passing_run_records_nothing(worker_head) -> None:
    g, affected = worker_head
    point, head = affected("true")
    assert g.main(["affected-tests"]) == 0
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "true")]) == 1
    # the flag is what records: the same run with it leaves the record
    assert g.main(["affected-tests", "--record"]) == 0
    assert g.main(["gate-record", head, "--", *narrowed_words(point, "true")]) == 0


def test_with_gate_steps_affected_tests_record_records_nothing_and_says_so(
    worker_head, capsys
) -> None:
    """With two `gate_steps` steps that are not `on_demand` the narrowed gate never runs, so `--record` would record
    the steps under the narrowed name (#4060)."""
    g, affected = worker_head
    set_checks(
        gate=None,
        steps=[
            {"name": "fast", "command": "true", "where": "any"},
            {"name": "slow", "command": "echo", "where": "any"},
        ],
    )
    _point, head = affected("true")
    assert g.main(["affected-tests", "--record"]) == 0
    assert "steps without `on_demand` (fast, slow)" in capsys.readouterr().err
    assert g.main(["gate-record", head, "--", "true"]) == 1


@pytest.mark.parametrize(
    "paths",
    [["docs/guide.md"], ["apm.yml", "apm.lock.yaml"], ["src/app.py"]],
    ids=["docs", "pack-bump", "build-input"],
)
def test_the_floor_finds_a_select_prs_record_from_a_batch_checkout(
    worker: dict,
    paths: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Under .gatekeeper.yml's `select`, the floor keys a PR's record by the PR's head, not by the batch: the batch
    holds another PR's code change, so its diff has a build input that a docs or pack-bump PR's record doesn't.
    The run takes no host gate slot (#2339): a bare run on a host whose slots are all held must pass, so the test
    sets `GATE_SLOTS=off` and leaves no slot file in a cache of its own."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.delenv("LOOP_GATE_SLOT_HELD", raising=False)
    monkeypatch.setenv("GATE_SLOTS", "off")
    worker["start"](SELECT)
    worker["commit"](*paths)
    point = base_of_work()
    assert approvals.main(["affected-tests", "--record"]) == 0
    head = head_of()
    repo = Path.cwd()
    git_in(repo, "checkout", "-q", "-b", "other", "main")
    (repo / "src" / "other.py").write_text("value = 4\n")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "other")
    git_in(repo, "checkout", "-q", "-b", "batch", "main")
    git_in(repo, "merge", "-q", "--no-ff", "-m", "Merge of PR 8", "other")
    git_in(repo, "merge", "-q", "--no-ff", "-m", "Merge of PR 7", "work")
    found, line = c.recorded(head, point)
    assert found, line
    assert not list(cache.rglob("gate.*.lock")), "the run took a host gate slot"
