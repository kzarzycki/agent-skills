#!/bin/sh
# #4755 Before merge lines 1 and 2: every old key is refused with a line naming its replacement, and neither
# gatekeeper.py nor a guard reads .agents/loop.yml.
set -e
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_gatekeeper_yml.py -k old_key
exec uv run pytest -q -p no:cacheprovider tests/test_skill_layers.py
