#!/bin/sh
# #5183: the two Before merge lines, the guards tests and lint.
set -e
uv run pytest -q -p no:cacheprovider guards/tests/
uv run ruff check guards/
uv run ruff format --check guards/
