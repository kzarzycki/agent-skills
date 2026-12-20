# ruff: noqa: F811
"""#4426: `claude-cloud-run`'s report opens with `EXIT:`, which `loop.py brief --proof` refuses, since a proof log's
line 1 is the bare head SHA and line 2 its command (engineering-loop's worker.md, rule `proof-log-head`). So the run
writes a proof log of its own beside the report, in that shape, and prints its path."""

import re
from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_model,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)
from test_omnigent_claude_cloud_run import (  # noqa: F401  (the checkout fixture applies here by name)
    checkout,
    cloud,
    cloud_run,
    git,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

REPLY = "REPORT\nEXIT: {code}\nLOG-TAIL-BEGIN\n3 passed in 0.1s\nLOG-TAIL-END\na note\n"


def printed_proof(out: str) -> Path:
    found = re.search(r"^claude-cloud-run: proof log (\S+) ", out, re.MULTILINE)
    assert found, out
    return Path(found[1])


@pytest.mark.parametrize("code", [0, 3])
def test_the_run_writes_a_proof_log_stamped_with_the_head_and_the_command_and_prints_it(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    cloud(monkeypatch, REPLY.format(code=code))
    assert cloud_run(checkout, "uv run pytest -q") == code
    out = capsys.readouterr().out
    proof = printed_proof(out)
    head = git("rev-parse", "HEAD", cwd=checkout)
    # brief's own check, byte for byte: line 1 is the bare head and nothing else
    assert proof.read_bytes().split(b"\n", 1)[0].decode() == head
    lines = proof.read_text().splitlines()
    assert lines[1] == "uv run pytest -q"
    assert lines[2] == f"EXIT: {code}" and "3 passed in 0.1s" in lines[3:]
    report = Path(re.search(r"; report (\S+)$", out, re.MULTILINE)[1])
    assert proof.parent == report.parent  # beside the report
    assert report.read_text().lstrip().startswith(("REPORT", "EXIT:"))  # the report keeps its shape


def test_a_report_with_no_log_tail_still_gets_a_proof_log_naming_the_report(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0\n")
    assert cloud_run(checkout, "make check") == 0
    proof = printed_proof(capsys.readouterr().out)
    head = git("rev-parse", "HEAD", cwd=checkout)
    lines = proof.read_text().splitlines()
    assert lines[:3] == [head, "make check", "EXIT: 0"]
    assert "no log tail" in lines[3]


def test_a_command_spanning_lines_keeps_line_2_the_command(tmp_path: Path) -> None:
    report = tmp_path / "claude-cloud-run-1.md"
    proof = omnigent_agent.cloud_run_proof(report, "a" * 40, "set -e\nmake check", 0, "ok")
    assert proof == tmp_path / "claude-cloud-run-1.proof.log"
    assert proof.read_text() == f"{'a' * 40}\nset -e make check\nEXIT: 0\nok\n"


def test_a_run_with_no_exit_line_writes_no_proof(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nI could not run it\n")
    assert cloud_run(checkout, "make check") == omnigent_agent.CLOUD_RUN_FAILED
    assert "proof log" not in capsys.readouterr().out
    assert not list(checkout.parent.rglob("*.proof.log"))
