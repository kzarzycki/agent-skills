#!/bin/sh
# #2767 Before merge line 2: `release-check` fails on a tag whose package doesn't install alone and passes on one
# that does (stubbed apm), and the release's tag job installs each pushed tag. The real `apm install` run is on the PR.
set -e
exec uv run pytest -q -p no:cacheprovider tests/capability_pack/test_release_literal_refs.py -k "install" tests/automation/test_workflows.py::test_the_tag_job_installs_each_pushed_tag_alone
