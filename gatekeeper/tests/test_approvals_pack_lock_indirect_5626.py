"""#5626: pin_target() accepts the `depth` and `resolved_by` apm 0.33.0 writes on indirect pack packages, and says on
stderr which read of the pack's repository failed."""

from __future__ import annotations

import hashlib
import subprocess
from typing import Any

import pytest
import yaml
from approvals_harness import (
    HEAD,
    approvals,
    pull,
    writers,  # noqa: F401
)

TAG, TAGGED, OLD = "engineering-v0.99.0", "c" * 40, "f" * 40
BLOB = "a" * 40
TEXT = "# skill\n"
# each package with its depth, as apm 0.33.0 locked `engineering`: none on the direct one
PACKAGES = {"engineering": 1, "gatekeeper": 2, "guards": 3}
SKILLS = {"engineering": "demo", "gatekeeper": "gatekeeper", "guards": "guards"}
TAGGED_FILES = {f"{p}/skills/{s}/SKILL.md": ("100644", BLOB) for p, s in SKILLS.items()}
PLACED = {f".claude/skills/{s}/SKILL.md": ("100644", BLOB) for s in SKILLS.values()}
MANIFEST = "dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n    ref: {}\n"


def lock(commit: str, tag: str, **indirect: Any) -> str:
    """apm 0.33.0's lock, its keys in its order; `indirect` overrides `guards`' entry."""
    version = tag.removeprefix("engineering-v")
    deps = []
    for name, depth in PACKAGES.items():
        skill = SKILLS[name]
        path = f".claude/skills/{skill}/SKILL.md"
        dep: dict[str, Any] = {
            "repo_url": approvals.PACK_REPO,
            "name": name,
            "host": "github.com",
            "resolved_commit": commit,
            "resolved_ref": tag if depth == 1 else f"{name}-v{version}",
            "version": version,
            "virtual_path": name,
            "is_virtual": True,
        }
        if depth > 1:
            dep |= {"depth": depth, "resolved_by": approvals.PACK_REPO}
        dep |= {
            "package_type": "skill_bundle",
            "deployed_files": [f".claude/skills/{skill}", path],
            "deployed_file_hashes": {path: f"sha256:{hashlib.sha256(TEXT.encode()).hexdigest()}"},
        }
        if depth > 1:
            dep["skill_subset"] = [skill]
        if name == "guards":
            dep |= indirect
        deps.append(dep)
    return yaml.safe_dump(
        {"lockfile_version": "1", "apm_version": "0.33.0", "dependencies": deps}, sort_keys=False
    )


def failed(*_args: Any, **_kwargs: Any) -> Any:
    raise subprocess.CalledProcessError(1, ["gh"], stderr="gh: HTTP 403:\nnot accessible")


def bump(
    monkeypatch: pytest.MonkeyPatch,
    head: str | None = None,
    *,
    ref: str = TAG,
) -> dict[str, object]:
    head = head or lock(TAGGED, TAG)
    changed = [
        {"filename": name, "status": "modified", "sha": "e" * 40}
        for name in ("apm.yml", "apm.lock.yaml")
    ]

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        if repo == approvals.PACK_REPO:
            return TEXT
        if path == "apm.yml":
            return MANIFEST.format(ref if at == HEAD else "engineering-v0.1.0")
        return head if at == HEAD else lock(OLD, "engineering-v0.1.0")

    monkeypatch.setattr(approvals, "DEPRECATED", set())  # what has been said already, per run
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: changed)
    monkeypatch.setattr(approvals, "file_at", file_at)
    monkeypatch.setattr(approvals, "tag_tree", lambda _repo, _tag: (TAGGED, TAGGED_FILES))
    monkeypatch.setattr(approvals, "tree", lambda _sha: PLACED)
    monkeypatch.setattr(approvals, "repo_tags", lambda _repo: {TAG: TAGGED})
    return pull(files=("apm.yml", "apm.lock.yaml"))


def test_indirect_packages_are_a_pin_target(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.pin_target(bump(monkeypatch)) == TAG
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "indirect",
    [
        {"depth": 1},
        {"depth": 3.0},
        {"depth": "3"},
        {"depth": None},
        {"depth": 2},  # valid, but not what main locked
        {"resolved_by": "someone/else"},
        {"resolved_by": None},
    ],
)
def test_an_unexpected_depth_or_parent_is_refused(
    indirect: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert approvals.pin_target(bump(monkeypatch, lock(TAGGED, TAG, **indirect))) is None


@pytest.mark.parametrize(
    "indirect", [{"depth": 1}, {"depth": 3.0}, {"resolved_by": "someone/else"}]
)
def test_a_bad_value_is_refused_with_no_base_lock_to_compare(indirect: dict[str, Any]) -> None:
    """The values are judged on their own, not only against main's."""
    head = lock(TAGGED, TAG, deployed_files=[], deployed_file_hashes={}, **indirect)
    good = lock(TAGGED, TAG, deployed_files=[], deployed_file_hashes={})
    args = (TAGGED, TAG, TAG, {}, set())
    head_only = [yaml.safe_load(text) for text in (head, good)]
    for data in head_only:
        data["dependencies"] = data["dependencies"][-1:]  # `guards` alone
    bad, fine = (yaml.safe_dump(data) for data in head_only)
    assert approvals._lock_only_bumps_pack(None, fine, *args)
    assert not approvals._lock_only_bumps_pack(None, bad, *args)


@pytest.mark.parametrize(
    "name,read,ref",
    [
        ("tag_tree", f"tag {TAG}", TAG),
        ("repo_tags", "the tags", TAGGED),
        ("file_at", "engineering/skills/demo/SKILL.md", TAG),
    ],
)
def test_a_failed_pack_read_is_named_once(
    name: str,
    read: str,
    ref: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    head = lock(TAGGED, TAG).replace(f"resolved_ref: {TAG}", f"resolved_ref: {ref}")
    found = bump(monkeypatch, head, ref=ref)
    real = getattr(approvals, name)

    def broken(*args: Any, **kwargs: Any) -> Any:
        if name == "file_at" and kwargs.get("repo") != approvals.PACK_REPO:
            return real(*args, **kwargs)
        return failed()

    monkeypatch.setattr(approvals, name, broken)
    assert approvals.pin_target(found) is None
    assert approvals.pin_target(found) is None
    assert capsys.readouterr().err == (
        f"no tag-pin proof: reading {read} of {approvals.PACK_REPO} failed:"
        " gh: HTTP 403: not accessible\n"
    )


def test_a_tag_that_reads_as_absent_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """GitHub answers a repository the token cannot see with Not Found, which tag_tree gives as None."""
    found = bump(monkeypatch)
    monkeypatch.setattr(approvals, "tag_tree", lambda _repo, _tag: None)
    assert approvals.pin_target(found) is None
    assert f"reading tag {TAG} of {approvals.PACK_REPO} failed: nothing readable" in (
        capsys.readouterr().err
    )


def test_a_failed_hook_read_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hooks = "guards-hooks/hooks/hooks.json"

    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        return failed() if repo else None

    monkeypatch.setattr(approvals, "DEPRECATED", set())
    monkeypatch.setattr(approvals, "file_at", file_at)
    assert not approvals.merged_hooks_are_tag(
        OLD, HEAD, ["guards-hooks"], TAGGED, {hooks: ("100644", BLOB)}
    )
    assert f"reading {hooks} of {approvals.PACK_REPO} failed: gh: HTTP 403" in (
        capsys.readouterr().err
    )
