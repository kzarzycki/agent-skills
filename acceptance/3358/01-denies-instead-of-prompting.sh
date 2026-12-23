#!/bin/sh
# #3358: every Claude session start/run creates launches with denyInsteadOfPrompting, a --direct lead apart (CLI to
# create), and run's wait declines a prompt that still arrives, leaves a question card alone and keeps its timeout.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_omnigent_agent.py omnigent/tests/test_omnigent_agent_no_supervise.py \
  -k "denies_instead_of_prompting or declines_a_prompt_and_keeps_waiting or direct_lead"
