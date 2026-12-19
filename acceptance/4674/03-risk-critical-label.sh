#!/usr/bin/env bash
set -euo pipefail
# A PR labelled risk:critical rates critical and needs an approval
uv run pytest -q gatekeeper/tests -k risk_critical_label
