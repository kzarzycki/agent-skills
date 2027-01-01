#!/usr/bin/env python3
"""A Claude Code PostToolUse hook on Bash: redact private key blocks and long base64 strings
from Bash tool output via ``hookSpecificOutput.updatedToolOutput`` (#5780).

Defense-in-depth behind ``secret_env_guard.py`` (PreToolUse). Claude Code 2.1.121+ replaces a
tool's output before sending it to the model when a PostToolUse hook returns
``hookSpecificOutput.updatedToolOutput`` matching the tool's output shape. Telemetry still
captures the original output, so PreToolUse remains the primary control.

When nothing in ``tool_response`` matches a private key block or a long base64 blob, the hook
writes nothing to stdout and exits 0. On any parse error it fails open (exit 0). Stdlib only,
Python 3.9+.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

REDACTED_PRIVATE_KEY = "[REDACTED: PRIVATE KEY]"
REDACTED_BASE64 = "[REDACTED: BASE64]"

MIN_BASE64_LEN = 100
MIN_WRAPPED_BASE64_LEN = 128
MIN_DISTINCT_CHARS = 12

PEM_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?"
    r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
)
PEM_PRIVATE_KEY_TRUNCATED = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----(?:[ \t]*\r?\n[A-Za-z0-9+/=:\- \t]{16,})*"
)
# Wrapped base64 (e.g. `base64` default 64- or 76-col output): 3+ consecutive lines of 60..76
# base64 chars, optional shorter final line with `=` padding.
WRAPPED_BASE64_BLOCK = re.compile(
    r"(?m)(?:^[A-Za-z0-9+/]{60,76}\r?\n){2,}[A-Za-z0-9+/]{16,76}={0,2}[ \t]*$"
)
SINGLE_LINE_BASE64 = re.compile(
    r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{98,}(?:={0,2})(?![A-Za-z0-9+/=_-])"
)
_PURE_HEX = re.compile(r"^[0-9a-fA-F]+$")
_HAS_UPPER = re.compile(r"[A-Z]")
_HAS_LOWER = re.compile(r"[a-z]")
_HAS_DIGIT = re.compile(r"[0-9]")


def _is_likely_base64(token: str, min_len: int = MIN_BASE64_LEN) -> bool:
    """Return True if ``token`` looks like an encoded base64 secret blob rather than a hash,
    separator line, or filesystem path."""
    if len(token) < min_len:
        return False
    # Reject filesystem paths and URL remainders (`//host/path...`)
    if token.startswith("/"):
        return False
    # `=` padding is only valid at the end (at most two `=` characters)
    body = token.rstrip("=")
    if len(token) - len(body) > 2 or "=" in body:
        return False
    # Reject pure hex digests (e.g. SHA-512)
    if _PURE_HEX.fullmatch(body):
        return False
    # Require mixed upper, lower, and digit classes plus character diversity
    if not (_HAS_UPPER.search(body) and _HAS_LOWER.search(body) and _HAS_DIGIT.search(body)):
        return False
    if len(set(body)) < MIN_DISTINCT_CHARS:
        return False
    # Reject multi-segment lowercase paths (e.g. `some/long/path/with/many/segments/...`)
    if "/" in body:
        segs = body.split("/")
        if len(segs) >= 4 and sum(1 for s in segs if s.islower()) >= len(segs) // 2:
            return False
    return True


def redact_text(text: str) -> tuple[str, bool]:
    """Redact PEM private key blocks and long base64 blobs from ``text``.

    Returns ``(redacted_text, changed)``.
    """
    changed = False

    def _sub_key(_m: re.Match[str]) -> str:
        nonlocal changed
        changed = True
        return REDACTED_PRIVATE_KEY

    out = PEM_PRIVATE_KEY_BLOCK.sub(_sub_key, text)
    out = PEM_PRIVATE_KEY_TRUNCATED.sub(_sub_key, out)

    def _sub_wrapped(m: re.Match[str]) -> str:
        nonlocal changed
        joined = "".join(m.group(0).split())
        if _is_likely_base64(joined, min_len=MIN_WRAPPED_BASE64_LEN):
            changed = True
            return REDACTED_BASE64
        return m.group(0)

    out = WRAPPED_BASE64_BLOCK.sub(_sub_wrapped, out)

    def _sub_single(m: re.Match[str]) -> str:
        nonlocal changed
        tok = m.group(0)
        if _is_likely_base64(tok, min_len=MIN_BASE64_LEN):
            changed = True
            return REDACTED_BASE64
        return tok

    out = SINGLE_LINE_BASE64.sub(_sub_single, out)
    return out, changed


def redact_value(value: Any) -> tuple[Any, bool]:
    """Recursively redact strings in ``value`` while preserving its exact JSON shape."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        changed = False
        out: dict[Any, Any] = {}
        for k, v in value.items():
            rv, c = redact_value(v)
            out[k] = rv
            changed = changed or c
        return out, changed
    if isinstance(value, list):
        changed = False
        out_list: list[Any] = []
        for item in value:
            ri, c = redact_value(item)
            out_list.append(ri)
            changed = changed or c
        return out_list, changed
    return value, False


def process(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Return the PostToolUse ``hookSpecificOutput`` JSON dict when redaction occurred, else None."""
    if payload.get("tool_name") not in (None, "Bash"):
        return None
    if "tool_response" not in payload or payload["tool_response"] is None:
        return None
    redacted, changed = redact_value(payload["tool_response"])
    if not changed:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "updatedToolOutput": redacted,
        }
    }


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        result = process(payload) if isinstance(payload, dict) else None
    except Exception:  # noqa: BLE001  (fail open: never break tool output on a parse bug)
        return 0
    if result is not None:
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
