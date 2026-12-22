"""A cloud session's GitHub proxy refuses commit-status writes and ref deletes with a 403 (#4204): each refusal is one
clear line naming what carries the step or the host command that does it, and none fails the run."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, git_in
from test_approvals import branch_of, loop_gate_branches, published_on_a_with, recorded_in_origin

PROXY_403 = "Write access to this GitHub API path is not permitted through this proxy. (HTTP 403)"


def test_a_delete_the_proxy_refuses_is_one_line_naming_the_host_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    head = published_on_a_with(tmp_path, monkeypatch, approvals.post_status)
    b, origin = tmp_path / "b", tmp_path / "origin.git"
    git_in(b, "fetch", "-q", "origin")
    old = recorded_in_origin(
        b, git_in(b, "rev-parse", "origin/main").strip(), "2026-01-01T00:00:00Z"
    )
    monkeypatch.setattr(approvals, "open_heads", list)  # no open PR needs the old record either
    hook = origin / "hooks" / "pre-receive"
    hook.write_text(f"#!/bin/sh\necho '{PROXY_403}'\nexit 1\n")
    hook.chmod(0o755)
    capsys.readouterr()
    approvals.drop_records([head])
    out = capsys.readouterr().out.splitlines()
    # two branches to delete, one line: the second push would fail the same way
    assert len(out) == 1, out
    assert out[0].startswith(
        "the record branches were not deleted, origin refused this session the delete ("
    )
    assert PROXY_403 in out[0] and out[0].endswith(f"they stay for {approvals.PRUNE_RECORDS}")
    assert {branch_of(head), old} <= loop_gate_branches(origin)


@pytest.mark.parametrize(
    ("context", "tail"),
    [
        ("land", "land goes on without it, and a `land` run on the host that lands writes it"),
        ("owner", "the go's `Approved: merge` record carries it"),
        (
            "gate",
            "the record is on origin, and `approvals.py write-pending <PR>` on the host that lands writes the status",
        ),
    ],
)
def test_a_refused_status_names_what_carries_the_step(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], context: str, tail: str
) -> None:
    def post(*_args: Any, **_kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr=f"gh: {PROXY_403}")

    monkeypatch.setattr(approvals, "post_status", post)
    assert approvals.unwritten("a" * 40, context, "said") == f"gh: {PROXY_403}"
    line = capsys.readouterr().out.strip()
    assert (
        line
        == f"the `{context}` status on {'a' * 40} was not written, GitHub refused it: gh: {PROXY_403}; {tail}"
    )


def test_another_delete_refusal_is_still_said_per_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    head = published_on_a_with(tmp_path, monkeypatch, approvals.post_status)
    origin = tmp_path / "origin.git"
    monkeypatch.setattr(approvals, "open_heads", list)
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho deleting is refused\nexit 1\n")
    hook.chmod(0o755)
    capsys.readouterr()
    approvals.drop_records([head])
    assert f"the record branch {branch_of(head)} was not deleted: remote: deleting is refused" in (
        capsys.readouterr().out
    )
