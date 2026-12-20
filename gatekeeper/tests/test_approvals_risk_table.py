"""Spike: .gatekeeper.yml's `risk.levels`, the risk levels as one ordered table, and the adapter that reads the settings
before it (legacy_levels) into the same table."""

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
    text = FOUR + "  critical_paths: [x]\n"
    with pytest.raises(approvals.Refused, match=r"`risk.levels` beside risk.critical_paths"):
        approvals.levels(loop_md(text))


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
