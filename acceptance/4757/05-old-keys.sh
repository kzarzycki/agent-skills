#!/bin/sh
# #4757 Before merge line 5: the old machine keys are refused with one line naming the new home, and MIGRATING.md lists
# them (#4761's rule); loop_config.py check refuses them too.
set -e
for key in host.heavy_wrapper host.min_available_mb host.max_swap_used_mb; do
  grep -q "\`$key" MIGRATING.md || { echo "MIGRATING.md has no row for $key" >&2; exit 1; }
done
uv run pytest -q -p no:cacheprovider resources/ -k old_key
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_loop_config_old_machine_keys.py -k old_machine_key
