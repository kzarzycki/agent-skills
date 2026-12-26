#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""omnigent-agents/scripts/loop_config.py: the loop config's reader's former path, which the `orchestrating-agents`
skill's scripts/loop_config.py is now (#5011). Kept for one release line, since a project's pre-commit check runs this
path: it runs that script with the same arguments, input and exit code, after one deprecation line on stderr."""

import runpy
import sys

# a forwarder, never a module: an import that found it took the wrong folder
if __name__ != "__main__":
    raise ImportError(f"{__file__} only forwards to another skill's script: import that script")

from _installed import installed

skill = "orchestrating-agents"
target = installed(skill) / "loop_config.py"
print(
    f"omnigent-agents/scripts/loop_config.py is deprecated: run the `{skill}` skill's scripts/{target.name}",
    file=sys.stderr,
)
# as if the target ran itself, so no forwarder beside this one is importable
sys.path[0] = str(target.parent)
# the target loads its own `_installed`, not this folder's
sys.modules.pop("_installed", None)
runpy.run_path(str(target), run_name="__main__")
