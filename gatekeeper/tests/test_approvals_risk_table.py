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


def test_a_table_beside_a_legacy_key_is_refused_naming_it() -> None:
    with pytest.raises(approvals.Refused, match=r"`risk.levels` beside risk.critical_paths"):
        approvals.levels(loop_md(FOUR + "  critical_paths: [x]\n"))


def test_the_adapter_reads_the_legacy_settings_into_the_table() -> None:
    """`risk`'s rule goes to the second level, `critical_paths` to the third, `spec.auto: true` sets the second to
    {approval, gates}, and `levels.<name>` keys override."""
    text = loop_md(
        "spec:\n  auto: true\nrisk:\n  paths: [a/**]\n  verifier: true\n  critical_paths: [b/**]\n"
        "levels:\n  critical:\n    rerun: true\n"
    )
    table = approvals.levels(text)
    assert list(table) == ["low", "high", "critical"]
    assert table["high"] == {
        "label": "risk:high",
        "when": {"paths": ["a/**"], "verifier": True},
        "rerun": False,
        "spec": "approval",
        "merge": "gates",
    }
    assert table["critical"]["when"] == {"paths": ["b/**"]}
    assert table["critical"]["rerun"] is True


@pytest.mark.parametrize(
    "text, why",
    [
        ("risk:\n  levels:\n    - name: a\n      when: {always: true}\n", "lowest level"),
        ("risk:\n  levels:\n    - name: a\n      when: {}\n", "lowest level"),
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


def test_the_flag_adds_the_second_levels_own_label(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    """The gate's flag raises to the table's second level by its own label, not a constant, and takes off no label of
    a level above it."""
    monkeypatch.setattr(approvals, "comment", lambda number, body: None)
    text = loop_md(FOUR)
    pr = judged_pr(judging("medium — a path rule"), labels=("risk:high",))
    assert approvals.flagged_label(text) == "risk:medium"
    assert approvals.flag(pr, [], text) == []
    assert added == []  # risk:high is above the flagged level: nothing added, nothing removed


def test_the_flag_removes_nothing_beside_a_custom_label(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    monkeypatch.setattr(approvals, "comment", lambda number, body: None)
    text = loop_md(FOUR)
    pr = judged_pr(judging("medium — a path rule"), labels=("risk:medium",))
    approvals.flag(pr, [], text)
    assert all(name != "risk:high" for _, name, _ in added)


def test_a_when_on_the_lowest_level_is_refused_even_when_empty() -> None:
    with pytest.raises(approvals.Refused, match="lowest level"):
        approvals.levels(loop_md("risk:\n  levels:\n    - name: a\n      when: {}\n"))


def test_the_lowest_level_of_a_custom_table_merges_on_its_gates(
    gating: Gate, capsys: pytest.CaptureFixture[str]
) -> None:
    """A change no rule raises takes the table's first level, `trivial`, whose merge is `gates`: exit 0."""
    state, _ = gating
    policy(FOUR.replace("paths: [app.py]", "paths: [other.py]"))
    state["pull"] = judged_pr(judging("trivial — fine"))
    code, _, err = check_merge(capsys)
    assert code == 0
    assert any("risk: trivial" in line and "merge: gates" in line for line in err)
