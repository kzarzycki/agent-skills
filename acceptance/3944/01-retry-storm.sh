#!/bin/sh
# #3944: the supervisor's retry-storm warning counts runs with no result (no marked final report naming `EXIT: <n>`),
# so reported red runs and long runs that end without a report are judged by their result, not their length.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_omnigent_supervise_3697.py \
  omnigent/tests/test_omnigent_supervise_alert_owner.py -k 'storm or exit_line or question'
