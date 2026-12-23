"""One `mise run agent-sync` across a hook package rename and a pruned hook leaves no entry naming a missing script
(#4113).

The task's own script from mise.toml runs in a scratch repo where a fake `apm install` does what apm does to hooks
across a release that renames `engineering-hooks` to `gatekeeper-hooks` and prunes `engineering`'s old hook: it deletes
the old scripts and deploys the new ones, writes the new entries and keeps the old ones in `.claude/settings.json` and
`.claude/apm-hooks.json`. The gatekeeper skill's `hook_sync.py` is deployed where the install puts it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = tomllib.loads((ROOT / "mise.toml").read_text())["tasks"]["agent-sync"]["run"]
HOOK_SYNC = ROOT / "gatekeeper/skills/gatekeeper/scripts/hook_sync.py"
OLD, NEW = ".claude/hooks/engineering-hooks/hooks", ".claude/hooks/gatekeeper-hooks/hooks"
PRUNED = ".claude/hooks/engineering/hooks/heavy_run_guard.py"


def entry(path: str) -> dict:
    return {"type": "command", "command": f'python3 "$CLAUDE_PROJECT_DIR"/{path}'}


# the install: old scripts gone, new ones deployed, new entries added beside the kept old ones
FAKE_APM = f"""#!/bin/sh
if [ "$1" = install ]; then
  rm -rf .claude/hooks/engineering-hooks .claude/hooks/engineering
  mkdir -p {NEW}
  printf 'import sys\\nsys.exit(0)\\n' > {NEW}/hold_guard.py
  python3 - <<'PY'
import json
from pathlib import Path
new = {json.dumps(entry(f"{NEW}/hold_guard.py"))}
for name, nested in ((".claude/settings.json", True), (".claude/apm-hooks.json", False)):
    path = Path(name)
    data = json.loads(path.read_text())
    events = data["hooks"] if nested else data
    events["PreToolUse"].append({{"matcher": "Bash", "hooks": [new]}})
    path.write_text(json.dumps(data, indent=2) + "\\n")
PY
fi
exit 0
"""


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    stale = {"matcher": "Bash", "hooks": [entry(PRUNED), entry(f"{OLD}/hold_guard.py")]}
    files = {
        "apm.yml": "name: consumer\ntargets:\n- claude\n",
        ".claude/settings.json": json.dumps({"hooks": {"PreToolUse": [stale]}}, indent=2) + "\n",
        ".claude/apm-hooks.json": json.dumps({"PreToolUse": [stale]}, indent=2) + "\n",
        ".pre-commit-config.yaml": (
            "repos:\n  - repo: local\n    hooks:\n      - id: hold_guard\n        name: hold_guard\n"
            f"        entry: python3 {OLD}/hold_guard.py --git-pre-push\n        language: system\n"
        ),
        PRUNED: "",
        f"{OLD}/hold_guard.py": "",
    }
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    deployed = repo / ".agents/skills/gatekeeper/scripts/hook_sync.py"
    deployed.parent.mkdir(parents=True)
    shutil.copy(HOOK_SYNC, deployed)
    return repo


def test_one_agent_sync_leaves_no_hook_entry_naming_a_missing_script(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "apm").write_text(FAKE_APM)
    (bin_dir / "apm").chmod(0o755)
    done = subprocess.run(
        ["sh", "-o", "errexit", "-c", SCRIPT],
        cwd=repo,
        env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    for name, nested in ((".claude/settings.json", True), (".claude/apm-hooks.json", False)):
        data = json.loads((repo / name).read_text())
        events = data["hooks"] if nested else data
        found = [h["command"] for g in events["PreToolUse"] for h in g["hooks"]]
        assert found == [f'python3 "$CLAUDE_PROJECT_DIR"/{NEW}/hold_guard.py'], (name, found)
    config = yaml.safe_load((repo / ".pre-commit-config.yaml").read_text())
    assert config["repos"][0]["hooks"][0]["entry"] == f"python3 {NEW}/hold_guard.py --git-pre-push"
