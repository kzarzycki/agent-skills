#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q omnigent/tests/test_activity_telemetry.py -k "test_compound_shell_dominance_weights_heavy_tests_above_featherweight_checks or test_shell_wrappers_and_task_runners_classify_to_expected_subactivities"
