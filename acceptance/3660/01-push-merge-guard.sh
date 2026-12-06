#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q engineering/tests/test_push_merge_guard.py
