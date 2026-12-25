"""omnigent_agent.py: the Antigravity quota record is kept per model group, and `agy-quota clear` lifts it (#3038)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent

GEMINI = "Individual quota reached for gemini-helium-medium. Resets in 129h55m"
PARTNER = "Individual quota reached for claude-sonnet-4-6. Resets in 100h2m"


@pytest.fixture(autouse=True)
def quota_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "cache" / "agy-quota.json"
    monkeypatch.setattr(omnigent_agent.CHOICE, "agy_quota_path", lambda: path)
    return path


def test_a_banner_for_the_partner_models_does_not_refuse_a_gemini_start() -> None:
    now = time.time()
    found = omnigent_agent.agy_banner(PARTNER, now)
    assert found is not None and found[3] == "partner"
    omnigent_agent.record_agy_quota(found[0], found[2], found[3])
    assert omnigent_agent.agy_quota_until(now) is None  # the Gemini group
    assert omnigent_agent.agy_quota_until(now, "partner") is not None
    assert (
        omnigent_agent.CHOICE.harness_unavailable("agy", None, now) is None
    )  # agy's default model is a Gemini one
    banner = omnigent_agent.agy_banner(GEMINI, now)
    assert banner is not None and banner[3] == "gemini"
    omnigent_agent.record_agy_quota(banner[0], banner[2], banner[3])
    assert omnigent_agent.agy_quota_until(now) is not None
    assert omnigent_agent.CHOICE.harness_unavailable("agy", None, now) is not None


def test_a_record_from_before_the_groups_is_the_gemini_one(quota_file: Path) -> None:
    quota_file.parent.mkdir(parents=True)
    quota_file.write_text(json.dumps({"until": time.time() + 3600, "seen": {}}))
    assert omnigent_agent.agy_quota_until(time.time()) is not None
    assert omnigent_agent.agy_quota_until(time.time(), "partner") is None


def test_clear_lets_a_refused_gemini_start_past_the_quota_check(
    quota_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = time.time()
    omnigent_agent.record_agy_quota(now + 3600, "aaaaaaaa-1111-1")
    with pytest.raises(omnigent_agent.Fail, match="quota is out"):
        omnigent_agent.apply_verifier_harness(
            omnigent_agent.argparse.Namespace(
                agent="codex", host="h", model=None, permission_mode=None
            ),
            "agy",
        )
    assert omnigent_agent.main(["agy-quota", "show"]) == 0
    assert "gemini: until " in capsys.readouterr().out
    assert omnigent_agent.main(["agy-quota", "clear"]) == 0
    assert "gemini: until none" in capsys.readouterr().out
    args = omnigent_agent.argparse.Namespace(
        agent="codex", host="h", model=None, permission_mode=None
    )
    omnigent_agent.apply_verifier_harness(args, "agy")  # past the quota check
    assert args.agent == omnigent_agent.AGY_AGENT
    saved = json.loads(quota_file.read_text())
    assert (
        "aaaaaaaa-1111-1" in saved["seen"]
    )  # kept, so an old banner on an open pane isn't counted again
    assert (
        omnigent_agent.agy_banner(GEMINI + "\nError ID: aaaaaaaa-1111-1", now + 7200, need_id=True)
        is None
    )
