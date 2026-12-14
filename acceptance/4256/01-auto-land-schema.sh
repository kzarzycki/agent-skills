#!/usr/bin/env bash
# land.auto_land is in both .gatekeeper.yml schemas (gatekeeper.py's and loop_config.py's), and
# `loop_config.py check` accepts true and refuses a string or a blank (#4256). The CLI test is
# marked slow, which `mise run test` leaves out; this runs it.
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_gatekeeper_yml.py -k test_the_two_schemas_name_the_same_keys
uv run pytest -q omnigent/tests/test_loop_config.py -k auto_land
