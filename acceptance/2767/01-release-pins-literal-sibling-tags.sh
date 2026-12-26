#!/bin/sh
# #2767: a release run on a scratch repo writes `ref: <sibling>-vX.Y.Z-dev` for every sibling and no `^` ref, and
# main's package apm.yml files name the newest release's literal sibling tags.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 tests/capability_pack/test_release_sibling_refs.py
