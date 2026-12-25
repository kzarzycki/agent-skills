#!/usr/bin/env python3
"""engineering-loop/scripts/job.py: forwarder to the `orchestrating-agents` skill's scripts/job.py, with the same
arguments, stdio and exit code, so the loop's instructions name a script of their own skill."""

import runpy
import sys

# a forwarder, never a module: an import that found it took the wrong folder
if __name__ != "__main__":
    raise ImportError(f"{__file__} only forwards to another skill's script: import that script")

from _installed import installed

target = installed("orchestrating-agents") / "job.py"
# as if the target ran itself, so no forwarder beside this one is importable
sys.path[0] = str(target.parent)
# the target loads its own `_installed`, not this folder's
sys.modules.pop("_installed", None)
runpy.run_path(str(target), run_name="__main__")
