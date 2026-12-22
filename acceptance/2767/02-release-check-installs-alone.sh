#!/bin/sh
# #2767: `release-check` fails on a tag whose package doesn't install alone and passes on one that does: a stubbed apm
# for both, and a real apm (the one mise.toml pins) on an offline copy of the repo tagged `-dev` only, as a release
# leaves it. The real install needs apm on PATH (`mise install`).
set -e
# The release workflow's install step: every pushed tag installs, and the first that doesn't fails the step.
exec uv run pytest -q -p no:cacheprovider -n0 tests/capability_pack/test_install_check.py \
  tests/automation/test_workflows.py -k 'test_install_check or install_step or installs_each_pushed_tag or tag_step_cuts'
