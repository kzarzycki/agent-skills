"""What `loop_config.py` learns from the process it runs in: the invoking harness, and the setup a cloud environment
carries. It is apart from that resolver, which reads no environment variable: every setting there comes from a file."""

from __future__ import annotations

import os
from collections.abc import Mapping


def invoking_harness(env: Mapping[str, str] | None = None) -> str:
    """`codex` under `$CODEX_THREAD_ID`, `claude` under `$CLAUDECODE`, `agy` under `$ANTIGRAVITY_AGENT` (agy sets it
    in the shells it runs), else ''."""
    env = os.environ if env is None else env
    markers = (("CODEX_THREAD_ID", "codex"), ("CLAUDECODE", "claude"), ("ANTIGRAVITY_AGENT", "agy"))
    return next((name for var, name in markers if env.get(var)), "")


def seeded_setup(env: Mapping[str, str] | None = None) -> str:
    """`$AGENTS_LOOP_YML`, the setup's export in base64 a cloud environment carries, else ''."""
    env = os.environ if env is None else env
    return env.get("AGENTS_LOOP_YML") or ""
