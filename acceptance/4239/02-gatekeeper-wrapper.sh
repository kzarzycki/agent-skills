#!/bin/sh
# #4239: the gatekeeper honours `host.heavy_wrapper`: `none` runs heavy steps with no slot and no slot folder, a command
# prefix runs each heavy step under it (approvals.py heavy, each local-ci step) in the slot's place, a value off its
# form is refused naming ~/.agents/loop.local.yml, and with the key unset or GATE_SLOTS=off the slot behaves as before.
set -e
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_approvals_heavy_wrapper_slot.py gatekeeper/tests/test_approvals_gate_slots.py
