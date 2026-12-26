"""gatekeeper.py: apm-copied root LICENSE files in skill folders (#5023) and uncommitted pack installs absent from both
base and head trees (#5024) are accepted by pin_target() and deployed_is_tag() without weakening checks on committed
or tampered files."""

from __future__ import annotations

import pytest
from approvals_harness import (
    BASE,
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)

TAG, TAGGED = "engineering-v0.99.0", "c" * 40
SKILL = ".claude/skills/demo/SKILL.md"
SKILL_SOURCE = "engineering/skills/demo/SKILL.md"
SKILL_LICENSE = ".claude/skills/demo/LICENSE"
SKILL_LICENSE_SOURCE = "engineering/skills/demo/LICENSE"
AGENTS_LICENSE = ".agents/skills/demo/LICENSE"
NESTED_LICENSE = ".claude/skills/demo/sub/LICENSE"
HOOK = ".claude/hooks/guards-hooks/hooks/hold_guard.py"
HOOK_SOURCE = "guards-hooks/hooks/hold_guard.py"
SKILL_BLOB, HOOK_BLOB, LICENSE_BLOB, TAMPERED = "a" * 40, "b" * 40, "d" * 40, "e" * 40


def lock(
    *,
    commit: str = TAGGED,
    ref: str = TAG,
    deployed: tuple[str, ...] = (".claude/skills/demo", SKILL, SKILL_LICENSE),
    hook: str | None = None,
) -> str:
    entries = "\n".join(f"  - {entry}" for entry in deployed)
    text = f"""\
lockfile_version: '1'
dependencies:
- repo_url: kzarzycki/agent-skills
  name: engineering
  host: github.com
  resolved_commit: {commit}
  resolved_ref: {ref}
  virtual_path: engineering
  deployed_files:
{entries}
"""
    if hook:
        text += f"""\
- repo_url: kzarzycki/agent-skills
  name: guards-hooks
  host: github.com
  resolved_commit: {commit}
  resolved_ref: guards-hooks-v0.99.0
  virtual_path: guards-hooks
  deployed_files:
  - {hook}
"""
    return text


def bump(
    monkeypatch: pytest.MonkeyPatch,
    *,
    changed: list[dict[str, str]],
    head_placed: dict[str, tuple[str, str]],
    base_placed: dict[str, tuple[str, str]] | None,
    tagged: dict[str, tuple[str, str]],
    deployed: tuple[str, ...] = (".claude/skills/demo", SKILL, SKILL_LICENSE),
    hook: str | None = None,
) -> dict[str, object]:
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    manifest = (
        f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
    )

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if at != HEAD:
            return (
                lock(commit="f" * 40, ref="engineering-v0.1.0", deployed=deployed, hook=hook)
                if path == "apm.lock.yaml"
                else None
            )
        return {
            "apm.lock.yaml": lock(deployed=deployed, hook=hook),
            "apm.yml": manifest,
        }.get(path)

    monkeypatch.setattr(approvals, "file_at", file_at)
    monkeypatch.setattr(
        approvals,
        "tag_tree",
        lambda repo, tag: (TAGGED, tagged) if repo == approvals.PACK_REPO and tag == TAG else None,
    )
    monkeypatch.setattr(
        approvals,
        "tree",
        lambda sha: base_placed if sha == BASE else head_placed,
    )
    monkeypatch.setattr(approvals, "repo_tags", lambda _repo: {TAG: TAGGED})
    return pull(files=tuple(found["filename"] for found in changed))


def test_skill_license_matching_root_license_is_a_pin_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tagged = {
        "LICENSE": ("100644", LICENSE_BLOB),
        SKILL_SOURCE: ("100644", SKILL_BLOB),
    }
    placed = {
        SKILL: ("100644", SKILL_BLOB),
        SKILL_LICENSE: ("100644", LICENSE_BLOB),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": SKILL, "status": "modified", "sha": SKILL_BLOB},
        {"filename": SKILL_LICENSE, "status": "added", "sha": LICENSE_BLOB},
    ]
    assert (
        approvals.pin_target(
            bump(
                monkeypatch,
                changed=changed,
                head_placed=placed,
                base_placed=placed,
                tagged=tagged,
            )
        )
        == TAG
    )


def test_tampered_skill_license_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    tagged = {
        "LICENSE": ("100644", LICENSE_BLOB),
        SKILL_SOURCE: ("100644", SKILL_BLOB),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": SKILL, "status": "modified", "sha": SKILL_BLOB},
        {"filename": SKILL_LICENSE, "status": "added", "sha": TAMPERED},
    ]
    placed = {
        SKILL: ("100644", SKILL_BLOB),
        SKILL_LICENSE: ("100644", TAMPERED),
    }
    assert (
        approvals.pin_target(
            bump(
                monkeypatch,
                changed=changed,
                head_placed=placed,
                base_placed=placed,
                tagged=tagged,
            )
        )
        is None
    )


def test_skill_license_cases_in_deployed_is_tag() -> None:
    pairs = [("engineering", ".claude/skills/demo")]
    packages = ["engineering"]
    tagged = {
        "LICENSE": ("100644", LICENSE_BLOB),
        SKILL_SOURCE: ("100644", SKILL_BLOB),
    }
    placed = {SKILL: ("100644", SKILL_BLOB), SKILL_LICENSE: ("100644", LICENSE_BLOB)}
    assert approvals.deployed_is_tag(pairs, packages, tagged, placed)
    # .agents root works identically
    assert approvals.deployed_is_tag(
        [("engineering", ".agents/skills/demo")],
        packages,
        tagged,
        {
            ".agents/skills/demo/SKILL.md": ("100644", SKILL_BLOB),
            AGENTS_LICENSE: ("100644", LICENSE_BLOB),
        },
    )
    # missing root LICENSE in tag refuses the copy
    assert not approvals.deployed_is_tag(
        pairs, packages, {SKILL_SOURCE: ("100644", SKILL_BLOB)}, placed
    )
    # nested LICENSE inside a skill subdirectory is not accepted
    assert not approvals.deployed_is_tag(
        pairs,
        packages,
        tagged,
        {SKILL: ("100644", SKILL_BLOB), NESTED_LICENSE: ("100644", LICENSE_BLOB)},
    )
    # when the tag ships its own skill-level LICENSE, that blob wins over root LICENSE
    own_blob = "f" * 40
    with_own = {**tagged, SKILL_LICENSE_SOURCE: ("100644", own_blob)}
    assert not approvals.deployed_is_tag(pairs, packages, with_own, placed)
    assert approvals.deployed_is_tag(
        pairs,
        packages,
        with_own,
        {SKILL: ("100644", SKILL_BLOB), SKILL_LICENSE: ("100644", own_blob)},
    )


def test_uncommitted_pack_bump_is_a_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """A project that does not commit its installed skills or hooks proves a pin-only bump when both trees lack them."""
    tagged = {
        SKILL_SOURCE: ("100644", SKILL_BLOB),
        HOOK_SOURCE: ("100644", HOOK_BLOB),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
    ]
    node = bump(
        monkeypatch,
        changed=changed,
        head_placed={"apm.yml": ("100644", TAMPERED), "apm.lock.yaml": ("100644", TAMPERED)},
        base_placed={"apm.yml": ("100644", "1" * 40), "apm.lock.yaml": ("100644", "2" * 40)},
        tagged=tagged,
        deployed=(".claude/skills/demo", SKILL),
        hook=HOOK,
    )
    assert approvals.pin_target(node) == TAG


def test_uncommitted_pack_still_requires_lock_completeness() -> None:
    """Even with no committed files, a lock that omits a skill the tag ships fails."""
    pairs = [("engineering", ".claude/skills/demo")]
    tagged = {
        SKILL_SOURCE: ("100644", SKILL_BLOB),
        "engineering/skills/other/SKILL.md": ("100644", SKILL_BLOB),
    }
    assert not approvals.deployed_is_tag(pairs, ["engineering"], tagged, {}, {})


def test_removing_committed_pack_file_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A file committed in base and absent in head is NOT treated as an uncommitted install."""
    tagged = {
        SKILL_SOURCE: ("100644", SKILL_BLOB),
        HOOK_SOURCE: ("100644", HOOK_BLOB),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
    ]
    node = bump(
        monkeypatch,
        changed=changed,
        head_placed={"apm.yml": ("100644", TAMPERED), "apm.lock.yaml": ("100644", TAMPERED)},
        base_placed={SKILL: ("100644", SKILL_BLOB), HOOK: ("100644", HOOK_BLOB)},
        tagged=tagged,
        deployed=(".claude/skills/demo", SKILL),
        hook=HOOK,
    )
    assert approvals.pin_target(node) is None


def test_unreadable_base_tree_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    tagged = {SKILL_SOURCE: ("100644", SKILL_BLOB)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
    ]
    node = bump(
        monkeypatch,
        changed=changed,
        head_placed={},
        base_placed=None,
        tagged=tagged,
        deployed=(".claude/skills/demo", SKILL),
    )
    assert approvals.pin_target(node) is None


def test_uncommitted_pack_with_bogus_lock_entry_is_refused() -> None:
    pairs = [("engineering", ".claude/skills/demo"), ("engineering", ".claude/skills/demo/gone.py")]
    tagged = {SKILL_SOURCE: ("100644", SKILL_BLOB)}
    assert not approvals.deployed_is_tag(pairs, ["engineering"], tagged, {}, {})


def test_uncommitted_pack_with_skill_license_is_accepted() -> None:
    pairs = [("engineering", ".claude/skills/demo"), ("engineering", SKILL_LICENSE)]
    tagged = {
        "LICENSE": ("100644", LICENSE_BLOB),
        SKILL_SOURCE: ("100644", SKILL_BLOB),
    }
    assert approvals.deployed_is_tag(pairs, ["engineering"], tagged, {}, {})
    assert not approvals.deployed_is_tag(
        pairs, ["engineering"], {SKILL_SOURCE: ("100644", SKILL_BLOB)}, {}, {}
    )
