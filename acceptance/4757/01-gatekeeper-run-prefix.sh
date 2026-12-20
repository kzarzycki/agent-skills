#!/bin/sh
# #4757 Before merge line 1: gatekeeper.py holds no slot, memory or host-settings code, and runs its checks behind
# GATEKEEPER_RUN_PREFIX when set.
set -e
# git grep, which every checkout has: a missing rg would read as no match under `!`
! git grep -nE "heavy_slot|take_slot|heavy_wrapper|host_settings|min_available_mb" -- gatekeeper/skills
exec uv run pytest -q -p no:cacheprovider gatekeeper/ -k run_prefix
