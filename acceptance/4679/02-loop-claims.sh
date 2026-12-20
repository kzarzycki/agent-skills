#!/bin/sh
# #4679 Before merge line 2: `loop.py claim` and `loop.py record waiting` write the records the gatekeeper verbs did,
# their tests moved from gatekeeper/tests.
exec uv run pytest -q -p no:cacheprovider loop/tests/test_loop_claim.py loop/tests/test_loop_claim_build.py \
  loop/tests/test_loop_claim_fail_closed.py loop/tests/test_loop_owner_record.py loop/tests/test_loop_wait_record.py \
  loop/tests/test_loop_session_field.py loop/tests/test_loop_session_link_2825.py loop/tests/test_loop_session_link_cloud.py \
  loop/tests/test_loop.py
