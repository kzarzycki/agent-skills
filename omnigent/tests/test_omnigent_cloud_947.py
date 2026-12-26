"""omnigent_agent.py: one PR per cloud session in the preamble, enforced on CLI/send, PR branch on
working-tree starts, and DONE/READY reported-head check (#947)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

WRITES_HOME = True


def test_cloud_preamble_states_one_pr_per_session_and_host_preamble_does_not() -> None:
    for lead in (True, False):
        for pr in (None, 7):
            brief = omnigent_agent.first_message(True, lead, pr, "/r.md", None, "do X")
            assert brief.count(omnigent_agent.CLOUD_ONE_PR) == 1
            assert "One PR per cloud session" in brief
            assert "start one cloud worker per extra PR" in brief
    for lead in (True, False):
        assert omnigent_agent.CLOUD_ONE_PR not in omnigent_agent.first_message(
            False, lead, None, "/r.md", None, "do X"
        )


@pytest.mark.parametrize("cmd", ["start", "run"])
def test_start_and_run_refuse_a_second_pr_flag(
    cmd: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        omnigent_agent.main(
            [cmd, "claude-cloud", "w", "do X", str(tmp_path / "r.md"), "--pr", "7", "--pr", "8"]
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "one --pr per session" in err
    assert "7" in err and "8" in err


def test_send_refuses_a_different_pr_for_a_cloud_session_already_owning_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeOmnigent()
    fake.harnesses = {"claude-cloud": "acp:claude-cloud"}
    sid = fake.create("claude-cloud", "worker")
    fake.label(sid, {omnigent_agent.PR_LABEL: "o/r#7"})
    fake.info = lambda s: {  # type: ignore[method-assign]
        "id": s,
        "status": "idle",
        "agent_name": "claude-cloud",
        "harness": "acp:claude-cloud",
        "workspace": str(tmp_path),
        "labels": {omnigent_agent.PR_LABEL: "o/r#7"},
    }
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: fake)
    monkeypatch.setattr(omnigent_agent, "cloud_session", lambda _og, _info: True)
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *_a, **_k: "o/r")
    sent: list[object] = []
    monkeypatch.setattr(omnigent_agent, "send", lambda *a, **k: sent.append(a) or ("delivered", ""))

    code = omnigent_agent.main(
        ["send", sid, "fix second PR", str(tmp_path / "r.md"), "--pr", "o/r#8"]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "o/r#8" in err and "o/r#7" in err and "one PR per cloud session" in err
    assert sent == []

    # Same PR is allowed.
    code = omnigent_agent.main(
        ["send", sid, "fix same PR", str(tmp_path / "r.md"), "--pr", "o/r#7"]
    )
    assert code == 0
    assert len(sent) == 1


def test_local_cloud_start_with_pr_on_working_tree_sends_pr_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/o/r.git"],
        check=True,
    )
    (repo / "README.md").write_text("hi\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-qm",
            "init",
        ],
        check=True,
    )
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text("cloud:\n  env: env_1\n")

    fake = FakeOmnigent()
    fake.harnesses = {"claude-cloud": "acp:claude-cloud"}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: fake)
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *_a, **_k: "o/r")
    monkeypatch.setattr(omnigent_agent, "pr_head", lambda *_a, **_k: "a" * 40)
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *_a, **_k: "claude/ready-7-fix")
    captured: dict[str, object] = {}

    def record_target(
        workspace: Path,
        remote_url: str = "",
        cloud_ref: str = "",
        cloud_env: str = "",
        infer: bool = True,
    ) -> dict[str, str]:
        captured["cloud_ref"] = cloud_ref
        return {"cloud_ref": cloud_ref, "cloud_environment_id": "env_1"}

    monkeypatch.setattr(omnigent_agent, "cloud_target", record_target)

    report = repo / "tmp" / "r.md"
    code = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "w",
            "fix it",
            str(report),
            "--workspace",
            str(repo),
            "--pr",
            "7",
            "--confirm-seconds",
            "0",
        ]
    )
    assert code == 0
    assert captured["cloud_ref"] == "claude/ready-7-fix"
    # Working tree stays on main.
    head_branch = subprocess.run(
        ["git", "-C", str(repo), "symbolic-ref", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert head_branch == "main"


def _mock_gh(monkeypatch: pytest.MonkeyPatch, head_ref: str, head_sha: str, branches: list[str]):
    def fake_gh(*args: str, **_kw: object) -> str:
        endpoint = args[-1]
        if endpoint.endswith("/pulls/7"):
            return json.dumps({"state": "open", "head": {"ref": head_ref, "sha": head_sha}})
        if "/branches-where-head" in endpoint:
            return json.dumps([{"name": b} for b in branches])
        raise omnigent_agent.Fail(f"unexpected gh call: {args}")

    monkeypatch.setattr(omnigent_agent, "gh", fake_gh)


def test_reported_head_mismatch_flags_wrong_sha_and_names_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_gh(monkeypatch, "claude/ready-7-fix", "a" * 40, ["claude/wrong-side-branch"])

    msg = omnigent_agent.reported_head_mismatch(
        "DONE: pushed fix at bbbbbbb12345. Report: r.md", "o/r", 7
    )
    assert "bbbbbbb12345" in msg
    assert "claude/wrong-side-branch" in msg
    assert "claude/ready-7-fix" in msg
    assert "a" * 12 in msg

    ready_msg = omnigent_agent.reported_head_mismatch(
        "READY FOR VERIFIER: head bbbbbbb12345", "o/r", 7
    )
    assert "bbbbbbb12345" in ready_msg and "claude/wrong-side-branch" in ready_msg

    # Matching SHA passes.
    assert (
        omnigent_agent.reported_head_mismatch(
            f"DONE: pushed fix at {'a' * 12}. Report: r.md", "o/r", 7
        )
        == ""
    )
    # Merged line is ignored.
    assert (
        omnigent_agent.reported_head_mismatch(
            "DONE: PR #7 merged at bbbbbbb12345. Report: r.md", "o/r", 7
        )
        == ""
    )


def test_watch_refuses_ended_session_whose_done_sha_is_not_pr_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_gh(monkeypatch, "claude/ready-7-fix", "a" * 40, ["claude/session-branch"])
    fake = FakeOmnigent()
    sid = fake.create("claude-cloud", "lead")
    state = {"status": "running", "items": []}

    def info(_s: str) -> dict[str, object]:
        return {
            "id": sid,
            "title": "lead",
            "status": state["status"],
            "git_branch": "claude/session-branch",
            "labels": {omnigent_agent.PR_LABEL: "o/r#7"},
        }

    fake.info = info  # type: ignore[method-assign]
    fake.items = lambda _s: state["items"]  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "TURN_END_SECONDS", 0.0)

    def switch_to_ended(_secs: float) -> None:
        state["status"] = "idle"
        state["items"] = [
            {
                "id": "m1",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "DONE: head bbbbbbb12345"}],
            }
        ]

    monkeypatch.setattr(omnigent_agent.time, "sleep", switch_to_ended)
    with pytest.raises(omnigent_agent.Fail, match="claude/session-branch"):
        omnigent_agent.watch(fake, [sid], timeout=5.0)


def test_reported_head_mismatch_ignores_url_and_session_id_hex_before_head_sha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = "a1b2c3d4e5f6" + "a" * 28
    session_id = "0123456789abcdef0123456789abcdef"
    _mock_gh(monkeypatch, "claude/ready-7-fix", head, ["claude/wrong-side-branch"])

    # URL containing hex token and bare 32-hex session ID before matching head SHA pass.
    assert (
        omnigent_agent.reported_head_mismatch(
            f"DONE: https://example.com/c/{session_id} pushed {head[:12]}",
            "o/r",
            7,
        )
        == ""
    )
    assert (
        omnigent_agent.reported_head_mismatch(
            f"DONE: session {session_id} pushed {head[:12]}",
            "o/r",
            7,
        )
        == ""
    )

    # When no SHA on the line matches, the real commit SHA is flagged (not the URL hex token).
    msg = omnigent_agent.reported_head_mismatch(
        f"DONE: https://example.com/c/{session_id} pushed bbbbbbb12345",
        "o/r",
        7,
    )
    assert "bbbbbbb12345" in msg
    assert session_id[:12] not in msg
    assert "claude/wrong-side-branch" in msg


def test_wait_with_pr_checks_fetched_comment_body_for_reported_head_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = "a1b2c3d4e5f6" + "a" * 28
    comment_url = "https://github.com/o/r/pull/7#issuecomment-123"
    _mock_gh(monkeypatch, "claude/ready-7-fix", head, ["claude/session-branch"])

    fake = FakeOmnigent()
    sid = fake.create("claude-cloud", "worker")
    fake.info = lambda _s: {  # type: ignore[method-assign]
        "id": sid,
        "title": "worker",
        "status": "idle",
        "agent_name": "claude-cloud",
        "harness": "acp:claude-cloud",
        "git_branch": "claude/session-branch",
        "labels": {omnigent_agent.PR_LABEL: "o/r#7"},
    }
    fake.items = lambda _s: [  # type: ignore[method-assign]
        {
            "id": "m1",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": comment_url}],
        }
    ]
    monkeypatch.setattr(omnigent_agent, "TURN_END_SECONDS", 0.0)
    monkeypatch.setattr(omnigent_agent, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(omnigent_agent, "pr_where", lambda *_a, **_k: (None, 7))
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *_a, **_k: "o/r")

    # Mismatched SHA inside the PR comment body raises Fail naming the branch.
    monkeypatch.setattr(
        omnigent_agent,
        "pr_report",
        lambda *_a, **_k: "READY FOR VERIFIER: head bbbbbbb12345",
    )
    report_bad = tmp_path / "bad.md"
    with pytest.raises(omnigent_agent.Fail, match="claude/session-branch"):
        omnigent_agent.wait(fake, sid, report_bad, timeout=5.0, pr=7)

    # Matching SHA inside the PR comment body passes.
    monkeypatch.setattr(
        omnigent_agent,
        "pr_report",
        lambda *_a, **_k: f"DONE: pushed {head[:12]}",
    )
    report_ok = tmp_path / "ok.md"
    assert omnigent_agent.wait(fake, sid, report_ok, timeout=5.0, pr=7) == str(report_ok)
