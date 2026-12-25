"""A cloud VM's verifier pass is waited on with no stall limit, and its brief names nothing the VM can't get (#5301)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_loop import loop
from test_loop_brief_2870 import clone, git, stand_in  # noqa: F401  (clone is a fixture)
from test_loop_brief_3429 import other_checkout, run_from

LOOP = Path(__file__).resolve().parents[1] / "skills/engineering-loop"


@pytest.mark.parametrize(
    ("doc", "text"),
    [
        ("references/cloud-worker.md", "wait-for --log <log> --pid <pid> --stall 0 --budget 570"),
        ("scripts/cloud_verifier.py", "waits with `wait-for --stall 0`"),
        ("verifier.md", "a `cloud_verifier.py verify` run takes `--stall 0`"),
    ],
)
def test_the_documented_verifier_waits_pass_stall_0(doc: str, text: str) -> None:
    assert text in " ".join((LOOP / doc).read_text().split())


def test_a_brief_with_no_verify_skill_says_how_to_get_one(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work, base, head = clone
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #5301\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)

    assert loop.brief(7, None, [], far=work) == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("- Protocol:"))
    assert 'git clone -q --depth 1 https://github.com/kzarzycki/agent-skills "$HOME/pack"' in line
