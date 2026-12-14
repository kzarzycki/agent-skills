from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = PLUGIN_ROOT / "skills" / "chief-of-staff"
CONTRACTS_DIR = SKILL_DIR / "contracts"
SCRIPTS_DIR = SKILL_DIR / "scripts"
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


def test_skill_md_contract_references_exist_in_packaged_skill() -> None:
    """#4177: every contracts/*.role.yaml referenced in SKILL.md must ship inside skills/chief-of-staff/."""
    import re

    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r"contracts/[A-Za-z0-9_.-]+\.role\.yaml", skill_md)))
    assert refs == ["contracts/cos.role.yaml", "contracts/pm.role.yaml"]
    for rel in refs:
        assert (SKILL_DIR / rel).is_file(), f"packaged skill missing referenced contract: {rel}"


def test_contract_validation_fails_closed(tmp_path: Path) -> None:
    # Unknown allow capability
    bad_allow = tmp_path / "bad-allow.yaml"
    bad_allow.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "role": "bad-role",
                "capabilities": {"allow": ["does.not.exist"], "forbid": ["os.shell"]},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(render_adapter.ContractError, match="unknown or non-allowable"):
        render_adapter.load_contract(bad_allow)

    # Unknown or unenforceable forbid capability (e.g. memory.retain in forbid)
    for bad_cap in ("does.not.exist", "memory.retain"):
        bad_forbid = tmp_path / f"bad-forbid-{bad_cap}.yaml"
        bad_forbid.write_text(
            yaml.safe_dump(
                {
                    "schema_version": 1,
                    "role": "bad-role",
                    "capabilities": {"allow": ["cos.board.read"], "forbid": [bad_cap]},
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(render_adapter.ContractError, match="unknown or unenforceable"):
            render_adapter.load_contract(bad_forbid)

    # Forbidden capability placed in allow
    bad_in_allow = tmp_path / "forbid-in-allow.yaml"
    bad_in_allow.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "role": "bad-role",
                "capabilities": {"allow": ["os.shell"], "forbid": []},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(render_adapter.ContractError, match="unknown or non-allowable"):
        render_adapter.load_contract(bad_in_allow)

    # Unsupported schema_version
    bad_ver = tmp_path / "bad-ver.yaml"
    bad_ver.write_text(
        yaml.safe_dump(
            {
                "schema_version": 99,
                "role": "bad-role",
                "capabilities": {"allow": [], "forbid": []},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(render_adapter.ContractError, match="unsupported schema_version"):
        render_adapter.load_contract(bad_ver)

    # Overlap
    overlap = tmp_path / "overlap.yaml"
    overlap.write_text(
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
        render_adapter.load_contract(overlap)

    # Renderer fails closed if constructed RoleContract has an unenforceable forbid
    synthetic = render_adapter.RoleContract(
        role="x",
        title="X",
        description="",
        instructions="",
        allow=(),
        forbid=("custom.unenforceable",),
    )
    with pytest.raises(render_adapter.ContractError, match="cannot structurally enforce"):
        render_adapter.render_adapter(synthetic, "codex")


def test_render_omnigent_emits_valid_spec_and_enforces_all_prohibitions(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "omnigent")
    spec = yaml.safe_load(out["config.yaml"])

    assert spec["spec_version"] == 1
    assert spec["executor"]["type"] == "omnigent"
    assert spec["executor"]["config"]["harness"] == "claude-native"
    assert spec["spawn"] is True
    assert set(spec["tool_groups"].keys()) == set(render_adapter._OMNIGENT_ALL_TOOL_GROUPS)
    assert spec["tool_groups"]["browser"] is False
    assert spec["tool_groups"]["files"] is False
    assert spec["tool_groups"]["gadgets"] is False
    assert spec["tool_groups"]["projects"] is True

    disallowed = set(spec["executor"]["config"]["disallowed_tools"])
    assert {
        "Bash",
        "run_command",
        "send_command_input",
        "sys_os_shell",
        "Write",
        "Edit",
        "write_file",
        "edit_file",
    }.issubset(disallowed)

    policies = spec["guardrails"]["policies"]
    assert policies["read_only_os"] == {
        "type": "function",
        "handler": "omnigent.policies.builtins.orchestration.read_only_os",
    }
    assert policies["github_read_only"] == {
        "type": "function",
        "handler": "omnigent.policies.builtins.github.github_policy",
        "factory_params": {"read_all": True, "write_repos": []},
    }
    cel_pol = policies["enforce_capability_contract"]
    assert cel_pol["type"] == "function"
    assert cel_pol["handler"] == "omnigent.policies.builtins.cel.cel_policy"
    cel_expr = cel_pol["factory_params"]["expression"]
    for token in (
        "event.target",
        "event.data",
        "Bash",
        "spawn_agent",
        "sys_session_create",
        "worker",
        "verifier",
    ):
        assert token in cel_expr
    assert "event.tool_name" not in cel_expr
    assert "event.arguments" not in cel_expr
    # Dispatch clause must conjoin tool name AND blocked role (kills m23-cel-dispatch-or)
    assert (
        '["Agent", "Task", "invoke_subagent", "spawn_agent", "sys_session_create"]) && ('
        in cel_expr
    )

    # Exercise the rendered Omnigent guard script directly (kills m09 & m15)
    guard = tmp_path / "chief-of-staff-guard.py"
    guard.write_text(out["chief-of-staff-guard.py"], encoding="utf-8")

    def run_guard(payload: dict) -> str:
        proc = subprocess.run(
            [sys.executable, "-B", str(guard)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"]

    assert run_guard({"tool_name": "Bash", "tool_input": {"command": "ls"}}) == "deny"
    assert (
        run_guard({"tool_name": "sys_session_create", "tool_input": {"role": "verifier"}}) == "deny"
    )
    assert (
        run_guard({"tool_name": "sys_session_create", "tool_input": {"role": "worker"}}) == "deny"
    )
    assert run_guard({"tool_name": "sys_session_create", "tool_input": {"role": "lead"}}) == "allow"


@pytest.mark.skipif(
    importlib.util.find_spec("omnigent.policies") is None,
    reason="requires omnigent package installed for live AgentSpec/CEL evaluation (#4140)",
)
def test_render_omnigent_live_parse_validate_and_cel_evaluation(tmp_path: Path) -> None:
    from omnigent.policies.builtins.cel import cel_policy as omni_cel_policy
    from omnigent.spec import parser as omni_parser
    from omnigent.spec import validator as omni_validator

    for contract_name in ("cos.role.yaml", "pm.role.yaml"):
        contract = render_adapter.load_contract(CONTRACTS_DIR / contract_name)
        out = render_adapter.render_adapter(contract, "omnigent")
        spec = yaml.safe_load(out["config.yaml"])
        cel_pol = spec["guardrails"]["policies"]["enforce_capability_contract"]

        bundle_dir = tmp_path / f"omni-{contract.role}"
        bundle_dir.mkdir()
        (bundle_dir / "config.yaml").write_text(out["config.yaml"], encoding="utf-8")
        parsed_spec = omni_parser.parse(bundle_dir)
        val_res = omni_validator.validate(parsed_spec)
        assert val_res.valid, val_res.errors

        cel_fn = omni_cel_policy(**cel_pol["factory_params"])
        assert cel_fn({"type": "tool_call", "target": "Bash", "data": {}})["result"] == "DENY"
        assert (
            cel_fn(
                {
                    "type": "tool_call",
                    "target": "Agent",
                    "data": {"subagent_type": "verifier"},
                }
            )["result"]
            == "DENY"
        )
        assert (
            cel_fn(
                {
                    "type": "tool_call",
                    "target": "spawn_agent",
                    "data": {"agent_type": "worker"},
                }
            )["result"]
            == "DENY"
        )
        assert (
            cel_fn(
                {
                    "type": "tool_call",
                    "target": "Agent",
                    "data": {"subagent_type": "lead"},
                }
            )["result"]
            == "ALLOW"
        )


def test_render_claude_code_standalone_scoping_skills_and_guard_hook(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "claude-code")
    md = out["chief-of-staff.md"]
    frontmatter = yaml.safe_load(md.split("---", 2)[1])
    settings = json.loads(out["settings.hooks.json"])

    # Preloads chief-of-staff skill for CoS, and does NOT strip read-only tools on fs.write_code
    assert frontmatter["skills"] == ["chief-of-staff"]
    assert "Bash" in frontmatter["disallowedTools"]
    assert {"Edit", "Write", "MultiEdit", "NotebookEdit"}.issubset(
        set(frontmatter["disallowedTools"])
    )
    assert not ({"Read", "Glob", "Grep"} & set(frontmatter["disallowedTools"]))
    assert "mcp__cos-ops__cos_board_read" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_on_duty_get" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_on_duty_set" in frontmatter["tools"]
    assert "mcp__cos-ops__cos_tracker_issue" in frontmatter["tools"]
    assert "Bash" not in frontmatter["tools"]

    # PM contract uses its own instructions path instead of hardcoding chief-of-staff skill
    pm_contract = render_adapter.load_contract(CONTRACTS_DIR / "pm.role.yaml")
    pm_out = render_adapter.render_adapter(pm_contract, "claude-code")
    pm_fm = yaml.safe_load(pm_out["project-manager.md"].split("---", 2)[1])
    assert "skills" not in pm_fm
    assert "roles/pm.md" in pm_out["project-manager.md"]

    # Project-wide settings MUST NOT strip tools from leads/users; hook matcher is '*'
    assert "permissions" not in settings
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == "*"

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

    # Enforced for chief-of-staff
    cos_agent = "chief-of-staff"
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "Bash",
                    "tool_input": {"command": "gh pr merge 1"},
                }
            )
        )["permissionDecision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "Write",
                    "tool_input": {"file_path": "a.py"},
                }
            )
        )["permissionDecision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "verifier"},
                }
            )
        )["permissionDecision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "worker"},
                }
            )
        )["permissionDecision"]
        == "deny"
    )
    for forge_tool in (
        "mcp__github__merge_pull_request",
        "mcp__github__enable_pull_request_auto_merge",
        "mcp__github__pull_request_review_write",
        "mcp__github__update_ref",
        "mcp__github__push_files",
        "mcp__github__create_workflow_dispatch",
    ):
        assert (
            run_hook(
                json.dumps({"agent_type": cos_agent, "tool_name": forge_tool, "tool_input": {}})
            )["permissionDecision"]
            == "deny"
        )

    # Allowed for chief-of-staff: lead dispatch & cos-ops (even if name contains 'workflow')
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "lead"},
                }
            )
        )["permissionDecision"]
        == "allow"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "mcp__cos-ops__cos_board_read",
                    "tool_input": {},
                }
            )
        )["permissionDecision"]
        == "allow"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "mcp__cos-ops__cos_workflow_status",
                    "tool_input": {},
                }
            )
        )["permissionDecision"]
        == "allow"
    )
    # cos-ops exemption: even a cos-ops tool whose name contains a forge needle is allowed (kills m04)
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "mcp__cos-ops__cos_merge_pr_status",
                    "tool_input": {},
                }
            )
        )["permissionDecision"]
        == "allow"
    )
    # Narrow workflow needles: read-only get_workflow_run is allowed (kills m05)
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": cos_agent,
                    "tool_name": "mcp__github__get_workflow_run",
                    "tool_input": {},
                }
            )
        )["permissionDecision"]
        == "allow"
    )

    # Scoped to role: plain interactive sessions (no agent_type) AND leads keep their tools
    for tool in ("Bash", "Read", "Edit", "Write"):
        assert (
            run_hook(json.dumps({"tool_name": tool, "tool_input": {}}))["permissionDecision"]
            == "allow"
        )
    assert (
        run_hook(
            json.dumps(
                {"agent_type": "lead", "tool_name": "Bash", "tool_input": {"command": "pytest"}}
            )
        )["permissionDecision"]
        == "allow"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "agent_type": "lead",
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "verifier"},
                }
            )
        )["permissionDecision"]
        == "allow"
    )

    # Fail-closed on malformed JSON, non-object JSON, and missing tool_name for CoS
    assert run_hook("not-valid-json")["permissionDecision"] == "deny"
    assert run_hook("[1, 2, 3]")["permissionDecision"] == "deny"
    assert (
        run_hook(json.dumps({"agent_type": cos_agent, "tool_input": {}}))["permissionDecision"]
        == "deny"
    )


def test_render_agy_enforces_real_call_shapes(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "agy")
    settings = json.loads(out["settings.json"])
    hooks = json.loads(out["hooks.json"])

    denied = set(settings["permissions"]["deny"])
    assert {"run_command", "write_file", "edit_file", "replace_file_content"}.issubset(denied)
    assert hooks["hooks"]["PreToolUse"][0]["matcher"] == "*"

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
    # Real agy invoke_subagent Subagents array shape
    assert (
        run_hook(
            json.dumps(
                {
                    "toolCall": {
                        "name": "invoke_subagent",
                        "args": {"Subagents": [{"TypeName": "verifier", "Role": "Reviewer"}]},
                    }
                }
            )
        )["decision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "toolCall": {
                        "name": "invoke_subagent",
                        "args": {"Subagents": [{"TypeName": "worker"}]},
                    }
                }
            )
        )["decision"]
        == "deny"
    )
    # Real agy call_mcp_tool shape for forge mutations
    assert (
        run_hook(
            json.dumps(
                {
                    "toolCall": {
                        "name": "call_mcp_tool",
                        "args": {"ServerName": "github", "ToolName": "merge_pull_request"},
                    }
                }
            )
        )["decision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "toolCall": {
                        "name": "call_mcp_tool",
                        "args": {"ServerName": "github", "ToolName": "pull_request_review_write"},
                    }
                }
            )
        )["decision"]
        == "deny"
    )
    assert (
        run_hook(
            json.dumps(
                {
                    "toolCall": {
                        "name": "call_mcp_tool",
                        "args": {"ServerName": "cos-ops", "ToolName": "cos_values_get"},
                    }
                }
            )
        )["decision"]
        == "allow"
    )
    assert run_hook("{bad json")["decision"] == "deny"


def test_render_codex_valid_toml_and_pretooluse_guard(tmp_path: Path) -> None:
    contract = render_adapter.load_contract(CONTRACTS_DIR / "cos.role.yaml")
    out = render_adapter.render_adapter(contract, "codex")
    parsed = tomllib.loads(out["config.toml"])

    assert parsed["sandbox_mode"] == "read-only"
    assert parsed["approval_policy"] == "never"
    assert "capabilities" not in parsed  # Codex --strict-config rejects unknown tables
    assert parsed["mcp_servers"]["cos-ops"]["command"] == "cos-ops"

    hooks = json.loads(out["hooks.json"])
    assert hooks["hooks"]["PreToolUse"][0]["matcher"] == "*"

    guard = tmp_path / "chief-of-staff-guard.py"
    guard.write_text(out["chief-of-staff-guard.py"], encoding="utf-8")

    def run_hook(payload: dict) -> str:
        proc = subprocess.run(
            [sys.executable, "-B", str(guard)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"]

    assert run_hook({"tool_name": "shell", "tool_input": {"command": "ls"}}) == "deny"
    assert run_hook({"tool_name": "apply_patch", "tool_input": {}}) == "deny"
    assert run_hook({"tool_name": "mcp__github__merge_pull_request", "tool_input": {}}) == "deny"
    assert (
        run_hook({"tool_name": "spawn_agent", "tool_input": {"agent_type": "verifier"}}) == "deny"
    )
    assert run_hook({"tool_name": "spawn_agent", "tool_input": {"agent_type": "worker"}}) == "deny"
    assert run_hook({"tool_name": "spawn_agent", "tool_input": {"agent_type": "lead"}}) == "allow"
    assert run_hook({"tool_name": "Agent", "tool_input": {"subagent_type": "verifier"}}) == "deny"
    assert run_hook({"tool_name": "mcp__cos-ops__cos_board_read", "tool_input": {}}) == "allow"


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
