"""#5650: a failed tag-pin proof names the condition that failed on stderr, once, and passes or fails as before."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)
from test_approvals_pack_lock_indirect_5626 import TAG, TAGGED, bump, lock

PIN = ["apm.yml", "apm.lock.yaml"]
PREFIX = "no tag-pin proof for PR #"


def refused(found: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> str:
    """The one line a refused PR says, however often it is asked."""
    assert approvals.pin_target(found) is None
    assert approvals.pin_target(found) is None
    err = capsys.readouterr().err
    assert err.startswith(f"{PREFIX}{found['number']}: ") and err.count("\n") == 1, err
    return err


def files_at(
    monkeypatch: pytest.MonkeyPatch, path: str, change: Any, *, at_head: bool = True
) -> None:
    """Rewrite what file_at gives for `path` of the PR's head (or base)."""
    real = approvals.file_at

    def file_at(at: str, name: str, repo: str | None = None) -> str | None:
        text = real(at, name, repo)
        if repo is None and name == path and (at == HEAD) == at_head:
            return change(text)
        return text

    monkeypatch.setattr(approvals, "file_at", file_at)


def test_a_passing_proof_says_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.pin_target(bump(monkeypatch)) == TAG
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "indirect,said",
    [
        ({"surprise": 1}, "disallowed key(s) in guards: surprise"),
        ({"depth": 1}, "disallowed `depth` or `resolved_by` value in guards"),
        ({"depth": 2}, "mismatched value(s) in guards: depth"),
        (
            {"deployed_file_hashes": {".claude/skills/other/SKILL.md": "sha256:0"}},
            "guards hashes .claude/skills/other/SKILL.md, which it does not deploy",
        ),
        (
            {"deployed_file_hashes": {".claude/skills/guards/SKILL.md": "sha256:0"}},
            "file hash mismatch: guards's hash of .claude/skills/guards/SKILL.md",
        ),
    ],
)
def test_a_lock_refusal_names_the_key(
    indirect: dict[str, Any],
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    head = lock(TAGGED, TAG, **indirect)
    assert said in refused(bump(monkeypatch, head), capsys)


@pytest.mark.parametrize(
    "path,change,said",
    [
        (
            "apm.yml",
            lambda text: text.replace(TAG, "engineering-v0.98.0"),
            "apm.yml vs apm.lock.yaml pin mismatch",
        ),
        (
            "apm.yml",
            lambda text: text + "scripts:\n  x: y\n",
            "apm.yml changes more than the pack's pin refs: its top-level keys differ",
        ),
        (
            "apm.yml",
            lambda text: text + "    skills: [demo]\n",
            "subset selection mismatch: apm.yml selects other packages or skills than the base's in engineering",
        ),
        (
            "apm.lock.yaml",
            lambda text: text + "surprise: 1\n",
            "mismatched top-level key(s): surprise",
        ),
        ("apm.lock.yaml", lambda _text: "a: 1\n", "has no `engineering` dependency"),
        ("apm.lock.yaml", lambda _text: "a: 1\na: 2\n", "reading the PR's pin failed"),
    ],
)
def test_a_pin_file_refusal_names_the_condition(
    path: str,
    change: Any,
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = bump(monkeypatch)
    files_at(monkeypatch, path, change)
    assert said in refused(found, capsys)


def test_another_commit_than_the_tags_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    monkeypatch.setattr(approvals, "tag_tree", lambda _repo, _tag: ("d" * 40, {}))
    assert f"resolved_commit {TAGGED} is not tag {TAG}'s commit {'d' * 40}" in refused(
        found, capsys
    )


def test_a_vendored_file_off_the_tag_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    path = ".claude/skills/demo/SKILL.md"
    placed = dict(approvals.tree(HEAD)) | {path: ("100644", "1" * 40)}
    monkeypatch.setattr(approvals, "tree", lambda _sha: placed)
    assert f"file hash mismatch: {path}" in refused(found, capsys)


def test_a_pack_file_the_lock_does_not_deploy_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    changed = [{"filename": ".claude/skills/own/SKILL.md", "status": "added", "sha": "e" * 40}]
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    assert "the lock deploys no pack file at .claude/skills/own/SKILL.md" in refused(found, capsys)


def test_a_non_pack_file_is_named_without_a_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bump(monkeypatch)
    found = pull(files=(*PIN, "src/app.py"))
    assert "non-pack files in the diff: src/app.py" in refused(found, capsys)


def test_a_quoted_value_stays_on_one_printable_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bump(monkeypatch)
    err = refused(pull(files=(*PIN, "a\x1b[2J\n::error::" + "x" * 900)), capsys)
    assert "\x1b" not in err and len(err) < 400


@pytest.mark.parametrize(
    "lane,named",
    [({"verifier": "tag-pin"}, True), ({"verifier": "exempt"}, False)],
)
def test_a_file_outside_a_tag_pin_lanes_paths_is_named(
    lane: dict[str, str],
    named: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bump(monkeypatch)
    lanes = [{"branch": "claude/", "paths": PIN, **lane}]
    monkeypatch.setattr(approvals, "settings", lambda _loop: {"bot": lanes})
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: [])
    found = pull(files=(*PIN, "src/app.py")) | {
        "headRefName": "claude/bump",
        "isCrossRepository": False,
        "author": {"login": "someone", "__typename": "User"},
    }
    assert approvals.laning(found, None) is None
    err = capsys.readouterr().err
    assert ("outside the lane's paths: src/app.py" in err) is named
    assert named or err == ""
