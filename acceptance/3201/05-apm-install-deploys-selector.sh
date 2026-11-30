#!/bin/sh
# #3201, Before merge 1 and After merge's deployed_files, before the tag: `apm install` of the gatekeeper package alone
# (a local publish of this tree) deploys scripts/affected_tests.py and scripts/cross_change_tests.py, its lock's
# deployed_files lists both, and the deployed copy selects a conftest change's directory in a consumer with no tools/.
set -e
exec mise exec -- uv run pytest -q -p no:cacheprovider -n0 tests/test_packaged_selector_install.py
