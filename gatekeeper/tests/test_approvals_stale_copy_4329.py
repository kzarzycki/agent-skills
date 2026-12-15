"""gatekeeper.py: a copy whose record names differ from origin/main's refuses to write a record, so a stale cloud-env
copy cannot lose a green run under a ref main's gate-record never reads (#4329)."""

from __future__ import annotations

import importlib.util
import subprocess

import pytest
from approvals_harness import approvals, writers  # noqa: F401

PATH = approvals.GATEKEEPER_COPIES[0]
MAIN = 'RECORD_BRANCH = "refs/heads/loop-gate/{}"\nRECORD_REF = "refs/loop/gate/{}"\n'


def older(monkeypatch: pytest.MonkeyPatch, module: object) -> None:
    """An older copy: its RECORD_REF is the one main renamed."""
    monkeypatch.setattr(module, "RECORD_REF", "refs/heads/loop-gate/{}")


def main_has(monkeypatch: pytest.MonkeyPatch, text: str | None, module: object = approvals) -> None:
    def git(*args: str) -> str:
        if text is None or args[-1] != f"origin/main:{PATH}":
            raise subprocess.CalledProcessError(128, "git")
        return text

    monkeypatch.setattr(module, "git", git)
    monkeypatch.setattr(module, "forge", lambda *_a: "origin")
    monkeypatch.setattr(module, "default_branch", lambda: "main")
    monkeypatch.setattr(module, "toplevel", lambda: approvals.Path("."))


def test_a_copy_whose_names_match_mains_may_write(monkeypatch: pytest.MonkeyPatch) -> None:
    main_has(monkeypatch, MAIN)
    assert approvals.stale_copy() is None


def test_an_older_copy_refuses_and_names_both(monkeypatch: pytest.MonkeyPatch) -> None:
    main_has(monkeypatch, MAIN)
    older(monkeypatch, approvals)
    why = approvals.stale_copy()
    assert why and "default branch" in why and "gate-record" in why


def test_no_copy_in_main_refuses_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    main_has(monkeypatch, None)
    older(monkeypatch, approvals)
    assert approvals.stale_copy() is None


def test_push_record_refuses_before_pushing(monkeypatch: pytest.MonkeyPatch) -> None:
    # the harness stubs push_record on `approvals`, so the real one is read from a fresh load of the script
    spec = importlib.util.spec_from_file_location("approvals_real", approvals.__file__)
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    pushed: list[str] = []
    monkeypatch.setattr(real, "stale_copy", lambda: "stale")
    monkeypatch.setattr(real, "record_commit", lambda _r: pushed.append("commit") or "x")
    record = {"tree": "a" * 40, "command": "mise run gate", "time": "2026-01-01T00:00:00Z"}
    with pytest.raises(real.Refused, match="stale"):
        real.push_record(record)
    assert pushed == []


def test_a_default_branch_other_than_main_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    # F2 of the pass-2 verdict: the branch name was hardcoded, so on `master` the guard passed in silence
    seen: list[str] = []

    def git(*args: str) -> str:
        seen.append(args[-1])
        return MAIN

    monkeypatch.setattr(approvals, "git", git)
    monkeypatch.setattr(approvals, "forge", lambda *_a: "upstream")
    monkeypatch.setattr(approvals, "default_branch", lambda: "master")
    monkeypatch.setattr(approvals, "toplevel", lambda: approvals.Path("."))
    older(monkeypatch, approvals)
    assert approvals.stale_copy()
    assert seen[0] == f"upstream/master:{PATH}"


def shim() -> object:
    """approvals.py loaded by path, as `approvals.py ... --record` runs: it execs gatekeeper.py in its own globals."""
    path = approvals.Path(approvals.__file__).with_name("approvals.py")
    spec = importlib.util.spec_from_file_location("approvals_shim", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_approvals_shim_with_mains_names_may_write(monkeypatch: pytest.MonkeyPatch) -> None:
    # #4406: the names were read from __file__, the shim's, which defines none, so every --record through it refused
    module = shim()
    main_has(monkeypatch, MAIN, module)
    assert module.stale_copy() is None


def test_the_approvals_shim_still_refuses_an_older_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    module = shim()
    main_has(monkeypatch, MAIN, module)
    older(monkeypatch, module)
    assert module.stale_copy()
