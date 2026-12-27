"""Lightweight zero-dependency JSON-RPC 2.0 stdio MCP server for cos-ops."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from cos_ops import __version__
from cos_ops.operations import CosOpsContext, CosOpsError

PROTOCOL_VERSION = "2024-11-05"

CORE_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "cos_values_get",
        "description": "Read validated setup value(s) from cos.yml / cos-values.yml.",
        "inputSchema": {
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_start_gate_check",
        "description": "Check whether starting a session is allowed (always denies role='verifier').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string"},
                "host": {"type": "string"},
                "role": {"type": "string"},
                "agent": {"type": "string"},
                "registry": {"type": "string"},
                "owner_requested": {"type": "boolean"},
                "hosts_json": {"type": "string"},
            },
            "required": ["repo", "host"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_board_read",
        "description": "Read the path-jailed CoS board markdown, sha256 etag, and optional live state digest.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "section": {"type": "string"},
                "include_console_digest": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_board_update",
        "description": "Atomically update the path-jailed CoS board with optimistic etag locking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "expected_etag": {"type": "string"},
                "section": {"type": "string"},
            },
            "required": ["content", "expected_etag"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_decision_log",
        "description": "Append a structured JSONL decision entry (what, why, undo, actor, scope, kind, refs) to the path-jailed monthly decisions log.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "what": {"type": "string"},
                "why": {"type": "string"},
                "undo": {"type": "string"},
                "by": {"type": "string"},
                "actor": {"type": "string", "enum": ["cos", "pm", "lead", "owner"]},
                "scope": {"type": "string"},
                "kind": {
                    "type": "string",
                    "enum": ["policy", "ops", "delegated_go", "exception"],
                },
                "ref": {"type": "string"},
                "refs": {"type": "array", "items": {"type": "string"}},
                "now": {"type": "string"},
            },
            "required": ["what", "why", "undo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_decision_digest",
        "description": "Draft the grouped owner decision digest (markdown or HTML) from the path-jailed monthly JSONL decisions log and board.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "all_entries": {"type": "boolean"},
                "mark_sent_via": {"type": "string"},
                "format": {"type": "string", "enum": ["markdown", "html"]},
                "now": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_registry_list",
        "description": (
            "Read-only listing of the path-jailed leads registry and live state: its open cards"
            " and attention queue, or the whole state file with its event history when"
            " include_history is true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "registry": {"type": "string"},
                "include_history": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_registry_update",
        "description": "Typed follow/unfollow mutation on the path-jailed leads registry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["follow", "unfollow"]},
                "session_id": {"type": "string"},
                "report": {"type": "string"},
                "brief": {"type": "string"},
                "registry": {"type": "string"},
            },
            "required": ["action", "session_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_on_duty_get",
        "description": "Read the single replaceable on-duty async event sink target pointer and its etag.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_on_duty_set",
        "description": "Atomically claim, hand off, or clear the on-duty async event sink pointer with optimistic etag locking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": ["string", "null"]},
                "expected_etag": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["session_id", "expected_etag"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_rules_list",
        "description": "List typed rules across root and project rules.yml ledgers with schema lint errors.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string"},
                "now": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_rules_active",
        "description": "Return inherited active rules (global + scope) with read-time expiry filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string"},
                "now": {"type": "string"},
            },
            "required": ["scope"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_rules_update",
        "description": (
            "Add, update, retire, or supersede a typed rule in the path-jailed rules.yml "
            "ledger with full schema and conflict validation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "update", "retire", "supersede"],
                },
                "id": {"type": "string"},
                "scope": {"type": "string"},
                "kind": {"type": "string", "enum": ["permanent", "temporary", "workaround"]},
                "rule": {"type": "string"},
                "source": {"type": "string"},
                "expires": {"type": "string"},
                "until_closed": {"type": "string"},
                "supersedes": {"type": "array", "items": {"type": "string"}},
                "confirmed_at": {"type": "string"},
                "ttl_override": {"type": "string"},
                "reason": {"type": "string"},
                "now": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
]

TRACKER_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "cos_tracker_read",
        "description": "Read-only GitHub REST lookup for issues, PRs, or commit check-runs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string"},
                "kind": {"type": "string", "enum": ["issue", "pr", "checks"]},
                "number": {"type": "integer"},
                "query": {"type": "string"},
            },
            "required": ["repo", "kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cos_tracker_issue",
        "description": "Allowlisted GitHub issue create, comment, or label only (zero merge/approve/push).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "comment", "label"]},
                "repo": {"type": "string"},
                "number": {"type": "integer"},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "labels": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["action", "repo"],
            "additionalProperties": False,
        },
    },
]


def list_tools(ctx: CosOpsContext) -> list[dict[str, Any]]:
    tools = list(CORE_TOOL_SCHEMAS)
    if ctx.enable_tracker:
        tools.extend(TRACKER_TOOL_SCHEMAS)
    return tools


def dispatch_tool(ctx: CosOpsContext, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    allowed = {tool["name"] for tool in list_tools(ctx)}
    if name not in allowed:
        raise CosOpsError(f"Unknown or disabled tool: {name}")
    method = getattr(ctx, name)
    return method(**arguments)


def handle_request(ctx: CosOpsContext, message: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    req_id = message.get("id")
    method = message.get("method")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}

    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "cos-ops", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": list_tools(ctx)}}
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            result = dispatch_tool(ctx, tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, sort_keys=True)}],
                    "isError": False,
                },
            }
        except Exception as exc:  # noqa: BLE001 — keep MCP server alive on any tool error
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(
    ctx: CosOpsContext,
    *,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> int:
    """Run the line-delimited JSON-RPC 2.0 stdio MCP server loop."""
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            stdout.write(json.dumps(err) + "\n")
            stdout.flush()
            continue
        if not isinstance(message, dict):
            continue
        response = handle_request(ctx, message)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
    return 0
