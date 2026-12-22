"""Which harness runs this process: what `loop_config.py` allows when no `harnesses:` list is set. It is apart from that
resolver, which reads no environment variable: every choice there comes from a file."""

from __future__ import annotations

import os
from collections.abc import Mapping


def invoking_harness(env: Mapping[str, str] | None = None) -> str:
    """`codex` under `$CODEX_THREAD_ID`, `claude` under `$CLAUDECODE`, else ''."""
    env = os.environ if env is None else env
    return "codex" if env.get("CODEX_THREAD_ID") else "claude" if env.get("CLAUDECODE") else ""
