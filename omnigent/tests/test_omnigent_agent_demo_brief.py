"""Config-gated zero-token worker demo pointer injection in omnigent_agent.py (#3710)."""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


omnigent_agent = _load(
    "omnigent_agent_demo_brief_test",
    REPO / "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py",
)
gatekeeper = _load(
    "gatekeeper_demo_brief_test",
    REPO / "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py",
)


def _policy(yaml_block: str) -> Any:
    return gatekeeper.Policy(f"# Gatekeeper\n\n## Policy\n\n```yaml\n{yaml_block}```\n")


def _pr(files: tuple[str, ...], labels: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "number": 7,
        "baseRefName": "main",
        "headRefOid": "a" * 40,
        "body": "Closes #1\n",
        "labels": {"nodes": [{"name": name} for name in labels]},
        "files": {
            "nodes": [{"path": path, "changeType": "MODIFIED"} for path in files],
            "totalCount": len(files),
        },
        "comments": {"nodes": []},
    }


def test_worker_brief_adds_zero_tokens_and_zero_github_calls_when_demo_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: gatekeeper)
    monkeypatch.setattr(gatekeeper, "project", lambda: (None, _policy("spec:\n  auto: true\n")))
    monkeypatch.setattr(
        gatekeeper,
        "pull_request",
        lambda n: calls.append(n) or _pr(("src/ui/App.tsx",)),
    )
    msg_off = omnigent_agent.first_message(
        cloud=False, top_level=False, pr=7, report="tmp/loop/r.md", role="worker", brief="Do X."
    )
    assert calls == []
    assert "- Demo required" not in msg_off


def test_worker_brief_injects_one_line_pointer_only_for_matching_pr_and_worker_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pol = _policy("demo:\n  required_paths:\n    - 'src/ui/**'\n")
    monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: gatekeeper)
    monkeypatch.setattr(gatekeeper, "project", lambda: (None, pol))
    monkeypatch.setattr(gatekeeper, "policy_from", lambda _b: contextlib.nullcontext())
    monkeypatch.setattr(gatekeeper, "closing_issues", lambda _p: [])
    monkeypatch.setattr(gatekeeper, "adopted", lambda items, _l: items)

    # Non-UI PR -> 0 extra bytes compared to demo-off brief.
    monkeypatch.setattr(gatekeeper, "pull_request", lambda _n: _pr(("src/api/server.py",)))
    non_ui = omnigent_agent.first_message(
        cloud=False, top_level=False, pr=7, report="tmp/loop/r.md", role="worker", brief="Do X."
    )
    assert "- Demo required" not in non_ui

    # UI PR -> injects 1-line pointer to demo/SKILL.md and Demo: not-demoable.
    monkeypatch.setattr(gatekeeper, "pull_request", lambda _n: _pr(("src/ui/App.tsx",)))
    ui = omnigent_agent.first_message(
        cloud=False, top_level=False, pr=7, report="tmp/loop/r.md", role="worker", brief="Do X."
    )
    demo_lines = [line for line in ui.splitlines() if line.startswith("- Demo required")]
    assert len(demo_lines) == 1
    assert "demo/SKILL.md" in demo_lines[0] and "not-demoable" in demo_lines[0]

    # Non-worker role (verifier) gets no worker demo pointer.
    verifier_msg = omnigent_agent.first_message(
        cloud=False, top_level=False, pr=7, report="tmp/loop/r.md", role="verifier", brief="Verify."
    )
    assert "- Demo required" not in verifier_msg
