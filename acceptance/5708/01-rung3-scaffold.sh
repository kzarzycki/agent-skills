#!/bin/sh
# #5708: a fresh rung 3 scaffold holds spec.auto and both levels' actions, passes `check setup`, and a key the repo
# set is kept (gatekeeper/tests/test_init.py).
set -eu
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest gatekeeper/tests/test_init.py -q
