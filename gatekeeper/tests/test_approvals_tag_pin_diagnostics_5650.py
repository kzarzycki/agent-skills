"""#5650: a failed tag-pin proof names the condition that failed on stderr, once, and passes or fails as before."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from approvals_harness import (
    BASE,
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


# one case per refusal of the helpers the proof calls

REPO = approvals.PACK_REPO
ENG = f"{REPO}/engineering"
OLD_REF = "engineering-v0.1.0"
BLOB = "a" * 40
SKILL = ".claude/skills/s/SKILL.md"
TAGGED_SKILL = {"engineering/skills/s/SKILL.md": ("100644", BLOB)}


def said(result: bool) -> str:
    assert result is False
    return str(approvals.PIN_WHY[0])


@pytest.fixture(autouse=True)
def no_reason_yet() -> None:
    approvals.PIN_WHY.clear()


def manifest(*apm: Any, **top: Any) -> str:
    return yaml.safe_dump({"dependencies": {"apm": list(apm)}, **top})


def entry(ref: str = TAG, **more: Any) -> dict[str, Any]:
    return {"git": ENG, "ref": ref, **more}


@pytest.mark.parametrize(
    "base,head,why",
    [
        (None, "- a\n", "it is not a mapping"),
        (None, "dependencies: 1\n", "`dependencies` is not a mapping"),
        (None, "dependencies: {apm: 1}\n", "`dependencies.apm` is not a list"),
        (None, manifest(entry(), name="x"), "holds more than `dependencies.apm`"),
        (None, manifest(entry(extra=1)), "keys other than git, ref, skills"),
        (None, manifest("other/pack#v1"), "names no pack"),
        (None, manifest(entry(OLD_REF)), f"pins engineering at {OLD_REF}"),
        ("- a\n", manifest(entry()), "the base's apm.yml is not a mapping"),
        (manifest(), manifest(entry(), name="x"), "its top-level keys differ"),
        ("dependencies: 1\n", manifest(entry()), "the base's `dependencies` is not a mapping"),
        (manifest(), "dependencies: {apm: [], mcp: 1}\n", "differs outside `apm`"),
        (manifest(), manifest(entry()), "number of `dependencies.apm` entries"),
        (manifest("a/b#1"), manifest("a/b#2"), "an entry that is not the pack's differs"),
        (manifest(entry(OLD_REF)), manifest("a/b#2"), "a pack entry is no longer the pack's"),
        (manifest(f"{ENG}#{OLD_REF}"), manifest(f"{ENG}.git#{TAG}"), "target differs"),
        (manifest(f"{ENG}#{OLD_REF}"), manifest(f"{ENG}#v9"), "pins engineering at v9"),
        (manifest(entry(OLD_REF)), manifest(entry(extra=1)), "differs outside `ref`"),
        (manifest(entry(OLD_REF)), manifest(entry("v9")), "pins engineering at v9"),
        (manifest(f"{ENG}#{OLD_REF}"), manifest(entry()), "a pack entry changes form"),
    ],
)
def test_each_manifest_refusal_is_named(base: str | None, head: str, why: str) -> None:
    assert why in said(approvals._manifest_only_bumps_pack(base, head, TAG, TAG))


def record(value: str = SKILL, **more: Any) -> dict[str, Any]:
    return {
        "kind": "project-relative",
        "target": "claude",
        "value": value,
        "owners": [ENG],
        "active_owner": ENG,
        "content_hash": "h",
    } | more


FOLDER = ".claude/skills/s"
BARE = {k: v for k, v in record(FOLDER).items() if k != "content_hash"}


def deploys(
    head: list[dict[str, Any]],
    *,
    base: list[dict[str, Any]] | None = None,
    files: set[str] | None = None,
    hashes: dict[str, str] | None = None,
    stale: set[str] | None = None,
) -> str:
    return said(
        approvals._deployments_only_bump_pack(
            base or [],
            head,
            {"engineering": {SKILL} if files is None else files},
            {"engineering": {SKILL: "h"} if hashes is None else hashes},
            stale or set(),
            TAGGED_SKILL,
        )
    )


@pytest.mark.parametrize(
    "args,why",
    [
        ({"head": [{"owners": ["x"]}]}, "a record that is not the pack's differs"),
        ({"head": [record(surprise=1)]}, "disallowed key(s) surprise"),
        ({"head": [record(kind="x")]}, "`kind` is not project-relative"),
        ({"head": [record(active_owner=f"{REPO}/x")]}, "`active_owner` is not among"),
        ({"head": [record(value=1)]}, "`value` is not a string"),
        ({"head": [record(target="codex")]}, f"`target` codex does not match {SKILL}"),
        ({"head": [record(content_hash=1)]}, "is not a string"),
        ({"head": [record()], "files": set()}, "is not in the engineering dependency"),
        ({"head": [record(), record()]}, "is recorded twice"),
        ({"head": [record(content_hash="x")]}, "file hash mismatch: `content_hash`"),
        ({"head": [record(FOLDER)], "files": {FOLDER}}, "has a `content_hash`"),
        ({"head": [BARE], "files": {FOLDER}, "hashes": {FOLDER: "h"}}, "has a file hash"),
        (
            {"head": [], "base": [record()], "stale": {"engineering"}},
            "a stale pack record differs",
        ),
        ({"head": []}, f"do not match the deployed files: {SKILL}"),
    ],
)
def test_each_deployment_refusal_is_named(args: dict[str, Any], why: str) -> None:
    assert why in deploys(**args)


def dep(**more: Any) -> dict[str, Any]:
    return {
        "repo_url": REPO,
        "virtual_path": "engineering",
        "resolved_commit": TAGGED,
        "resolved_ref": TAG,
    } | more


def locked(*deps: dict[str, Any], **top: Any) -> str:
    return yaml.safe_dump({"dependencies": list(deps), **top})


OTHER = {"repo_url": "a/b", "virtual_path": "x"}
STALE = dep(virtual_path="loop", resolved_commit="f" * 40)


@pytest.mark.parametrize(
    "base,head,why",
    [
        (None, "- a\n", "the head's is not a mapping"),
        (None, "dependencies: 1\n", "the head's `dependencies` is not a list"),
        (None, locked(dep(), dep()), "listed twice"),
        (None, locked(dep(resolved_ref="v9")), "engineering's resolved_ref v9 is not"),
        (None, locked(dep(deployed_files=1)), "`deployed_files` is not a list"),
        (None, locked(dep(deployed_files=[SKILL, SKILL])), "repeats a path"),
        (None, locked(dep(deployed_files=["src/x"])), "maps to no pack file"),
        (None, locked(dep(deployed_file_hashes=1)), "is not a mapping of strings"),
        (
            None,
            locked(dep(), surprise=1),
            "disallowed top-level key(s) with no base lock: surprise",
        ),
        (None, locked(dep(), OTHER), "a dependency is not the pack's at commit"),
        (None, locked(dep(), deployments=1), "`deployments` is not a list"),
        ("- a\n", locked(dep()), "the base's is not a mapping"),
        ("dependencies: 1\n", locked(dep()), "the base's `dependencies` is not a list"),
        (locked(OTHER), locked(dep()), "a dependency that is not the pack's differs"),
        (locked(), locked(dep(), STALE), "at another commit"),
        (locked(deployments=1), locked(dep()), "the base's `deployments` is not a list"),
        (locked(), locked(dep(), deployments=1), "the head's `deployments` is not a list"),
    ],
)
def test_each_lock_refusal_is_named(base: str | None, head: str, why: str) -> None:
    assert why in said(
        approvals._lock_only_bumps_pack(base, head, TAGGED, TAG, TAG, TAGGED_SKILL, None)
    )


def skills(*names: str) -> dict[str, tuple[str, str]]:
    return {f"engineering/skills/{name}": ("100644", BLOB) for name in names}


def files(*names: str) -> dict[str, tuple[str, str]]:
    return {f".claude/skills/{name}": ("100644", BLOB) for name in names}


HOOK = ".claude/hooks/engineering/x.sh"


@pytest.mark.parametrize(
    "entries,tagged,placed,selected,why",
    [
        (["src/x"], skills(), {}, None, "map to no pack file: src/x"),
        ([HOOK], skills(), {}, None, f"the head lacks the deployed file {HOOK}"),
        ([HOOK], skills(), {HOOK: ("100644", BLOB)}, None, f"file hash mismatch: {HOOK}"),
        ([FOLDER], skills("s/SKILL.md"), {}, None, f"the head lacks the deployed file {FOLDER}"),
        ([FOLDER], skills(), files("s/SKILL.md"), None, f"file hash mismatch: {SKILL}"),
        ([], skills(), {}, {"loop": None}, "apm.yml selects loop"),
        (
            [FOLDER],
            skills("s/SKILL.md"),
            files("s/SKILL.md"),
            {"engineering": set()},
            "engineering/skills/s is deployed but not selected",
        ),
        (
            [],
            skills(),
            {},
            {"engineering": {"t"}},
            "selected engineering/skills/t is not deployed",
        ),
        (
            [FOLDER],
            skills("s/a.md"),
            files("s/a.md"),
            {"engineering": {"s"}},
            "the tag has no engineering/skills/s/SKILL.md",
        ),
        (
            [f"{FOLDER}/a.md"],
            skills("s/a.md", "s/SKILL.md"),
            files("s/a.md"),
            {"engineering": {"s"}},
            f"subset selection mismatch: {SKILL} is not deployed",
        ),
        ([], skills("t/SKILL.md"), {}, None, "the tag ships engineering/skills/t,"),
        (
            [SKILL],
            skills("s/SKILL.md", "s/a.md"),
            files("s/SKILL.md"),
            None,
            f"does not deploy to {FOLDER}/a.md",
        ),
        (
            [FOLDER],
            skills("s/SKILL.md", "s/a.md"),
            files("s/SKILL.md"),
            None,
            f"the head lacks the deployed file {FOLDER}/a.md",
        ),
    ],
)
def test_each_deployed_file_refusal_is_named(
    entries: list[str],
    tagged: dict[str, tuple[str, str]],
    placed: dict[str, tuple[str, str]],
    selected: dict[str, set[str] | None] | None,
    why: str,
) -> None:
    deployed = [("engineering", path) for path in entries]
    assert why in said(
        approvals.deployed_is_tag(deployed, ["engineering"], tagged, placed, selected=selected)
    )


@pytest.mark.parametrize(
    "settings_at_head,why",
    [
        ('{"x": 1}', "change the project's own part"),
        ("{", "reading .claude/"),
    ],
)
def test_each_hook_file_refusal_is_named(
    settings_at_head: str, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def file_at(at: str, path: str, repo: str | None = None) -> str | None:
        return settings_at_head if at == HEAD and path.endswith("settings.json") else None

    monkeypatch.setattr(approvals, "file_at", file_at)
    assert why in said(approvals.merged_hooks_are_tag(BASE, HEAD, [], TAGGED, {}))


def test_hooks_the_tag_ships_and_the_head_lacks_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "guards-hooks/hooks/hooks.json"

    def file_at(at: str, name: str, repo: str | None = None) -> str | None:
        return '{"hooks": {"Stop": [{}]}}' if repo else None

    monkeypatch.setattr(approvals, "file_at", file_at)
    found = approvals.merged_hooks_are_tag(
        BASE, HEAD, ["guards-hooks"], TAGGED, {path: ("100644", BLOB)}
    )
    assert "do not hold exactly the released tag's hooks" in said(found)


# one case per refusal of _pin_target() itself


def changing(monkeypatch: pytest.MonkeyPatch, *changes: dict[str, str]) -> None:
    monkeypatch.setattr(approvals, "pr_changes", lambda _n: list(changes))


def test_a_pr_with_no_file_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    assert "the PR changes no file" in refused(pull(files=()), capsys)


def test_a_file_list_read_short_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    changing(monkeypatch)
    found["files"]["totalCount"] = 2
    assert "files are more than the 0 read" in refused(found, capsys)


def test_a_ref_that_is_no_tag_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch, lock(TAGGED, TAG).replace(TAG, "main"))
    assert "resolved_ref main names no released tag" in refused(found, capsys)


def test_a_subset_outside_a_tag_pin_lane_is_refused_without_a_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    files_at(monkeypatch, "apm.yml", lambda text: text + "    skills: [demo]\n")
    assert approvals.full_pin_target(found) is None
    assert "only a `verifier: tag-pin` lane takes a subset" in str(approvals.PIN_WHY[0])
    assert capsys.readouterr().err == ""


def test_a_subset_with_no_base_manifest_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    files_at(monkeypatch, "apm.yml", lambda text: text + "    skills: [demo]\n")
    files_at(monkeypatch, "apm.yml", lambda _text: None, at_head=False)
    assert "the base has no apm.yml selecting that subset" in refused(found, capsys)


def test_a_selected_package_the_lock_lacks_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    more = f"  - git: {REPO}/loop\n    ref: {TAG}\n"
    files_at(monkeypatch, "apm.yml", lambda text: text + more)
    files_at(monkeypatch, "apm.yml", lambda text: text + more, at_head=False)
    assert "apm.yml selects loop, which the head's apm.lock.yaml" in refused(found, capsys)


def test_a_package_only_the_new_lock_names_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    files_at(monkeypatch, "apm.lock.yaml", lambda _text: locked(), at_head=False)
    assert "adds gatekeeper, guards, which apm.yml does not select" in refused(found, capsys)


@pytest.mark.parametrize("at,side", [(HEAD, "head"), (BASE, "base")])
def test_an_unread_tree_is_named(
    at: str, side: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    monkeypatch.setattr(approvals, "tree", lambda sha: None if sha == at else {})
    assert f"the {side}'s tree could not be read" in refused(found, capsys)


def test_a_failed_lock_read_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_args: Any) -> bool:
        raise ValueError("bad lock")

    found = bump(monkeypatch)
    monkeypatch.setattr(approvals, "_lock_only_bumps_pack", broken)
    assert "reading the lockfiles failed: bad lock" in refused(found, capsys)


@pytest.mark.parametrize(
    "change,why",
    [
        ({"filename": ".claude/settings.json", "status": "removed"}, "settings.json is removed"),
        (
            {"filename": "apm.yml", "status": "renamed", "previous_filename": "apm.yml"},
            "apm.yml is renamed away",
        ),
        ({"filename": "apm.yml", "status": "removed"}, "pin file apm.yml is removed"),
    ],
)
def test_a_changed_file_refusal_is_named(
    change: dict[str, str],
    why: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = bump(monkeypatch)
    changing(monkeypatch, change, {"filename": "apm.lock.yaml", "status": "modified"})
    assert why in refused(found, capsys)


@pytest.mark.parametrize(
    "status,why",
    [
        ("removed", f"is removed, but tag {TAG} still ships"),
        ("unchanged", "has status unchanged"),
    ],
)
def test_a_vendored_file_status_is_named(
    status: str,
    why: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = bump(monkeypatch)
    path = ".claude/skills/demo/SKILL.md"
    changing(
        monkeypatch,
        {"filename": path, "status": status},
        {"filename": "apm.lock.yaml", "status": "modified"},
    )
    assert why in refused(found, capsys)


def test_a_symlinked_pin_file_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    placed = dict(approvals.tree(HEAD)) | {"apm.yml": ("120000", BLOB)}
    monkeypatch.setattr(approvals, "tree", lambda _sha: placed)
    assert "pin file apm.yml is no regular file" in refused(found, capsys)


def test_a_vendored_change_with_another_blob_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    path = ".claude/skills/demo/SKILL.md"
    changing(
        monkeypatch,
        {"filename": path, "status": "modified", "sha": "1" * 40},
        {"filename": "apm.lock.yaml", "status": "modified"},
    )
    assert f"file hash mismatch: {path} is not tag {TAG}'s" in refused(found, capsys)


def test_keys_that_are_no_string_are_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = bump(monkeypatch)
    files_at(monkeypatch, "apm.lock.yaml", lambda text: text + "1: x\nsurprise: y\n")
    assert "mismatched top-level key(s): 1, surprise" in refused(found, capsys)
    approvals.PIN_WHY.clear()
    head = locked(dep()) + "2: x\nz: y\n"
    why = said(approvals._lock_only_bumps_pack(None, head, TAGGED, TAG, TAG, {}))
    assert "disallowed top-level key(s) with no base lock: 2, z" in why
