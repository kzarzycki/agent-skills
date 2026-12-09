"""How the pack's scripts find a sibling skill in real runs: CI's plain checkout, the deprecated forwarders and the
driver. The same-tree rule itself (#4021) is tests/test_installed_same_tree.py."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
FORWARDER = REPOSITORY / "engineering/skills/orchestrating-agents/scripts"


def place_forwarder(scripts: Path) -> Path:
    """The forwarder and the `_installed.py` beside it, as engineering ships them, in `scripts`."""
    scripts.mkdir(parents=True)
    for name in ("omnigent_agent.py", "_installed.py"):
        shutil.copy(FORWARDER / name, scripts / name)
    return scripts / "omnigent_agent.py"


def test_the_pack_own_ci_finds_its_scripts_in_the_checkout_it_runs_in(tmp_path: Path) -> None:
    """#2560: main's push run, the nightly and the tag check run `nightly.py moved <event>` in a plain checkout of the
    pack, with no installed plugin. It resolves the gatekeeper skill there, as from any checkout, and exits 0 (the forge
    read, here refused at once, only means "run as usual"), on every event's path, a PR's included."""
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path / "empty"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": "owner/pack",
        "GITHUB_SHA": "0" * 40,
        "GITHUB_TOKEN": "unused",
        "GITHUB_API_URL": "http://127.0.0.1:9",
    }
    script = REPOSITORY / "loop/skills/engineering-loop/scripts/nightly.py"
    for mode in ("push", "schedule", "tag"):
        done = subprocess.run(
            [sys.executable, str(script), "moved", mode],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, (mode, done.stderr)
        assert "Running:" in done.stdout, (mode, done.stdout)


def pack_checkout(tmp_path: Path) -> Path:
    """A pack checkout laid as the real one is, holding the forwarder and a stub `omnigent-agents` script."""
    root = tmp_path / "pack"
    (root / ".git").mkdir(parents=True)
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    place_forwarder(root / "engineering/skills/orchestrating-agents/scripts")
    sibling = root / "omnigent/skills/omnigent-agents"
    (sibling / "scripts").mkdir(parents=True)
    (sibling / "SKILL.md").write_text("x")
    (sibling / "scripts" / "omnigent_agent.py").write_text("print('checkout copy')\n")
    return root


def test_the_deprecated_forwarder_runs_the_installed_omnigent_agents_script(
    tmp_path: Path,
) -> None:
    """Outside a checkout, the forwarder runs the installed script."""
    home = tmp_path / "home"
    installed = home / ".claude/plugins/cache/mkt/omnigent/1.0.0/skills/omnigent-agents"
    (installed / "scripts").mkdir(parents=True)
    (installed / "SKILL.md").write_text("x")
    (installed / "scripts" / "omnigent_agent.py").write_text("print('installed copy')\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
    forwarder = place_forwarder(tmp_path / "plugin/skills/orchestrating-agents/scripts")
    done = subprocess.run(
        [sys.executable, str(forwarder)], env=env, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (0, "installed copy\n"), done.stderr
    bare = {**env, "HOME": str(tmp_path / "empty")}
    refused = subprocess.run(
        [sys.executable, str(forwarder)], env=bare, capture_output=True, text=True, check=False
    )
    assert refused.returncode != 0
    assert "needs the `omnigent-agents` skill" in refused.stderr


def test_the_forwarder_in_a_pack_checkout_runs_its_sibling_script_with_no_env_var(
    tmp_path: Path,
) -> None:
    """#2670: a supervisor unit whose ExecStart names the forwarder, run from a checkout, must not exit 1: the
    checkout's own omnigent-agents is in the forwarder's tree, so no special case finds it."""
    root = pack_checkout(tmp_path)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "empty"), "PYTHONDONTWRITEBYTECODE": "1"}
    forwarder = root / "engineering/skills/orchestrating-agents/scripts/omnigent_agent.py"
    done = subprocess.run(
        [sys.executable, str(forwarder)], env=env, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (0, "checkout copy\n"), done.stderr


def test_no_pack_script_names_a_developer_checkout() -> None:
    """The grep of the proof: a path into a developer clone of the pack in a shipped script or skill file."""
    files = subprocess.run(
        ["git", "ls-files", "*/skills/*"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    pattern = re.compile(r"(~|\$HOME|\$\{HOME\}|/home/[a-z]+|/Users/[A-Za-z]+)/dev/agent-skills")
    hits = [
        f"{f}:{n}"
        for f in files
        if not f.startswith((".claude/", ".agents/")) and "/tests/" not in f
        for n, line in enumerate((REPOSITORY / f).read_text(errors="ignore").splitlines(), 1)
        if pattern.search(line)
    ]
    assert hits == []
