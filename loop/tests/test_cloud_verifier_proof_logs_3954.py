"""A thread pass writes the brief's local proof logs into the VM's checkout before its turn, since git never brings
tmp/loop/ there (#3954); a path outside the checkout, or a file that is not here, is never sent."""

# ruff: noqa: F811 - the imported fixtures, used by name
from __future__ import annotations

import base64
import re

import pytest
from test_cloud_verifier import cv
from test_cloud_verifier_events import (  # noqa: F401 - fixtures by name
    REPORT,
    checkout,
    events,
    thread,
)


def sent(
    monkeypatch, tmp_path, thread, proof: str, bytes_: bytes | None = b"abc123\nok\n"
) -> list[str]:
    """The commands a satisfied pass sends the VM, in order, with a turn marker where the turn ran."""
    monkeypatch.chdir(tmp_path)
    if bytes_ is not None:
        (tmp_path / "tmp" / "loop").mkdir(parents=True, exist_ok=True)
        (tmp_path / "tmp" / "loop" / "proof-1.log").write_bytes(bytes_)
    run, _ = thread(report=REPORT.format("yes"))
    run.brief.write_text(
        run.brief.read_text() + f"- Proof log: {proof} (its first line is the head)\n"
    )
    calls: list[str] = []
    answer = run.answer
    monkeypatch.setattr(cv, "thread_exec", lambda *a: (calls.append(a[3]), answer(*a))[1])
    monkeypatch.setattr(cv, "thread_turn", lambda *a: (calls.append("TURN"), "final message")[1])
    assert cv.thread_verify(7, run.brief, None, None, None, "env") == 0
    return calls


def written(calls: list[str]) -> bytes:
    return b"".join(
        base64.b64decode(m[1])
        for c in calls
        if (m := re.search(r"printf %s (\S*) \| base64 -d >>? /vm/pr7/tmp/loop/proof-1.log", c))
    )


def test_a_local_proof_log_is_written_at_its_path_in_the_vm_before_the_turn(
    monkeypatch, tmp_path, thread
) -> None:
    calls = sent(monkeypatch, tmp_path, thread, "tmp/loop/proof-1.log")
    turn = calls.index("TURN")
    assert written(calls[:turn]) == b"abc123\nok\n" and not written(calls[turn:])


def test_a_log_over_one_chunk_is_written_whole(monkeypatch, tmp_path, thread) -> None:
    big = bytes(range(256)) * 400  # 100 KiB, three 64 KiB chunks of base64
    calls = sent(monkeypatch, tmp_path, thread, "tmp/loop/proof-1.log", big)
    assert written(calls) == big and sum("proof-1.log" in c for c in calls) == 3


@pytest.mark.parametrize(
    "proof",
    ["tmp/loop/missing.log", "{abs}", "tmp/../tmp/loop/proof-1.log"],
    ids=["missing", "absolute", "dotdot"],
)
def test_a_proof_log_that_is_not_a_local_file_inside_the_checkout_is_not_sent(
    monkeypatch, tmp_path, thread, proof
) -> None:
    calls = sent(monkeypatch, tmp_path, thread, proof.format(abs=tmp_path / "tmp/loop/proof-1.log"))
    assert not any("base64 -d" in c for c in calls)
