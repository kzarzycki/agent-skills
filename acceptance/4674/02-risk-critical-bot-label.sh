#!/usr/bin/env bash
set -euo pipefail
# A PR labelled risk:critical by an allow-listed bot rates critical
uv run pytest -q gatekeeper/tests -k risk_critical_bot_label
