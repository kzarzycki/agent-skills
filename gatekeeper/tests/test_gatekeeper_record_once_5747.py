"""One evaluation of a head's gate records lists origin once and reads the records through one git process (#5747).
Git is counted by a `git` on PATH that logs its arguments, so a call that goes round `gatekeeper.git` counts too."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md
from approvals_repos import git_in
from test_gatekeeper_fetch_perf_5583 import _init_origin_and_clones, _push_fake_record

STEPS = ("lint", "unit", "docs", "types", "build")
KEYED = ("docs", "types")  # keyed by app.py's content, so found on another tree


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A clone at a head whose policy has five gate steps, and an origin holding: `lint` and `unit` on the head's tree,
    `docs` on an older tree with the same inputs, `types` there with other inputs only, `build` under another env, and
    twelve more `docs` records. The clone holds none of the record commits. `asked(verb)` is the logged git calls."""
    origin, pusher, reader = _init_origin_and_clones(tmp_path)
    policy = "loop:\n  gate_steps:\n" + "".join(
        f"    - name: {name}\n      command: run-{name}\n      where: any\n"
        + ("      paths: [app.py]\n" if name in KEYED else "")
        for name in STEPS
    )
    monkeypatch.setattr(
        approvals, "project", lambda: (None, approvals.Policy(gatekeeper_md(policy)))
    )

    def commit(files: dict[str, str]) -> tuple[str, str]:
        for name, text in files.items():
            (pusher / name).write_text(text)
        git_in(pusher, "add", "-A")
        git_in(pusher, "commit", "-qm", "change")
        git_in(pusher, "push", "-q", "origin", "HEAD:refs/heads/main")
        return tuple(git_in(pusher, "rev-parse", "HEAD", "HEAD^{tree}").split())  # type: ignore[return-value]

    old, old_tree = commit({"app.py": "v = 1\n", "other.txt": "old\n"})
    head, tree = commit({"other.txt": "new\n"})
    git_in(reader, "fetch", "-q", "origin")
    git_in(reader, "checkout", "-q", "--detach", head)
    monkeypatch.chdir(reader)
    plan = {step["name"]: step for step in approvals.gate_plan()}
    key, types_key = (approvals.inputs_key(tree, plan[name]) for name in KEYED)
    assert key and key == approvals.inputs_key(old_tree, plan["docs"])

    def push(name: str, on: tuple[str, str], env: dict[str, str] | None = None, **kw: Any) -> str:
        return _push_fake_record(
            pusher, head=on[0], tree=on[1], command=f"run-{name}", env=env or {}, **kw
        )[0]

    refs = {
        "lint": push("lint", (head, tree)),
        "unit": push("unit", (head, tree)),
        "docs": push("docs", (old, old_tree), inputs=key),
    }
    push("types", (old, old_tree), inputs="f" * 40)
    push("build", (head, tree), {"OTHER": "1"})
    for at in range(12):
        other = commit({"app.py": f"v = {at + 2}\n"})
        push("docs", other, inputs=f"{at:040x}", when=1_700_000_100 + at)

    log, shim = tmp_path / "git.log", tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\necho "$*" >> {log}\nexec {shutil.which("git")} "$@"\n')
    shim.chmod(0o755)
    log.touch()
    monkeypatch.setenv("PATH", str(shim.parent), prepend=":")

    def asked(verb: str) -> list[str]:
        return [line for line in log.read_text().splitlines() if verb in line.split()]

    return {
        "origin": origin,
        "head": head,
        "tree": tree,
        "old": (old, old_tree),
        "key": key,
        "types_key": types_key,
        "refs": refs,
        "push": push,
        "asked": asked,
        "forget": lambda: log.write_text(""),
    }


def test_a_gate_record_of_many_steps_lists_origin_once_and_reads_through_one_process(
    world: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    head, tree, refs, key = (world[name] for name in ("head", "tree", "refs", "types_key"))
    assert approvals.main(["gate-record", head]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(STEPS)
    for line, name in zip(lines, ("lint", "unit")):
        assert line.startswith("recorded: ") and f"as {refs[name]} at " in line
    assert lines[2].startswith("recorded by inputs: ") and f"as {refs['docs']} at " in lines[2]
    assert lines[3] == (
        f"no record of `run-types` with inputs {key} on tree {tree}: run it"
        f" (origin holds no record branch of it with the inputs key {key})"
    )
    assert lines[4].startswith(f"no record of `run-build` on tree {tree}: run it (")
    assert "the env the gate runs under now" in lines[4]
    assert len(world["asked"]("ls-remote")) == 1
    assert len(world["asked"]("cat-file")) == 1

    # again, with every record commit in the clone: the same answer, and nothing fetched
    world["forget"]()
    assert approvals.main(["gate-record", head]) == 1
    assert capsys.readouterr().out.splitlines() == lines
    assert len(world["asked"]("ls-remote")) == 1
    assert len(world["asked"]("cat-file")) == 1
    assert world["asked"]("fetch") == []


def test_a_gate_record_inside_an_evaluation_reads_that_evaluations_listing(
    world: dict[str, Any],
) -> None:
    with approvals.record_listing_scope():
        assert approvals.record_listing(f"{world['tree']}-*")
        assert approvals.gate_record(world["head"], []) == 1
        assert approvals.gate_record(world["head"], ["run-lint"]) == 0
        assert approvals.reruns(world["tree"]) == []
    assert len(world["asked"]("ls-remote")) == 1
    assert len(world["asked"]("cat-file")) == 1
    assert approvals._RECORD_LISTING_CACHE.get() is None and approvals._COMMIT_READER.get() is None


def test_an_unreadable_origin_is_said_for_each_step_and_is_asked_again(
    world: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    away = world["origin"].with_name("away.git")
    with approvals.record_listing_scope():
        world["origin"].rename(away)
        assert approvals.gate_record(world["head"], []) == 1
        lines = capsys.readouterr().out.splitlines()
        assert len(lines) == len(STEPS)
        assert all(line.startswith("no record of `run-") for line in lines)
        assert all(approvals.UNREADABLE in line for line in lines)
        # a failure is no listing: once origin answers, the same evaluation reads it
        away.rename(world["origin"])
        assert approvals.gate_record(world["head"], ["run-lint"]) == 0


def test_a_push_and_a_delete_are_seen_by_the_next_read_of_the_same_evaluation(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    head, tree, (old, old_tree), key = (world[name] for name in ("head", "tree", "old", "key"))
    monkeypatch.setattr(approvals, "stale_copy", lambda: None)
    passed = {"exit": 0, "env": {}, "time": "2026-01-01T00:00:00Z"}
    with approvals.record_listing_scope():
        assert approvals.record_ref(tree, "run-new", {}) is None
        assert approvals.input_candidates("run-types", key) == []
        approvals.push_record({"head": head, "tree": tree, "command": "run-new", **passed})
        approvals.push_record(
            {"head": head, "tree": tree, "command": "run-types", "inputs": key, **passed}
        )
        assert approvals.record_ref(tree, "run-new", {}) is not None
        assert approvals.input_candidates("run-types", key) == [tree]
        assert approvals.input_candidates("run-docs", key) == [old_tree]
        monkeypatch.setattr(approvals, "open_heads", list)
        monkeypatch.setattr(approvals, "live_input_keys", lambda *_a, **_kw: set())
        approvals.drop_records([head, old])
        assert approvals.record_ref(tree, "run-new", {}) is None
        assert approvals.input_candidates("run-docs", key) == []


def test_a_record_that_moved_since_the_listing_is_listed_again(world: dict[str, Any]) -> None:
    """The record workflow moves a cloud session's branch to refs/loop/gate/: a read that finds the old name gone says
    so, and the next one reads the new name."""
    origin, ref = world["origin"], world["refs"]["lint"]
    branch = approvals.RECORD_BRANCH.format(ref.rsplit("/", 1)[1])
    commit = git_in(origin, "rev-parse", ref).strip()
    git_in(origin, "update-ref", branch, commit)
    git_in(origin, "update-ref", "-d", ref)
    with approvals.record_listing_scope():
        assert approvals.record_listing(f"{world['tree']}-*")
        git_in(origin, "update-ref", ref, commit)
        git_in(origin, "update-ref", "-d", branch)
        why: list[str] = []
        assert approvals.record_ref(world["tree"], "run-lint", {}, why) is None
        assert len(why) == 1 and approvals.UNREADABLE in why[0]
        found = approvals.record_ref(world["tree"], "run-lint", {})
        assert found is not None and found["ref"] == ref


def test_outside_an_evaluation_only_the_asked_names_are_listed(world: dict[str, Any]) -> None:
    name = approvals.record_name(world["tree"], "run-lint")
    assert approvals.record_ref(world["tree"], "run-lint", {}) is not None
    (listed,) = world["asked"]("ls-remote")
    assert approvals.RECORD_REF.format(name) in listed.split()
    assert approvals.RECORD_REF.format("*") not in listed.split()


def test_the_reader_finds_a_commit_fetched_after_it_started_and_survives_its_process(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = git_in(world["origin"], "rev-parse", world["refs"]["lint"]).strip()
    show: Callable[[], str] = lambda: git_in(Path.cwd(), "cat-file", "commit", commit)
    with approvals.commit_reader() as reader:
        assert reader.read(world["tree"]) is None  # a tree is no commit
        assert reader.read(commit) is None
        git_in(Path.cwd(), "fetch", "-q", "origin", world["refs"]["lint"])
        assert reader.read(commit) == show()
        assert len(world["asked"]("--batch")) == 1
        reader.process.kill()
        reader.process.wait()
        assert approvals.commit_text(commit) == show()  # git itself is asked where the process died
        assert reader.read(commit) == show()
        other = tmp_path / "other"
        other.mkdir()
        git_in(other, "init", "-q")
        monkeypatch.chdir(other)
        assert reader.read(commit) is None  # another checkout's store, not the first one's
        process = reader.process
    assert process.poll() is not None
