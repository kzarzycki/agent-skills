#!/bin/sh
# #4239: `host.heavy_wrapper` in the machine layer. The resources package replaced the key (#4757): loop_config.py now
# refuses it with one line naming its new home, GATEKEEPER_RUN_PREFIX, in the block and in `loop_config.py check`.
set -e
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config_old_machine_keys.py
