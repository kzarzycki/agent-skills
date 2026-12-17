"""#4595: the loop's opt-out is YAML. `loop.enabled` and `loop.guards.{push_merge,heavy_run}` in the loop config's layers
turn the loop's own guards off, read fail-closed by a stdlib reader that agrees with PyYAML; `Engineering loop: off` is
a deprecated fallback a YAML value overrides; the hold and secret guards and the legacy-layout refusal never read any of
it."""

# ruff: noqa: F811
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_push_guard_scope import (  # noqa: F401  (fixtures, as that module's tests use them)
    HEAVY,
    HOLD,
    HOST,
    LOOP_OFF,
    MERGE,
    OPEN_INTO_MAIN,
    WRAPPERS,
    bare_template,
    call,
    forge,
    gated,
    merged,
    merged_templates,
    row,
    run_hook,
)

COMMON = HEAVY.sys.modules["_guard_common"]
UNREAD = COMMON.UNREAD
LOAD = yaml.safe_load
LEGACY = "gatekeeper/skills/gatekeeper/scripts/_guard_common.py"

# (text, loop.enabled, loop.guards.push_merge, loop.guards.heavy_run): True/False, None = sets none, "U" = unread
READ_CASES = [
    ("loop:\n  enabled: false\n", False, None, None),
    ("loop:\n  enabled: true  # on\n", True, None, None),
    ("loop: {enabled: false}\n", False, None, None),
    ("loop:\n  enabled:\n", None, None, None),
    ("loop:\n  enabled: ~\n", None, None, None),
    ("loop:\n  ignore_branches:\n    - spike/*\n  enabled: false\n", False, None, None),
    ("loop:\n  guards:\n    push_merge: false\n    heavy_run: true\n", None, False, True),
    ("loop:\n  guards: {push_merge: false}\n", None, False, None),
    ("loop: {guards: {heavy_run: false}, enabled: true}\n", True, None, False),
    ("loop:\n  guards:\n    push_merge: ~\n", None, None, None),
    ("loop:\n  guards:\n", None, None, None),
    ("loop: {}\n", None, None, None),
    ("x: 1\n", None, None, None),
    ("", None, None, None),
    # shapes it refuses: YAML 1.1 words, quoted strings, a second `loop:`, no YAML, a list, a nested row
    ("loop:\n  enabled: yes\n", "U", None, None),
    ("loop:\n  enabled: off\n", "U", None, None),
    ("loop:\n  enabled: no\n", "U", None, None),
    ("loop:\n  enabled: on\n", "U", None, None),
    ('loop:\n  enabled: "false"\n', "U", None, None),
    ("loop:\n  enabled: 'false'\n", "U", None, None),
    ("loop:\n  enabled: False\n", "U", None, None),
    ("loop:\n  enabled: 0\n", "U", None, None),
    ("loop:\n  enabled: [false]\n", "U", None, None),
    ("loop:\n  enabled:\n    - false\n", "U", None, None),
    ("loop:\n  guards:\n    push_merge: off\n", None, "U", None),
    ('loop:\n  guards:\n    push_merge: "false"\n', None, "U", None),
    ("loop:\n  guards: {push_merge: no}\n", None, "U", None),
    ("loop:\n  guards: false\n", None, "U", "U"),
    ("loop:\n  enabled: false\nloop:\n  enabled: true\n", "U", "U", "U"),
    ("loop:\n  enabled: false\n  enabled: true\n", "U", "U", "U"),
    ("loop:\n  enabled: [\n", "U", None, None),
    ("loop: false\n", "U", "U", "U"),
    ("loop: {enabled: true, enabled: false}\n", "U", "U", "U"),
    ("loop: {guards: {push_merge: true, push_merge: false}}\n", "U", "U", "U"),
]


def _norm(value):
    return "U" if value is UNREAD else value


@pytest.mark.parametrize(("text", "enabled", "push", "heavy"), READ_CASES)
def test_stdlib_reader_reads_the_forms_and_refuses_the_rest(text, enabled, push, heavy):
    got = (
        _norm(COMMON.loop_enabled_of(text)),
        _norm(COMMON.guard_enabled_of(text, "push_merge")),
        _norm(COMMON.guard_enabled_of(text, "heavy_run")),
    )
    assert got == (enabled, push, heavy), text


@pytest.mark.parametrize(("text", "enabled", "push", "heavy"), READ_CASES)
def test_pyyaml_path_agrees_with_the_stdlib_reader_or_is_stricter(text, enabled, push, heavy):
    """PyYAML reads `yes`/`off` as booleans (YAML 1.1); the guards accept only 1.2's `true`/`false`, so the PyYAML path
    is checked against the line reader and never looser than it."""
    got = (
        _norm(COMMON.loop_enabled_of(text, LOAD)),
        _norm(COMMON.guard_enabled_of(text, "push_merge", LOAD)),
        _norm(COMMON.guard_enabled_of(text, "heavy_run", LOAD)),
    )
    for answer, want in zip(got, (enabled, push, heavy)):
        assert answer in (want, "U"), (text, got)
    # where PyYAML itself reads a plain bool, both paths give the same answer
    if all(w in (True, False, None) for w in (enabled, push, heavy)):
        assert got == (enabled, push, heavy), text


def test_a_loader_that_reads_a_bool_the_line_reader_does_not_see_is_unread():
    """The PyYAML path is checked against the line reader: a bool only the loader found is never trusted."""
    seen = {"loop": {"enabled": False, "guards": {"heavy_run": False}}}
    assert COMMON.loop_enabled_of("x: 1\n", lambda _: seen) is UNREAD
    assert COMMON.guard_enabled_of("x: 1\n", "heavy_run", lambda _: seen) is UNREAD
    assert COMMON.loop_enabled_of("loop:\n  enabled: false\n", lambda _: seen) is False
    broken = COMMON.loop_enabled_of("loop:\n  enabled: false\n", lambda _: 1 / 0)
    assert broken is UNREAD


# rows nested under a boolean (a map, a list, garbage) are no YAML boolean: unread, so the guard stays on, as PyYAML's
# own read (a map or list, never a bool) leaves it
NESTED = [
    (
        "loop:\n  enabled: false\n  guards:\n    push_merge:\n      bogus: true\n",
        "guards",
        "push_merge",
    ),
    ("loop:\n  enabled: false\n  guards:\n    push_merge:\n      - true\n", "guards", "push_merge"),
    ("loop:\n  enabled: false\n    garbage: 1\n", "enabled", None),
    ("loop:\n  guards:\n    push_merge: false\n      garbage: 1\n", "guards", "push_merge"),
    ("loop:\n  enabled:\n    bogus: true\n", "enabled", None),
    ("loop:\n  enabled:\n    - false\n", "enabled", None),
    ("loop:\n  ignore_branches: [a]\n    garbage: 1\n  enabled: false\n", "enabled", None),
    (
        "loop:\n  guards:\n    heavy_run: false\n    push_merge:\n      - true\n",
        "guards",
        "heavy_run",
    ),
]


@pytest.mark.parametrize(("text", "kind", "name"), NESTED)
@pytest.mark.parametrize("load", [None, LOAD], ids=["stdlib", "pyyaml"])
def test_rows_nested_under_a_boolean_are_unread_and_keep_the_guard_on(
    gated, text, kind, name, load
):
    if kind == "enabled":
        assert COMMON.loop_enabled_of(text, load) is UNREAD
    else:
        assert COMMON.guard_enabled_of(text, name, load) is UNREAD
    _local(gated, text)
    assert COMMON.guard_disabled(gated, name or "push_merge", load) is False
    assert COMMON.guard_disabled(gated, "heavy_run", load) is False
    # loop_off asks `enabled` alone: where that is readable and false, it is off
    assert COMMON.loop_off(gated, load) is (COMMON.loop_enabled_of(text, load) is False)


def test_the_guard_module_imports_no_pyyaml():
    source = (Path(__file__).resolve().parents[2] / LEGACY).read_text()
    assert "import yaml" not in source and "from yaml" not in source


def _local(root: Path, text: str) -> None:
    (root / ".agents").mkdir(exist_ok=True)
    (root / ".agents" / "loop.local.yml").write_text(text)


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """The home layers are an empty directory of this test's own."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


def test_layers_keep_four_in_a_checkout_and_add_the_main_local_in_a_worktree(gated, tmp_path, home):
    assert COMMON.loop_layers(gated) == [
        gated / ".agents/loop.local.yml",
        gated / ".agents/loop.yml",
        home / ".agents/loop.local.yml",
        home / ".agents/loop.yml",
    ]
    wt = _worktree(gated, tmp_path)
    assert COMMON.loop_layers(wt) == [
        wt / ".agents/loop.local.yml",
        gated / ".agents/loop.local.yml",
        wt / ".agents/loop.yml",
        home / ".agents/loop.local.yml",
        home / ".agents/loop.yml",
    ]


def _worktree(main: Path, tmp_path: Path) -> Path:
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True, exist_ok=True)
    wt = tmp_path / "wt"
    wt.mkdir(exist_ok=True)
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    (wt / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    return wt


def _heavy_runs(root: Path) -> bool:
    """Whether the heavy-run guard lets `pytest` through at `root`."""
    return HEAVY.verdict(call("pytest", root), HOST) == (0, "")


# (loop.local.yml, push_merge guard disabled, heavy_run guard disabled)
DISABLED = [
    ("loop:\n  enabled: false\n", True, True),
    ("loop:\n  enabled: true\n", False, False),
    ("loop:\n  enabled: false\n  guards:\n    push_merge: true\n", False, True),
    ("loop:\n  enabled: false\n  guards: {heavy_run: true}\n", True, False),
    ("loop:\n  guards:\n    heavy_run: false\n", False, True),
    ("loop:\n  guards:\n    push_merge: false\n", True, False),
    ("loop: {enabled: true, guards: {push_merge: false, heavy_run: false}}\n", True, True),
    ("loop:\n  enabled: yes\n", False, False),
    ("loop:\n  enabled: off\n", False, False),
    ('loop:\n  enabled: "false"\n', False, False),
    ("loop:\n  enabled: false\nloop:\n  enabled: false\n", False, False),
    ("loop:\n  enabled: [\n", False, False),
    ("loop:\n  guards:\n    push_merge: no\n  enabled: false\n", False, True),
    ("loop:\n  enabled:\n", False, False),
]


@pytest.mark.parametrize(("text", "push", "heavy"), DISABLED)
@pytest.mark.parametrize("load", [None, LOAD], ids=["stdlib", "pyyaml"])
def test_guard_disabled_resolves_guard_then_enabled(gated, text, push, heavy, load):
    _local(gated, text)
    assert COMMON.guard_disabled(gated, "push_merge", load) is push
    assert COMMON.guard_disabled(gated, "heavy_run", load) is heavy
    assert COMMON.loop_off(gated, load) is (COMMON.loop_enabled_of(text, load) is False)


@pytest.mark.parametrize(("text", "push", "heavy"), DISABLED)
def test_the_heavy_run_hook_follows_guard_disabled(gated, text, push, heavy):
    _local(gated, text)
    assert _heavy_runs(gated) is heavy


def test_the_deepest_layer_wins_and_a_guard_beats_enabled_across_layers(gated, home):
    (home / ".agents").mkdir()
    (home / ".agents" / "loop.yml").write_text("loop:\n  guards:\n    heavy_run: false\n")
    assert COMMON.guard_disabled(gated, "heavy_run") is True  # the setup's layer alone
    _local(
        gated, "loop:\n  enabled: false\n"
    )  # a deeper `enabled` doesn't beat a lower guard value
    assert COMMON.guard_disabled(gated, "heavy_run") is True
    assert COMMON.guard_disabled(gated, "push_merge") is True
    (gated / ".agents" / "loop.yml").write_text("loop:\n  guards:\n    heavy_run: true\n")
    assert (
        COMMON.guard_disabled(gated, "heavy_run") is False
    )  # the repo's guard value beats the setup's
    assert COMMON.guard_disabled(gated, "push_merge") is True


def test_an_unreadable_layer_that_sets_the_key_keeps_the_guard_on(gated):
    (gated / ".agents").mkdir()
    (gated / ".agents" / "loop.yml").write_text("loop:\n  enabled: false\n")
    assert COMMON.guard_disabled(gated, "heavy_run") is True
    _local(gated, "loop:\n  enabled: maybe\n")  # a higher layer, unreadable: the guard stays on
    assert COMMON.guard_disabled(gated, "heavy_run") is False


def test_a_worktree_reads_its_main_checkouts_local_yml(gated, tmp_path):
    wt = _worktree(gated, tmp_path)
    assert not _heavy_runs(wt)
    _local(gated, "loop:\n  enabled: false\n")
    assert _heavy_runs(wt)
    # the worktree's own file is deeper than the main checkout's
    _local(wt, "loop:\n  enabled: true\n")
    assert not _heavy_runs(wt)


def test_yaml_overrides_the_legacy_line_and_legacy_still_works_with_a_deprecation(gated, capsys):
    (gated / "CLAUDE.local.md").write_text(LOOP_OFF)
    assert COMMON.guard_disabled(gated, "push_merge") is True
    assert COMMON.loop_off(gated) is True
    err = capsys.readouterr().err
    assert "deprecated:" in err and ".agents/loop.local.yml" in err
    for text in ("loop:\n  enabled: true\n", "loop:\n  guards:\n    push_merge: true\n"):
        _local(gated, text)
        assert COMMON.guard_disabled(gated, "push_merge") is False
        assert "deprecated" not in capsys.readouterr().err
    _local(gated, "loop:\n  enabled: oops\n")  # unreadable: on, whatever the prose says
    assert COMMON.guard_disabled(gated, "push_merge") is False
    assert COMMON.loop_off(gated) is False


def test_no_legacy_line_means_no_deprecation_line(gated, capsys):
    assert COMMON.guard_disabled(gated, "push_merge") is False
    assert COMMON.loop_off(gated) is False
    assert capsys.readouterr().err == ""


def test_no_checkout_means_no_opt_out(gated, tmp_path):
    _local(gated, "loop:\n  enabled: false\n")
    assert COMMON.guard_disabled(tmp_path / "nowhere", "push_merge") is False
    assert COMMON.loop_off(tmp_path / "nowhere") is False


def test_a_legacy_checkout_is_still_refused_whatever_the_yaml_says(tmp_path):
    legacy = tmp_path / "legacy"
    (legacy / ".git").mkdir(parents=True)
    (legacy / "docs" / "agents").mkdir(parents=True)
    (legacy / "docs" / "agents" / "gatekeeper.md").write_text("# legacy\n")
    _local(legacy, "loop:\n  enabled: false\n  guards: {heavy_run: false, push_merge: false}\n")
    code, err = HEAVY.verdict(call("pytest", legacy), HOST)
    assert code == 2 and "docs/agents/gatekeeper.md" in err


@pytest.mark.slow  # spawns the guard
def test_the_secret_guard_ignores_the_yaml_opt_out(gated):
    _local(gated, "loop:\n  enabled: false\n  guards: {heavy_run: false, push_merge: false}\n")
    done = subprocess.run(
        [sys.executable, str(WRAPPERS / "secret_env_guard.py")],
        input=json.dumps(call("env", gated)),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "secret_env_guard" in done.stderr


# --- push_merge_guard, through the hook and in a linked worktree too (`merged` runs both) ---


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(("text", "push", "heavy"), DISABLED)
def test_the_merge_guard_follows_guard_disabled(merged, forge, text, push, heavy):
    forge.set(pulls=OPEN_INTO_MAIN)
    _local(merged.main, text)  # the main checkout's local file, which a worktree reads too
    code, _ = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == (0 if push else 1)
    if push:
        assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guard
def test_yaml_true_overrides_the_legacy_line_for_the_merge_guard(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    (merged.main / "CLAUDE.local.md").write_text(LOOP_OFF)
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 0 and "deprecated:" in err and ".agents/loop.local.yml" in err
    _local(merged.main, "loop:\n  enabled: true\n")
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "text",
    ["loop:\n  enabled: false\n", "loop:\n  guards: {push_merge: false, heavy_run: false}\n"],
)
def test_a_hold_stays_in_force_under_the_yaml_opt_out(merged, forge, text):
    _local(merged.main, text)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(HOLD, merged, row(merged), env=forge.env)
    assert code == 1 and "loop:hold" in err
