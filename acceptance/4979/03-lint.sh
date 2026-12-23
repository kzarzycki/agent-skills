#!/usr/bin/env bash
set -euo pipefail
uv run ruff check gatekeeper/tests/ chief-of-staff/tests/test_intake_dispatcher_properties.py
uv run ruff format --check gatekeeper/tests/ chief-of-staff/tests/test_intake_dispatcher_properties.py
