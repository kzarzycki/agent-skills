"""gatekeeper.py (#4240): `.gatekeeper.yml`'s `branches:` map gives each base branch (a name or a glob) its own policy
sections over the top-level ones, resolved for the PR's actual base and read from `origin/<base>` only; and
`spec.required: false` lets a PR into such a base merge without an approved spec while every other merge gate
(evidence, verifier, threads, risk, CI) holds it as it holds a loop PR. `land.require_trail: false` keeps its meaning."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import gatekeeper as approvals

# the real reader of a fetched base's policy: the shared fixtures stub it for every other module
REAL_BASE_POLICY = approvals.base_policy

NO_ISSUE = "the PR names no issue: it needs a `Closes #<issue>` line for an approved spec"

# the in-repo topology the issue names: `project/*` loose, `dev` strict but spec-free, `main` the release promotion
TOPOLOGY = """\
verifier:
  cross_family: required
risk:
  levels:
    - {name: low, merge: gates}
    - {name: high, label: "risk:high", when: {paths: [".github/**"]}, merge: go}
    - {name: critical, label: "risk:critical", merge: approval}
branches:
  "project/*":
    land: {require_trail: false}
    spec: {required: false}
  dev:
    spec: {required: false}
  main:
    risk:
      levels:
        - {name: low, merge: go}
        - {name: high, label: "risk:high", when: {paths: [".github/**"]}, merge: go}
        - {name: critical, label: "risk:critical", merge: approval}
  "release/*":
    risk:
      levels:
        - {name: low, merge: gates}
        - {name: high, label: "risk:high", when: {paths: ["release/**"]}, merge: go}
        - {name: critical, label: "risk:critical", merge: approval}
"""


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """No policy line said yet, no working-tree override, no forge read of moves or pins."""
    monkeypatch.delenv(approvals.WORKING_TREE_POLICY, raising=False)
    for cached in (
        approvals.default_base,
        approvals.unbased,
        approvals.differs,
        approvals.bootstrapped,
        approvals.policy_ref,
        approvals.applied,
    ):
        if clear := getattr(cached, "cache_clear", None):
            clear()
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: [])
    monkeypatch.setattr(approvals, "pin_target", lambda _pull: None)
    monkeypatch.setattr(approvals, "merged_high", lambda _branch, _tags: [])


def policy(base: str | None, text: str = TOPOLOGY) -> approvals.Policy:
    """The policy as it applies to a PR into `base`."""
    found = approvals.targeted(text, base)
    assert found is not None
    return approvals.Policy(found)


def pr(
    base: str,
    *files: str,
    body: str = "## Evidence\n\nit works\n",
    threads: int = 0,
    labels: tuple[str, ...] = (),
    closing: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A person's PR into `base`, with no verifier review, as the GraphQL read gives it."""
    return {
        "number": 41,
        "body": body,
        "headRefName": "project/acme",
        "headRefOid": "abc1234",
        "baseRefName": base,
        "isCrossRepository": False,
        "state": "OPEN",
        "baseRepository": {"nameWithOwner": "owner/repo", "defaultBranchRef": {"name": "main"}},
        "author": {"login": "colleague", "__typename": "User"},
        "labels": {"nodes": [{"name": name} for name in labels]},
        "files": {"totalCount": len(files), "nodes": [{"path": path} for path in files]},
        "authored": {"totalCount": 0, "nodes": []},
        "closingIssuesReferences": {"nodes": closing or []},
        "reviews": {"nodes": []},
        "latestReviews": {"nodes": []},
        "reviewThreads": {
            "totalCount": threads,
            "nodes": [{"isResolved": False} for _ in range(threads)],
        },
        "comments": {"nodes": []},
    }


def spec_lines(found: list[str]) -> list[str]:
    """The lines of a gate run that ask for a spec: an issue to hold one, or its approval."""
    return [
        line
        for line in found
        if line == NO_ISSUE or "approved:spec" in line or "Approved: spec" in line
    ]


# --- resolution ----------------------------------------------------------------------------------------------------


def test_an_exact_name_beats_every_glob_and_the_first_declared_glob_wins() -> None:
    targets = {"release/*": {}, "*": {}, "release/1.0": {}, "rel*": {}}
    assert (
        approvals.target_for("release/1.0", targets) == "release/1.0"
    )  # exact, though declared after two globs
    assert (
        approvals.target_for("release/2.0", targets) == "release/*"
    )  # first declared of three matching globs
    assert approvals.target_for("main", targets) == "*"
    assert approvals.target_for("Release/2.0", {"release/*": {}}) is None  # case-sensitive
    assert approvals.target_for("project/a/b", {"project/*": {}}) == "project/*"  # `*` matches `/`
    assert approvals.target_for(None, targets) is None and approvals.target_for("", targets) is None


def test_a_target_deep_merges_maps_and_replaces_lists_and_scalars_without_mutating_the_defaults() -> (
    None
):
    two = [{"name": "low"}, {"name": "high"}]
    base = {
        "loop": {"cap": 3, "required": True},
        "risk": {"levels": two},
        "verifier": {"same_family": "never", "model": "m"},
    }
    before = repr(base)
    over = {
        "loop": {"required": False},
        "risk": {"levels": [{"name": "low"}]},
        "verifier": {"same_family": "allow"},
    }
    merged = approvals.deep_merged(base, over)
    assert merged == {
        "loop": {"cap": 3, "required": False},  # a map merges key by key
        "risk": {"levels": [{"name": "low"}]},  # a list replaces
        "verifier": {"same_family": "allow", "model": "m"},
    }
    assert repr(base) == before
    merged["loop"]["cap"] = 99  # the result shares nothing with the defaults
    assert base["loop"]["cap"] == 3
    assert (
        approvals.deep_merged(base, None) == base
    )  # an empty section (`loop:`) keeps the defaults
    assert approvals.deep_merged({"a": [1]}, {"a": "x"}) == {"a": "x"}  # a scalar replaces


def test_targeted_reads_the_matching_entry_over_the_defaults() -> None:
    dev = approvals.settings(policy("dev"))
    assert (
        dev["verifier"] == {"cross_family": "required"}
        and dev["spec_required"] is False
        and "required" not in dev
    )
    project = approvals.settings(policy("project/acme"))
    assert project["required"] is False and project["spec_required"] is False
    main = approvals.settings(policy("main"))
    assert approvals.levels(policy("main"))["low"]["merge"] == "go" and "spec_required" not in main
    release = approvals.settings(policy("release/2.0"))
    assert release["risk"]["levels"][1]["when"] == {
        "paths": ["release/**"]
    }  # the table replaced, not appended
    assert approvals.settings(policy("feature/x")) == approvals.settings(policy(None))
    assert "branches" not in approvals.block(policy("dev"))


def test_without_targets_the_policy_text_is_unchanged() -> None:
    plain = "verifier:\n  cross_family: required\n# a comment kept\n"
    assert approvals.targeted(plain, "dev") is plain
    assert approvals.targeted(None, "dev") is None
    asked: list[bool] = []
    approvals.targeted(plain, lambda: asked.append(True) or "dev")  # type: ignore[func-returns-value]
    assert asked == []  # the base is never looked up for a file without `branches:`


def test_no_matching_entry_applies_the_top_level_settings() -> None:
    text = "verifier:\n  cross_family: required\nbranches:\n  dev:\n    verifier: {cross_family: preferred}\n"
    assert approvals.settings(policy("main", text)) == {"verifier": {"cross_family": "required"}}


def test_the_applied_entry_is_said_once_on_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    policy("dev")
    policy("dev")
    err = capsys.readouterr().err
    assert err.count("`branches.dev` applies to the base dev") == 1


@pytest.mark.parametrize(
    ("text", "named"),
    [
        (
            "branches:\n  dev:\n    branches: {main: {}}\n",
            "`branches.dev` holds a `branches:` of its own",
        ),
        (
            "branches:\n  dev:\n    bot_lanes: {x: {paths: [a]}}\n",
            "`branches.dev` sets `bot_lanes`, which a target may not set",
        ),
        ("branches:\n  dev:\n    select: {shards: 2}\n", "`branches.dev` sets `select`"),
        (
            "branches:\n  dev:\n    land: {batch_size: x}\n",
            "`branches.dev`'s `land.batch_size` must be a whole number",
        ),
        ("branches:\n  dev:\n    spec: {requird: false}\n", "did you mean `required`?"),
        (
            "branches:\n  dev:\n    spec: {required: no}\n",
            "`spec.required` must be true or false",
        ),
        (
            "branches:\n  dev:\n    risk: {levels: [{name: low}, {name: high, merge: owners}]}\n",
            "`risk.levels.merge` must be one of",
        ),
        (
            "branches:\n  dev:\n    loop: {gate: x}\n",
            "`loop.gate` is a check: write it as `checks.full`",
        ),
        ("branches:\n  dev: [loop]\n", "`branches.dev` must be a section of policy sections"),
        (
            "branches:\n  1.10:\n    verifier: {cross_family: required}\n",
            "names 1.1, which is no branch name or glob",
        ),
        ("spec:\n  required: maybe\n", "`spec.required` must be true or false"),
    ],
)
def test_every_target_entry_is_checked_by_the_top_level_validators(text: str, named: str) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(approvals.Policy(text))
    assert named in str(refused.value), str(refused.value)
    if "branches" in text:
        with pytest.raises(approvals.Refused):  # and refused before any of it applies to a base
            approvals.targeted(text, "dev")


def test_a_removed_key_in_a_target_entry_is_refused_by_check_setups_strict_read() -> None:
    text = "branches:\n  dev:\n    loop: {opt_out: true}\n"
    assert any(
        "`branches.dev.loop.opt_out` is gone" in line
        for line in approvals.removals(approvals.Policy(text))
    )
    with pytest.raises(approvals.Gone, match="branches.dev.loop.opt_out"):
        approvals.settings(approvals.Policy(text), strict=True)


# --- the merge gate per base: project/* -> dev -> main ---------------------------------------------------------------


def test_a_pr_into_dev_needs_no_spec_but_every_other_merge_gate_holds() -> None:
    """`dev` (`spec.required: false`): a promoted spike with no issue is asked for no spec, but still for the
    verifier's pass, the evidence, resolved threads and the risk rating, as a loop PR is."""
    loop = policy("dev")
    assert approvals.spec_exempt(loop)
    found, issues = approvals.gated("merge", pr("dev", "app.py"), None, loop)
    assert spec_lines(found) == [] and issues == []
    assert found, "the verifier's pass is still owed"
    assert (
        approvals.outside(pr("dev", "app.py"), loop) is None
    )  # in the loop: land judges it, never its author
    bare = approvals.gated("merge", pr("dev", "app.py", body="", threads=2), None, loop)[0]
    assert "PR #41: its body has no `## Evidence` section with content" in bare
    assert any("2 review thread(s) unresolved" in line for line in bare)
    rated = approvals.rating(pr("dev", ".github/workflows/ci.yml"), [], loop)
    assert (
        rated.level == "high" and rated.merge != "gates"
    )  # the risk rule holds it for the owner's go
    assert approvals.holds(pr("dev", "app.py"), [], loop) == []  # no spec is the owner's to approve


def test_the_same_pr_into_main_still_needs_its_spec() -> None:
    loop = policy("main")
    assert not approvals.spec_exempt(loop)
    found, _ = approvals.gated("merge", pr("main", "app.py"), None, loop)
    assert NO_ISSUE in found
    assert approvals.rating(pr("main", "app.py"), [], loop).merge == "go"  # main's own `low` row


def test_an_issue_linked_into_a_spec_free_base_needs_no_approval_but_keeps_its_other_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issue = {
        "number": 99,
        "body": "a spike's notes",
        "state": "OPEN",
        "author": {"login": "colleague"},
        "repository": {"nameWithOwner": "owner/repo"},
        "labels": {"nodes": [{"name": approvals.NEEDS_OWNER}]},
        "comments": {"nodes": []},
        "timelineItems": {"nodes": []},
    }
    monkeypatch.setattr(approvals, "adopted", lambda issues, _loop: issues)
    monkeypatch.setattr(approvals, "closed", lambda _pull, _repo, _loop: {99})
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    linked = pr("dev", "app.py", body="Closes #99\n\n## Evidence\n\nok\n", closing=[issue])
    found = approvals.gated("merge", linked, None, policy("dev"))[0]
    assert spec_lines(found) == []
    assert (
        f"#99 waits for the owner ({approvals.NEEDS_OWNER})" in found
    )  # the issue's own state still holds it
    strict = approvals.gated("merge", linked, None, policy("main"))[0]
    assert spec_lines(strict), strict  # main asks the issue's approval
    auto = TOPOLOGY.replace(
        "verifier:\n  cross_family: required\n",
        "verifier:\n  cross_family: required\nspec:\n  auto: true\n",
    )
    assert (
        approvals.holds(linked, [issue], policy("dev", auto)) == []
    )  # no spec is anyone's to approve
    assert approvals.holds(
        linked, [issue], policy("main", auto)
    )  # its author can't write: the owner's


def test_check_build_skips_the_spec_lint_on_a_spec_free_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linted: list[int] = []
    monkeypatch.setattr(approvals, "spec_gate", lambda issues, _t, _l: linted.append(1) or ["lint"])
    monkeypatch.setattr(approvals, "adopted", lambda issues, _loop: issues)
    monkeypatch.setattr(approvals, "issue_node", lambda n: {"number": n, "labels": {"nodes": []}})
    monkeypatch.setattr(approvals, "unopened", lambda: pr("dev"))
    monkeypatch.setattr(approvals, "proofs", lambda *_a, **_k: [])
    monkeypatch.setattr(approvals, "problems", lambda _issues, _kinds: [])
    assert approvals.unbuilt(7, None, policy("dev")) == 0 and linted == []
    assert approvals.unbuilt(7, None, policy("main")) == 1 and linted == [1]


def test_check_build_on_a_pr_skips_the_spec_lint_on_a_spec_free_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linted: list[int] = []
    monkeypatch.setattr(approvals, "spec_gate", lambda issues, _t, _l: linted.append(1) or ["lint"])
    monkeypatch.setattr(approvals, "gated", lambda _point, _pull, _t, _l, **_k: ([], []))
    for base, code, calls in (("dev", 0, []), ("main", 1, [1])):
        loop = policy(base)
        monkeypatch.setattr(approvals, "project", lambda loop=loop: (None, loop))
        assert approvals.checked("build", pr(base, "app.py")) == code and linted == calls


def test_a_pr_into_a_project_branch_with_required_false_is_outside_the_loop_as_before() -> None:
    """`land.require_trail: false` keeps its meaning (#3183): a PR with no loop trail is outside the loop, and its author
    merges it; the entry's `spec.required: false` changes nothing about that."""
    loop = policy("project/acme")
    assert approvals.opted_out(loop)
    assert "is outside the loop" in (approvals.outside(pr("project/acme", "app.py"), loop) or "")
    assert not approvals.opted_out(policy("dev"))  # the top level's default holds for dev
    plain = approvals.Policy("land:\n  require_trail: false\n")
    assert approvals.opted_out(plain) and not approvals.spec_exempt(plain)


# --- read from origin/<base> --------------------------------------------------------------------------------------


def git(where: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(where), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A clone whose origin's `main` and `dev` both hold TOPOLOGY, checked out on a PR branch off `dev` that rewrites
    the policy to drop every target's rule."""
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for key, value in (
        ("user.email", "loop@example.com"),
        ("user.name", "loop"),
        ("commit.gpgsign", "false"),
    ):
        git(repo, "config", key, value)
    git(repo, "remote", "add", "origin", str(origin))
    (repo / ".gatekeeper.yml").write_text(TOPOLOGY)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "policy")
    git(repo, "push", "-q", "origin", "main", "main:dev")
    git(repo, "fetch", "-q", "origin")
    git(repo, "remote", "set-head", "origin", "main")
    git(repo, "switch", "-qc", "feature", "origin/dev")
    (repo / ".gatekeeper.yml").write_text(
        "land:\n  require_trail: false\nspec:\n  required: false\n"
    )
    git(repo, "commit", "-qam", "weaken every base")
    monkeypatch.chdir(repo)
    return repo


def test_the_target_is_read_from_origin_of_the_prs_base_never_the_working_tree(clone: Path) -> None:
    _, dev = approvals.project(base="dev")
    assert approvals.spec_exempt(dev) and not approvals.opted_out(
        dev
    )  # origin/dev's `branches.dev`
    with approvals.policy_from("main"):
        _, main = approvals.project()
    assert not approvals.spec_exempt(main) and approvals.levels(main)["low"]["merge"] == "go"
    _, default = approvals.project()  # no PR: the default branch's entry
    assert approvals.levels(default)["low"]["merge"] == "go"


def test_a_fetched_bases_policy_is_resolved_for_that_base(clone: Path) -> None:
    dev = REAL_BASE_POLICY("dev", None)
    assert dev is not None and approvals.spec_exempt(dev)
    main = REAL_BASE_POLICY("main", None)
    assert main is not None and not approvals.spec_exempt(main)
