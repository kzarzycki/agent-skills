#!/bin/sh
# #2085: a merge queue's rejections and flakes are counted, and the gatekeeper docs' queue-only variant keeps the skill references, layers and mergify template tests green. The
# relay of a dequeue to its lead is Omnigent's `sys_pr_watch` now (#4290).
set -e
exec uv run pytest -q -p no:cacheprovider -n0 \
  chief-of-staff/tests/test_queue_trends.py tests/test_skill_references.py tests/test_skill_layers.py tests/test_mergify_config.py
