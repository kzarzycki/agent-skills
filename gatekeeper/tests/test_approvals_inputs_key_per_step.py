"""approvals.py: a gate step's inputs key holds its own execution and the files it reads, never a sibling step or how
its `paths` are written (#5244)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md, git_in

Steps = dict[str, dict[str, Any]]
STEPS: Steps = {
    "a": {"command": "true a", "where": "any", "paths": ["app/**"]},
    "b": {"command": "true b", "where": "any", "paths": ["ios/**"]},
}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A checkout holding two files under app/ and one under ios/; its tree."""
    git_in(tmp_path, "init", "-q")
    git_in(tmp_path, "config", "user.email", "loop@example.com")
    git_in(tmp_path, "config", "user.name", "loop")
    for name in ("app/main.py", "app/util.py", "ios/App.swift"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(name)
    git_in(tmp_path, "add", "-A")
    git_in(tmp_path, "commit", "-qm", "files")
    monkeypatch.chdir(tmp_path)
    return git_in(tmp_path, "rev-parse", "HEAD^{tree}").strip()


def key(monkeypatch: pytest.MonkeyPatch, tree: str, **changes: dict[str, Any]) -> str:
    """Step `a`'s inputs key on `tree` under STEPS with `changes`, each a step's fields to replace."""
    rows = "".join(
        f"    - name: {name}\n" + "".join(f"      {k}: {v!r}\n" for k, v in step.items())
        for name, step in ((n, s | changes.get(n, {})) for n, s in STEPS.items())
    )
    text = gatekeeper_md(f"loop:\n  gate_steps:\n{rows}")
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(text)))
    found = approvals.inputs_key(tree, approvals.gate_plan()[0])
    assert found is not None
    return found


@pytest.mark.parametrize(
    "sibling",
    [
        {"paths": ["ios/**", "app/**"]},
        {"command": "true other"},
        {"command": "TIER=1 true b"},
        {"where": "host"},
    ],
)
def test_editing_a_sibling_step_keeps_the_key(
    repo: str, monkeypatch: pytest.MonkeyPatch, sibling: dict[str, Any]
) -> None:
    assert key(monkeypatch, repo, b=sibling) == key(monkeypatch, repo)


@pytest.mark.parametrize(
    "paths",
    [
        ["app/**", "app/main.py"],
        ["app/util.py", "app/main.py"],
        ["app/**", "nothing/**"],
    ],
)
def test_globs_that_match_the_same_files_keep_the_key(
    repo: str, monkeypatch: pytest.MonkeyPatch, paths: list[str]
) -> None:
    assert key(monkeypatch, repo, a={"paths": paths}) == key(monkeypatch, repo)


def test_a_glob_that_matches_a_new_file_changes_the_key(
    repo: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    wider = {"paths": ["app/**", "ios/**"]}
    assert key(monkeypatch, repo, a=wider) != key(monkeypatch, repo)


@pytest.mark.parametrize(
    "own", [{"command": "true other"}, {"command": "TIER=1 true a"}, {"where": "linux"}]
)
def test_changing_how_the_step_runs_changes_the_key(
    repo: str, monkeypatch: pytest.MonkeyPatch, own: dict[str, Any]
) -> None:
    assert key(monkeypatch, repo, a=own) != key(monkeypatch, repo)
