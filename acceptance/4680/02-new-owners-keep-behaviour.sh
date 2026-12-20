#!/bin/sh
# #4680 Before merge line 2: `match-hosts` and placement keep their behaviour under omnigent-agents (the tests that
# moved there from gatekeeper/tests), and the gatekeeper's land.needs and host admission still read the rows.
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_host_rows.py \
  omnigent/tests/test_omnigent_match_hosts.py omnigent/tests/test_omnigent_place_gate.py \
  gatekeeper/tests/test_host_capabilities.py gatekeeper/tests/test_approvals_land_needs.py
