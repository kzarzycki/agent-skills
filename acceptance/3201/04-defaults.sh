#!/bin/sh
# #3201, Before merge 4: a repo with no `select:` rules gets the defaults: test roots from pytest's testpaths (else
# `tests`), build inputs pyproject.toml, uv.lock and the root conftest.py, non-product docs/*, *CHANGELOG.md, .agents/*
# and .claude/*, no sweeps.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_packaged_selector.py \
  -k 'defaults or testpaths or mistyped or doc_tests'
