#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3696: omnigent-telemetry --activities timeline, time-to-first-code,
# >= 15m idle-gap breakdown, per-turn usage consumption, and infer_role() fix.
uv run pytest -q -p no:cacheprovider -n0 \
  omnigent/tests/test_activity_telemetry.py \
  omnigent/tests/test_omnigent_telemetry.py \
  tests/test_skill_references.py \
  tests/test_skill_layers.py \
  tests/test_env_reads.py \
  tests/test_script_docstring_size.py
