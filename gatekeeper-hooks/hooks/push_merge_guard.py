#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: the gatekeeper skill's ``push_merge_guard.py``, which refuses a ``git push`` of a clean merge of the base into a PR branch (#2602).

The guard is the gatekeeper's (stdlib only, so git's own ``pre-push`` hook runs the same file with
``--git-pre-push``); this file finds it where APM installed the gatekeeper beside these hooks (``heavy_run_guard``'s
``gatekeeper_scripts``) and runs it with the same arguments and stdin, so the rule is written once. Without the
gatekeeper skill it prints one stderr line and allows (exit 0), as a missing hook script does. Its rules are in the
Push guards section of the gatekeeper skill's SKILL.md.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    try:
        from heavy_run_guard import SCRIPTS_DIR
    except ImportError as missing:
        print(missing, file=sys.stderr)
        return 0
    try:
        spec = importlib.util.spec_from_file_location(
            "gatekeeper_push_merge_guard", SCRIPTS_DIR / "push_merge_guard.py"
        )
        assert spec and spec.loader
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
    except Exception:  # noqa: BLE001  (a gatekeeper without this guard, or one that fails to load, never blocks)
        print(
            "gatekeeper-hooks: the gatekeeper skill has no loadable push_merge_guard.py, so its guard is off",
            file=sys.stderr,
        )
        return 0
    return guard.main()


if __name__ == "__main__":
    sys.exit(main())
