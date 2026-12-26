#!/usr/bin/env bash
# #5011 Before merge line 3: an install without the omnigent package can run agents.py start.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_agents_cli.py -k "install_without_omnigent"
