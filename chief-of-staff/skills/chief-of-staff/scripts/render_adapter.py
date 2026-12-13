#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Compile a portable CoS/PM role capability contract into harness-native enforcement artifacts.

    render_adapter.py --contract <role.yaml> --target <omnigent|claude-code|agy|codex> [--out <dir>]

Zero Omnigent runtime dependency: runs standalone with Python 3.11+ and PyYAML.
Fails closed on unknown capabilities, overlapping allow/forbid sets, or any
``forbid`` capability that a target adapter cannot enforce structurally.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SCHEMA_VERSION = 1
SUPPORTED_TARGETS = ("omnigent", "claude-code", "agy", "codex")

KNOWN_ALLOW_CAPABILITIES: frozenset[str] = frozenset(
    {
        "orchestration.session.spawn_lead",
        "orchestration.session.message",
        "orchestration.session.observe",
        "orchestration.session.lifecycle",
        "orchestration.host.inspect",
        "cos.values.read",
        "cos.start_gate.check",
        "cos.board.read",
        "cos.board.write",
        "cos.decisions.read",
        "cos.decisions.append",
        "cos.registry.read_write",
        "cos.on_duty.read_write",
        "tracker.read",
        "tracker.issue.create",
        "tracker.issue.comment",
        "owner.ask_card",
        "owner.inbox.post",
        "memory.recall",
        "memory.retain",
        "schedule.reminder",
    }
)

KNOWN_FORBID_CAPABILITIES: frozenset[str] = frozenset(
    {
        "os.shell",
        "fs.write_code",
        "forge.merge_pr",
        "forge.approve_pr",
        "forge.push",
        "orchestration.dispatch_worker",
        "orchestration.dispatch_verifier",
    }
)

ALL_KNOWN_CAPABILITIES: frozenset[str] = KNOWN_ALLOW_CAPABILITIES | KNOWN_FORBID_CAPABILITIES

# Canonical forbidden tools per capability across harnesses.
_CLAUDE_FORBIDDEN_TOOLS: dict[str, tuple[str, ...]] = {
    "os.shell": ("Bash",),
    "fs.write_code": ("Edit", "Write", "MultiEdit", "NotebookEdit", "Read", "Glob", "Grep"),
}

_AGY_FORBIDDEN_TOOLS: dict[str, tuple[str, ...]] = {
    "os.shell": ("run_command", "send_command_input"),
    "fs.write_code": (
        "write_file",
        "edit_file",
        "write_to_file",
        "replace_file_content",
        "multi_replace_file_content",
    ),
}

_OMNIGENT_FORBIDDEN_TOOLS: dict[str, tuple[str, ...]] = {
    "os.shell": ("Bash", "run_command", "send_command_input", "sys_os_shell"),
    "fs.write_code": (
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
        "write_file",
        "edit_file",
        "write_to_file",
        "replace_file_content",
        "multi_replace_file_content",
        "sys_os_write",
        "sys_os_edit",
    ),
}

# Capability -> cos-ops MCP tool names (used across standalone and Omnigent targets).
_COS_OPS_TOOLS: dict[str, tuple[str, ...]] = {
    "cos.values.read": ("mcp__cos-ops__cos_values_get",),
    "cos.start_gate.check": ("mcp__cos-ops__cos_start_gate_check",),
    "cos.board.read": ("mcp__cos-ops__cos_board_read",),
    "cos.board.write": ("mcp__cos-ops__cos_board_update",),
    "cos.decisions.read": ("mcp__cos-ops__cos_decision_digest",),
    "cos.decisions.append": ("mcp__cos-ops__cos_decision_log",),
    "cos.registry.read_write": (
        "mcp__cos-ops__cos_registry_list",
        "mcp__cos-ops__cos_registry_update",
    ),
    "cos.on_duty.read_write": (
        "mcp__cos-ops__cos_on_duty_get",
        "mcp__cos-ops__cos_on_duty_set",
    ),
    "tracker.read": ("mcp__cos-ops__cos_tracker_read",),
    "tracker.issue.create": ("mcp__cos-ops__cos_tracker_issue",),
    "tracker.issue.comment": ("mcp__cos-ops__cos_tracker_issue",),
}

# Capability -> Omnigent tool_groups keys.
_OMNIGENT_TOOL_GROUPS: dict[str, tuple[str, ...]] = {
    "orchestration.session.spawn_lead": ("session_control", "projects", "agent_discovery"),
    "orchestration.session.message": ("session_control",),
    "orchestration.session.observe": ("session_read",),
    "orchestration.session.lifecycle": ("session_control",),
    "orchestration.host.inspect": ("host_inspect",),
    "owner.ask_card": ("user_inbox",),
    "owner.inbox.post": ("user_inbox",),
    "memory.recall": ("memory",),
    "memory.retain": ("memory",),
    "schedule.reminder": ("scheduled_tasks",),
}

# Capability -> Omnigent allow_tools patterns.
_OMNIGENT_ALLOW_TOOLS: dict[str, tuple[str, ...]] = {
    "orchestration.session.spawn_lead": (
        "sys_session_create",
        "sys_project_list",
        "sys_agent_list",
        "sys_list_models",
    ),
    "orchestration.session.message": ("sys_session_send", "sys_session_message"),
    "orchestration.session.observe": (
        "sys_session_list",
        "sys_session_get_info",
        "sys_session_get_history",
        "sys_session_subscribe",
        "sys_session_unsubscribe",
        "sys_session_subscriptions",
    ),
    "orchestration.session.lifecycle": (
        "sys_session_stop",
        "sys_session_close",
        "sys_session_rename",
        "sys_session_keep",
        "sys_session_link_pr",
    ),
    "orchestration.host.inspect": (
        "sys_host_list",
        "sys_host_inspect_workspace",
        "sys_host_read_file",
    ),
    "owner.ask_card": ("sys_ask_user_question", "sys_read_answer", "sys_resolve_question"),
    "owner.inbox.post": ("sys_user_inbox_post", "sys_user_inbox_list"),
    "memory.recall": ("memory_*",),
    "memory.retain": ("memory_*",),
    "schedule.reminder": ("sys_scheduled_task_*", "sys_reminder_set"),
}


class ContractError(ValueError):
    """Raised when a role capability contract is invalid or unenforceable."""


@dataclass(frozen=True)
class RoleContract:
    role: str
    title: str
    description: str
    instructions: str
    allow: tuple[str, ...]
    forbid: tuple[str, ...]


def load_contract(path: Path) -> RoleContract:
    """Load and validate a role capability contract YAML file."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ContractError(f"{path}: expected a YAML mapping")
    version = raw.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ContractError(
            f"{path}: unsupported schema_version {version!r} (expected {SCHEMA_VERSION})"
        )
    role = str(raw.get("role") or "").strip()
    if not role:
        raise ContractError(f"{path}: 'role' is required")
    title = str(raw.get("title") or role).strip()
    description = str(raw.get("description") or "").strip()
    instructions = str(raw.get("instructions") or "").strip()

    caps = raw.get("capabilities")
    if not isinstance(caps, dict):
        raise ContractError(f"{path}: 'capabilities' mapping is required")
    raw_allow = caps.get("allow")
    raw_forbid = caps.get("forbid")
    if not isinstance(raw_allow, list) or not isinstance(raw_forbid, list):
        raise ContractError(f"{path}: 'capabilities.allow' and 'capabilities.forbid' must be lists")

    allow = tuple(dict.fromkeys(str(c) for c in raw_allow))
    forbid = tuple(dict.fromkeys(str(c) for c in raw_forbid))

    unknown_allow = sorted(set(allow) - ALL_KNOWN_CAPABILITIES)
    unknown_forbid = sorted(set(forbid) - ALL_KNOWN_CAPABILITIES)
    if unknown_allow or unknown_forbid:
        parts = []
        if unknown_allow:
            parts.append(f"unknown allow capabilities: {', '.join(unknown_allow)}")
        if unknown_forbid:
            parts.append(f"unknown forbid capabilities: {', '.join(unknown_forbid)}")
        raise ContractError(f"{path}: " + "; ".join(parts))

    overlap = sorted(set(allow) & set(forbid))
    if overlap:
        raise ContractError(
            f"{path}: capabilities cannot be both allowed and forbidden: {', '.join(overlap)}"
        )

    return RoleContract(
        role=role,
        title=title,
        description=description,
        instructions=instructions,
        allow=allow,
        forbid=forbid,
    )


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _forge_deny_ops(forbid: tuple[str, ...]) -> list[str]:
    ops: list[str] = []
    if "forge.merge_pr" in forbid:
        ops.append("merge_pr")
    if "forge.approve_pr" in forbid:
        ops.append("approve_pr")
    if "forge.push" in forbid:
        ops.extend(["push", "delete_branch", "edit_workflow"])
    return _dedupe(ops)


def _forge_allow_ops(allow: tuple[str, ...]) -> list[str]:
    ops: list[str] = []
    if "tracker.read" in allow:
        ops.append("read")
    if "tracker.issue.create" in allow:
        ops.append("create_issue")
    if "tracker.issue.comment" in allow:
        ops.extend(["comment_issue", "label_issue"])
    return _dedupe(ops)


def _blocked_dispatch_roles(forbid: tuple[str, ...]) -> list[str]:
    roles: list[str] = []
    if "orchestration.dispatch_worker" in forbid:
        roles.append("worker")
    if "orchestration.dispatch_verifier" in forbid:
        roles.append("verifier")
    return _dedupe(roles)


def _render_pretooluse_guard_script(
    *,
    harness: str,
    forbidden_tools: list[str],
    blocked_dispatch_roles: list[str],
    forbidden_forge_ops: list[str],
) -> str:
    """Generate a self-contained fail-closed PreToolUse guard script (zero external deps)."""
    config_json = json.dumps(
        {
            "harness": harness,
            "forbidden_tools": forbidden_tools,
            "blocked_dispatch_roles": blocked_dispatch_roles,
            "forbidden_forge_ops": forbidden_forge_ops,
        },
        indent=2,
        sort_keys=True,
    )
    return f'''#!/usr/bin/env python3
"""Generated standalone PreToolUse capability guard ({harness}).

Enforces role contract prohibitions structurally with fail-closed semantics.
"""
from __future__ import annotations

import json
import sys

POLICY = json.loads({json.dumps(config_json)})

FORBIDDEN_TOOL_SUBSTRINGS = tuple(
    s
    for op, needles in (
        ("merge_pr", ("merge_pull_request", "merge_pr")),
        ("approve_pr", ("create_pull_request_review", "approve_pr")),
        ("push", ("push_files", "create_or_update_file", "delete_file", "create_branch")),
    )
    if op in POLICY["forbidden_forge_ops"]
    for s in needles
)


def _extract_call(payload: dict) -> tuple[str, dict]:
    if POLICY["harness"] == "agy":
        tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {{}}
        name = str(tc.get("name") or "")
        args = tc.get("args") if isinstance(tc.get("args"), dict) else {{}}
        return name, args
    name = str(payload.get("tool_name") or "")
    args = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {{}}
    return name, args


def _emit(decision: str, reason: str = "") -> None:
    if POLICY["harness"] == "agy":
        out = {{"decision": decision}}
        if reason:
            out["reason"] = reason
    else:
        out = {{
            "hookSpecificOutput": {{
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                **({{"permissionDecisionReason": reason}} if reason else {{}}),
            }}
        }}
    sys.stdout.write(json.dumps(out) + "\\n")


def evaluate(payload: dict) -> tuple[str, str]:
    name, args = _extract_call(payload)
    if not name:
        return "deny", "Missing tool name in PreToolUse payload; failing closed."
    if name in POLICY["forbidden_tools"]:
        return "deny", f"Tool '{{name}}' is forbidden by the role capability contract."
    lowered = name.lower()
    for needle in FORBIDDEN_TOOL_SUBSTRINGS:
        if needle in lowered:
            return "deny", f"Forge mutation tool '{{name}}' is forbidden by the role capability contract."
    if POLICY["blocked_dispatch_roles"] and name in ("Agent", "Task", "invoke_subagent", "sys_session_create"):
        role_fields = (
            str(args.get("subagent_type") or ""),
            str(args.get("role") or ""),
            str(args.get("agent") or ""),
            str(args.get("agent_name") or ""),
            str(args.get("TypeName") or ""),
        )
        for blocked_role in POLICY["blocked_dispatch_roles"]:
            if any(blocked_role in field.lower() for field in role_fields):
                return "deny", f"Dispatching a {{blocked_role}} is forbidden by the role capability contract."
    return "allow", ""


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {{}}
        if not isinstance(payload, dict):
            _emit("deny", "Invalid PreToolUse payload; failing closed.")
            return 0
        decision, reason = evaluate(payload)
        _emit(decision, reason)
        return 0
    except Exception as exc:  # noqa: BLE001 — fail-closed guarantee
        _emit("deny", f"Capability guard error (failing closed): {{exc}}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def render_omnigent(contract: RoleContract) -> dict[str, str]:
    """Render Omnigent AgentSpec YAML and control-plane policy bundle."""
    tool_groups: dict[str, bool] = {}
    allow_tools: list[str] = []
    for cap in contract.allow:
        for grp in _OMNIGENT_TOOL_GROUPS.get(cap, ()):
            tool_groups[grp] = True
        allow_tools.extend(_OMNIGENT_ALLOW_TOOLS.get(cap, ()))

    uses_cos_ops = any(cap.startswith("cos.") for cap in contract.allow)
    uses_tracker = any(cap.startswith("tracker.") for cap in contract.allow)
    if uses_cos_ops:
        allow_tools.append("mcp__cos-ops__*")
    if uses_tracker:
        allow_tools.append("mcp__github-cos__*")

    disallowed: list[str] = []
    for cap in contract.forbid:
        disallowed.extend(_OMNIGENT_FORBIDDEN_TOOLS.get(cap, ()))

    agent_spec: dict[str, Any] = {
        "name": contract.role,
        "title": contract.title,
        "description": contract.description,
        "require_policy_enforcement": True,
        "tool_groups_mode": "allowlist",
        "tool_groups": dict(sorted(tool_groups.items())),
        "executor": {
            "config": {
                "native_ask_user_question": False,
                "allowed_tools": [],
                "disallowed_tools": _dedupe(disallowed),
            }
        },
        "tools": {
            **({"cos-ops": {"type": "mcp", "transport": "registry"}} if uses_cos_ops else {}),
            **(
                {"github-cos": {"type": "mcp", "transport": "registry", "optional": True}}
                if uses_tracker
                else {}
            ),
        },
        "policy_bundles": ["base_guardrails", f"{contract.role.replace('-', '_')}_control_plane"],
        "os_env": {
            "sandbox": {
                "backend": "auto",
                "read_only_root": "fs.write_code" in contract.forbid,
                "writable_paths": ["$COS_STATE_DIR"],
            }
        },
    }

    policies: list[dict[str, Any]] = [
        {
            "handler": "omnigent.policies.builtins.safety.allow_tools",
            "config": {
                "allowed": _dedupe(allow_tools),
                "deny_reason": (
                    f"{contract.title} has no raw shell, code-edit, or PR-merge capability; "
                    "use typed cos-ops or delegate to a lead."
                ),
            },
        }
    ]
    if "fs.write_code" in contract.forbid:
        policies.append({"handler": "omnigent.policies.builtins.orchestration.read_only_os"})

    deny_ops = _forge_deny_ops(contract.forbid)
    if deny_ops or uses_tracker:
        policies.append(
            {
                "handler": "omnigent.policies.builtins.github.github_policy",
                "config": {
                    "read_all": True,
                    "allowed_ops": _forge_allow_ops(contract.allow),
                    "deny_ops": deny_ops,
                },
            }
        )

    policy_bundle: dict[str, Any] = {
        "policy_bundles": {
            f"{contract.role.replace('-', '_')}_control_plane": {
                "description": f"Compiled capability policy for {contract.role}.",
                "policies": policies,
            }
        }
    }
    blocked_roles = _blocked_dispatch_roles(contract.forbid)
    if blocked_roles:
        policy_bundle["scripted_host_policy_constraints"] = {
            "caller_exclude_agents": [contract.role],
            "excluded_target_roles": blocked_roles,
        }

    return {
        f"{contract.role}.agent.yaml": yaml.safe_dump(agent_spec, sort_keys=False),
        f"{contract.role}.policy.yaml": yaml.safe_dump(policy_bundle, sort_keys=False),
    }


def render_claude_code(contract: RoleContract) -> dict[str, str]:
    """Render standalone native Claude Code agent markdown + PreToolUse guard (zero Omnigent)."""
    tools: list[str] = []
    if "orchestration.session.spawn_lead" in contract.allow:
        tools.append("Agent")
    if "orchestration.session.message" in contract.allow:
        tools.append("SendMessage")
    if "owner.ask_card" in contract.allow:
        tools.append("AskUserQuestion")
    if "orchestration.session.observe" in contract.allow:
        tools.append("Monitor")
    for cap in contract.allow:
        tools.extend(_COS_OPS_TOOLS.get(cap, ()))

    disallowed: list[str] = []
    for cap in contract.forbid:
        disallowed.extend(_CLAUDE_FORBIDDEN_TOOLS.get(cap, ()))

    frontmatter = yaml.safe_dump(
        {
            "name": contract.role,
            "description": contract.description,
            "tools": _dedupe(tools),
            "disallowedTools": _dedupe(disallowed),
        },
        sort_keys=False,
    ).strip()

    agent_md = (
        f"---\n{frontmatter}\n---\n\n"
        f"Follow `{contract.instructions}` using the typed `cos-ops` MCP tools for board, "
        "decisions, start-gate, values, and read+issue-only tracker operations, and native "
        "`Agent` / `SendMessage` / `Monitor` for lead orchestration.\n"
    )

    guard_script = _render_pretooluse_guard_script(
        harness="claude-code",
        forbidden_tools=_dedupe(disallowed),
        blocked_dispatch_roles=_blocked_dispatch_roles(contract.forbid),
        forbidden_forge_ops=_forge_deny_ops(contract.forbid),
    )

    settings_snippet = {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"python3 .claude/hooks/{contract.role}-guard.py",
                        }
                    ],
                }
            ]
        },
        "permissions": {"deny": _dedupe(disallowed)},
    }

    return {
        f"{contract.role}.md": agent_md,
        f"{contract.role}-guard.py": guard_script,
        "settings.hooks.json": json.dumps(settings_snippet, indent=2) + "\n",
    }


def render_agy(contract: RoleContract) -> dict[str, str]:
    """Render antigravity-native (agy 1.5+) permissions.deny + PreToolUse hooks.json + guard."""
    denied: list[str] = []
    for cap in contract.forbid:
        denied.extend(_AGY_FORBIDDEN_TOOLS.get(cap, ()))
    denied = _dedupe(denied)

    settings = {"permissions": {"deny": denied}}
    hooks = {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"python3 hooks/{contract.role}-guard.py",
                        }
                    ],
                }
            ]
        }
    }
    guard_script = _render_pretooluse_guard_script(
        harness="agy",
        forbidden_tools=denied,
        blocked_dispatch_roles=_blocked_dispatch_roles(contract.forbid),
        forbidden_forge_ops=_forge_deny_ops(contract.forbid),
    )
    return {
        "settings.json": json.dumps(settings, indent=2) + "\n",
        "hooks.json": json.dumps(hooks, indent=2) + "\n",
        f"{contract.role}-guard.py": guard_script,
    }


def render_codex(contract: RoleContract) -> dict[str, str]:
    """Render Codex read-only sandbox config + cos-ops MCP configuration."""
    sandbox_mode = (
        "read-only"
        if ("fs.write_code" in contract.forbid or "os.shell" in contract.forbid)
        else "workspace-write"
    )
    approval_policy = "never" if "os.shell" in contract.forbid else "on-request"
    deny_ops = _forge_deny_ops(contract.forbid)
    lines = [
        f"# Generated Codex adapter config for role '{contract.role}'",
        f'sandbox_mode = "{sandbox_mode}"',
        f'approval_policy = "{approval_policy}"',
        "",
        "[capabilities]",
        f"forbid = {json.dumps(list(contract.forbid))}",
        f"forbidden_forge_ops = {json.dumps(deny_ops)}",
        f"blocked_dispatch_roles = {json.dumps(_blocked_dispatch_roles(contract.forbid))}",
        "",
        "[mcp_servers.cos-ops]",
        'command = "cos-ops"',
        'args = ["mcp", "--enable-tracker"]',
        "",
    ]
    return {"config.toml": "\n".join(lines)}


def render_adapter(contract: RoleContract, target: str) -> dict[str, str]:
    """Compile *contract* for *target*, returning a mapping of relative filename -> file text."""
    if target not in SUPPORTED_TARGETS:
        raise ContractError(
            f"Unsupported target {target!r} (expected one of {', '.join(SUPPORTED_TARGETS)})"
        )
    if target == "omnigent":
        return render_omnigent(contract)
    if target == "claude-code":
        return render_claude_code(contract)
    if target == "agy":
        return render_agy(contract)
    return render_codex(contract)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile a portable role capability contract for a target harness."
    )
    parser.add_argument(
        "--contract",
        required=True,
        type=Path,
        help="Path to role contract YAML (e.g. cos.role.yaml)",
    )
    parser.add_argument(
        "--target", required=True, choices=SUPPORTED_TARGETS, help="Target harness adapter"
    )
    parser.add_argument(
        "--out", type=Path, help="Output directory (if omitted, prints JSON bundle to stdout)"
    )
    args = parser.parse_args(argv)

    try:
        contract = load_contract(args.contract)
        rendered = render_adapter(contract, args.target)
    except ContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        for rel_name, content in rendered.items():
            dest = args.out / rel_name
            dest.write_text(content, encoding="utf-8")
            if rel_name.endswith(".py"):
                dest.chmod(0o755)
    else:
        print(json.dumps(rendered, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
