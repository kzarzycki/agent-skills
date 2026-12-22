#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q guards/tests/test_push_merge_guard.py
