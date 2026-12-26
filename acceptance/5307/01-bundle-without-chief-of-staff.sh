#!/usr/bin/env bash
# engineering installs no chief-of-staff skill; declaring the package installs both (needs apm)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest -q -p no:cacheprovider tests/test_engineering_bundle.py
