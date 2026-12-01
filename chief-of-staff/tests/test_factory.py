"""factory.py: the Factory Dashboard reads its repos, server and private words from the setup's values (#3238)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "factory.py"
)


def run(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *([f"--home={home}"] if home else []), *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"]},
    )


def test_the_self_check_passes() -> None:
    done = run("--check")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_setup_without_repos_or_server_is_told_which_keys_to_set(tmp_path: Path) -> None:
    (tmp_path / "cos-values.yml").write_text("dashboard:\n  port: 9999\n")
    done = run("--once", home=tmp_path)
    assert done.returncode == 1
    assert "`server` and `dashboard.repos`" in done.stderr


def test_a_missing_omnigent_skill_stops_the_start_with_its_message(tmp_path: Path) -> None:
    (tmp_path / "cos-values.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n  port: 1\n"
    )
    done = run(
        home=tmp_path
    )  # serve; the pack checkout without AGENT_SKILLS_CHECKOUT finds no sibling skill
    assert done.returncode == 1 and "omnigent-agents" in done.stderr


def test_configure_reads_every_dashboard_key(tmp_path: Path) -> None:
    sys.path.insert(0, str(SCRIPT.parent))
    import cos_values
    import factory

    (tmp_path / "cos-values.yml").write_text(
        "server: https://agents.example.invalid/\nboard: b/board.md\n"
        "dashboard:\n  repos: {o/r: r}\n  aliases: {old: r}\n  projects: {p1: r}\n"
        "  redact: [plan\\w*]\n  prometheus: http://prom.invalid/api/v1\n"
    )
    factory.configure(cos_values.load(home=tmp_path))
    assert factory.LINK == "https://agents.example.invalid/c/"
    assert factory.BOARD == tmp_path.resolve() / "b" / "board.md"
    assert (factory.REPOS, factory.ALIASES, factory.PROJECTS) == (
        {"o/r": "r"},
        {"old": "r"},
        {"p1": "r"},
    )
    assert factory.PROM == "http://prom.invalid/api/v1"
    assert factory.clean("planB ok") == "[private] ok"
    assert (
        factory.repo_of({"project_id": "p1"}) == "r"
        and factory.repo_of({"workspace": "/w/old-wt"}) == "r"
    )
