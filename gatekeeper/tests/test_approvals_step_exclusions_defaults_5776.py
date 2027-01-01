"""#5776: `checks.steps[].paths` negated exclusions (`!<glob>`) and built-in defaults for `risk`,
`bot_lanes`, and `issue_lint`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, authored, gatekeeper_md, loop_md, pull
from test_approvals_gate_step_inputs import PATHS, inputs, step  # noqa: F401
from test_legacy_layout_fail_closed import GATEKEEPER, init_repo


def _check_policy(work: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GATEKEEPER), "check", "policy"],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )


# --- checks.steps[].paths exclusions ---


def test_exclusion_only_step_matches_everything_except_excluded_and_reuses_pass(
    inputs: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """An exclusion-only `paths` list (`!docs/**`, `!ios/**`) hashes every other file and reuses
    the step's pass when only excluded files change."""
    first = inputs["set_paths"](PATHS | {"lint": ["!docs/**", "!ios/**"]})
    lint = step("lint")
    key_before = approvals.inputs_key(first, lint)
    assert key_before is not None

    assert approvals.main(["local-ci", "--record"]) == 0
    ran_before = len(inputs["ran"]())
    capsys.readouterr()

    # Changing an excluded file leaves the inputs key unchanged and reuses `lint`.
    second = inputs["commit"]({"docs/readme.md": "# excluded change\n"})
    assert approvals.inputs_key(second, lint) == key_before
    assert approvals.main(["local-ci", "--record"]) == 0
    assert "lint" not in inputs["ran"]()[ran_before:]
    assert f"lint: reused, inputs unchanged since {first}" in capsys.readouterr().out

    # Changing a non-excluded file changes the inputs key and re-runs `lint`.
    ran_mid = len(inputs["ran"]())
    third = inputs["commit"]({"app.py": "value = 42\n"})
    assert approvals.inputs_key(third, lint) != key_before
    assert approvals.main(["local-ci", "--record"]) == 0
    assert "lint" in inputs["ran"]()[ran_mid:]


def test_exclusion_with_leading_double_star_matches_root_and_nested(
    inputs: dict[str, Any],
) -> None:
    """`!**/*.md` excludes both root-level `README.md` and nested `docs/readme.md`."""
    first = inputs["set_paths"](PATHS | {"lint": ["!**/*.md"]})
    lint = step("lint")
    key_before = approvals.inputs_key(first, lint)
    assert key_before is not None

    second = inputs["commit"]({"README.md": "# root readme\n", "docs/readme.md": "# nested\n"})
    assert approvals.inputs_key(second, lint) == key_before

    third = inputs["commit"]({"app.py": "value = 99\n"})
    assert approvals.inputs_key(third, lint) != key_before


def test_combined_include_and_exclude_patterns(inputs: dict[str, Any]) -> None:
    """Combined include + exclude matches files matching any include glob and no exclude glob,
    deterministically regardless of pattern order."""
    inputs["commit"](
        {
            "src/core.py": "x = 1\n",
            "src/generated/pb.py": "g = 1\n",
        }
    )
    first = inputs["set_paths"](PATHS | {"lint": ["src/**", "!src/generated/**"]})
    lint = step("lint")
    key_before = approvals.inputs_key(first, lint)
    assert key_before is not None

    # Pattern order does not affect the deterministic inputs key.
    reordered = {**lint, "paths": ["!src/generated/**", "src/**"]}
    assert approvals.inputs_key(first, reordered) == key_before

    # Editing an excluded path under `src/` or an unrelated path keeps the key unchanged.
    second = inputs["commit"]({"src/generated/pb.py": "g = 2\n", "docs/readme.md": "# unrelated\n"})
    assert approvals.inputs_key(second, lint) == key_before

    # Editing an included, non-excluded path changes the key.
    third = inputs["commit"]({"src/core.py": "x = 2\n"})
    assert approvals.inputs_key(third, lint) != key_before


def test_excluding_every_file_falls_back_to_whole_tree_key(inputs: dict[str, Any]) -> None:
    """When exclusions filter out every file in the tree, `inputs_key` returns None."""
    tree = inputs["set_paths"](PATHS | {"lint": ["!**"]})
    assert approvals.inputs_key(tree, step("lint")) is None


@pytest.mark.parametrize(
    ("bad_paths", "reason"),
    [
        ([""], "empty `paths` pattern"),
        (["   "], "empty `paths` pattern"),
        (["!"], "empty negated `paths` pattern"),
        (["!   "], "empty negated `paths` pattern"),
        (["!!docs/**"], "double-negated `paths` pattern"),
    ],
)
def test_invalid_step_path_patterns_are_refused_by_settings_and_check_policy(
    tmp_path: Path, bad_paths: list[str], reason: str
) -> None:
    yaml_text = (
        "checks:\n"
        "  steps:\n"
        "    - name: test\n"
        "      command: echo ok\n"
        "      where: any\n"
        f"      paths: {json.dumps(bad_paths)}\n"
    )
    with pytest.raises(approvals.Refused, match=reason):
        approvals.settings(approvals.Policy(gatekeeper_md(yaml_text)))

    work = init_repo(tmp_path, {".gatekeeper.yml": yaml_text})
    done = _check_policy(work)
    assert done.returncode == 1, done.stdout + done.stderr
    assert reason in done.stdout


def test_valid_exclusion_step_passes_check_policy(tmp_path: Path) -> None:
    yaml_text = (
        "checks:\n"
        "  steps:\n"
        "    - name: app\n"
        "      command: echo ok\n"
        "      where: any\n"
        '      paths: ["!docs/**", "!scripts/**"]\n'
        "    - name: src\n"
        "      command: echo src\n"
        "      where: any\n"
        '      paths: ["src/**", "!src/generated/**"]\n'
    )
    work = init_repo(tmp_path, {".gatekeeper.yml": yaml_text})
    done = _check_policy(work)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "policy: this pack reads the base's .gatekeeper.yml" in done.stdout


# --- built-in defaults: risk, bot_lanes, issue_lint ---


def test_default_risk_levels_include_high_risk_paths_and_verifier_and_allow_override() -> None:
    omitted = loop_md()
    table = approvals.risk_table(omitted)
    assert list(table) == ["low", "high", "critical"]
    assert table["high"]["label"] == "risk:high"
    assert table["high"]["merge"] == "go"
    assert table["high"]["when"]["verifier"] is True
    assert set(table["high"]["when"]["paths"]) == {".github/**", "CODEOWNERS", ".gatekeeper.yml"}

    # Default risk rules fire on .github/**, CODEOWNERS, and .gatekeeper.yml when risk: is omitted.
    for path in (".github/workflows/ci.yml", "CODEOWNERS", ".gatekeeper.yml"):
        why = approvals.ruled(set(), [path], omitted)
        assert why is not None and "path" in why
    assert approvals.ruled(set(), ["src/app.py"], omitted) is None

    # Without any .gatekeeper.yml (None), no default path rules trigger.
    assert approvals.risk_table(None)["high"]["when"] == {}
    assert approvals.ruled(set(), [".github/workflows/ci.yml"], None) is None

    # Explicit risk.levels replaces defaults cleanly.
    custom = loop_md(
        "risk:\n"
        "  levels:\n"
        "    - name: low\n"
        "    - name: elevated\n"
        "      label: risk:elevated\n"
        "      when: {paths: [billing/**]}\n"
        "      merge: approval\n"
    )
    custom_table = approvals.risk_table(custom)
    assert list(custom_table) == ["low", "elevated"]
    assert approvals.ruled(set(), [".github/workflows/ci.yml"], custom) is None
    assert approvals.ruled(set(), ["billing/charge.py"], custom) is not None


def test_default_bot_lanes_waive_issue_and_evidence_while_keeping_review_and_allow_override() -> (
    None
):
    omitted = loop_md()
    defaults = approvals.bot_lanes_of(omitted)
    logins = [lane["login"] for lane in defaults]
    assert {
        "dependabot[bot]",
        "renovate[bot]",
        "renovate",
        "renovate-pack-bump",
        "pack-bump",
    } <= set(logins)
    assert approvals.bot_lanes_of(None) == []

    # Dependabot lockfile PR matches default lane: waives issue+evidence, still requires review.
    dep_pr = {
        **pull(files=("uv.lock", "web/package.json")),
        "author": {"__typename": "Bot", "login": "dependabot"},
        "authored": {"nodes": [authored("dependabot[bot]")]},
    }
    assert approvals.bot_waives(dep_pr, omitted) == {"issue", "evidence"}
    assert approvals.exempt(dep_pr, omitted) is False

    # Renovate branch PR matches default lane: waives issue+evidence, still requires review.
    ren_pr = {
        **pull(files=("package.json", "package-lock.json")),
        "headRefName": "renovate/all-minor",
        "author": {"__typename": "User", "login": "maintainer"},
        "authored": {"nodes": [authored("maintainer")]},
    }
    assert approvals.bot_waives(ren_pr, omitted) == {"issue", "evidence"}
    assert approvals.exempt(ren_pr, omitted) is False

    # Explicit `bot_lanes: {}` disables all default bot lanes.
    empty_policy = loop_md("bot_lanes: {}\n")
    assert approvals.bot_lanes_of(empty_policy) == []
    assert approvals.bot_waives(dep_pr, empty_policy) == set()

    # Explicit `bot_lanes:` replaces defaults with only the configured lanes.
    custom_policy = loop_md("bot_lanes:\n  dependabot[bot]:\n    paths:\n      - uv.lock\n")
    assert [lane["login"] for lane in approvals.bot_lanes_of(custom_policy)] == ["dependabot[bot]"]
    assert approvals.exempt(dep_pr, custom_policy) is False  # web/package.json outside custom paths
    uv_only = {
        **pull(files=("uv.lock",)),
        "author": {"__typename": "Bot", "login": "dependabot"},
        "authored": {"nodes": [authored("dependabot[bot]")]},
    }
    assert approvals.exempt(uv_only, custom_policy) is True


def test_default_issue_lint_mode_is_warn_and_overrides_cleanly() -> None:
    default = approvals.issue_lint_settings(None)
    assert default["mode"] == "warn"
    assert default["require_after_merge"] is True
    assert default["require_before_merge_checks"] is True
    assert default["public_repo_hygiene"] is None
    assert default["exempt_kinds"] == []
    assert default["exempt_labels"] == []
    assert default["since"] is None

    # Explicit `mode: off` or `mode: enforce` overrides the default while keeping other defaults.
    off = approvals.issue_lint_settings(loop_md("issue_lint:\n  mode: off\n"))
    assert off["mode"] == "off"
    assert off["require_after_merge"] is True

    enforce = approvals.issue_lint_settings(
        loop_md("issue_lint:\n  mode: enforce\n  exempt_kinds: [bug]\n")
    )
    assert enforce["mode"] == "enforce"
    assert enforce["exempt_kinds"] == ["bug"]
    assert enforce["require_before_merge_checks"] is True
