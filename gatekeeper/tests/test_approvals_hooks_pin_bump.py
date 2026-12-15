"""gatekeeper.py: a pack bump whose lock deploys a package folder with no SKILL.md (a hooks-only package, its files
under `.claude/hooks/<package>/`) is a pin target when those files are the tag's byte for byte, and none when one is
tampered with (#4419)."""

from __future__ import annotations

import pytest
from approvals_harness import (
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)

TAG, TAGGED = "engineering-v0.99.0", "c" * 40
SKILL = ".claude/skills/engineering-loop/SKILL.md"
SKILL_SOURCE = "engineering/skills/engineering-loop/SKILL.md"
HOOK = ".claude/hooks/gatekeeper-hooks/hooks/hold_guard.py"
HOOK_SOURCE = "gatekeeper-hooks/hooks/hold_guard.py"
SKILL_BLOB, HOOK_BLOB, TAMPERED = "a" * 40, "b" * 40, "e" * 40


def lock(
    commit: str = TAGGED, ref: str = TAG, hook: str = HOOK, hooks_commit: str | None = None
) -> str:
    return f"""\
lockfile_version: '1'
dependencies:
- repo_url: kzarzycki/agent-skills
  name: engineering
  host: github.com
  resolved_commit: {commit}
  resolved_ref: {ref}
  virtual_path: engineering
  deployed_files:
  - .claude/skills/engineering-loop
  - {SKILL}
- repo_url: kzarzycki/agent-skills
  name: gatekeeper-hooks
  host: github.com
  resolved_commit: {hooks_commit or commit}
  resolved_ref: gatekeeper-hooks-v0.99.0
  virtual_path: gatekeeper-hooks
  deployed_files:
  - {hook}
"""


def change(path: str, sha: str = "e" * 40, status: str = "modified") -> dict[str, str]:
    return {"filename": path, "status": status, "sha": sha}


def bump(
    monkeypatch: pytest.MonkeyPatch,
    *,
    hook_blob: str = HOOK_BLOB,
    placed_hook: str | None = None,
    head_lock: str | None = None,
    extra: tuple[dict[str, str], ...] = (),
    in_diff: bool = True,
) -> dict[str, object]:
    """A bump to TAG whose diff carries the pin files, the skill and (`in_diff`) the hook at `hook_blob`; the head's
    tree holds the hook at `placed_hook` (`hook_blob` when None). Returns the PR node."""
    changed = [change("apm.yml"), change("apm.lock.yaml"), change(SKILL, SKILL_BLOB)]
    if in_diff:
        changed.append(change(HOOK, hook_blob))
    changed += extra
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    manifest = (
        f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
    )

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if at != HEAD:
            return lock("f" * 40, "engineering-v0.1.0") if path == "apm.lock.yaml" else None
        return {"apm.lock.yaml": head_lock or lock(), "apm.yml": manifest}.get(path)

    monkeypatch.setattr(approvals, "file_at", file_at)
    tagged = {SKILL_SOURCE: ("100644", SKILL_BLOB), HOOK_SOURCE: ("100644", HOOK_BLOB)}
    monkeypatch.setattr(
        approvals,
        "tag_tree",
        lambda repo, tag: (TAGGED, tagged) if repo == approvals.PACK_REPO and tag == TAG else None,
    )
    placed = {SKILL: ("100644", SKILL_BLOB), HOOK: ("100644", placed_hook or hook_blob)}
    # each extra file the diff adds or changes is in the head's tree too, so a test reaches the mapping, not a gap
    placed |= {c["filename"]: ("100644", c["sha"]) for c in extra if c["status"] != "removed"}
    monkeypatch.setattr(approvals, "tree", lambda _sha: placed)
    monkeypatch.setattr(approvals, "repo_tags", lambda _repo: {TAG: TAGGED})
    return pull(files=tuple(found["filename"] for found in changed))


def test_a_hooks_package_at_the_tag_is_a_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    assert approvals.pin_target(bump(monkeypatch)) == TAG


def test_a_tampered_hook_in_the_diff_is_no_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    assert approvals.pin_target(bump(monkeypatch, hook_blob=TAMPERED)) is None


def test_a_tampered_hook_outside_the_diff_is_no_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """The head's deployed hook differs from the tag though the diff leaves it alone (a bump that skipped it)."""
    assert approvals.pin_target(bump(monkeypatch, in_diff=False, placed_hook=TAMPERED)) is None


def test_a_hook_under_another_packages_namespace_is_no_pin_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hooks package's lock entry that names another package's folder maps to no file of the tag."""
    other = ".claude/hooks/engineering/hooks/hold_guard.py"
    node = bump(monkeypatch, head_lock=lock(hook=other), extra=(change(other, HOOK_BLOB),))
    assert approvals.pin_target(node) is None


def test_a_file_of_no_known_layout_is_still_no_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    assert approvals.pin_target(bump(monkeypatch, extra=(change(".claude/settings.json"),))) is None


def test_deployed_is_tag_reads_a_package_folder_with_no_skill() -> None:
    pairs = [("engineering", SKILL), ("gatekeeper-hooks", HOOK)]
    packages = ["engineering", "gatekeeper-hooks"]
    tagged = {SKILL_SOURCE: ("100644", SKILL_BLOB), HOOK_SOURCE: ("100644", HOOK_BLOB)}
    placed = {SKILL: ("100644", SKILL_BLOB), HOOK: ("100644", HOOK_BLOB)}
    assert approvals.deployed_is_tag(pairs, packages, tagged, placed)
    assert not approvals.deployed_is_tag(
        pairs, packages, tagged, {**placed, HOOK: ("100644", TAMPERED)}
    )
    # an entry the head's tree lacks, and one the tag lacks
    assert not approvals.deployed_is_tag(pairs, packages, tagged, {SKILL: placed[SKILL]})
    assert not approvals.deployed_is_tag(
        pairs, packages, {SKILL_SOURCE: tagged[SKILL_SOURCE]}, placed
    )
