"""`python -m tools.capability_pack.cli`, the call a consumer's pinned `bump-pack.yml` makes in a clone of the newest
release tag: a workflow pinned before the tool moved to `vendoring/` still finds it here (#616)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vendoring/skills/vendoring/scripts"))

from capability_pack.cli import main

if __name__ == "__main__":
    sys.exit(main())
