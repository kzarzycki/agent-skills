#!/bin/sh
# #2767: `release-check` fails on a tag whose package doesn't install alone and passes on one that does: a stubbed apm
# for both, and a real apm (the one mise.toml pins) on an offline copy of the repo tagged `-dev` only, as a release
# leaves it. The real install needs apm on PATH (`mise install`).
set -e
exec uv run pytest -q -p no:cacheprovider -n0 tests/capability_pack/test_install_check.py
