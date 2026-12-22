#!/bin/sh
# #4290 Before merge lines 1 and 2: a lead starts with no supervisor registry, the lead roles name no supervisor routing,
# and the chief of staff's portfolio tools pass with the loop plumbing gone from omnigent_agent.py.
set -e
uv run pytest -q -p no:cacheprovider loop/tests/test_standalone_no_supervise.py omnigent/tests/test_omnigent_agent_no_supervise.py
exec uv run pytest -q -p no:cacheprovider chief-of-staff/tests/
