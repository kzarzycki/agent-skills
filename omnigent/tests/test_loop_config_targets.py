"""loop_config.py (#4240): `.gatekeeper.yml`'s `branches:` (was `targets:`) (per-base-branch policy entries, each checked as the
top-level section it overrides) and `spec.required`, and the operational `loop.ignore_branches` of
`.agents/loop(.local).yml`, layer first, with the branch-matching helper the loop's guards share in spirit."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "loop_config.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("loop_config_targets_4240", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LC = _load()

TOPOLOGY = """\
verifier:
  max_passes: 3
risk:
  levels:
    - {name: low}
    - {name: high, label: "risk:high", when: {paths: [".github/**"]}}
branches:
  "project/*":
    land: {require_trail: false}
    spec: {required: false}
    risk: {levels: [{name: low}]}
  dev:
    spec: {required: false}
    verifier: {cross_family: required}
    checks: {full: mise run check-full}
  main:
    risk:
      levels:
        - {name: low, merge: go}
        - {name: high, label: "risk:high", when: {paths: [".github/**"]}}
"""


def check(text: str, strict: bool = True) -> dict[str, Any]:
    return LC.validate_gatekeeper(LC.parse(text, ".gatekeeper.yml"), ".gatekeeper.yml", strict)


# ── branches: in .gatekeeper.yml ──────────────────────────────────────────────────────────────────────────────────────


def test_a_valid_targets_map_and_spec_required_pass() -> None:
    data = check(TOPOLOGY)
    assert data["branches"]["dev"]["spec"] == {"required": False}
    assert check("spec:\n  required: false\n")["spec"]["required"] is False


@pytest.mark.parametrize(
    ("text", "named"),
    [
        (
            "branches:\n  dev:\n    bot_lanes: {x: {paths: [a]}}\n",
            "branches.dev.bot_lanes: not a section a target may set",
        ),
        (
            "branches:\n  dev:\n    tracker: {}\n",
            "branches.dev.tracker: not a section a target may set",
        ),
        (
            "branches:\n  dev:\n    branches: {main: {}}\n",
            "branches.dev.branches: a branch entry holds no",
        ),
        (
            "branches:\n  dev:\n    spec: {requird: false}\n",
            "branches.dev.spec.requird: unknown key",
        ),
        (
            "branches:\n  dev:\n    spec: {required: no}\n",
            "branches.dev.spec.required: 'no' is not",
        ),
        (
            "branches:\n  dev:\n    risk: {levels: [{name: low}, {name: high, merge: owners}]}\n",
            "branches.dev.risk.levels[1].merge: 'owners'",
        ),
        (
            "branches:\n  dev:\n    checks: {cost: {cores: 2}}\n",
            "branches.dev.checks.cost: lacks gb",
        ),
        (
            "branches:\n  dev:\n    land: {auto_land: }\n",
            "branches.dev.land.auto_land: must be true or false",
        ),
        ("branches:\n  dev: [loop]\n", "branches.dev: must be a map of policy sections"),
        ("branches: [dev]\n", "branches: must be a map of branch names or globs"),
        ("spec:\n  required: maybe\n", "spec.required: 'maybe' is not true or false"),
        ("loop:\n  ignore_branches: [spike/*]\n", "loop.ignore_branches: is an operational key"),
        (
            "branches:\n  dev:\n    loop: {gate_exclude_hosts: [x]}\n",
            "branches.dev.loop.gate_exclude_hosts: is gone",
        ),
    ],
)
def test_targets_entries_are_checked_strictly_with_the_top_level_validators(
    text: str, named: str
) -> None:
    with pytest.raises(LC.ConfigError, match=None) as caught:
        check(text)
    assert named in str(caught.value), str(caught.value)


def test_a_section_a_target_may_not_set_is_refused_even_on_a_lenient_read() -> None:
    """A lenient read (an older pack reading the base) drops an unknown key, never a target section it can't apply,
    since an entry that silently lost a section would judge PRs by a rule nobody wrote."""
    with pytest.raises(LC.ConfigError, match="branches.dev.branches"):
        check("branches:\n  dev:\n    branches: {}\n", strict=False)
    assert check("branches:\n  dev:\n    loop: {newer: 1}\n", strict=False)["branches"]["dev"]


def test_resolution_exact_name_beats_globs_and_the_first_declared_glob_wins() -> None:
    targets = {"release/*": {"a": 1}, "*": {"b": 2}, "release/1.0": {"c": 3}, "rel*": {"d": 4}}
    assert LC.target_for("release/1.0", targets) == "release/1.0"
    assert LC.target_for("release/2.0", targets) == "release/*"  # declared before `*` and `rel*`
    assert LC.target_for("main", targets) == "*"
    assert LC.target_for("Release/2.0", {"release/*": {}}) is None  # case-sensitive
    assert LC.target_for(None, targets) is None and LC.target_for("dev", None) is None


def test_target_policy_deep_merges_maps_and_replaces_lists_without_touching_the_input() -> None:
    data = check(TOPOLOGY)
    before = repr(data)
    dev, key = LC.target_policy(data, "dev")
    assert key == "dev" and "branches" not in dev
    assert dev["verifier"] == {
        "max_passes": 3,
        "cross_family": "required",
    }  # a map merges key by key
    assert dev["checks"] == {"full": "mise run check-full"}
    project, key = LC.target_policy(data, "project/acme")
    assert key == "project/*" and project["risk"] == {"levels": [{"name": "low"}]}
    replaced, _ = LC.target_policy(
        {
            "risk": {"levels": [{"name": "a"}, {"name": "b"}]},
            "branches": {"x": {"risk": {"levels": [{"name": "c"}]}}},
        },
        "x",
    )
    assert replaced["risk"]["levels"] == [{"name": "c"}]  # a list replaces
    assert repr(data) == before  # nothing mutated
    plain, key = LC.target_policy(data, "feature/x")
    assert key is None and plain == {k: v for k, v in data.items() if k != "branches"}


# ── loop.ignore_branches in the operational files ───────────────────────────────────────────────────────────────────


def layered(home: Path, root: Path, **texts: str) -> Any:
    """The four files (`setup`, `machine`, `repo`, `checkout`) written, then loaded as a host loads them."""
    where = {
        "setup": home / ".agents" / "loop.yml",
        "machine": home / ".agents" / "loop.local.yml",
        "repo": root / ".agents" / "loop.yml",
        "checkout": root / ".agents" / "loop.local.yml",
    }
    for name, text in texts.items():
        where[name].parent.mkdir(parents=True, exist_ok=True)
        where[name].write_text(text)
    return LC.load_config(root, home=home)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def test_ignore_branches_the_deepest_layer_that_sets_it_wins(tmp_path: Path, repo: Path) -> None:
    home = tmp_path / "home"
    config = layered(home, repo, setup="loop:\n  ignore_branches: [spike/*]\n")
    assert LC.ignored_branches(config) == (["spike/*"], str(home / ".agents" / "loop.yml"))
    config = layered(home, repo, repo="loop:\n  ignore_branches:\n    - project/*\n    - spike/*\n")
    assert LC.ignored_branches(config)[0] == ["project/*", "spike/*"]
    config = layered(
        home, repo, checkout="loop:\n  ignore_branches: []\n"
    )  # clears the lower layers' list
    assert LC.ignored_branches(config) == ([], str(repo / ".agents" / "loop.local.yml"))
    assert LC.ignored_branches(LC.load_config(None, home=tmp_path / "empty")) == ([], "")


@pytest.mark.parametrize(
    ("text", "named"),
    [
        (
            "loop:\n  ignore_branches: spike/*\n",
            "loop.ignore_branches: must be a list of branch globs",
        ),
        ("loop:\n  ignore_branches: ['']\n", "loop.ignore_branches[0]: '' is no branch glob"),
        ("loop:\n  cap: 3\n", "loop.cap is a repo policy key: it belongs in .gatekeeper.yml"),
        ("loop: [x]\n", "loop: must be a map"),
    ],
)
def test_ignore_branches_is_validated_in_every_layer(
    tmp_path: Path, repo: Path, text: str, named: str
) -> None:
    for layer in ("setup", "machine", "repo", "checkout"):
        home = tmp_path / f"home-{layer}"
        (repo / ".agents").mkdir(exist_ok=True)
        for leftover in (repo / ".agents").glob("*.yml"):
            leftover.unlink()
        with pytest.raises(LC.ConfigError) as caught:
            layered(home, repo, **{layer: text})
        assert named in str(caught.value), (layer, str(caught.value))


@pytest.mark.parametrize(
    ("branch", "ignored"),
    [
        ("spike/try", True),
        ("spike/a/b", True),  # fnmatch's `*` matches `/`
        ("project/acme", True),
        ("main", False),
        ("dev", False),
        ("Spike/try", False),  # case-sensitive
        ("", False),
        (None, False),  # a detached HEAD
    ],
)
def test_branch_ignored_matches_globs(branch: str | None, ignored: bool) -> None:
    assert LC.branch_ignored(branch, ["spike/*", "project/*"]) is ignored
    assert LC.branch_ignored(branch, ["*"]) is bool(branch)  # no glob names a detached HEAD


def test_the_cli_check_validates_both_files(tmp_path: Path, repo: Path) -> None:
    """`loop_config.py check`, as pre-commit runs it (through uv), refuses a bad target entry and a bad ignore list,
    naming the file and the key, and passes the topology above with a valid ignore list."""
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home)}

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["uv", "run", "-q", "--script", str(SCRIPT), "check", "--repo", str(repo)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=300,
        )

    (repo / ".agents").mkdir()
    (repo / ".gatekeeper.yml").write_text(TOPOLOGY)
    (repo / ".agents" / "loop.yml").write_text("loop:\n  ignore_branches: [spike/*, project/*]\n")
    done = run()
    assert done.returncode == 0 and done.stdout.startswith("ok: "), done.stderr
    (repo / ".gatekeeper.yml").write_text(TOPOLOGY + "  release/*:\n    select: {shards: 2}\n")
    done = run()
    assert (
        done.returncode == 1
        and "branches.release/*.select: not a section a target may set" in done.stderr
    )
    (repo / ".gatekeeper.yml").write_text(TOPOLOGY)
    (repo / ".agents" / "loop.yml").write_text("loop:\n  ignore_branches: spike/*\n")
    done = run()
    assert done.returncode == 1 and "loop.yml: loop.ignore_branches: must be a list" in done.stderr


def test_target_policy_shares_nothing_with_its_input() -> None:
    data = check(TOPOLOGY)
    plain, _ = LC.target_policy(data, "feature/x")
    plain["verifier"]["max_passes"] = 0
    dev, _ = LC.target_policy(data, "dev")
    dev["risk"]["levels"].append({"name": "x"})
    assert data["verifier"]["max_passes"] == 3 and [
        row["name"] for row in data["risk"]["levels"]
    ] == [
        "low",
        "high",
    ]


def test_land_needs_placement_reads_the_default_branchs_target_entry(tmp_path: Path) -> None:
    """`omnigent_agent.py`'s `policy_needs`, which places a lead by `land.needs`, applies the default branch's entry."""
    from test_omnigent_agent import omnigent_agent

    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    (tmp_path / ".gatekeeper.yml").write_text(
        "land:\n  needs: [env:loop-work]\nbranches:\n  main:\n    land: {needs: [net:forge-direct]}\n"
    )
    needs, where = omnigent_agent.policy_needs(tmp_path)
    assert needs == ["net:forge-direct"] and where.endswith("(branches.main)")
    (tmp_path / ".gatekeeper.yml").write_text(
        "land:\n  needs: [env:loop-work]\nbranches:\n  dev:\n    land: {needs: [net:forge-direct]}\n"
    )
    needs, where = omnigent_agent.policy_needs(tmp_path)
    assert needs == ["env:loop-work"] and "branches" not in where
