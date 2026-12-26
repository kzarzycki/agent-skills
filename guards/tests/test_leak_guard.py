"""leak_guard.py: home-path and private-term rules, its modes, switch and marker (#4937)."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "guards" / "scripts" / "leak_guard.py"
spec = importlib.util.spec_from_file_location("leak_guard_test", SCRIPT)
assert spec and spec.loader
lg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".agents").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(*args, stdin=None, cwd=None, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        text=True,
        capture_output=True,
        cwd=cwd,
        env=env,
        check=False,
    )


@pytest.mark.parametrize(
    "text", ["/Users/alice/dev/x", "open /home/bob/.ssh/id", "cd '/Users/carol.d/p'"]
)
def test_a_home_path_is_a_hit(repo, text):
    hits = lg.scan_text(text, "f", lg.Denylist(repo), set())
    assert hits and "[home-path]" in hits[0]


@pytest.mark.parametrize(
    "text",
    [
        "/home/user/x",
        "/Users/<name>/x",
        "~/x",
        "$HOME/x",
        "/Users/you/x",
        "/var/home",
        "a/home/b/c",
        "/home/alice",
    ],
)
def test_placeholders_and_other_shapes_are_no_hit(repo, text):
    assert lg.scan_text(text, "f", lg.Denylist(repo), set()) == []


def test_the_allow_marker_and_allowed_homes_pass(repo):
    deny = lg.Denylist(repo)
    assert lg.scan_text("/Users/alice/x  # leak-guard: allow", "f", deny, set()) == []
    assert lg.scan_text("/Users/ci/x", "f", deny, {"ci"}) == []


def test_private_terms_match_at_word_boundaries_ignoring_case(repo, monkeypatch):
    (repo / "deny.txt").write_text("# comment\nacme-secret-host  # why\n")
    monkeypatch.setenv("LOOP_DENY_LIST", str(repo / "deny.txt"))
    deny = lg.Denylist(repo)
    assert (
        lg.scan_text("ssh ACME-Secret-Host now", "f", deny, set())[0].count("[private-term]") == 1
    )
    assert lg.scan_text("acme-secret-hostile", "f", deny, set()) == []
    link = "https://acme-secret-host:6767/c/" + "a" * 32
    assert lg.scan_text(link, "f", deny, set()) == []


def test_a_denylist_named_in_guards_yml_is_read_and_an_unreadable_one_is_reported(repo):
    (repo / "terms.txt").write_text("project-nightjar\n")
    (repo / ".agents" / "guards.yml").write_text("leak_denylist: terms.txt\n")
    assert lg.Denylist(repo).terms == ["project-nightjar"]
    (repo / ".agents" / "guards.yml").write_text("leak_denylist: missing.txt\n")
    assert lg.Denylist(repo).error


def test_cli_files_exit_codes_and_binary_skip(repo):
    (repo / "a.txt").write_text("ok\n")
    (repo / "b.txt").write_text("x\n/Users/alice/dev\n")
    (repo / "c.bin").write_bytes(b"\0/Users/alice/dev")
    assert run("a.txt", "c.bin", cwd=repo).returncode == 0
    done = run("b.txt", cwd=repo)
    assert done.returncode == 1 and done.stdout.startswith("b.txt:2:1: [home-path]")


def test_cli_staged_reads_the_index(repo):
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".git" / "config").write_text("")
    (repo / "s.txt").write_text("/home/bob/x\n")
    subprocess.run(["git", "add", "s.txt"], cwd=repo, check=True)
    (repo / "s.txt").write_text("clean\n")  # the worktree is clean, the staged blob is not
    assert run("--staged", cwd=repo).returncode == 1


def test_cli_diff_text_and_stdin(repo):
    diff = "--- a/f\n+++ b/f\n@@ -1,1 +1,2 @@\n /Users/old/x\n+/Users/alice/y\n"
    done = run("--diff", stdin=diff, cwd=repo)
    assert done.returncode == 1 and "f:2:1:" in done.stdout and "old" not in done.stdout
    assert run("--text", "-", stdin="/home/bob/x", cwd=repo).returncode == 1
    assert run("--text", "fine", cwd=repo).returncode == 0


def test_the_switch_turns_it_off(repo):
    (repo / "b.txt").write_text("/Users/alice/dev\n")
    (repo / ".agents" / "guards.yml").write_text("leak_guard: off\n")
    assert run("b.txt", cwd=repo).returncode == 0
    (repo / ".agents" / "guards.yml").write_text("poll_loop: off\n")  # another guard's key
    assert run("b.txt", cwd=repo).returncode == 1


def test_it_imports_nothing_of_other_packages():
    text = SCRIPT.read_text()
    assert "import gatekeeper" not in text and "omnigent" not in text.split('"""', 2)[2]


@pytest.mark.parametrize(
    "text", ["file:///Users/alice/dev/x", "[n](file:///home/bob/notes.md)", "err:/Users/alice/x"]
)
def test_a_file_url_home_path_is_a_hit(repo, text):
    assert lg.scan_text(text, "f", lg.Denylist(repo), set())


def test_a_slash_before_the_path_inside_a_longer_path_is_still_no_hit(repo):
    assert lg.scan_text("a/home/b/c and x/Users/y/z", "f", lg.Denylist(repo), set()) == []
