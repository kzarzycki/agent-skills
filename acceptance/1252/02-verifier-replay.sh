#!/bin/sh
# #1252: verifier-replay rebuilds each past change at its reviewed head, runs a verifier command on it and scores recall
# on the misses and over-flagging on the clean controls; this repo's own set is valid.
set -e
uv run -q loop/skills/engineering-loop/scripts/verifier_replay.py check
exec uv run pytest -q -p no:cacheprovider -n0 loop/tests/test_verifier_replay.py
