#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3627: harmonized Caught by: vocabulary and parsing across
# _reproduced_finding, verifier_metrics, and verifier.md.
uv run pytest -q gatekeeper/tests/test_approvals_delta_mutants.py gatekeeper/tests/test_verifier_metrics.py
python3 - <<'PY'
from pathlib import Path
text = Path("loop/skills/engineering-loop/verifier.md").read_text()
assert "Caught by: repro|test|acceptance|proof" in text
assert "Caught by: review|repro|test|mutation|acceptance|proof" in text
PY
