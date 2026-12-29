#!/bin/sh
# #5677 Before merge lines 1 and 2: ux-design and the upgraded prototype skill pass the structure and packaging checks.
set -e
test -f engineering/skills/ux-design/SKILL.md
diff -r engineering/overlays/skills/prototype engineering/skills/prototype
exec uv run pytest -q -p no:cacheprovider tests/test_skill_references.py tests/test_skill_requires.py tests/test_skill_layers.py engineering/tests/test_contract.py
