#!/bin/sh
# #3360: a run whose child fails with a terminal exit resumes it in place once (a revive and one continue) and
# returns its report; a second crash or a failed revive fails, naming `relay --unarchive <sid>` before a fresh run;
# the archived note leads with `relay --unarchive <sid>` and puts a fresh run after a failed resume.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_omnigent_agent.py \
  -k "wait_resumes_a_crashed_child_in_place_once or archived_note_names_the_resume_first or a_second_crash_fails or a_failed_revive_of_a_crashed_child"
