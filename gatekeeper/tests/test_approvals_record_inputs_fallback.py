"""approvals.py: a cloud session's fallback record branch carries the pass's inputs key, so two passes of one command
on one tree with other inputs push side by side, and record_ref reads either (#4373)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, git_in

REAL_PUSH = approvals.push_record
REAL_READ = approvals.record_ref
REAL_GIT = approvals.git
INPUTS_A = "a" * 64
INPUTS_B = "b" * 64


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An origin and its clone with one commit on main, built once and copied into each test."""
    root = tmp_path_factory.mktemp("record-inputs")
    origin, clone = root / "origin.git", root / "repo"
    git_in(root, "init", "-q", "--bare", "-b", "main", str(origin))
    git_in(root, "clone", "-q", str(origin), str(clone))
    git_in(clone, "config", "user.email", "loop@example.com")
    git_in(clone, "config", "user.name", "loop")
    git_in(clone, "checkout", "-q", "-b", "main")
    (clone / "a.txt").write_text("a\n")
    git_in(clone, "add", "-A")
    git_in(clone, "commit", "-qm", "base")
    git_in(clone, "push", "-q", "-u", "origin", "main")
    return root


@pytest.fixture
def repo(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copytree(template, tmp_path, dirs_exist_ok=True, symlinks=True)
    clone = tmp_path / "repo"
    git_in(clone, "remote", "set-url", "origin", str(tmp_path / "origin.git"))
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "push_record", REAL_PUSH)
    monkeypatch.setattr(approvals, "record_ref", REAL_READ)
    return clone


@pytest.fixture
def proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cloud session's proxy: a push to a ref outside refs/heads/ is refused (#2821)."""

    def git(*args: str) -> str:
        if args[0] == "push" and any(":refs/loop/" in arg for arg in args):
            raise subprocess.CalledProcessError(1, ["git", *args], "", "refused by the proxy")
        return REAL_GIT(*args)

    monkeypatch.setattr(approvals, "git", git)


def record(repo: Path, **more: Any) -> dict[str, Any]:
    return {
        "head": git_in(repo, "rev-parse", "HEAD").strip(),
        "tree": git_in(repo, "rev-parse", "HEAD^{tree}").strip(),
        "command": "affected-tests --base main",
        "exit": 0,
        "env": {},
        "time": "2026-01-01T00:00:00Z",
        **more,
    }


def origin_refs(repo: Path) -> list[str]:
    return git_in(repo, "ls-remote", "origin", "refs/heads/loop-gate/*", "refs/loop/*").split()[
        1::2
    ]


@pytest.mark.usefixtures("proxy")
def test_two_inputs_on_one_tree_push_as_two_fallback_branches(repo: Path) -> None:
    first = approvals.push_record(record(repo, inputs=INPUTS_A))
    git_in(repo, "commit", "-q", "--allow-empty", "-m", "same tree, other head")
    second = approvals.push_record(record(repo, inputs=INPUTS_B, time="2026-01-01T00:00:09Z"))
    name = approvals.record_name(record(repo)["tree"], record(repo)["command"])
    assert first == f"refs/heads/loop-gate/{name}-{INPUTS_A[:12]}"
    assert second == f"refs/heads/loop-gate/{name}-{INPUTS_B[:12]}"
    assert sorted(origin_refs(repo)) == [first, second]


@pytest.mark.usefixtures("proxy")
def test_record_ref_reads_the_newest_inputs_tailed_branch(repo: Path) -> None:
    approvals.push_record(record(repo, inputs=INPUTS_A))
    git_in(repo, "commit", "-q", "--allow-empty", "-m", "same tree, other head")
    approvals.push_record(record(repo, inputs=INPUTS_B, time="2026-01-01T00:00:09Z"))
    rec = record(repo)
    why: list[str] = []
    found = approvals.record_ref(rec["tree"], rec["command"], {}, why)
    assert found is not None, why
    assert (found["inputs"], found["head"]) == (INPUTS_B, rec["head"])
    assert found["ref"].endswith(f"-{INPUTS_B[:12]}")


def test_record_ref_reads_a_moved_inputs_tailed_ref_and_a_legacy_branch(repo: Path) -> None:
    rec = record(repo, inputs=INPUTS_A)
    name = approvals.record_name(rec["tree"], rec["command"])
    commit = approvals.record_commit(rec)
    # the record workflow moved a tailed branch to refs/loop/gate/; a branch from before #4373 has no tail
    git_in(repo, "push", "-q", "origin", f"{commit}:refs/loop/gate/{name}-{INPUTS_A[:12]}")
    found = approvals.record_ref(rec["tree"], rec["command"], {})
    assert found is not None and found["ref"] == f"refs/loop/gate/{name}-{INPUTS_A[:12]}"
    git_in(repo, "push", "-q", "origin", f":refs/loop/gate/{name}-{INPUTS_A[:12]}")
    git_in(repo, "push", "-q", "origin", f"{commit}:refs/heads/loop-gate/{name}")
    found = approvals.record_ref(rec["tree"], rec["command"], {})
    assert found is not None and found["ref"] == f"refs/heads/loop-gate/{name}"


def test_a_tail_its_inputs_line_does_not_say_counts_for_nothing(repo: Path) -> None:
    rec = record(repo, inputs=INPUTS_A)
    name = approvals.record_name(rec["tree"], rec["command"])
    ref = f"refs/heads/loop-gate/{name}-{INPUTS_B[:12]}"
    git_in(repo, "push", "-q", "origin", f"{approvals.record_commit(rec)}:{ref}")
    why: list[str] = []
    assert approvals.record_ref(rec["tree"], rec["command"], {}, why) is None
    assert why and ref in why[0] and "Inputs:" in why[0]


def test_a_pass_with_no_inputs_and_a_rerun_keep_their_names() -> None:
    name = "f" * 40 + "-" + "0" * 12
    assert approvals.fallback_name(name, {}) == name
    assert approvals.fallback_name(f"{name}-12345678", {"inputs": INPUTS_A}) == f"{name}-12345678"
    assert approvals.RECORD_NAME.fullmatch(approvals.fallback_name(name, {"inputs": INPUTS_A}))


def test_an_inputs_tail_is_no_rerun_to_drop_records(repo: Path) -> None:
    rec = record(repo, inputs=INPUTS_A)
    git_in(repo, "update-ref", "refs/loop/records/x", approvals.record_commit(rec))
    key = approvals.gate_key(rec["command"])
    assert approvals._record_meta("refs/loop/records/x", f"{key}-{INPUTS_A[:12]}") == (
        False,
        INPUTS_A,
        True,
    )
    assert approvals._record_meta("refs/loop/records/x", f"{key}-12345678")[0] is True


def host_push(repo: Path, rec: dict[str, Any]) -> str:
    """A host's push of `rec` to its refs/loop/gate/ name, which a cloud session's proxy refuses."""
    ref = approvals.RECORD_REF.format(approvals.record_name(rec["tree"], rec["command"]))
    git_in(repo, "push", "-q", "origin", f"{approvals.record_commit(rec)}:{ref}")
    return ref


@pytest.mark.usefixtures("proxy")
def test_a_host_record_with_other_inputs_on_another_head_does_not_stop_the_fallback(
    repo: Path,
) -> None:
    host_push(repo, record(repo, inputs=INPUTS_A))
    git_in(repo, "commit", "-q", "--allow-empty", "-m", "same tree, other head")
    ref = approvals.push_record(record(repo, inputs=INPUTS_B, time="2026-01-01T00:00:09Z"))
    assert ref.startswith("refs/heads/loop-gate/") and ref.endswith(f"-{INPUTS_B[:12]}")


@pytest.mark.usefixtures("proxy")
def test_a_host_record_with_other_inputs_on_the_same_head_is_not_this_pass(repo: Path) -> None:
    primary = host_push(repo, record(repo, inputs=INPUTS_A))
    ref = approvals.push_record(record(repo, inputs=INPUTS_B, time="2026-01-01T00:00:09Z"))
    assert ref != primary and ref.endswith(f"-{INPUTS_B[:12]}")
    assert ref in origin_refs(repo)


def test_input_candidates_finds_an_inputs_tailed_fallback_branch(repo: Path) -> None:
    rec = record(repo, inputs=INPUTS_A)
    name = approvals.record_name(rec["tree"], rec["command"])
    git_in(
        repo,
        "push",
        "-q",
        "origin",
        f"{approvals.record_commit(rec)}:refs/heads/loop-gate/{name}-{INPUTS_A[:12]}",
    )
    assert approvals.input_candidates(rec["command"], INPUTS_A) == [rec["tree"]]


@pytest.mark.usefixtures("proxy")
def test_record_ref_with_inputs_skips_a_newer_pass_with_other_inputs(repo: Path) -> None:
    approvals.push_record(record(repo, inputs=INPUTS_A))
    git_in(repo, "commit", "-q", "--allow-empty", "-m", "same tree, other head")
    approvals.push_record(record(repo, inputs=INPUTS_B, time="2026-01-01T00:00:09Z"))
    rec = record(repo)
    found = approvals.record_ref(rec["tree"], rec["command"], {}, inputs=INPUTS_A)
    assert found is not None and found["inputs"] == INPUTS_A


def test_events_reads_an_inputs_tailed_record_as_no_event() -> None:
    path = Path(approvals.__file__).with_name("events.py")
    spec = importlib.util.spec_from_file_location("loop_events_4373", path)
    assert spec is not None and spec.loader is not None
    events = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(events)
    name = "f" * 40 + "-" + "0" * 12 + "-" + INPUTS_A[:12]
    assert events.RECORD_NAME.pattern == approvals.RECORD_NAME.pattern
    assert events.RECORD_NAME.fullmatch(name)
