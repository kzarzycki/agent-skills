#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3690 (Stage 1: engineering-loop split into references/,
# section-citation checks, role-file size ceilings, and weekend-fix preservation).
uv run pytest -q \
  tests/test_section_citations.py \
  tests/test_loop_skill_size.py \
  tests/test_skill_references.py \
  tests/test_skill_layers.py \
  tests/test_skill_requires.py
bash acceptance/1491/02-skill-text-points-at-helper.sh
bash acceptance/2301/01-check-rule-once.sh
bash acceptance/3627/01-caught-by-harmonize.sh
