"""Each loop-scoped guard has a switch of its own in `.agents/guards.yml` layers (#4595): `push_merge: off` and
`poll_loop: off`, read like `ignore_branches`: the highest layer that sets one wins, a value that can't be read for
sure keeps the guard on, and a guard follows only its own key."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "guards" / "scripts"


def _load():
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "guard_switches_common", SCRIPTS / "_guard_common.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


common = _load()


def yaml_load(text: str):
    import yaml

    return yaml.safe_load(text)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    return root


@pytest.mark.parametrize("load", [None, yaml_load], ids=["by-line", "yaml"])
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("push_merge: off\n", True),
        ("push_merge: OFF  # mine\n", True),
        ("push_merge: 'off'\n", True),
        ('push_merge: "off"\n', True),
        ("push_merge: on\n", False),
        ("other: 1\n", None),
        ("", None),
        ("# only a comment\n", None),
    ],
)
def test_switch_reads_off_on_and_absent(text, expected, load) -> None:
    assert common.switch_of(text, "push_merge", load) is expected


@pytest.mark.parametrize("load", [None, yaml_load], ids=["by-line", "yaml"])
@pytest.mark.parametrize(
    "text",
    [
        "push_merge: maybe\n",
        "push_merge: [off]\n",
        "push_merge: 3\n",
        "push_merge:\n  - off\n",
        "push_merge: off\npush_merge: on\n",
        "- push_merge: off\n",
    ],
)
def test_unread_switch_value_is_unread(text, load) -> None:
    assert common.switch_of(text, "push_merge", load) is not True  # never off on a guess


@pytest.mark.parametrize("key", ["push_merge", "poll_loop"])
@pytest.mark.parametrize("layer", ["local", "repo", "home-local", "home"])
def test_switch_in_every_guards_layer_turns_off_only_its_own_guard(
    repo, tmp_path, key, layer
) -> None:
    other = "poll_loop" if key == "push_merge" else "push_merge"
    where = {
        "local": repo / ".agents" / "guards.local.yml",
        "repo": repo / ".agents" / "guards.yml",
        "home-local": tmp_path / "home" / ".agents" / "guards.local.yml",
        "home": tmp_path / "home" / ".agents" / "guards.yml",
    }[layer]
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(f"{key}: off\n")
    assert common.guard_off(repo, key) is True
    assert common.guard_off(repo, other) is False


def test_a_higher_layer_beats_a_lower_one(repo) -> None:
    (repo / ".agents" / "guards.yml").write_text("push_merge: off\n")
    (repo / ".agents" / "guards.local.yml").write_text("push_merge: on\n")
    assert common.guard_off(repo, "push_merge") is False


def test_switch_in_a_linked_worktree_reads_the_main_checkouts_local_file(repo, tmp_path) -> None:
    (repo / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'wt'}\n")
    assert common.guard_off(wt, "poll_loop") is False
    (repo / ".agents" / "guards.local.yml").write_text("poll_loop: off\n")
    assert common.guard_off(wt, "poll_loop") is True
    assert common.guard_off(wt, "push_merge") is False


@pytest.mark.parametrize("load", [None, yaml_load], ids=["by-line", "yaml"])
def test_an_unread_switch_file_keeps_the_guard_on_even_under_a_lower_off(
    repo, tmp_path, load
) -> None:
    (repo / ".agents" / "guards.yml").write_text("push_merge: off\n")
    (repo / ".agents" / "guards.local.yml").write_text("push_merge: perhaps\n")
    assert common.guard_off(repo, "push_merge", load) is False


def test_an_unreadable_yaml_file_keeps_the_guard_on(repo) -> None:
    (repo / ".agents" / "guards.local.yml").write_text("push_merge: [off\n")
    assert common.guard_off(repo, "push_merge", yaml_load) is False
    assert common.guard_off(repo, "push_merge") is False


def test_the_prose_line_turns_nothing_off(repo) -> None:
    (repo / "AGENTS.local.md").write_text("Engineering loop: off\n")
    for key in ("push_merge", "poll_loop"):
        assert common.guard_off(repo, key) is False
    assert common.retired_line_found(repo) is True
    assert "workflow.enabled" in common.retired_line_notice(repo, "push_merge")
