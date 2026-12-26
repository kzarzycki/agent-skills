"""gatekeeper.py: a pack tag whose package folder ships a `skills/<name>/` folder with no SKILL.md (a script-only
forwarder, which apm never deploys) is still a pin target when every deployed skill is the tag's, while a real skill
(one with SKILL.md) that the lock leaves out still makes none (#4445)."""

from __future__ import annotations

import pytest
from approvals_harness import (
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)

TAG, TAGGED = "engineering-v0.99.0", "c" * 40
SKILL = ".claude/skills/demo/SKILL.md"
SKILL_SOURCE = "engineering/skills/demo/SKILL.md"
FORWARDER_SOURCE = "engineering/skills/engineering-loop/scripts/approvals.py"
OTHER_SKILL_SOURCE = "engineering/skills/browsing/SKILL.md"
BLOB, TAMPERED = "a" * 40, "e" * 40


def lock(commit: str = TAGGED, ref: str = TAG) -> str:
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
  - .claude/skills/demo
  - {SKILL}
"""


def bump(monkeypatch: pytest.MonkeyPatch, tagged: dict[str, tuple[str, str]]) -> dict[str, object]:
    """A bump to TAG whose lock deploys the one skill `demo`, at BLOB in the head's tree; the tag holds `tagged`."""
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": SKILL, "status": "modified", "sha": BLOB},
    ]
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    manifest = (
        f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
    )

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if at != HEAD:
            return lock("f" * 40, "engineering-v0.1.0") if path == "apm.lock.yaml" else None
        return {"apm.lock.yaml": lock(), "apm.yml": manifest}.get(path)

    monkeypatch.setattr(approvals, "file_at", file_at)
    monkeypatch.setattr(
        approvals,
        "tag_tree",
        lambda repo, tag: (TAGGED, tagged) if repo == approvals.PACK_REPO and tag == TAG else None,
    )
    monkeypatch.setattr(approvals, "tree", lambda _sha: {SKILL: ("100644", BLOB)})
    monkeypatch.setattr(approvals, "repo_tags", lambda _repo: {TAG: TAGGED})
    return pull(files=tuple(found["filename"] for found in changed))


def test_a_script_only_folder_the_lock_leaves_out_is_still_a_pin_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tagged = {SKILL_SOURCE: ("100644", BLOB), FORWARDER_SOURCE: ("100644", BLOB)}
    assert approvals.pin_target(bump(monkeypatch, tagged)) == TAG


def test_a_real_skill_the_lock_leaves_out_is_no_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    tagged = {
        SKILL_SOURCE: ("100644", BLOB),
        FORWARDER_SOURCE: ("100644", BLOB),
        OTHER_SKILL_SOURCE: ("100644", BLOB),
    }
    assert approvals.pin_target(bump(monkeypatch, tagged)) is None


def test_deployed_is_tag_skips_only_a_folder_with_no_skill_md() -> None:
    pairs, packages = [("engineering", ".claude/skills/demo")], ["engineering"]
    placed = {SKILL: ("100644", BLOB)}
    tagged = {SKILL_SOURCE: ("100644", BLOB), FORWARDER_SOURCE: ("100644", BLOB)}
    assert approvals.deployed_is_tag(pairs, packages, tagged, placed)
    # the same folder with a SKILL.md is a skill apm deploys, so a lock that leaves it out fails
    with_skill_md = {**tagged, "engineering/skills/engineering-loop/SKILL.md": ("100644", BLOB)}
    assert not approvals.deployed_is_tag(pairs, packages, with_skill_md, placed)
    # the deployed skill is still checked byte for byte
    assert not approvals.deployed_is_tag(pairs, packages, tagged, {SKILL: ("100644", TAMPERED)})


def test_a_deployed_folder_with_no_skill_md_is_still_checked_whole() -> None:
    """The skip covers only a folder the lock leaves out: one it deploys must be the tag's, file for file."""
    deployed = ".claude/skills/engineering-loop"
    pairs, packages = [("engineering", deployed)], ["engineering"]
    tagged = {
        FORWARDER_SOURCE: ("100644", BLOB),
        "engineering/skills/engineering-loop/scripts/board.py": ("100644", BLOB),
    }
    placed = {f"{deployed}/scripts/approvals.py": ("100644", BLOB)}
    assert not approvals.deployed_is_tag(pairs, packages, tagged, placed)
    placed[f"{deployed}/scripts/board.py"] = ("100644", BLOB)
    assert approvals.deployed_is_tag(pairs, packages, tagged, placed)
