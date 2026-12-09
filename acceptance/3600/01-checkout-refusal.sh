#!/bin/sh
# #3600: a pack checkout still counts only with AGENT_SKILLS_CHECKOUT=1 (the restriction is kept), and every
# "not installed" refusal names that variable when it skipped the checkout it runs from, and only then, so a
# missing install reads differently from the checkout rule.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 tests/test_installed_refusal_3600.py tests/test_installed_pack.py \
  gatekeeper/tests/test_approvals_checkout_note_3600.py
