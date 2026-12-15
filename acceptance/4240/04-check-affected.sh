#!/bin/sh
# #4240 Before merge line 4: affected checks and the docs and layer checks pass (`mise run check-affected`).
set -e
uv run pytest -q -p no:cacheprovider tests/test_skill_layers.py tests/test_skill_references.py tests/test_package_notes.py
exec mise run check-affected
