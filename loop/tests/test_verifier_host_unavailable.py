"""verifier.md routes a gate-covered check this host can't run to `Out of scope:`, not `Not run:` (#5076)."""

from __future__ import annotations

from pathlib import Path

ROLE = Path(__file__).resolve().parents[1] / "skills" / "engineering-loop" / "verifier.md"


def test_host_unavailable_gate_covered_checks_go_out_of_scope() -> None:
    # the body: the frontmatter the runner reads (#1069) is no instruction line
    lines = ROLE.read_text().split("---\n", 2)[2].splitlines()
    bullet = next(line for line in lines if line.startswith("- `Not run: <run>` names only"))
    assert "`Out of scope: <step>, <why>`" in bullet
    assert "this host cannot run (a missing SDK, or forbidden by host rules)" in bullet
    assert "gate or posted proof already covers: never `Not run:`" in bullet
    assert "stays a finding or `Not run:`" in bullet
    # the acceptance rule names the same exception, so the two don't contradict
    assert any("the host-unavailable one under Report" in line for line in lines)
    assert len(lines) <= 68  # the file grew no line
