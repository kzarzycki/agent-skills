#!/bin/sh
# #5677 Before merge line 2: the board template passes its own gate, and the gate names each kind of fault.
set -e
engineering/skills/prototype/scripts/check_board.py engineering/skills/prototype/assets/board.html
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_prototype_board.py
