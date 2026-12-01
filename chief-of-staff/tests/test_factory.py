"""factory.py: the Factory Dashboard reads its repos, server and private words from the setup's values (#3238)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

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


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPT.parent))
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    return module


def values(tmp_path: Path, text: str):
    import cos_values

    (tmp_path / "cos-values.yml").write_text(text)
    return cos_values.load(home=tmp_path)


def test_the_self_check_passes() -> None:
    done = run("--check")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    "text",
    [
        "dashboard:\n  port: 9999\n",
        "server: https://a.invalid\n",
        "dashboard:\n  repos: {o/r: r}\n",
    ],
)
def test_a_setup_without_repos_or_server_is_told_which_keys_to_set(
    tmp_path: Path, text: str
) -> None:
    (tmp_path / "cos-values.yml").write_text(text)
    done = run("--once", home=tmp_path)
    assert done.returncode == 1
    assert "`server` and `dashboard.repos`" in done.stderr


def test_a_bad_values_file_named_by_file_is_one_error_line(tmp_path: Path) -> None:
    bad = tmp_path / "elsewhere.yml"
    bad.write_text("dashboard:\n  reposs: {o/r: r}\n")
    done = run("--once", "--file", str(bad), home=tmp_path)
    assert done.returncode == 1
    assert done.stderr.startswith("error: ") and "dashboard.reposs" in done.stderr
    assert "Traceback" not in done.stderr


def test_it_serves_on_127_0_0_1_unless_the_setup_says_otherwise(tmp_path: Path, factory) -> None:
    assert factory.address(values(tmp_path, "")) == ("127.0.0.1", 8765)
    assert factory.address(values(tmp_path, "dashboard:\n  bind: 100.64.0.1\n  port: 9000\n")) == (
        "100.64.0.1",
        9000,
    )


def test_no_prometheus_means_no_call_and_no_panel(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def urlopen(*_: object, **__: object) -> None:
        raise AssertionError("Prometheus called with none configured")

    monkeypatch.setattr(factory.urllib.request, "urlopen", urlopen)
    factory.configure(values(tmp_path, "server: https://a.invalid\n"))
    assert factory.burn() is None and factory.PROM is None

    class Og:
        def call(self, method: str, path: str) -> dict:
            return {"data": []} if path.startswith("/v1/sessions") else {"hosts": []}

    monkeypatch.setattr(factory, "gh_repo", lambda full: {})
    assert (
        factory.collect(Og(), str, {}, 0)["prometheus"] is False
    )  # the page reads this to leave the panel out
    assert "d.prometheus === false) return h" in (SCRIPT.parent / "factory.html").read_text()
    factory.configure(values(tmp_path, "dashboard:\n  prometheus: http://prom.invalid/api/v1/\n"))
    monkeypatch.setattr(factory, "burn", lambda: None)
    assert factory.collect(Og(), str, {}, 0)["prometheus"] is True


@pytest.mark.parametrize(
    ("text", "addr"),
    [("", ("127.0.0.1", 8765)), ("  bind: 100.64.0.1\n  port: 9000\n", ("100.64.0.1", 9000))],
)
def test_the_server_listens_where_the_setup_says(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch, text: str, addr: tuple
) -> None:
    import types

    (tmp_path / "cos-values.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n" + text
    )
    monkeypatch.setitem(sys.modules, "cos_page", types.ModuleType("cos_page"))
    monkeypatch.setattr(
        factory.threading, "Thread", lambda **_: types.SimpleNamespace(start=lambda: None)
    )
    seen = []

    class Server:
        def __init__(self, where: tuple, _handler: object) -> None:
            seen.append(where)

        def serve_forever(self) -> None:
            pass

    monkeypatch.setattr(factory, "ThreadingHTTPServer", Server)
    factory.main(["--home", str(tmp_path)])
    assert seen == [addr]


def test_no_redact_words_leave_titles_as_they_are(tmp_path: Path, factory) -> None:
    factory.configure(values(tmp_path, ""))
    assert factory.clean("plan the work") == "plan the work"


def test_without_server_the_sessions_own_server_is_used(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUNNER_SERVER_URL", "https://own.invalid/")
    factory.configure(values(tmp_path, ""))
    assert factory.LINK == "https://own.invalid/c/"


def test_a_missing_omnigent_skill_stops_the_start_with_its_message(tmp_path: Path) -> None:
    (tmp_path / "cos-values.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n  port: 1\n"
    )
    done = run(
        home=tmp_path
    )  # serve; the pack checkout without AGENT_SKILLS_CHECKOUT finds no sibling skill
    assert done.returncode == 1 and "omnigent-agents" in done.stderr


def test_configure_reads_every_dashboard_key(tmp_path: Path, factory) -> None:
    import cos_values

    (tmp_path / "cos-values.yml").write_text(
        "server: https://agents.example.invalid/\nboard: b/board.md\n"
        "dashboard:\n  repos: {o/r: r}\n  aliases: {old: r}\n  projects: {p1: r}\n"
        "  redact: [plan\\w*]\n  prometheus: http://prom.invalid/api/v1/\n"
    )
    factory.configure(cos_values.load(home=tmp_path))
    assert factory.LINK == "https://agents.example.invalid/c/"
    assert factory.BOARD == tmp_path.resolve() / "b" / "board.md"
    assert (factory.REPOS, factory.ALIASES, factory.PROJECTS) == (
        {"o/r": "r"},
        {"old": "r"},
        {"p1": "r"},
    )
    assert factory.PROM == "http://prom.invalid/api/v1"  # the trailing slash is dropped
    assert factory.clean("planB ok") == "[private] ok"
    assert (
        factory.repo_of({"project_id": "p1"}) == "r"
        and factory.repo_of({"workspace": "/w/old-wt"}) == "r"
    )
