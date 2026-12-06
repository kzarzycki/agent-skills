#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q \
  omnigent/tests/test_omnigent_remote_report_3605.py \
  omnigent/tests/test_omnigent_agent_cloud_host.py \
  omnigent/tests/test_omnigent_cloud_direct_3432.py
