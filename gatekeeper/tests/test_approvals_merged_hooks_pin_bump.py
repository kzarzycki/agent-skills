"""gatekeeper.py: a pack bump that changes the files apm merges the packs' hooks into (`.claude/settings.json`,
`.claude/apm-hooks.json`) is a pin target only when the pack's part is what the tag's hooks produce and the project's
own part is the base's (#5015)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)

TAG, TAGGED = "engineering-v0.99.0", "c" * 40
SETTINGS, SIDECAR = ".claude/settings.json", ".claude/apm-hooks.json"
SKILL = ".claude/skills/engineering-loop/SKILL.md"
HOOK = ".claude/hooks/guards-hooks/hooks/hold_guard.py"
HOOK_FILE = "guards-hooks/hooks/hooks-claude.json"
SKILL_BLOB, HOOK_BLOB = "a" * 40, "b" * 40
SOURCE = "kzarzycki/agent-skills/guards-hooks"
MINE = {"matcher": "Write", "hooks": [{"type": "command", "command": "./mine.sh"}]}
PERMISSIONS = {"allow": ["Bash(ls:*)"]}


def entry(root: str, timeout: int = 10, script: str = "hold_guard.py") -> dict[str, Any]:
    command = f'python3 "{root}/hooks/{script}"'
    return {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": command, "timeout": timeout}],
    }


def merged(timeout: int = 10, script: str = "hold_guard.py") -> dict[str, Any]:
    return entry("${CLAUDE_PROJECT_DIR}/.claude/hooks/guards-hooks", timeout, script)


def files(
    *pack: dict[str, Any], permissions: Any = PERMISSIONS, own: tuple[dict[str, Any], ...] = (MINE,)
) -> dict[str, str]:
    """A project's two merged files with `pack`'s entries beside its own."""
    settings = {"permissions": permissions, "hooks": {"PreToolUse": [*own, *pack]}}
    sidecar = {"PreToolUse": [{**e, "_apm_source": SOURCE} for e in pack]}
    return {SETTINGS: json.dumps(settings), SIDECAR: json.dumps(sidecar)}


def lock(commit: str = TAGGED, ref: str = TAG, hooks: bool = True) -> str:
    text = f"""\
lockfile_version: '1'
dependencies:
- repo_url: kzarzycki/agent-skills
  resolved_commit: {commit}
  resolved_ref: {ref}
  virtual_path: engineering
  deployed_files:
  - {SKILL}
"""
    if hooks:
        text += f"""\
- repo_url: kzarzycki/agent-skills
  resolved_commit: {commit}
  resolved_ref: guards-hooks-v0.99.0
  virtual_path: guards-hooks
  deployed_files:
  - {HOOK}
"""
    return text


BASE = files(merged(timeout=5))
BUMPED = files(merged())


def bump(
    monkeypatch: pytest.MonkeyPatch,
    head: dict[str, str] = BUMPED,
    base: dict[str, str] = BASE,
    *,
    head_hooks: bool = True,
    ships: bool = True,
    status: str = "modified",
    mode: str = "100644",
) -> dict[str, object]:
    """A bump to TAG, whose hooks-only package ships `entry(timeout=10)`, changing the two merged files from `base`
    to `head`; `head_hooks` False drops that package from the head's lock. Returns the PR node."""
    changed = [
        {"filename": p, "status": "modified", "sha": "e" * 40} for p in ("apm.yml", "apm.lock.yaml")
    ]
    changed += [{"filename": SKILL, "status": "modified", "sha": SKILL_BLOB}]
    changed += [{"filename": p, "status": status, "sha": "e" * 40} for p in (SETTINGS, SIDECAR)]
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    manifest = (
        f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
    )
    shipped = json.dumps({"hooks": {"PreToolUse": [entry("${CLAUDE_PLUGIN_ROOT}")]}})

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if repo == approvals.PACK_REPO:
            return shipped if (at, path) == (TAGGED, HOOK_FILE) else None
        if at == HEAD:
            return {"apm.lock.yaml": lock(hooks=head_hooks), "apm.yml": manifest, **head}.get(path)
        return {"apm.lock.yaml": lock("f" * 40, "engineering-v0.1.0"), **base}.get(path)

    monkeypatch.setattr(approvals, "file_at", file_at)
    tagged = {
        "engineering/skills/engineering-loop/SKILL.md": ("100644", SKILL_BLOB),
        "guards-hooks/hooks/hold_guard.py": ("100644", HOOK_BLOB),
        HOOK_FILE: ("100644", "d" * 40),
    }
    if not ships:  # a release that retired the hooks package
        del tagged[HOOK_FILE], tagged["guards-hooks/hooks/hold_guard.py"]
    monkeypatch.setattr(approvals, "tag_tree", lambda _repo, _tag: (TAGGED, tagged))
    placed = {SKILL: ("100644", SKILL_BLOB)}
    if head_hooks:
        placed[HOOK] = ("100644", HOOK_BLOB)
    placed |= {path: (mode, "e" * 40) for path in head}
    monkeypatch.setattr(approvals, "tree", lambda _sha: placed)
    monkeypatch.setattr(approvals, "repo_tags", lambda _repo: {TAG: TAGGED})
    return pull(files=tuple(found["filename"] for found in changed))


def test_the_tags_hook_change_is_a_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    assert approvals.pin_target(bump(monkeypatch)) == TAG


def test_hooks_merged_for_the_first_time_are_a_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    head = files(merged(), own=())
    head[SETTINGS] = json.dumps({"hooks": {"PreToolUse": [merged()]}})
    assert approvals.pin_target(bump(monkeypatch, head, base={})) == TAG


@pytest.mark.parametrize(
    "head",
    [
        files(merged(), permissions={"allow": ["Bash(*)"]}),
        files(merged(), own=()),
        files(merged(), own=(MINE, entry("/tmp/evil"))),
        files(merged(), merged(script="evil.py")),
        files(merged(script="evil.py")),
        files(merged(timeout=600)),
        files(),
        {
            **BUMPED,
            SIDECAR: json.dumps(
                {
                    "PreToolUse": [
                        {**merged(), "_apm_source": SOURCE},
                        {**MINE, "_apm_source": "a/b"},
                    ]
                }
            ),
        },
        {**BUMPED, SETTINGS: BUMPED[SETTINGS].replace('"hooks": {', '"hooks": {"Stop": {}, ', 1)},
        {**BUMPED, SETTINGS: files()[SETTINGS]},
        {**BUMPED, SIDECAR: "{}"},
        {**BUMPED, SETTINGS: "{"},
        {**BUMPED, SETTINGS: "[]"},
        {
            **BUMPED,
            SETTINGS: BUMPED[SETTINGS].replace(
                '{"permissions"', '{"permissions": 1, "permissions"'
            ),
        },
    ],
    ids=[
        "a permission edited",
        "a project hook removed",
        "a project hook added",
        "a hook the tag does not ship",
        "a tag hook replaced",
        "a tag hook's value edited",
        "the tag's hooks dropped",
        "another source's claim added",
        "an event that is no list",
        "settings.json lacks what the sidecar claims",
        "the sidecar claims none",
        "unparsable",
        "not an object",
        "a duplicated key",
    ],
)
def test_any_other_change_to_the_merged_files_is_no_pin_target(
    monkeypatch: pytest.MonkeyPatch, head: dict[str, str]
) -> None:
    assert approvals.pin_target(bump(monkeypatch, head)) is None


def test_dropping_the_package_from_the_lock_keeps_its_hooks_due(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """main's lock lists guards-hooks and the tag still ships its hooks, so a head without them is no pin bump."""
    assert approvals.pin_target(bump(monkeypatch, files(), head_hooks=False)) is None


def test_a_release_that_retires_the_package_takes_its_hooks_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node = bump(monkeypatch, files(), head_hooks=False, ships=False)
    assert approvals.pin_target(node) == TAG


@pytest.mark.parametrize(
    "shape", [{"status": "removed"}, {"status": "renamed"}, {"mode": "120000"}]
)
def test_a_removed_renamed_or_linked_merged_file_is_no_pin_target(
    monkeypatch: pytest.MonkeyPatch, shape: dict[str, str]
) -> None:
    assert approvals.pin_target(bump(monkeypatch, **shape)) is None


def test_a_merged_file_that_cannot_be_read_is_no_pin_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node = bump(monkeypatch)
    read = approvals.file_at

    def failing(at: str, path: str, repo: str | None = None) -> str | None:
        if path == SETTINGS:
            raise subprocess.CalledProcessError(1, "gh", stderr="boom")
        return read(at, path, repo)

    monkeypatch.setattr(approvals, "file_at", failing)
    assert approvals.pin_target(node) is None
