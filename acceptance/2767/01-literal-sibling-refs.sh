#!/bin/sh
# #2767 Before merge line 1: a release dry run on a scratch repo writes `ref: <sibling>-vX.Y.Z-dev` for every
# sibling and no `^` ref, and main's apm.yml files name the newest release's literal sibling tags.
set -e
exec uv run pytest -q -p no:cacheprovider tests/capability_pack/test_release_literal_refs.py -k "cut or check_fails or main_branch"
