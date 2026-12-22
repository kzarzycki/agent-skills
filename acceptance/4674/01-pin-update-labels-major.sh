#!/usr/bin/env bash
set -euo pipefail
# A bump within a patch gets no risk:critical; a major or a 0.x minor does
uv run pytest -q chief-of-staff/tests/test_pin_update.py -k pin_update_labels_major
