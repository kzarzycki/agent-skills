#!/usr/bin/env bash
# The split approvals files and the intake dispatcher properties stay within `timeouts.file_budget` and
# `timeouts.test_budget`, by the same `durations --check` the nightly runs.
set -euo pipefail
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
TEST_DURATIONS="$out/durations.log" uv run pytest -q -p no:cacheprovider --hypothesis-profile=nightly \
  gatekeeper/tests/test_approvals.py gatekeeper/tests/test_approvals_land_batch.py \
  gatekeeper/tests/test_approvals_local_ci.py chief-of-staff/tests/test_intake_dispatcher_properties.py
gatekeeper=gatekeeper/skills/gatekeeper/scripts/gatekeeper.py
uv run "$gatekeeper" durations --record "$out/durations.log" --out "$out/files.json" --tests-out "$out/tests.json"
uv run "$gatekeeper" durations --check "$out/files.json" --tests "$out/tests.json"
