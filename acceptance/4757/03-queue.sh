#!/bin/sh
# #4757 Before merge line 3: with `queue.slots: 1` a second heavy run waits for the first; with only `queue.memory` set a
# run waits for free memory (read from the capping cgroup, agents.slice) and takes no slot.
set -e
exec uv run pytest -q -p no:cacheprovider resources/ -k queue
