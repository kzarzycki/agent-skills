#!/usr/bin/env bash
set -euo pipefail

python3 - <<'PY'
from pathlib import Path

row = next(
    line
    for line in Path("gatekeeper/skills/gatekeeper/references/policy-keys.md").read_text().splitlines()
    if line.startswith("| `bot_lanes.<login>` |")
)
assert "kzarzycki/agent-skills/<pack>" in row, row
assert "<pack>-v<ver>" in row, row
assert "`-dev`" in row, row
assert "`-next`" in row, row
assert "one or several" in row, row
assert "another pack's tag" in row, row
assert "pin_target" in row, row
assert "linked issue" in row, row
assert "kzarzycki/agent-skills/engineering" not in row, row
PY

uv run pytest -q tests/test_skill_references.py tests/test_skill_layers.py gatekeeper/tests/test_approvals_pack_bump.py
