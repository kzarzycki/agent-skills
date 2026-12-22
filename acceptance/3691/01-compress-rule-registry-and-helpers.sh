#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3691 (Stage 2: role-file compression, rule-reachability
# registry across host/cloud venues, loop.py stamp, LOOP_HEAVY_LOCK (heavy's since #4757), and handback).
uv run pytest -q \
  tests/test_loop_rule_registry.py \
  tests/test_loop_skill_size.py \
  loop/tests/test_loop_stamp.py \
  omnigent/tests/test_omnigent_handback.py
# the lead's heavy lock moved from the gatekeeper to the host queue (#4757)
uv run pytest -q resources/tests/test_heavy.py -k lead_lock
bash acceptance/1601/01-cloud-lead-section.sh
