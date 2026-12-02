#!/bin/sh
# #3216: acceptance.py runs a `*.py` check as `uv run python <check>` from the repo root, executable or not; it prints
# a `SKIP` line with the reason for every file it does not run; it never runs `.md`, `.txt`, `.json` or dotfiles.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_acceptance.py \
  -k "py_check_runs_in_the_projects_environment or every_file_not_run_gets_a_skip_line or no_check_to_run"
