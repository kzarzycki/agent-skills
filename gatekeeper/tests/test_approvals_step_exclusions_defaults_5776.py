"""#5776: `checks.steps[].paths` negated exclusions (`!<glob>`) and built-in defaults for `risk`,
`bot_lanes`, and `issue_lint`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, authored, gatekeeper_md, loop_md, pull, put_policy
from test_approvals import OPTED, VERDICT, gate, landing  # noqa: F401
from test_approvals_gate_step_inputs import PATHS, inputs, step  # noqa: F401
from test_approvals_issue_lint_gate import (  # noqa: F401
    approve,
    build,
    checkout,
    policy,
    spec_issue,
)
from test_legacy_layout_fail_closed import GATEKEEPER, init_repo

_REAL_PR_LINT_DEFAULTS = dict(approvals.PR_LINT_DEFAULTS)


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


def test_positive_leading_double_star_include_matches_root_file(inputs: dict[str, Any]) -> None:
    """A positive `**/*.py` include glob matches root-level `app.py` (uses `under()`, not raw fnmatch)."""
    first = inputs["set_paths"](PATHS | {"lint": ["**/*.py"]})
    lint = step("lint")
    key_before = approvals.inputs_key(first, lint)
    assert key_before is not None

    second = inputs["commit"]({"app.py": "value = 123\n"})
    assert approvals.inputs_key(second, lint) != key_before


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
        ([" !docs/**"], "leading whitespace before `!`"),
        ([" !"], "leading whitespace before `!`"),
        (["! docs/**"], "whitespace after `!`"),
        (["! !x"], "whitespace after `!`"),
        (["!/docs/**"], "root-prefixed negated `paths` pattern"),
        (["!./docs/**"], "root-prefixed negated `paths` pattern"),
        (["!docs/"], "directory-style negated `paths` pattern"),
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


def test_default_risk_levels_include_high_risk_paths_and_allow_override() -> None:
    omitted = loop_md()
    table = approvals.risk_table(omitted)
    assert list(table) == ["low", "high", "critical"]
    assert table["high"]["label"] == "risk:high"
    assert table["high"]["merge"] == "go"
    assert "verifier" not in table["high"]["when"]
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


def test_default_bot_lanes_waive_issue_and_evidence_while_keeping_review_and_allow_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    omitted = loop_md()
    defaults = approvals.bot_lanes_of(omitted)
    by_login = {lane["login"]: lane for lane in defaults}
    assert {
        "dependabot[bot]",
        "renovate[bot]",
        "renovate",
        "renovate-pack-bump",
        "pack-bump",
    } <= set(by_login)
    assert approvals.bot_lanes_of(None) == []

    # Dependabot lockfile PR matches default lane: waives issue+evidence, still requires review.
    dep_pr = {
        **pull(files=("uv.lock", "web/package.json")),
        "author": {"__typename": "Bot", "login": "dependabot"},
        "authored": {"nodes": [authored("dependabot[bot]")]},
    }
    assert approvals.bot_waives(dep_pr, omitted) == {"issue", "evidence"}
    assert approvals.exempt(dep_pr, omitted) is False

    # renovate[bot] lockfile PR matches default lane: waives issue+evidence, still requires review.
    ren_bot_pr = {
        **pull(files=("package.json",)),
        "author": {"__typename": "Bot", "login": "renovate"},
        "authored": {"nodes": [authored("renovate[bot]")]},
    }
    assert approvals.bot_waives(ren_bot_pr, omitted) == {"issue", "evidence"}
    assert approvals.exempt(ren_bot_pr, omitted) is False

    # Renovate branch PR matches default lane: waives issue+evidence, still requires review.
    ren_pr = {
        **pull(files=("package.json", "package-lock.json")),
        "headRefName": "renovate/all-minor",
        "author": {"__typename": "User", "login": "maintainer"},
        "authored": {"nodes": [authored("maintainer")]},
    }
    assert approvals.bot_waives(ren_pr, omitted) == {"issue", "evidence"}
    assert approvals.exempt(ren_pr, omitted) is False

    # renovate-pack-bump requires a verified tag-pin proof (not unconditionally exempt).
    assert by_login["renovate-pack-bump"]["verifier"] == "tag-pin"
    monkeypatch.setattr(approvals, "pin_target", lambda _pr: None)
    pack_pr = {
        **pull(files=("apm.yml",)),
        "headRefName": "renovate/agent-packages",
        "isCrossRepository": False,
        "author": {"__typename": "Bot", "login": "renovate"},
        "authored": {"nodes": [authored("renovate[bot]")]},
    }
    assert approvals.laning(pack_pr, omitted) is None
    assert approvals.exempt(pack_pr, omitted) is False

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


@pytest.mark.parametrize(
    ("branch", "files", "pinned"),
    [
        ("renovate/agent-packages", ("apm.yml", "apm.lock.yaml"), True),
        ("claude/ready-pack-bump-v1", ("apm.yml", "apm.lock.yaml"), True),
        ("renovate/lodash", ("package.json", "package-lock.json"), False),
    ],
    ids=["renovate-agent-packages", "pack-bump", "renovate-branch"],
)
def test_default_bot_lanes_exempt_branch_prs_from_pr_lint(
    landing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    branch: str,
    files: tuple[str, ...],
    pinned: bool,
) -> None:
    """When `bot_lanes` is omitted and `pr_lint` is active, built-in branch lanes are exempt from `pr_lint`."""
    monkeypatch.setitem(approvals.PR_LINT_DEFAULTS, "mode", _REAL_PR_LINT_DEFAULTS["mode"])
    monkeypatch.setattr(approvals, "pin_target", lambda _pr: "v1" if pinned else None)
    monkeypatch.setattr(approvals, "full_pin_target", lambda _pr: None)
    monkeypatch.setattr(approvals, "changed", lambda _pr: [])
    put_policy(Path(), gatekeeper_md(""))
    mine = landing["pull"]
    mine.update(pull(files=files, reviews=() if pinned else (VERDICT,)))
    mine.update(
        headRefName=branch,
        body="Bump",
        author={"__typename": "User", "login": "maintainer"},
    )
    mine["closingIssuesReferences"]["nodes"] = []
    mine["authored"] = {"totalCount": 1, "nodes": [authored("maintainer")]}
    code, lines = gate(capsys, "check", "merge", "7")
    assert code == 0, lines

    # Explicitly clearing `bot_lanes: {}` removes the exemption so `pr_lint` refuses the missing Door line.
    put_policy(Path(), gatekeeper_md("bot_lanes: {}\n"))
    code_cleared, lines_cleared = gate(capsys, "check", "merge", "7")
    assert code_cleared == 1, lines_cleared
    assert any("**Door:**" in line for line in lines_cleared), lines_cleared


@pytest.mark.parametrize(
    ("kind", "login", "branch", "files"),
    [
        ("Bot", "dependabot", "dependabot/uv/x", ("uv.lock",)),
        ("Bot", "renovate", "renovate/x", ("package.json",)),
        ("User", "maintainer", "renovate/x", ("pyproject.toml",)),
    ],
    ids=["dependabot", "renovate-bot", "renovate-branch"],
)
def test_opted_out_repo_with_default_bot_lanes_keeps_bot_prs_outside(
    landing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    kind: str,
    login: str,
    branch: str,
    files: tuple[str, ...],
) -> None:
    """With `land.require_trail: false` and omitted `bot_lanes`, built-in default lanes do not pull bot PRs into the loop."""
    put_policy(Path(), OPTED)
    mine = landing["pull"]
    mine.update(pull(files=files))
    mine.update(headRefName=branch, body="Bump", author={"__typename": kind, "login": login})
    mine["reviews"]["nodes"] = []
    mine["closingIssuesReferences"]["nodes"] = []
    mine["authored"] = {"nodes": [authored(login + ("[bot]" if kind == "Bot" else ""))]}
    code, _lines = gate(capsys, "check", "merge", "7")
    assert code == approvals.OUTSIDE


@pytest.mark.parametrize("extra", ["", "bot_lanes: {}\n"], ids=["omitted-lanes", "empty-lanes"])
@pytest.mark.parametrize(
    ("kind", "login", "branch", "files"),
    [
        ("Bot", "dependabot", "dependabot/github_actions/x", (".github/workflows/ci.yml",)),
        ("Bot", "renovate", "renovate/actions", (".github/workflows/ci.yml",)),
        ("Bot", "renovate", "renovate/all", (".github/workflows/ci.yml", "package.json")),
        ("User", "maintainer", "fix-ci", (".github/workflows/ci.yml",)),
        ("User", "maintainer", "fix-owners", ("CODEOWNERS",)),
        ("User", "maintainer", "fix-policy", (".gatekeeper.yml",)),
    ],
    ids=[
        "dependabot-workflow",
        "renovate-workflow",
        "renovate-workflow-and-manifest",
        "person-workflow",
        "person-codeowners",
        "person-gatekeeper-yml",
    ],
)
def test_opted_out_repo_with_omitted_risk_keeps_default_risk_paths_outside(
    landing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    extra: str,
    kind: str,
    login: str,
    branch: str,
    files: tuple[str, ...],
) -> None:
    """With `land.require_trail: false` and omitted `risk`, built-in default `risk` paths do not hold outside PRs."""
    put_policy(Path(), gatekeeper_md("land:\n  require_trail: false\n" + extra))
    mine = landing["pull"]
    mine.update(pull(files=files))
    mine.update(headRefName=branch, body="Bump", author={"__typename": kind, "login": login})
    mine["reviews"]["nodes"] = []
    mine["closingIssuesReferences"]["nodes"] = []
    mine["authored"] = {"nodes": [authored(login + ("[bot]" if kind == "Bot" else ""))]}
    code, _lines = gate(capsys, "check", "merge", "7")
    assert code == approvals.OUTSIDE


@pytest.mark.parametrize(
    ("kind", "login", "branch", "files"),
    [
        ("Bot", "dependabot", "dependabot/github_actions/x", (".github/workflows/ci.yml",)),
        ("Bot", "renovate", "renovate/actions", (".github/workflows/ci.yml",)),
        ("User", "maintainer", "fix-ci", (".github/workflows/ci.yml",)),
        ("User", "maintainer", "fix-owners", ("CODEOWNERS",)),
    ],
    ids=["dependabot-workflow", "renovate-workflow", "person-workflow", "person-codeowners"],
)
def test_opted_out_repo_with_explicit_risk_holds_outside_prs(
    landing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    kind: str,
    login: str,
    branch: str,
    files: tuple[str, ...],
) -> None:
    """With `land.require_trail: false` and explicit `risk.levels`, risk path rules still hold outside PRs."""
    put_policy(
        Path(),
        gatekeeper_md(
            "land:\n"
            "  require_trail: false\n"
            "risk:\n"
            "  levels:\n"
            "    - name: low\n"
            "    - name: high\n"
            "      label: risk:high\n"
            "      when:\n"
            "        paths:\n"
            "          - .github/**\n"
            "          - CODEOWNERS\n"
            "      merge: go\n"
        ),
    )
    mine = landing["pull"]
    mine.update(pull(files=files))
    mine.update(headRefName=branch, body="Bump", author={"__typename": kind, "login": login})
    mine["reviews"]["nodes"] = []
    mine["closingIssuesReferences"]["nodes"] = []
    mine["authored"] = {"nodes": [authored(login + ("[bot]" if kind == "Bot" else ""))]}
    code, lines = gate(capsys, "check", "merge", "7")
    assert code == 1
    assert any("approved:merge" in line for line in lines), lines


@pytest.mark.parametrize("label", ["risk:high", "risk:critical"])
def test_opted_out_repo_with_omitted_risk_still_holds_risk_high_label(
    landing: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    label: str,
) -> None:
    """With `land.require_trail: false` and omitted `risk`, an explicit `risk:high`/`risk:critical` label still holds the outside PR."""
    put_policy(Path(), gatekeeper_md("land:\n  require_trail: false\n"))
    mine = landing["pull"]
    mine.update(pull(files=("src/app.py",), labels=(label,)))
    mine.update(
        headRefName="fix-app", body="Fix", author={"__typename": "User", "login": "maintainer"}
    )
    mine["reviews"]["nodes"] = []
    mine["closingIssuesReferences"]["nodes"] = []
    mine["authored"] = {"nodes": [authored("maintainer")]}
    code, lines = gate(capsys, "check", "merge", "7")
    assert code == 1
    assert any(label in line and "approved:merge" in line for line in lines), lines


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


@pytest.mark.parametrize("text", ["", policy(mode="warn")], ids=["omitted", "explicit-warn"])
def test_default_issue_lint_warns_hyg002_on_public_repo(
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    text: str,
) -> None:
    """When `issue_lint` is omitted (or explicit `mode: warn`) on a public repo, HYG-002 warns by default."""
    checkout["write"](text)
    checkout["issue"] = spec_issue(spec_issue()["body"] + "\nSee /home/alice/private/notes.md\n")
    monkeypatch.setattr(approvals, "repo_settings", lambda: {"private": False})
    code, _out, err = approve(capsys)
    assert code == 0
    assert any("HYG-002" in line for line in err.splitlines()), err


@pytest.mark.parametrize(
    "exc",
    [
        approvals.Refused("gh api repos/{owner}/{repo}: HTTP 502"),
        subprocess.CalledProcessError(1, ["gh", "api", "repos/{owner}/{repo}"], "", "HTTP 502"),
        OSError("gh not found"),
        ValueError("malformed json"),
    ],
    ids=["refused", "called-process-error", "os-error", "value-error"],
)
def test_warn_mode_does_not_crash_when_repo_visibility_unreadable(
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    exc: Exception,
) -> None:
    """Under advisory `mode: warn` (omitted `issue_lint`), an unreadable visibility API does not block `approve spec`."""
    checkout["write"]("")
    checkout["issue"] = spec_issue(spec_issue()["body"] + "\nSee /home/alice/private/notes.md\n")

    def down() -> dict[str, Any]:
        raise exc

    monkeypatch.setattr(approvals, "repo_settings", down)
    code, _out, _err = approve(capsys)
    assert code == 0


@pytest.mark.parametrize("verb", ["approve-spec", "check-build", "lint-issue"])
def test_enforce_and_lint_issue_fail_closed_when_repo_visibility_unreadable(
    checkout: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    verb: str,
) -> None:
    """With `issue_lint.mode: enforce` (and in `lint-issue`), an unreadable repo visibility fails closed (exit 1, no writes)."""
    checkout["write"](policy(mode="enforce"))
    checkout["issue"] = spec_issue(spec_issue()["body"] + "\nSee /home/alice/private/notes.md\n")
    checkout["pull"]["closingIssuesReferences"]["nodes"] = [checkout["issue"]]

    def down() -> dict[str, Any]:
        raise approvals.Refused("gh api repos/{owner}/{repo}: HTTP 502")

    monkeypatch.setattr(approvals, "repo_settings", down)
    if verb == "approve-spec":
        code, _out, _err = approve(capsys)
    elif verb == "check-build":
        code, _out, _err = build(capsys, "7")
    else:
        code = approvals.main(["lint-issue", "1"])
        capsys.readouterr()
    assert code == 1
    assert checkout["writes"] == []
