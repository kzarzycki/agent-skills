#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q -p no:cacheprovider \
  omnigent/tests/test_omnigent_cloud_run_3598.py \
  omnigent/tests/test_omnigent_claude_cloud_run.py \
  omnigent/tests/test_omnigent_forge_remote.py \
  omnigent/tests/test_omnigent_cloud_direct_3432.py \
  omnigent/tests/test_omnigent_launch_dir.py
