#!/bin/sh
# #4239: the gatekeeper's slot folder no longer names the loop's skill, and the layer test passes with the map's
# exceptions; the gatekeeper's one remaining mention of the loop is land's env-sync call.
set -e
uv run pytest -q -p no:cacheprovider -n0 tests/test_skill_layers.py
test "$(git grep -l engineering-loop -- gatekeeper/skills/gatekeeper/)" = gatekeeper/skills/gatekeeper/scripts/gatekeeper.py
git grep -n engineering-loop -- gatekeeper/skills/gatekeeper/ | grep -v -e setup_env_check -e 'installed_scripts("engineering-loop")' -e 'the engineering-loop skill is not installed' -e "run the engineering-loop's" -e 'cloud_verifier.py env-sync --landed' && exit 1
exit 0
