#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q -p no:cacheprovider guards/tests/test_secret_env_guard.py
