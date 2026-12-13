"""CLI entrypoint for cos-ops (stdio MCP server and direct typed tool calls)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cos_ops.mcp_server import dispatch_tool, list_tools, serve_stdio
from cos_ops.operations import CosOpsContext, CosOpsError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Shell-less typed MCP server and CLI for Chief of Staff."
    )
    parser.add_argument(
        "--home", type=Path, default=Path.cwd(), help="CoS home directory (path jail root)"
    )
    parser.add_argument(
        "--values", type=Path, default=None, help="Explicit path to cos.yml / cos-values.yml"
    )
    parser.add_argument(
        "--enable-tracker",
        action="store_true",
        help="Enable standalone read+issue-only GitHub tracker tools (cos_tracker_read, cos_tracker_issue)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("mcp", help="Run JSON-RPC 2.0 stdio MCP server")
    sub.add_parser("tools", help="Print JSON schema list of enabled tools")
    call_p = sub.add_parser("call", help="Invoke one typed tool directly and print JSON output")
    call_p.add_argument("tool_name", help="Tool name (e.g. cos_values_get, cos_board_read)")
    call_p.add_argument(
        "--json", dest="payload", default="{}", help="JSON object of tool arguments"
    )

    args = parser.parse_args(argv)
    ctx = CosOpsContext(home=args.home, values_file=args.values, enable_tracker=args.enable_tracker)

    if args.cmd == "mcp":
        return serve_stdio(ctx)
    if args.cmd == "tools":
        print(json.dumps(list_tools(ctx), indent=2))
        return 0

    try:
        parsed_args = json.loads(args.payload)
        if not isinstance(parsed_args, dict):
            raise CosOpsError("--json payload must be a JSON object.")
        result = dispatch_tool(ctx, args.tool_name, parsed_args)
    except (CosOpsError, json.JSONDecodeError, TypeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
