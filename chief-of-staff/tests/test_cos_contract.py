from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = PLUGIN_ROOT / "contracts"
SCRIPTS_DIR = PLUGIN_ROOT / "skills" / "chief-of-staff" / "scripts"
RENDER_SCRIPT = SCRIPTS_DIR / "render_adapter.py"

sys.path.insert(0, str(SCRIPTS_DIR))
import render_adapter

REQUIRED_FORBID = {
    "os.shell",
    "fs.write_code",
    "forge.merge_pr",
    "forge.approve_pr",
    "forge.push",
    "orchestration.dispatch_worker",
    "orchestration.dispatch_verifier",
}


@pytest.mark.parametrize("filename", ["cos.role.yaml", "pm.role.yaml"])
def test_contracts_validate_and_enforce_required_prohibitions(filename: str) -> None:
    path = CONTRACTS_DIR / filename
    assert path.exists(), f"missing contract: {path}"
    contract = render_adapter.load_contract(path)
    assert contract.role
    assert REQUIRED_FORBID.issubset(set(contract.forbid))
    assert not (set(contract.allow) & set(contract.forbid))


def test_unknown_capability_fails_closed(tmp_path: Path) -> None:
    bad = tmp_path / "bad.role.yaml"
    bad.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "role": "bad-role",
                "capabilities": {"allow": ["does.not.exist"], "forbid": ["os.shell"]},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(render_adapter.ContractError, match="unknown allow capabilities"):
        render_adapter.load_contract(bad)


def test_overlapping_allow_and_forbid_fails_closed(tmp_path: Path) -> None:
    bad = tmp_path / "overlap.role.yaml"
    bad.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "role": "overlap-role",
                "capabilities": {"allow": ["cos.board.read"], "forbid": ["cos.board.read"]},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(render_adapter.ContractError, match="both allowed and forbidden"):
        render_adapter.load_contract(bad)


def test_render_omnigent_enforces_all_prohibitions() -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "omnigent")
    spec = yaml.safe_load(out["chief-of-staff.agent.yaml"])
    policy = yaml.safe_load(out["chief-of-staff.policy.yaml"])

    assert spec["tool_groups_mode"] == "allowlist"
    assert spec["require_policy_enforcement"] is True
    assert spec["executor"]["config"]["allowed_tools"] == []
    disallowed = set(spec["executor"]["config"]["disallowed_tools"])
    assert {"Bash", "run_command", "Write", "Edit", "write_file", "edit_file"}.issubset(disallowed)
    assert spec["os_env"]["sandbox"]["read_only_root"] is True

    bundle = policy["policy_bundles"]["chief_of_staff_control_plane"]["policies"]
    handlers = {p["handler"]: p.get("config", {}) for p in bundle}
    assert "omnigent.policies.builtins.safety.allow_tools" in handlers
    assert "omnigent.policies.builtins.orchestration.read_only_os" in handlers
    gh_cfg = handlers["omnigent.policies.builtins.github.github_policy"]
    assert {"merge_pr", "approve_pr", "push"}.issubset(set(gh_cfg["deny_ops"]))
    assert policy["scripted_host_policy_constraints"]["caller_exclude_agents"] == ["chief-of-staff"]
    assert policy["scripted_host_policy_constraints"]["excluded_target_roles"] == [
        "worker",
        "verifier",
    ]


def test_render_claude_code_standalone_and_guard_hook(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "claude-code")
    md = out["chief-of-staff.md"]
    frontmatter = yaml.safe_load(md.split("---", 2)[1])

    assert "Bash" in frontmatter["disallowedTools"]
    assert {"Edit", "Write", "MultiEdit", "NotebookEdit"}.issubset(
        set(frontmatter["disallowedTools"])
    )
    assert "mcp__cos-ops__cos_board_read" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_on_duty_get" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_on_duty_set" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_tracker_issue" in frontmatter["tools"]
    assert "Bash" not in frontmatter["tools"]

    guard = tmp_path / "chief-of-staff-guard.py"
    guard.write_text(out["chief-of-staff-guard.py"], encoding="utf-8")

    def run_hook(payload: str) -> dict:
        proc = subprocess.run(
            [sys.executable, "-B", str(guard)],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)["hookSpecificOutput"]

    assert (
        run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "gh pr merge 1"}}))[
            "permissionDecision"
        ]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"tool_name": "Write", "tool_input": {"file_path": "a.py"}}))[
            "permissionDecision"
        ]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "verifier"}}))[
            "permissionDecision"
        ]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "worker"}}))[
            "permissionDecision"
        ]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"tool_name": "mcp__github__merge_pull_request", "tool_input": {}}))[
            "permissionDecision"
        ]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "lead"}}))[
            "permissionDecision"
        ]
        == "allow"
    )
    assert (
        run_hook(json.dumps({"tool_name": "mcp__cos-ops__cos_board_read", "tool_input": {}}))[
            "permissionDecision"
        ]
        == "allow"
    )
    assert run_hook("not-valid-json")["permissionDecision"] == "deny"


def test_render_agy_enforces_permissions_and_pretooluse_hook(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "agy")
    settings = json.loads(out["settings.json"])
    hooks = json.loads(out["hooks.json"])

    denied = set(settings["permissions"]["deny"])
    assert {"run_command", "write_file", "edit_file", "replace_file_content"}.issubset(denied)
    assert "PreToolUse" in hooks["hooks"]

    guard = tmp_path / "chief-of-staff-guard.py"
    guard.write_text(out["chief-of-staff-guard.py"], encoding="utf-8")

    def run_hook(payload: str) -> dict:
        proc = subprocess.run(
            [sys.executable, "-B", str(guard)],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)

    assert (
        run_hook(json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}))[
            "decision"
        ]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps({"toolCall": {"name": "invoke_subagent", "args": {"role": "verifier"}}})
        )["decision"]
        == "deny"
    )
    assert (
        run_hook(json.dumps({"toolCall": {"name": "mcp__cos-ops__cos_values_get", "args": {}}}))[
            "decision"
        ]
        == "allow"
    )
    assert run_hook("{bad json")["decision"] == "deny"


def test_render_codex_enforces_read_only_sandbox() -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "codex")
    toml_text = out["config.toml"]
    assert 'sandbox_mode = "read-only"' in toml_text
    assert 'blocked_dispatch_roles = ["worker", "verifier"]' in toml_text
    assert '"merge_pr"' in toml_text


def test_cli_writes_output_directory(tmp_path: Path) -> None:
    out_dir = tmp_path / "rendered"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RENDER_SCRIPT),
            "--contract",
            str(CONTRACTS_DIR / "cos.role.yaml"),
            "--target",
            "claude-code",
            "--out",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (out_dir / "chief-of-staff.md").exists()
    assert (out_dir / "chief-of-staff-guard.py").exists()
    assert (out_dir / "settings.hooks.json").exists()
