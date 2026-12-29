"""The prototype skill's board template and its pre-publish gate (#5677), in a real headless browser."""

from __future__ import annotations

import re
import runpy
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "overlays/skills/prototype"
CHECK = SKILL / "scripts/check_board.py"
TEMPLATE = (SKILL / "assets/board.html").read_text(encoding="utf-8")


def swap(page: str, *changes: tuple[str, str]) -> str:
    for old, new in changes:
        assert page.count(old) == 1, f"the template holds {old!r} {page.count(old)} times"
        page = page.replace(old, new)
    return page


# One variant group instead of two keeps a run short; acceptance/5677 checks the template whole.
SMALL = re.sub(r"\n  \{ id: 'list', label: 'Task list.*", "", TEMPLATE)


def gate(tmp_path: Path, page: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "board.html"
    path.write_text(page, encoding="utf-8")
    return subprocess.run([str(CHECK), str(path)], capture_output=True, text=True, check=False)


def test_combinations_cover_exclusive_choices_and_toggles() -> None:
    combinations = runpy.run_path(str(CHECK))["combinations"]
    combos = combinations(
        [
            {"id": "nav", "pick": "one", "options": ["tabs", "menu"]},
            {"id": "list", "pick": "any", "options": ["count", "hint"]},
        ]
    )
    on = {frozenset(option for (_, option), pressed in c.items() if pressed) for c in combos}
    assert len(combos) == len(on) == 8
    assert all(len(c & {"tabs", "menu"}) == 1 for c in on)
    assert {"tabs"} in on and {"menu", "count", "hint"} in on


@pytest.mark.slow
@pytest.mark.timeout(180)
@pytest.mark.needs_tool("uv")
def test_the_template_passes_its_gate(tmp_path: Path) -> None:
    page = swap(
        SMALL,
        # what BOARD.md allows: a marked part on a shared screen, and an id a still would repeat
        (
            "(v.count ?",
            """(v.add === 'inline' ? '<p data-variant="add">' + btn('go:list', 'Reload') + '</p>' : '') + (v.count ?""",
        ),
        ('<p class="dim">Due this week</p>', '<p id="draft" class="dim">Due this week</p>'),
    )
    done = gate(tmp_path, page)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PASS: 2 variant combinations, 10 scenario runs" in done.stdout
    assert "Pixels not visually inspected" in done.stdout


@pytest.mark.slow
@pytest.mark.timeout(180)
@pytest.mark.needs_tool("uv")
def test_the_gate_names_each_fault(tmp_path: Path) -> None:
    """One page with a fault of every kind the gate promises to catch."""
    page = swap(
        SMALL,
        # a step that never ticks off, and a swipe that works with a mouse but that touch scrolling takes over
        ("done: s => s.screen === 'task'", "done: s => false"),
        ("touch-action: pan-y;", ""),
        # a switch that stays on the screen the choice replaced
        ("if (!screens().some(x => x.id === screenOf(S)))", "if (false)"),
        # a variant part in front of the shared ones, unmarked
        (
            """return '<div class="app"><h1>Tasks</h1>' + (""",
            """return '<div class="app">' + (V.add === 'inline' ? '<i></i>' : '') + '<h1>Tasks</h1>' + (""",
        ),
        # contrast too low in dark mode only
        ("--dim: light-dark(#565c50, #b4bbad)", "--dim: light-dark(#565c50, #3a403a)"),
        # a covered control, clipped text, an id used twice, a second file, a script error
        (
            """'<div class="app"><h1>New task</h1>'""",
            """'<div class="app"><h1 id="draft" style="width:40px;overflow:hidden;white-space:nowrap">New task</h1><div style="position:absolute;inset:0;z-index:2"></div>'""",
        ),
        (
            "</body>",
            '<img alt="" src="https://example.invalid/x.png"><script>throw Error("boom")</script></body>',
        ),
    )
    done = gate(tmp_path, page)
    assert done.returncode == 1, done.stdout + done.stderr
    for fault in (
        r'step "Open the first task" does not tick off',
        r'step "Swipe the first task to the left" does not tick off \[phone',
        r"shared screen list: a control moved",
        r"switching a variant stays on \w+-add-page, which the choice replaced",
        r"axe color-contrast: .*dark",
        r"covered: ",
        r'cut off or scrolls sideways: h1 "New task"',
        r"two elements have the id draft",
        r"loads https://example.invalid/x.png",
        r"page error: boom",
    ):
        assert re.search(rf"^FAIL {fault}", done.stdout, re.MULTILINE), f"{fault}\n{done.stdout}"
    assert not re.search(r"color-contrast: .*, light ", done.stdout), done.stdout


@pytest.mark.slow
@pytest.mark.timeout(180)
@pytest.mark.needs_tool("uv")
def test_the_gate_names_a_harness_that_misleads(tmp_path: Path) -> None:
    page = swap(
        SMALL,
        # a dead variant button, a tile that opens another screen, a step without its control
        ("V[group] = option; else", "V[group] = 'page'; else"),
        ("{ S = snap(id); run = null;", "{ S = snap(id === 'task' ? 'list' : id); run = null;"),
        ("sel: '[data-a=save]'", "sel: '[data-a=gone]'"),
        (
            "</body>",
            (
                '<button style="position:fixed;left:-500px;top:0">Lost</button>'
                '<div style="width:3000px;height:1px"></div>'
                '<div style="height:9px;overflow:hidden">Too tall</div></body>'
            ),
        ),
    )
    done = gate(tmp_path, page)
    assert done.returncode == 1, done.stdout + done.stderr
    for fault in (
        r"variant add/page does not switch",
        r"the tile task opens another screen",
        r'step "Save it": its control is not on the screen',
        r'off screen: button "Lost"',
        r"the page scrolls sideways",
        r'cut off at the bottom: div "Too tall"',
    ):
        assert re.search(rf"^FAIL {fault}", done.stdout, re.MULTILINE), f"{fault}\n{done.stdout}"


@pytest.mark.slow
@pytest.mark.needs_tool("uv")
def test_a_page_without_the_contract_is_refused(tmp_path: Path) -> None:
    done = gate(tmp_path, "<!DOCTYPE html><title>x</title><p>hello</p>")
    assert done.returncode == 1
    assert "BOARD.md has the contract" in done.stderr
