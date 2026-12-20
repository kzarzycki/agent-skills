""".gatekeeper.yml's `risk.levels`, the risk levels as one ordered table: its rating, refusals and default."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals, gating, judged_pr, judging, loop_md  # noqa: F401
from test_approvals_risk_levels import GO_ON_MAIN, check_merge, policy

Gate = tuple[dict[str, Any], list[tuple[int, str]]]

FOUR = """risk:
  levels:
    - name: trivial
    - name: medium
      label: risk:medium
      when: {paths: [app.py]}
      merge: go
    - name: high
      label: risk:high
      when: {verifier: true}
      merge: go
    - name: severe
      label: risk:severe
      merge: approval
"""


def test_a_table_level_of_its_own_rates_a_change_and_asks_its_merge(
    gating: Gate, capsys: pytest.CaptureFixture[str]
) -> None:
    """A four-level table no default names: a path its `medium` rule names rates the change medium, which waits for a
    go, and the lowest level is the table's own."""
    state, _ = gating
    policy(FOUR)
    state["pull"] = judged_pr(judging("trivial — fine"))
    code, out, err = check_merge(capsys)
    why = "it matches a risk rule (path `app.py`)"
    assert (code, out) == (approvals.WAITING, [GO_ON_MAIN + f"medium risk: {why}"])
    assert f"PR #7: risk: medium ({why}); merge: go" in err


def test_a_table_levels_label_raises_to_it(
    gating: Gate, capsys: pytest.CaptureFixture[str]
) -> None:
    """`risk:severe`, the top level's label, rates the change severe and asks an approver's go."""
    state, _ = gating
    policy(FOUR)
    state["pull"] = judged_pr(judging("trivial — fine"), labels=("risk:severe",))
    _, _, err = check_merge(capsys)
    assert any(
        line.startswith("PR #7: risk: severe (`risk:severe` is on PR #7); merge: approval")
        for line in err
    )


OLD = {
    "levels:\n  high:\n    rerun: true\n": "`levels` is gone",
    "risk:\n  paths: [a]\n": "`risk.paths` is gone",
    "risk:\n  critical_paths: [a]\n": "`risk.critical_paths` is gone",
    "risk:\n  merge_paths: [a]\n": "`risk.merge_paths` is gone",
    "risk:\n  labels: [a]\n": "`risk.labels` is gone",
    "risk:\n  verifier: true\n": "`risk.verifier` is gone",
    "risk:\n  always: true\n": "`risk.always` is gone",
}


@pytest.mark.parametrize("text", OLD)
def test_old_key_is_refused_naming_its_replacement(text: str) -> None:
    with pytest.raises(approvals.Refused, match=OLD[text] + r".*(`risk.levels`|`risk.levels`)"):
        approvals.levels(loop_md(text))


@pytest.mark.parametrize(
    "text, why",
    [
        ("risk:\n  levels:\n    - name: a\n      when: {always: true}\n", "lowest level"),
        ("risk:\n  levels:\n    - name: a\n      label: x\n", "lowest level"),
        (
            "risk:\n  levels:\n    - name: a\n    - name: b\n      label: x\n    - name: c\n      label: x\n",
            "more than one level",
        ),
        ("risk:\n  levels: []\n", "list of"),
    ],
)
def test_refused_tables(text: str, why: str) -> None:
    with pytest.raises(approvals.Refused, match=why):
        approvals.levels(loop_md(text))


def test_no_level_literals_outside_the_default_table() -> None:
    import re
    from pathlib import Path

    src = Path(approvals.__file__).read_text().splitlines()
    hits = [
        n
        for n, line in enumerate(src, 1)
        if re.search(r"[\"'](low|high|critical)[\"']", line) and '"name":' not in line
    ]
    assert hits == []


def test_the_default_table_is_low_high_critical() -> None:
    assert list(approvals.levels(loop_md("spec:\n  auto: true\n"))) == ["low", "high", "critical"]
