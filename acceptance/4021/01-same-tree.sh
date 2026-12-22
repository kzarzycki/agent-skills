#!/bin/sh
# #4021 Before merge lines 1-3: a script resolves its siblings from the tree it runs from (a checkout with no variable
# set, an installed tree never outside it, a checkout over a cached copy).
set -e
exec uv run pytest -q -p no:cacheprovider -n0 \
  tests/test_installed_same_tree.py::test_checkout_resolves_its_own_siblings \
  tests/test_installed_same_tree.py::test_installed_tree_never_resolves_outside_it \
  tests/test_installed_same_tree.py::test_checkout_prefers_its_own_over_a_cached_copy
