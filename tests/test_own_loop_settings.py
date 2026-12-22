"""This repo's own .gatekeeper.yml parses with the approvals.py it ships and with the copy apm installed
(.agents/plugins or .claude/skills), which is what lands this repo's PRs, so a settings change either copy can't read
fails here instead of refusing every land in this repo (#548, #613)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
# The shipped gatekeeper is its own package's; a release before the package split installed it in engineering-loop.
# apm 0.39 installs the gatekeeper package as a native Claude plugin under .agents/plugins/, where engineering-loop's
# gatekeeper.py is only a shim that runs it, so the plugin is looked at first.
COPIES = {
    copy: next(
        path
        for root in roots
        for folder in ("gatekeeper", "engineering-loop")
        for name in ("gatekeeper.py", "approvals.py")
        if (path := root / "skills" / folder / "scripts" / name).exists()
    )
    for copy, roots in (
        ("shipped", (REPOSITORY / "gatekeeper",)),
        ("installed", (REPOSITORY / ".agents/plugins/gatekeeper", REPOSITORY / ".claude")),
    )
}


@pytest.mark.parametrize("copy", COPIES)
def test_this_repos_policy_and_tracker_settings_parse(copy: str, monkeypatch) -> None:
    """A refusal raises the copy's Refused with the reader's own message, which fails the test."""
    spec = importlib.util.spec_from_file_location(f"approvals_{copy}", COPIES[copy])
    assert spec and spec.loader
    approvals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(approvals)
    monkeypatch.setattr(approvals, "toplevel", lambda: REPOSITORY)
    if str(getattr(approvals, "POLICY", "")) != ".gatekeeper.yml":
        # the installed pack is the released tag apm.yml pins: one before .gatekeeper.yml (#4039) reads the
        # docs/agents/ files this repo no longer has, until the release and the pack bump
        assert copy == "installed", "the shipped gatekeeper reads .gatekeeper.yml"
        pytest.skip(f"the installed pack predates .gatekeeper.yml: it reads {approvals.POLICY}")
    # the checkout's own file, not origin/main's: this repo's policy as the change ships it (the PR that adds the
    # file has none on its base)
    monkeypatch.setenv(approvals.WORKING_TREE_POLICY, "1")
    try:
        tracker, policy = approvals.project()
    except approvals.Refused as refusal:
        # The installed pack is the released tag apm.yml pins, so a setting this repo's docs adopt before that tag
        # exists is unknown to it until the pin moves; skip on that alone, never on another refusal.
        if copy == "installed" and "unknown setting" in str(refusal):
            pytest.skip(f"the installed pack predates a setting the docs use: {refusal}")
        raise
    risk = approvals.settings(policy).get("risk", {})
    if copy == "installed" and "levels" not in risk:
        pytest.skip(
            "the installed pack predates `risk.levels`: it ignores the table until the pin moves"
        )
    assert any(level.get("when", {}).get("paths") for level in risk["levels"])
    # settings() takes any string for `gate`; gate() is what local-ci refuses a malformed one with
    assert approvals.gate()[1]
    assert approvals.tracker_settings(tracker)
    assert approvals.label_names(tracker)["component"]
    # qualify's QUALIFY_TIMEOUT exit (tools/capability_pack/cli.py), so a gate timed out on a loaded host is a
    # machine fault local-ci refuses, never a red gate (#851)
    assert approvals.settings(policy).get("machine_exit") == 78


def test_hook_script_the_settings_name_is_tracked() -> None:
    """A fresh checkout must hold the script settings.json runs, or every Bash call fails (#1432)."""
    root = Path(__file__).resolve().parents[1]
    settings = json.loads((root / ".claude" / "settings.json").read_text())
    commands = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
    # every hook script the settings run, whatever package the pinned release ships it under
    scripts = sorted({m for c in commands for m in re.findall(r"\.claude/hooks/[\w./-]+\.py", c)})
    assert scripts, "settings.json names no .claude/hooks script"
    for script in scripts:
        assert (root / script).is_file(), f"{script} is named by settings.json but missing"
        tracked = subprocess.run(
            ["git", "ls-files", script], cwd=root, capture_output=True, text=True, check=True
        )
        assert tracked.stdout.strip() == script, f"{script} is not git-tracked"
    # --no-index: git skips ignore rules for a tracked path, so the plain command passes with the ignore line back
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", ".claude/hooks"], cwd=root, check=False
    )
    assert ignored.returncode == 1, (
        ".claude/hooks/ is git-ignored: a later hook would miss a fresh checkout"
    )


def test_every_plugin_has_a_component() -> None:
    """`check build` refuses an issue with no listed `area:` label, so a plugin missing from `components` blocks
    every issue that touches only it (#2185)."""
    spec = importlib.util.spec_from_file_location("approvals_components", COPIES["shipped"])
    assert spec and spec.loader
    approvals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(approvals)
    tracker = (REPOSITORY / ".gatekeeper.yml").read_text()
    components = {
        name.removeprefix("area:") for name in approvals.label_names(tracker)["component"]
    }
    plugins = {path.parent.parent.name for path in REPOSITORY.glob("*/.claude-plugin/plugin.json")}
    assert plugins <= components, f"no component for: {sorted(plugins - components)}"


def test_breakglass_smoke_is_the_gate_and_check_land_is_gone() -> None:
    """Break-glass's smoke is the `gate` command (check-fast), so the worker's gate record already proves the head
    builds; `check-land` duplicated check-fast minus the Mergify drift check and is gone (#2260)."""
    import tomllib

    spec = importlib.util.spec_from_file_location("approvals_smoke", COPIES["shipped"])
    assert spec and spec.loader
    approvals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(approvals)
    # this checkout's file, not project()'s origin/main copy, so the test judges the change it ships with
    policy = approvals.Policy((REPOSITORY / ".gatekeeper.yml").read_text())
    assert approvals.breakglass_settings(policy)["smoke"] == approvals.settings(policy)["gate"]
    assert "mise run check-fast" in approvals.settings(policy)["gate"]
    tasks = tomllib.loads((REPOSITORY / "mise.toml").read_text())["tasks"]
    assert "check-land" not in tasks
