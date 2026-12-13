"""CLI entrypoint for cos-ops (stdio MCP server and direct typed tool calls)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cos_ops.mcp_server import dispatch_tool, list_tools, serve_stdio
from cos_ops.operations import CosOpsContext, CosOpsError


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--home",
        type=Path,
        default=argparse.SUPPRESS,
        help="CoS home directory (path jail root)",
    )
    parser.add_argument(
        "--values",
        type=Path,
        default=argparse.SUPPRESS,
        help="Explicit path to cos.yml / cos-values.yml",
    )
    parser.add_argument(
        "--enable-tracker",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Enable standalone read+issue-only GitHub tracker tools (cos_tracker_read, cos_tracker_issue)",
    )


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    _add_common_flags(common)

    parser = argparse.ArgumentParser(
        description="Shell-less typed MCP server and CLI for Chief of Staff.",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("mcp", parents=[common], help="Run JSON-RPC 2.0 stdio MCP server")
    sub.add_parser("tools", parents=[common], help="Print JSON schema list of enabled tools")
    call_p = sub.add_parser(
        "call", parents=[common], help="Invoke one typed tool directly and print JSON output"
    )
    call_p.add_argument("tool_name", help="Tool name (e.g. cos_values_get, cos_board_read)")
    call_p.add_argument(
        "--json", dest="payload", default="{}", help="JSON object of tool arguments"
    )

    args = parser.parse_args(argv)
    home = getattr(args, "home", Path.cwd())
    values = getattr(args, "values", None)
    enable_tracker = getattr(args, "enable_tracker", False)
    ctx = CosOpsContext(home=home, values_file=values, enable_tracker=enable_tracker)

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
    except Exception as exc:  # noqa: BLE001 — surface clean CLI error
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
