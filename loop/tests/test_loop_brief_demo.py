"""Zero-token progressive disclosure in loop.py brief for demo.verify (#3710)."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest
from test_loop import loop
from test_loop_brief_2870 import clone, stand_in  # noqa: F401  (clone is a fixture)

ATTACHMENT = "https://github.com/user-attachments/assets/0b1c-2d3e"
REAL_GK = loop.gatekeeper


def _setup(
    monkeypatch: pytest.MonkeyPatch,
    base: str,
    head: str,
    policy_yaml: str,
    comments: list[dict[str, Any]],
) -> None:
    stand_in(monkeypatch, base, head, "Closes #3710\nSpec deviations: none\n")
    policy = REAL_GK.Policy(f"# Gatekeeper\n\n## Policy\n\n```yaml\n{policy_yaml}```\n")
    monkeypatch.setattr(loop.gatekeeper, "project", lambda: (None, policy))
    monkeypatch.setattr(loop.gatekeeper, "policy_from", lambda _b: contextlib.nullcontext())
    monkeypatch.setattr(REAL_GK, "writer", lambda login: login == "me")
    monkeypatch.setattr(REAL_GK, "viewer", lambda: "me")
    monkeypatch.setattr(
        loop.gatekeeper, "demo_verify_needed", REAL_GK.demo_verify_needed, raising=False
    )
    monkeypatch.setattr(
        loop.gatekeeper, "demo_verifier_pointer", REAL_GK.demo_verifier_pointer, raising=False
    )
    orig_pr = loop.gatekeeper.pull_request

    def pr_with_comments(number: int) -> dict[str, Any]:
        data = dict(orig_pr(number))
        data["number"] = number
        data["author"] = {"login": "me"}
        data["comments"] = {"nodes": comments}
        return data

    monkeypatch.setattr(loop.gatekeeper, "pull_request", pr_with_comments)


def test_verifier_brief_adds_zero_bytes_when_demo_verify_is_off_or_no_demo(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    demo_note = {
        "body": f"## Demo\n\nHead: {head}\n{ATTACHMENT}\n",
        "author": {"login": "me"},
        "isMinimized": False,
    }
    _setup(monkeypatch, base, head, "spec:\n  auto: true\n", [demo_note])
    assert loop.brief(7, None, []) == 0
    off_out = capsys.readouterr().out
    assert "demo_inspect.py" not in off_out and "verify.md" not in off_out

    # demo.verify: true, but no ## Demo comment -> byte-for-byte identical (0 extra tokens).
    _setup(monkeypatch, base, head, "demo:\n  verify: true\n", [])
    assert loop.brief(7, None, []) == 0
    no_demo_out = capsys.readouterr().out
    assert no_demo_out == off_out


def test_verifier_brief_injects_one_line_pointer_only_when_demo_verify_and_demo_present(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    demo_note = {
        "body": f"## Demo\n\nHead: {head}\n{ATTACHMENT}\n",
        "author": {"login": "me"},
        "isMinimized": False,
    }
    _setup(monkeypatch, base, head, "demo:\n  verify: true\n", [demo_note])
    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    demo_lines = [line for line in out.splitlines() if line.startswith("- Demo:")]
    assert len(demo_lines) == 1
    assert "demo_inspect.py 7" in demo_lines[0] and "verify.md" in demo_lines[0]
