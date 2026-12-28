#!/bin/sh
# #5639 Before merge line 1: an explicit `waive:` on a tag-pin lane replaces the default, an omitted one keeps it.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_tag_pin_explicit_waive_5639.py
