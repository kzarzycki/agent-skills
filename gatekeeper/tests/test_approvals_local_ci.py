"""`local-ci`, the local check run on the PR head; split out of test_approvals.py to keep each file under
`timeouts.file_budget` (#4979)."""

import fcntl
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (  # noqa: F401
    BARE,
    ENV_LOOP,
    HEAD,
    HEAD_PROOF,
    LOOP,
    OWNED,
    SCRIPTS,
    TREE,
    VERDICT,
    add,
    approvals,
    approved,
    at,
    caller,
    check_by_run,
    checkout,
    gate,
    gate_faked,
    gated,
    github,
    merge,
    note,
    polled,
    posts,
    published_on_a,
    pull,
    pushed_pass,
    put_policy,
    record,
    run,
    status,
    verdict_on,
)
from approvals_repos import committed, git_in


def test_a_passing_check_on_the_clean_head_is_recorded(
    github: list[tuple[Any, ...]], checkout: dict[str, Any]
) -> None:
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert github == [
        (
            "comment",
            7,
            f"{approvals.CHECKED}\nHead: {HEAD}\nCommand: mise run check:all\nEnv: default\n",
        )
    ]
    record = json.loads(record_at().read_text())
    assert {k: record[k] for k in ("head", "tree", "command", "exit")} == {
        "head": HEAD,
        "tree": TREE,
        "command": "mise run check:all",
        "exit": 0,
    }
    assert record["time"] and record["host"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"head": "b" * 40}, f"the checkout is at {'b' * 40}, PR #7's head is {HEAD}"),
        ({"status": " M app.py\n"}, "the tree has changes"),
        ({"exit": 2}, "mise run check:all exited 2: nothing recorded"),
        (
            {"exit": 78, "loop": add(BARE, "loop", "machine_exit: 78\n")},
            "mise run check:all hit a machine fault (exit 78, .gatekeeper.yml's `checks.not_ready_exit`): nothing recorded",
        ),
        ({"exit": 78}, "mise run check:all exited 78: nothing recorded"),
        ({"after": " M uv.lock\n"}, "mise run check:all changed the checkout"),
    ],
)
def test_a_check_off_the_head_failed_or_changing_the_tree_records_nothing(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    change: dict[str, Any],
    said: str,
) -> None:
    checkout.update(change)
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    assert github == []
    assert said in capsys.readouterr().out
    assert not (checkout["common"] / "approvals").exists()


@pytest.mark.parametrize("change", [{"exit": 2}, {"after": " M uv.lock\n"}])
def test_record_writes_only_a_passing_check_on_a_clean_unchanged_tree(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    change: dict[str, Any],
) -> None:
    checkout.update(change)
    assert approvals.main(["local-ci", "--record"]) == 1
    assert not (checkout["common"] / "approvals").exists()
    # a failed run writes its failure status (test_approvals_failed_gate.py), never a pass
    assert not [s for found in hub.values() for s in found if s["state"] == "success"]
    checkout.update({"status": "", "exit": 0, "after": None})
    assert approvals.main(["local-ci", "--record"]) == 0
    assert record_at().exists()
    assert github == []  # no PR yet: nothing is posted


@pytest.mark.parametrize("flags", [[], ["--rerun"]])
def test_record_on_a_checkout_with_changes_never_runs_a_check(
    checkout: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
) -> None:
    """The refusal comes before any check runs, so a run behind a queued host prefix never makes it wait hours
    (#3006)."""

    def ran(*_: Any, **__: Any) -> Any:
        raise AssertionError("a dirty --record ran a check")

    monkeypatch.setattr(approvals, "run_check", ran)
    checkout.update({"status": "?? gate.log\n?? gate.pid\n", "exit": 0})
    try:
        code = approvals.main(["local-ci", "--record", *flags])
    except SystemExit as exit_:
        code = exit_.code
    out = capsys.readouterr()
    assert code != 0 and checkout["runs"] == 0
    assert "gate.log" in out.out + out.err and "gate.pid" in out.out + out.err


@pytest.mark.parametrize("flags", [[], ["--step", "check"], ["--rerun"]])
def test_record_on_a_checkout_with_changes_is_refused_before_the_dispatch_detaches_or_reads_a_plan(
    checkout: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
) -> None:
    """A caller that does not lead its session would detach and follow a run already going on the head; a `--step` name
    reads the plan and a narrowed `--rerun` resolves its base: the refusal comes first, naming the files (#3006)."""

    def boom(*_: Any, **__: Any) -> Any:
        raise AssertionError("the dispatch went on past a checkout with changes")

    for name in ("detach", "asked_steps", "selection_base", "gate_plan"):
        monkeypatch.setattr(approvals, name, boom)
    monkeypatch.setattr(approvals, "leads_its_session", lambda: False)
    checkout.update({"status": "?? gate.pid\n", "exit": 0})
    assert approvals.main(["local-ci", "--record", *flags]) == 1
    assert "gate.pid" in capsys.readouterr().out
    assert checkout["runs"] == 0


def test_record_on_a_checkout_with_changes_is_refused_before_the_check_runs(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A run on changes is no pass on HEAD, so it can never give the record asked for: it is refused at once, naming
    the changed files, and the check never runs (#3006). A clean green run records itself."""
    assert approvals.main(["local-ci", "--record"]) == 0
    checkout.update({"status": " M app.py\n?? gate.log\n", "exit": 0})
    assert approvals.main(["local-ci", "--record"]) == 1
    assert checkout["runs"] == 1  # the clean run only: the dirty one never ran the check
    out = capsys.readouterr()
    assert "the tree has changes, so the check would not run on the head" in out.out + out.err
    assert "M app.py" in out.out + out.err and "gate.log" in out.out + out.err
    assert len(hub[HEAD]) == 1 and github == []


def test_record_on_a_tree_already_green_reuses_it_and_publishes_it_again(
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    refs: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rerun once the head is pushed, it publishes a pass origin and GitHub could not take before, without running the
    check: the record branch again, and the `gate` status that shows it."""
    assert approvals.main(["local-ci", "--record"]) == 0
    hub.clear()  # the commit was not on GitHub yet
    refs.clear()  # nor origin
    assert approvals.main(["local-ci", "--record"]) == 0
    assert checkout["runs"] == 1
    assert [s["description"] for s in hub[HEAD]] == [
        f"Tree {TREE} on {HEAD[:12]}: mise run check:all"
    ]
    assert list(refs) == [approvals.record_name(TREE, "mise run check:all")]
    out = capsys.readouterr().out
    assert f"Reused by tree from the pass recorded on {HEAD}" in out


def test_a_recorded_pass_on_the_head_is_posted_without_running_again(
    github: list[tuple[Any, ...]], checkout: dict[str, Any]
) -> None:
    assert approvals.main(["local-ci", "--record"]) == 0
    record = json.loads(record_at().read_text())
    checkout["head"] = "c" * 40  # the checkout moved on: the record still proves the PR's head
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1
    assert github == [
        (
            "comment",
            7,
            (
                f"{approvals.CHECKED}\nHead: {HEAD}\nCommand: mise run check:all\nEnv: default\n"
                f"Reused by tree from the pass recorded on {HEAD} at {record['time']}, not run again.\n"
            ),
        )
    ]
    posted = [body for kind, _pr, body in github if kind == "comment"]
    merged = pull(reviews=(VERDICT,), comments=tuple(posted), labels=OWNED, checks=())
    assert merge(merged, [approved(1, "area:web")], LOOP) == []


def test_a_local_ci_comment_names_no_host(
    checkout: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run and recorded on a host named for its owner, the pass is posted without it, and still proves the head."""
    sent = posts(monkeypatch)
    assert approvals.main(["local-ci", "--record"]) == 0
    record = json.loads(record_at().read_text())
    assert record["host"] == "owner-MacBook.local"  # the local record keeps it
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    [body] = sent
    assert "owner-MacBook" not in body and "/Users/owner" not in body
    merged = pull(reviews=(VERDICT,), comments=(body,), labels=OWNED, checks=())
    assert merge(merged, [approved(1, "area:web")], LOOP) == []


@pytest.mark.parametrize(
    ("file", "record"),
    [
        ("f" * 40, {"tree": "f" * 40, "command": "mise run check:all", "exit": 0}),
        (TREE, {"tree": TREE, "command": "mise run check", "exit": 0}),
        (TREE, {"tree": TREE, "command": "mise run check:all", "exit": 2}),
        (TREE, {"tree": "f" * 40, "command": "mise run check:all", "exit": 0}),
    ],
    ids=["another tree", "another command", "a failed run", "a record naming another tree"],
)
def test_a_record_for_another_tree_or_command_or_a_failed_run_runs_the_check(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], file: str, record: dict[str, Any]
) -> None:
    where = approvals.recorded(file, "mise run check:all")
    where.parent.mkdir(parents=True)
    where.write_text(json.dumps({**record, "head": HEAD, "env": {}, "time": "t", "host": "h"}))
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1
    assert github == [
        (
            "comment",
            7,
            f"{approvals.CHECKED}\nHead: {HEAD}\nCommand: mise run check:all\nEnv: default\n",
        )
    ]


def test_local_ci_with_no_record_refuses_without_running_the_gate(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.main(["local-ci", "7"]) == 1
    out = capsys.readouterr().out
    name = approvals.RECORD_REF.format(approvals.record_name(TREE, "mise run check:all"))
    assert (checkout["runs"], github) == (0, [])
    assert HEAD in out and TREE in out and name in out and "--run" in out


def test_local_ci_with_a_record_missing_its_time_refuses_and_names_the_field(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    where = approvals.recorded(TREE, "mise run check:all")
    where.parent.mkdir(parents=True)
    where.write_text(
        json.dumps(
            {
                "head": HEAD,
                "tree": TREE,
                "command": "mise run check:all",
                "exit": 0,
                "env": {},
                "host": "h",
            }
        )
    )
    assert approvals.main(["local-ci", "7"]) == 1
    assert (checkout["runs"], github) == (0, [])
    assert "lacks its `time` field" in capsys.readouterr().out


def test_local_ci_run_alone_is_refused_without_a_pr(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.main(["local-ci", "--record", "--run"]) == 1
    assert checkout["runs"] == 0


def record_at(head: str = HEAD) -> Path:
    """Where this clone records a pass on `head`'s tree under the current env."""
    return approvals.recorded(approvals.tree_of(head), approvals.gate()[0])


def recorded_pass(checkout: dict[str, Any]) -> dict[str, Any]:
    return json.loads(record_at().read_text())


def test_the_gate_runs_with_the_names_local_ci_env_lists_cleared_so_an_ambient_tier_changes_no_pass(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host's ambient GATE_UI_TESTS is no part of the gate: it is cleared for the run, and the pass is reused
    whatever the next host has set."""
    checkout["loop"] = ENV_LOOP
    monkeypatch.setenv("GATE_UI_TESTS", "0")
    monkeypatch.setenv("UNLISTED", "kept")
    assert approvals.main(["local-ci", "--record"]) == 0
    assert "GATE_UI_TESTS" not in checkout["env"] and checkout["env"]["UNLISTED"] == "kept"
    assert recorded_pass(checkout)["env"] == {}
    monkeypatch.setenv("GATE_UI_TESTS", "full")
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1
    [(_, _, body)] = github
    assert "Env: default\nReused by tree" in body


def test_a_gate_that_sets_a_name_runs_with_it_and_names_it(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout["loop"] = add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n")
    monkeypatch.setenv("GATE_UI_TESTS", "full")
    monkeypatch.setenv("GATE_SCOPE", "changed")
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["env"]["GATE_UI_TESTS"] == "0" and "GATE_SCOPE" not in checkout["env"]
    assert github == [
        (
            "comment",
            7,
            f"{approvals.CHECKED}\nHead: {HEAD}\nCommand: GATE_UI_TESTS=0 mise run check:all\nEnv: GATE_UI_TESTS=0\n",
        )
    ]


def test_record_head_proof_runs_the_gate_with_the_callers_tier_over_the_gate_lines_and_publishes_it(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the head proof's names pass through, and its pass is no plain gate pass: the plain gate runs again."""
    gated = add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n")
    checkout["loop"] = add(gated, "loop", HEAD_PROOF)
    monkeypatch.setenv("GATE_UI_TESTS", "smoke")
    monkeypatch.setenv("GATE_SCOPE", "changed")
    assert approvals.main(["local-ci", "--record", "--head-proof"]) == 0
    assert checkout["env"]["GATE_UI_TESTS"] == "smoke" and "GATE_SCOPE" not in checkout["env"]
    assert [(s["context"], s["description"]) for s in hub[HEAD]] == [
        ("gate-ui", f"Tree {TREE} on {HEAD[:12]}: GATE_UI_TESTS=smoke")
    ]
    assert approvals.main(["local-ci", "--record", "--head-proof"]) == 0
    assert (checkout["runs"], len(hub[HEAD])) == (1, 1)  # reused, and published once
    assert approvals.main(["local-ci", "--record"]) == 0
    assert checkout["runs"] == 2 and checkout["env"]["GATE_UI_TESTS"] == "0"
    assert [s["context"] for s in hub[HEAD]] == ["gate", "gate-ui"]
    assert github == []


def test_record_head_proof_on_a_checkout_with_changes_is_refused_and_publishes_nothing(
    checkout: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    gated = add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n")
    checkout.update(loop=add(gated, "loop", HEAD_PROOF), status=" M app.py\n")
    monkeypatch.setenv("GATE_UI_TESTS", "smoke")
    assert approvals.main(["local-ci", "--record", "--head-proof"]) == 1
    assert checkout["runs"] == 0
    assert hub == {}


@pytest.mark.parametrize(
    ("loop", "argv"),
    [
        (LOOP, ["local-ci", "--record", "--head-proof"]),
        (add(LOOP, "loop", HEAD_PROOF), ["local-ci", "7", "--head-proof"]),
        (
            add(LOOP, "loop", "head_proof:\n  status: gate-ui\n  env:\n    - 1GATE\n"),
            ["local-ci", "--record", "--head-proof"],
        ),
        *(
            (
                add(LOOP, "loop", f"head_proof:\n  status: {taken}\n  env:\n    - GATE_UI_TESTS\n"),
                ["local-ci", "--record", "--head-proof"],
            )
            for taken in (approvals.PUBLISHED, approvals.OWNER_GO, approvals.APPROVALS)
        ),
    ],
    ids=[
        "no head_proof in .gatekeeper.yml",
        "with a PR",
        "an env naming no variable",
        "the gate's own status",
        "the owner's go",
        "the approvals status",
    ],
)
def test_head_proof_without_the_setting_or_with_a_pr_is_refused(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    loop: str,
    argv: list[str],
) -> None:
    checkout["loop"] = loop
    assert approvals.main(argv) == 1
    assert (checkout["runs"], github, hub) == (0, [], {})


def test_head_proof_reuses_a_gate_pass_published_under_the_command_it_runs_naming_its_values(
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    refs: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A record from when the gate line itself set `smoke` is a pass of the command the head proof runs."""
    gated = add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n")
    checkout["loop"] = add(gated, "loop", HEAD_PROOF)
    monkeypatch.setenv("GATE_UI_TESTS", "smoke")
    command, _, env = approvals.gate(["GATE_UI_TESTS"])
    assert command == "GATE_UI_TESTS=smoke mise run check:all"
    pushed_pass(refs, HEAD, TREE, command, env)
    assert approvals.main(["local-ci", "--record", "--head-proof"]) == 0
    assert checkout["runs"] == 0
    assert hub[HEAD][0] == status("gate-ui", f"Tree {TREE} on {HEAD[:12]}: GATE_UI_TESTS=smoke")


def test_a_head_proof_description_says_default_for_no_value_and_fits_github() -> None:
    record = {"tree": TREE, "head": HEAD, "env": {"LONG": "x" * 200}}
    assert approvals.proof_line(record, ["UNSET"]) == f"Tree {TREE} on {HEAD[:12]}: default"
    assert len(approvals.proof_line(record, ["UNSET", "LONG"])) == approvals.DESCRIBED


def test_the_status_local_ci_records_proves_the_test_it_ran_and_a_default_one_proves_none(
    checkout: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#5306: `proved` reads the status `local-ci --record --head-proof` itself writes."""
    gated = add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n")
    checkout["loop"] = add(gated, "loop", HEAD_PROOF + "  test_paths: [e2e/**]\n")
    proof = approvals.head_proof(checkout["loop"])
    monkeypatch.setattr(approvals, "tree_of", lambda _head: TREE)
    monkeypatch.setenv("GATE_UI_TESTS", "e2e/test_login.py")
    assert approvals.main(["local-ci", "--record", "--head-proof"]) == 0
    assert approvals.proved(HEAD, proof)
    assert approvals.proved(HEAD, proof, ["test_logout", "test_login"])
    assert not approvals.proved(HEAD, proof, ["test_logout"])
    record = {"tree": TREE, "head": HEAD, "env": {}}
    hub[HEAD] = [status("gate-ui", approvals.proof_line(record, ["GATE_UI_TESTS"]))]
    assert not approvals.proved(HEAD, proof)
    assert approvals.proved(HEAD, {key: proof[key] for key in ("status", "env")})


def test_a_head_proof_description_names_no_home_directory() -> None:
    scope = f"{Path.home()}/work/app"
    record = {"tree": TREE, "head": HEAD, "env": {"GATE_SCOPE": scope}}
    line = approvals.proof_line(record, ["GATE_SCOPE"])
    assert str(Path.home()) not in line
    assert line.endswith("GATE_SCOPE=~/work/app")


def test_a_name_added_to_local_ci_env_keeps_every_pass(
    github: list[tuple[Any, ...]], checkout: dict[str, Any]
) -> None:
    assert approvals.main(["local-ci", "--record"]) == 0
    checkout["loop"] = ENV_LOOP
    assert approvals.reusable(HEAD) is not None
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1


@pytest.mark.parametrize(
    "gate",
    [
        "GATE_UI_TESTS=0",
        "1GATE=0 mise run check:all",
        "' '",
        "'mise run a && mise run b'",
        "'mise run a;mise run b'",
        "'mise run a | tee log'",
    ],
    ids=["nothing to run", "no variable name", "empty", "a chain", "a sequence", "a pipe"],
)
def test_a_gate_that_runs_nothing_or_sets_no_variable_is_refused(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    gate: str,
) -> None:
    checkout["loop"] = add(LOOP, "loop", f"gate: {gate}\n")
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    assert (checkout["runs"], github) == (0, [])
    assert ".gatekeeper.yml's `checks.full`" in capsys.readouterr().out


def test_a_gate_whose_command_is_not_there_is_refused_naming_it(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def missing(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory", "misee")

    monkeypatch.setattr(approvals.subprocess, "run", missing)
    monkeypatch.setattr(approvals, "run_check", check_by_run)
    assert approvals.main(["local-ci", "--record"]) == 1
    assert "can't run: [Errno 2] No such file or directory: 'misee'" in capsys.readouterr().out
    assert not (checkout["common"] / "approvals").exists()


def test_a_hash_inside_a_word_is_part_of_it(checkout: dict[str, Any]) -> None:
    checkout["loop"] = add(LOOP, "loop", 'gate: "GATE_X=a#b mise run check:all#x"\n')
    assert approvals.gate()[1:] == (["mise", "run", "check:all#x"], {"GATE_X": "a#b"})


def test_a_variable_set_twice_runs_the_command_with_the_last_value(
    checkout: dict[str, Any],
) -> None:
    checkout["loop"] = add(LOOP, "loop", "gate: A=1 A=2 mise run check:all\n")
    assert approvals.gate() == (
        "A=1 A=2 mise run check:all",
        ["mise", "run", "check:all"],
        {"A": "2"},
    )


def test_a_gate_too_long_for_a_status_publishes_its_digest_and_is_reused_from_it(
    checkout: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    """GitHub refuses a description over 140 characters: the command's digest stands in, and still matches it."""
    long = "GATE_SCOPE=full GATE_UI_TESTS=0 GATE_ANDROID=skip GATE_LINUX=skip mise run check:all"
    checkout["loop"] = add(LOOP, "loop", f"gate: {long}\n")
    assert approvals.main(["local-ci", "--record"]) == 0
    [published] = hub[HEAD]
    assert len(published["description"]) <= approvals.DESCRIBED
    assert (
        published["description"] == f"Tree {TREE} on {HEAD[:12]}: sha256 {approvals.gate_key(long)}"
    )
    record_at().unlink()  # another clone: only the record branch
    assert approvals.reusable(HEAD)["published"] is True


def test_a_record_without_env_runs_the_check_again(
    github: list[tuple[Any, ...]], checkout: dict[str, Any]
) -> None:
    where = record_at()
    where.parent.mkdir(parents=True)
    old = {
        "head": HEAD,
        "tree": TREE,
        "command": "mise run check:all",
        "exit": 0,
        "time": "t",
        "host": "h",
    }
    where.write_text(json.dumps(old))  # as 0.23.1 wrote it, but for the tree
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1
    assert recorded_pass(checkout)["env"] == {}


@pytest.mark.parametrize(
    "drop",
    [{"time": None}, {"head": None}, {"time": 1}, {"env": []}],
    ids=["no time", "no commit", "a number for time", "env not a dict"],
)
def test_an_incomplete_record_runs_the_check_again(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], drop: dict[str, Any]
) -> None:
    where = record_at()
    where.parent.mkdir(parents=True)
    full = {
        "head": HEAD,
        "tree": TREE,
        "command": "mise run check:all",
        "exit": 0,
        "env": {},
        "time": "t",
        "host": "h",
    }
    record = {k: v for k, v in {**full, **drop}.items() if v is not None}
    where.write_text(json.dumps(record))
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1
    assert github == [
        (
            "comment",
            7,
            f"{approvals.CHECKED}\nHead: {HEAD}\nCommand: mise run check:all\nEnv: default\n",
        )
    ]


@pytest.mark.parametrize("names", ["\n  - GATE-UI", "\n  - GATE_UI GATE_SCOPE"])
def test_a_local_ci_env_that_is_no_list_of_variable_names_is_refused(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    names: str,
) -> None:
    checkout["loop"] = add(LOOP, "loop", f"local_ci_env:{names}\n")
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    assert (checkout["runs"], github) == (0, [])
    assert "`local_ci_env`" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["local-ci"], ["local-ci", "7", "--record"]])
def test_local_ci_takes_a_pr_or_record(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], argv: list[str]
) -> None:
    assert approvals.main(argv) == 1
    assert (checkout["runs"], github) == (0, [])


def test_a_local_ci_record_is_the_merge_proof_without_ci(
    github: list[tuple[Any, ...]], checkout: dict[str, Any]
) -> None:
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    posted = [body for kind, _pr, body in github if kind == "comment"]
    merged = pull(reviews=(VERDICT,), comments=tuple(posted), labels=OWNED, checks=())
    assert merge(merged, [approved(1, "area:web")], LOOP) == []


def hidden_untracked(repo: Path) -> None:
    git_in(repo, "config", "status.showUntrackedFiles", "no")
    (repo / "new.py").write_text("")


def hidden_submodule_edit(repo: Path) -> None:
    committed(repo.parent / "lib")
    git_in(repo, "submodule", "add", "-q", str(repo.parent / "lib"), "lib")
    git_in(repo, "commit", "-qm", "lib")
    git_in(repo, "config", "submodule.lib.ignore", "all")
    (repo / "lib" / "app.py").write_text("value = 2\n")


def hidden_by_ignore_stat(repo: Path) -> None:
    git_in(repo, "config", "core.ignoreStat", "true")
    (repo / "lib.py").write_text("value = 1\n")
    git_in(repo, "add", "lib.py")  # core.ignoreStat marks it assume-unchanged
    git_in(repo, "commit", "-qm", "lib")
    (repo / "lib.py").write_text("value = 2\n")


@pytest.mark.parametrize("hide", [hidden_untracked, hidden_submodule_edit, hidden_by_ignore_stat])
def test_a_change_the_status_config_hides_still_records_nothing(
    github: list[tuple[Any, ...]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    hide: Any,
) -> None:
    repo = tmp_path / "repo"
    committed(repo)
    hide(repo)
    head = git_in(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(approvals, "pull_request", lambda _n: {**pull(), "headRefOid": head})
    monkeypatch.chdir(repo)
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    assert github == []
    assert "the tree has changes" in capsys.readouterr().out


def test_a_record_made_in_one_worktree_is_reused_from_another(
    github: list[tuple[Any, ...]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    head = committed(repo)
    git_in(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "tree"), head)
    monkeypatch.setattr(approvals, "LOCAL_CI", ["true"])
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.chdir(tmp_path / "tree")
    assert approvals.main(["local-ci", "--record"]) == 0
    assert git_in(repo, "status", "--porcelain", "--untracked-files=all") == ""  # nothing to commit
    monkeypatch.chdir(repo)
    assert approvals.reusable(head)["head"] == head
    assert approvals.reusable("c" * 40) is None


def shallow_clone(tmp_path: Path, behind: int = 3, depth: int = 1) -> tuple[Path, str, str]:
    """A bare origin whose main has one commit and whose `feature` is `behind` commits past it, and a `--depth`
    clone of `feature` that holds none of main. Returns the clone, the fork point and the clone's head."""
    origin, work, clone = tmp_path / "origin.git", tmp_path / "work", tmp_path / "clone"
    git_in(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    fork = committed(work)
    git_in(work, "branch", "-M", "main")
    git_in(work, "remote", "add", "origin", str(origin))
    git_in(work, "push", "-q", "origin", "main")
    # One `git fast-import` writes the history: no per-commit `git commit` to race a background gc or maintenance
    # job for the index lock, sign with a host's key or need a host identity (#970).
    stream = f"reset refs/heads/feature\nfrom {fork}\n" + "".join(
        f"commit refs/heads/feature\ncommitter loop <loop@example.com> {1_700_000_000 + n} +0000\n"
        f"data {len(f'change {n}')}\nchange {n}\nM 100644 inline app.py\n"
        f"data {len(f'value = {n + 2}' + chr(10))}\nvalue = {n + 2}\n\n"
        for n in range(behind)
    )
    subprocess.run(
        ["git", "-C", str(work), "-c", "gc.auto=0", "-c", "maintenance.auto=false", "fast-import", "--quiet"],
        input=stream, check=True, capture_output=True, text=True,
    )  # fmt: skip
    git_in(work, "push", "-q", "origin", "refs/heads/feature:refs/heads/feature")
    git_in(
        tmp_path, "clone", "-q", "--depth", str(depth), "--branch", "feature",
        f"file://{origin}", str(clone),
    )  # fmt: skip
    return clone, fork, git_in(clone, "rev-parse", "HEAD").strip()


def test_a_shallow_clone_is_deepened_until_the_merge_base_with_the_base_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone, fork, head = shallow_clone(tmp_path)
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: {**pull(), "baseRefName": "main"})
    assert git_in(clone, "rev-parse", "--is-shallow-repository").strip() == "true"
    approvals.deepened(None)
    assert git_in(clone, "merge-base", "origin/main", "HEAD").strip() == fork
    assert git_in(clone, "rev-parse", "HEAD").strip() == head
    err = capsys.readouterr().err.splitlines()
    assert err and all(line.startswith("local-ci: ") for line in err)
    assert any("--deepen" in line for line in err)


def test_a_pr_s_base_is_the_one_a_shallow_clone_is_deepened_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone, fork, _ = shallow_clone(tmp_path)
    origin = tmp_path / "origin.git"
    git_in(origin, "branch", "release", fork)
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: {**pull(), "baseRefName": "release"})
    approvals.deepened(7)
    assert git_in(clone, "merge-base", "origin/release", "HEAD").strip() == fork


def test_a_history_deeper_than_one_step_unshallows_when_deepening_falls_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone, fork, _ = shallow_clone(tmp_path, behind=400)
    monkeypatch.chdir(clone)
    approvals.deepened(None)
    assert git_in(clone, "merge-base", "origin/main", "HEAD").strip() == fork
    assert "--unshallow" in capsys.readouterr().err


def test_a_full_clone_runs_no_deepening_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone, _, _ = shallow_clone(tmp_path)
    git_in(clone, "fetch", "-q", "--unshallow", "origin")
    calls: list[list[str]] = []
    real = subprocess.run

    def traced(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(list(cmd))
        return real(cmd, *args, **kwargs)

    monkeypatch.chdir(clone)
    monkeypatch.setattr(subprocess, "run", traced)
    approvals.deepened(None)
    assert not [c for c in calls if "--deepen" in c or "--unshallow" in c or "fetch" in c]
    assert capsys.readouterr().err == ""


def test_local_ci_record_in_a_shallow_clone_gives_the_gate_a_merge_base_and_records_the_head_tree(
    github: list[tuple[Any, ...]],
    hub: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clone, fork, head = shallow_clone(tmp_path)
    seen = tmp_path / "seen"
    script = tmp_path / "gate.sh"
    script.write_text(f"#!/bin/sh\ngit merge-base origin/main HEAD > {seen}\n")
    script.chmod(0o755)
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "LOCAL_CI", [str(script)])
    assert approvals.main(["local-ci", "--record"]) == 0
    assert seen.read_text().strip() == fork
    [record] = (clone / ".git" / "approvals" / "local-ci").glob("*.json")
    assert (
        json.loads(record.read_text())["tree"] == git_in(clone, "rev-parse", "HEAD^{tree}").strip()
    )
    assert git_in(clone, "rev-parse", "HEAD").strip() == head


def test_a_shallow_clone_that_already_reaches_the_base_is_not_deepened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # the clone holds the fork point, but not origin/main yet
    clone, fork, _ = shallow_clone(tmp_path, depth=4)
    monkeypatch.chdir(clone)
    approvals.deepened(None)
    assert git_in(clone, "merge-base", "origin/main", "HEAD").strip() == fork
    assert git_in(clone, "rev-parse", "--is-shallow-repository").strip() == "true"
    err = capsys.readouterr().err
    assert "--deepen" not in err and "--unshallow" not in err


def test_local_ci_record_on_a_changed_shallow_checkout_is_refused_and_records_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone, _, _ = shallow_clone(tmp_path)
    (clone / "app.py").write_text("value = 99\n")
    seen = tmp_path / "seen"
    script = tmp_path / "gate.sh"
    script.write_text(f"#!/bin/sh\ngit merge-base origin/main HEAD > {seen}\n")
    script.chmod(0o755)
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "LOCAL_CI", [str(script)])
    assert approvals.main(["local-ci", "--record"]) == 1
    assert not seen.exists()  # refused before the gate ran (#3006)
    assert "the tree has changes" in capsys.readouterr().out
    assert not list((clone / ".git" / "approvals" / "local-ci").glob("*.json"))


def test_a_pass_recorded_on_one_host_is_reused_on_another_for_the_same_head_and_env(
    github: list[tuple[Any, ...]],
    hub: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Host B finds A's pushed pass and posts it without running the check, which would fail there."""
    head = published_on_a(tmp_path, monkeypatch)
    line = f"Tree {approvals.tree_of(head)} on {head[:12]}: true"
    assert [s["description"] for s in hub[head]] == [line]

    def never(*_args: Any) -> Any:
        raise AssertionError("host B ran the check")

    monkeypatch.setattr(approvals, "run_local_ci", never)
    assert approvals.reusable(head)["head"] == head  # local-ci <pr> reads this
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    [(_, _, body)] = github
    assert re.search(
        rf"Reused by tree from the pass recorded on {re.escape(head)} at \d{{4}}-\d{{2}}-\d{{2}}T\d{{2}}:\d{{2}}:\d{{2}}Z",
        body,
    )
    assert {s["description"] for s in hub[head]} == {line}  # B shows the same pass


def test_a_pass_published_under_another_command_is_not_reused_on_another_host(
    github: list[tuple[Any, ...]],
    hub: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Host B has no record to compare the command with, so the published status's key alone must tell: a gate whose
    command changed since A's pass runs again."""
    head = published_on_a(tmp_path, monkeypatch)
    posted = note(f"{approvals.CHECKED}\nHead: {head}\nCommand: true\nEnv: default\n")
    merged = {
        **pull(reviews=(verdict_on(head),), comments=(posted,), labels=OWNED, checks=()),
        "headRefOid": head,
    }
    assert merge(merged, [approved(1, "area:web")], LOOP) == []
    monkeypatch.setattr(approvals, "LOCAL_CI", ["true", "--another-tier"])
    ran: list[str | None] = []

    def run_local_ci(pr: int | None, at: str | None, _passed: Any = ()) -> dict[str, Any]:
        ran.append(at)
        raise approvals.Refused("the check would run")

    monkeypatch.setattr(approvals, "run_local_ci", run_local_ci)
    assert approvals.reusable(head) is None
    # check merge reads no local-ci pass (#1872): only `local-ci` runs the gate again
    assert merge(merged, [approved(1, "area:web")], LOOP) == []
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    assert (ran, github) == ([head], [])


def test_a_green_gate_status_with_no_record_branch_is_no_pass(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance 2: a `gate` status naming the head's tree and today's command, by a writer, is only shown: with no
    record branch and no record in this clone, the check runs."""
    monkeypatch.setattr(approvals, "writer", lambda login: login == "maintainer")
    hub[HEAD] = [status("gate", f"Tree {TREE} on {HEAD[:12]}: mise run check:all", by="maintainer")]
    assert approvals.reusable(HEAD) is None
    assert approvals.main(["local-ci", "7", "--run"]) == 0
    assert checkout["runs"] == 1


def test_two_commits_with_one_tree_and_env_share_a_pass_and_another_tree_runs_it(
    github: list[tuple[Any, ...]], checkout: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    """A rebase or amended message keeps the tree: the second commit reuses the first's pass, naming it."""
    assert approvals.main(["local-ci", "--record"]) == 0
    amended = "c" * 40
    checkout["head"] = amended
    assert approvals.main(["local-ci", "--record"]) == 0
    assert checkout["runs"] == 1
    assert hub[amended][0]["description"] == f"Tree {TREE} on {HEAD[:12]}: mise run check:all"
    checkout["trees"][amended] = "f" * 40  # the same commit name, another tree
    hub.clear()
    assert approvals.main(["local-ci", "--record"]) == 0
    assert checkout["runs"] == 2


def test_without_github_or_origin_the_pass_is_recorded_here_and_says_what_was_not_published(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    refs: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A refused status is said and is no error, since the record branch is the pass; a refused push leaves the pass
    in this clone, which still reuses it, and exits 1, since no other gate reads it (#3783)."""

    def offline(*_args: Any) -> Any:
        raise subprocess.CalledProcessError(1, "gh", stderr="error connecting to api.github.com")

    monkeypatch.setattr(approvals, "statuses", offline)
    monkeypatch.setattr(approvals, "post_status", offline)
    assert approvals.main(["local-ci", "--record"]) == 0
    out = capsys.readouterr().out
    assert "published in origin as the record branch refs/loop/gate/" in out
    assert (
        "the `gate` status, which only shows the pass on the PR, was not written: error connecting"
        in out
    )
    refs.clear()

    def no_origin(*_args: Any) -> Any:
        raise subprocess.CalledProcessError(
            1, "git push", stderr="could not read from remote repository"
        )

    monkeypatch.setattr(approvals, "push_record", no_origin)
    assert approvals.main(["local-ci", "--record"]) == 1
    out = capsys.readouterr().out
    assert (
        "not pushed to origin, so only this clone reuses it: could not read from remote repository"
        in out
    )
    assert "the record was not pushed to origin" in out
    assert record_at().exists()
    assert approvals.reusable(HEAD)["head"] == HEAD


# what approvals.py prints once reading the policy in a checkout without origin, as gate_faked's repo is (#1047)
UNBASED = "approvals.py: no origin/<base> ref, so the policy is read from the working tree\n"


def test_a_killed_caller_leaves_the_detached_check_to_finish_and_record(tmp_path: Path) -> None:
    repo, head, env = gate_faked(tmp_path, held=True)
    common = repo / ".git" / "approvals" / "local-ci"
    run = caller(repo, env, "--record")
    pid = common / f"{head}.pid"
    try:
        # detach() fills the pid file only after the child's setsid, so the kill can't reach it (#732)
        polled(lambda: pid.exists() and pid.read_text())
        os.killpg(run.pid, signal.SIGKILL)
        run.wait()
    finally:
        (
            tmp_path / "release"
        ).touch()  # the gate was held through the kill, and ends now (or the test failed)
    polled(lambda: (common / f"{head}.exit").exists())
    assert (common / f"{head}.exit").read_text() == "0\n"
    [record] = common.glob("*.json")  # keyed by tree and env
    assert json.loads(record.read_text())["exit"] == 0
    assert "gate done" in (common / f"{head}.log").read_text()
    status = subprocess.run(
        [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--status", head],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (status.returncode, status.stdout.split(":")[0]) == (0, f"passed on {head}")


def test_status_of_a_detached_head_proof_run_reads_the_command_it_ran(tmp_path: Path) -> None:
    """Through the real detached entry point: the run records its command beside its exit code, so --status finds a
    head proof under the caller's tier, and a plain --record run still reads under the plain gate."""
    repo, head, env = gate_faked(tmp_path)
    loop = add(
        add(ENV_LOOP, "loop", "gate: GATE_UI_TESTS=0 mise run check:all\n"), "loop", HEAD_PROOF
    )
    repo.mkdir(parents=True, exist_ok=True)
    put_policy(repo, loop)
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "loop")
    head = git_in(repo, "rev-parse", "HEAD").strip()
    common = repo / ".git" / "approvals" / "local-ci"

    def status() -> str:
        run = subprocess.run(
            [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--status", head],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        return run.stdout

    proof = {**env, "GATE_UI_TESTS": "smoke"}
    first = caller(repo, proof, "--record", "--head-proof")
    out, err = first.communicate(timeout=60)
    assert first.returncode == 0, out + err
    polled(lambda: (common / f"{head}.exit").exists())
    assert status().startswith(
        f"passed on {head} under `GATE_UI_TESTS=smoke mise run check:all`: log"
    )
    # a plain run, as before: the plain gate's command and record
    plain = {k: v for k, v in env.items() if k != "GATE_UI_TESTS"}
    assert caller(repo, plain, "--record").wait(timeout=60) == 0
    runs = tmp_path / "runs"
    polled(lambda: runs.read_text().count("run") == 2 and (common / f"{head}.exit").exists())
    assert status().startswith(f"passed on {head}: log")


def test_status_never_says_passed_for_a_run_that_recorded_nothing(tmp_path: Path) -> None:
    """A --record on a checkout with changes is refused with no pass on HEAD: --status must not call HEAD passed."""
    repo, head, env = gate_faked(tmp_path)
    (repo / "app.py").write_text("value = 3\n")
    assert caller(repo, env, "--record").wait(timeout=60) == 1
    status = subprocess.run(
        [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--status", head],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (status.returncode, status.stdout.split(":")[0]) == (
        1,
        f"no detached local-ci run on {head}\n",
    )


@pytest.mark.parametrize(
    ("exit_code", "code", "last"),
    [
        (0, 0, "{checked} on {head}: recorded in {record}"),
        (2, 1, "mise run check:all exited 2: nothing recorded"),
    ],
)
def test_a_caller_left_alone_exits_and_prints_as_an_attached_run(
    tmp_path: Path, exit_code: int, code: int, last: str
) -> None:
    repo, head, env = gate_faked(tmp_path, exit_code)
    out, err = (
        text.replace(UNBASED, "") for text in caller(repo, env, "--record").communicate(timeout=60)
    )
    record = next((repo / ".git" / "approvals" / "local-ci").glob("*.json"), None)
    # a pass then says it isn't published: the repo has no remote
    assert (out.splitlines()[:2], err) == (
        ["gate done", last.format(checked=approvals.CHECKED, head=head, record=record)],
        "",
    )
    assert (
        subprocess.run(
            [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--record"],
            cwd=repo,
            env=env,
            capture_output=True,
            check=False,
            start_new_session=True,
        ).returncode
        == code
    )  # leading its session, it runs in place, as before


def test_a_second_local_ci_on_a_running_head_follows_it(tmp_path: Path) -> None:
    repo, head, env = gate_faked(tmp_path, held=True)
    first = caller(repo, env, "--record")
    pid = repo / ".git" / "approvals" / "local-ci" / f"{head}.pid"
    second = None
    try:
        polled(lambda: pid.exists() and pid.read_text())  # detach() writes it once the child runs
        claimed = pid.read_text()
        second = caller(repo, env, "--record")
        status = subprocess.run(
            [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--status", "HEAD"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert status.returncode == 3 and status.stdout.startswith(f"running on {head}")
        # the held gate is released only once the second caller shows the run's output: it has joined the run, and a
        # second that started its own would have written a second line to `starts` by then
        assert second.stdout is not None
        seen = ""
        deadline = time.monotonic() + 30
        while "gate started\n" not in seen:
            assert time.monotonic() < deadline, "the second caller never showed the run's output"
            if select.select([second.stdout], [], [], 0.1)[0]:
                seen += os.read(second.stdout.fileno(), 4096).decode()
        assert (tmp_path / "starts").read_text() == "started\n"
        # a follower never writes the claim; a second caller that started its own run replaces it
        assert pid.read_text() == claimed
    finally:
        (tmp_path / "release").touch()
    assert (
        first.communicate(timeout=60)[0]
        .replace(UNBASED, "")
        .startswith("gate started\ngate done\n")
    )
    second.communicate(timeout=60)
    assert (first.returncode, second.returncode) == (0, 0)
    assert (tmp_path / "runs").read_text() == "run\n"  # one gate ran


def test_two_callers_started_at_once_run_one_gate(tmp_path: Path) -> None:
    repo, _, env = gate_faked(tmp_path, seconds=1)
    callers = [caller(repo, env, "--record") for _ in range(4)]
    for process in callers:
        process.communicate(timeout=60)
    assert [process.returncode for process in callers] == [0] * 4
    assert (tmp_path / "runs").read_text() == "run\n"  # the pid file's lock let one start


def test_a_caller_starts_no_gate_while_another_holds_the_pid_file(tmp_path: Path) -> None:
    repo, head, env = gate_faked(tmp_path)
    common = repo / ".git" / "approvals" / "local-ci"
    common.mkdir(parents=True)
    with open(common / f"{head}.pid", "a+") as claim:
        fcntl.flock(claim, fcntl.LOCK_EX)
        run = caller(repo, env, "--record")
        time.sleep(2)  # long enough for an unlocked caller to start the gate and finish
        # an unlocked caller writes its claim into the pid file, and opens the log, well before the gate ends
        assert (run.poll(), (tmp_path / "runs").exists()) == (None, False)
        assert (common / f"{head}.pid").read_text() == "" and not (common / f"{head}.log").exists()
    run.communicate(timeout=30)
    assert (run.returncode, (tmp_path / "runs").read_text()) == (0, "run\n")


def dead_pid() -> int:
    ended = subprocess.Popen(["true"])
    ended.wait()
    return ended.pid


def test_a_run_s_start_time_reads_the_same_whatever_the_caller_s_locale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    german = approvals.since(os.getpid())
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    assert german is not None and approvals.since(os.getpid()) == german


@pytest.mark.parametrize(
    ("pid", "exit_file"),
    [
        (dead_pid, "1\n"),  # an older run left its exit code; this one passes
        (dead_pid, None),  # an older run was killed before it wrote one
        (os.getpid, None),  # its pid now belongs to another process, started at another time
    ],
)
def test_a_stale_run_on_the_head_is_replaced_by_a_new_one(
    tmp_path: Path, pid: Callable[[], int], exit_file: str | None
) -> None:
    repo, head, env = gate_faked(tmp_path)
    common = repo / ".git" / "approvals" / "local-ci"
    common.mkdir(parents=True)
    stale = {"pid": pid(), "since": "Thu Jan  1 00:00:00 1970", "argv": ["local-ci", "--record"]}
    (common / f"{head}.pid").write_text(json.dumps(stale))
    if exit_file:
        (common / f"{head}.exit").write_text(exit_file)
    status = subprocess.run(
        [sys.executable, str(SCRIPTS / "approvals.py"), "local-ci", "--status", head],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert status.returncode == 1  # failed, or ended without an exit code: not running (3)
    run = caller(repo, env, "--record")
    out, _ = run.communicate(timeout=30)
    assert (run.returncode, out.replace(UNBASED, "").splitlines()[0]) == (0, "gate done")
    assert (common / f"{head}.exit").read_text() == "0\n"
    assert (tmp_path / "runs").read_text() == "run\n"


def test_git_ceiling_directories_suppresses_stale_outer_pack_behind_while_keeping_inner_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4770: a ceiling above the script directory stops `pack_behind` from reading a stale outer checkout's
    upstream state while leaving an inner repository discoverable."""
    origin = tmp_path / "origin.git"
    outer = tmp_path / "outer"
    upstream = tmp_path / "upstream"
    git_in(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    committed(outer)
    git_in(outer, "branch", "-M", "main")
    script = outer / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
    script.parent.mkdir(parents=True)
    script.write_text("# v1\n")
    git_in(outer, "add", "-A")
    git_in(outer, "commit", "-qm", "add gatekeeper.py")
    git_in(outer, "remote", "add", "origin", str(origin))
    git_in(outer, "push", "-q", "-u", "origin", "main")

    # Advance origin/main on gatekeeper.py from another clone so `outer` is behind @{upstream}.
    git_in(tmp_path, "clone", "-q", str(origin), str(upstream))
    git_in(upstream, "config", "user.email", "loop@example.com")
    git_in(upstream, "config", "user.name", "loop")
    (upstream / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py").write_text(
        "# v2\n"
    )
    git_in(upstream, "add", "-A")
    git_in(upstream, "commit", "-qm", "update gatekeeper.py")
    git_in(upstream, "push", "-q", "origin", "main")
    git_in(outer, "fetch", "-q", "origin")

    inner = outer / "inner"
    committed(inner)

    monkeypatch.delenv("GIT_CEILING_DIRECTORIES", raising=False)
    warning = approvals.pack_behind(script)
    assert warning is not None and "1 commit(s) changed this script" in warning
    assert Path(git_in(inner, "rev-parse", "--show-toplevel").strip()).resolve() == inner.resolve()

    # Exercise `gate_faked` directly with `SCRIPTS` pointing into the stale outer checkout: removing
    # `GIT_CEILING_DIRECTORIES` from `gate_faked` leaves `pack_behind` warning on `script`.
    monkeypatch.setitem(gate_faked.__globals__, "SCRIPTS", script.parent)
    existing_ceiling = str(tmp_path / "existing-ceiling")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", existing_ceiling)
    faked_root = outer / "faked"
    faked_root.mkdir()
    repo, _, env = gate_faked(faked_root)
    ceilings = env.get("GIT_CEILING_DIRECTORIES", "").split(os.pathsep)
    assert str(script.parents[1]) in ceilings
    assert existing_ceiling in ceilings
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", env["GIT_CEILING_DIRECTORIES"])
    assert approvals.pack_behind(script) is None
    assert Path(git_in(inner, "rev-parse", "--show-toplevel").strip()).resolve() == inner.resolve()
    assert Path(git_in(repo, "rev-parse", "--show-toplevel").strip()).resolve() == repo.resolve()
