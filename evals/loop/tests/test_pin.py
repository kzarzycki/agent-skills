"""eval_loop's pin: pin_text keeps the project's apm.yml as written but for the pack's entries, and
clear_pack_deployment clears what the pack deployed before the install."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import eval_loop
from eval_loop import pin_text

PROJECT = """name: p
dependencies:
  apm:
  - git: other/thing
    ref: v1
  - git: kzarzycki/agent-skills/engineering
    ref: ^0.28.0
  - git: kzarzycki/agent-skills/engineering-hooks
    ref: ^0.1.1
  mcp: []
"""


def test_every_package_is_pinned_where_the_pack_entry_was():
    got = pin_text(PROJECT, "kzarzycki/agent-skills", ["engineering", "loop"], "engineering-v9.9.9")
    assert got == (
        "name: p\ndependencies:\n  apm:\n  - git: other/thing\n    ref: v1\n"
        "  - git: kzarzycki/agent-skills/engineering\n    ref: engineering-v9.9.9\n"
        "  - git: kzarzycki/agent-skills/loop\n    ref: engineering-v9.9.9\n"
        "  mcp: []\n"
    )


def test_a_manifest_without_the_pack_has_no_anchor():
    assert pin_text("name: p\n", "kzarzycki/agent-skills", ["engineering"], "x") is None


def test_the_pin_clears_what_the_pack_deployed_and_keeps_the_rest(tmp_path):
    """A file the arm's ref moves to another package has no deployment baseline there, and a stale pack hook in the
    merged settings reads as drift: both go before the install; the project's own files and hooks stay."""
    cfg = {"pack_repo": "kzarzycki/agent-skills"}
    (tmp_path / ".agents/skills/moved").mkdir(parents=True)
    (tmp_path / ".agents/skills/moved/SKILL.md").write_text("x")
    (tmp_path / ".agents/skills/own").mkdir(parents=True)
    (tmp_path / ".agents/skills/own/SKILL.md").write_text("x")
    lock = {
        "dependencies": [
            {
                "repo_url": "kzarzycki/agent-skills",
                "deployed_files": [".agents/skills/moved", "../outside"],
            },
            {"repo_url": "someone/else", "deployed_files": [".agents/skills/own"]},
        ]
    }
    (tmp_path / "apm.lock.yaml").write_text(yaml.safe_dump(lock))
    pack_hook = {"matcher": "Bash", "hooks": [{"type": "command", "command": "guard.py"}]}
    own_hook = {"matcher": "Edit", "hooks": [{"type": "command", "command": "mine.py"}]}
    ledger = {"PreToolUse": [{**pack_hook, "_apm_source": "kzarzycki/agent-skills/engineering"}]}
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/apm-hooks.json").write_text(json.dumps(ledger))
    settings = {"model": "x", "hooks": {"PreToolUse": [pack_hook, own_hook]}}
    (tmp_path / ".claude/settings.json").write_text(json.dumps(settings))
    (tmp_path.parent / "outside").write_text("kept")

    eval_loop.clear_pack_deployment(cfg, tmp_path)

    assert not (tmp_path / ".agents/skills/moved").exists()
    assert (tmp_path / ".agents/skills/own/SKILL.md").exists()
    assert (tmp_path.parent / "outside").exists()
    assert not (tmp_path / ".claude/apm-hooks.json").exists()
    got = json.loads((tmp_path / ".claude/settings.json").read_text())
    assert got == {"model": "x", "hooks": {"PreToolUse": [own_hook]}}


def test_owner_stand_in_ends_a_failed_session_instead_of_waiting_for_wall_cap():
    class FakeOG:
        def __init__(self, status: str, items: list[dict]):
            self._status, self._items = status, items

        def info(self, sid: str) -> dict:
            return {"status": self._status, "pending_elicitations": []}

        def items(self, sid: str) -> list[dict]:
            return self._items

    arm = {"key": "c/old/s1", "issue": 1, "mirror": "o/r"}
    state = {"owner_answers": 0}
    assert eval_loop.owner_stand_in(None, FakeOG("failed", []), arm, "s", state) == "failed"
    done = [{"type": "message", "role": "assistant", "id": "1", "content": "ok\nDONE"}]
    assert eval_loop.owner_stand_in(None, FakeOG("failed", done), arm, "s", state) == "done"
    assert eval_loop.owner_stand_in(None, FakeOG("idle", []), arm, "s", state) is None


@pytest.mark.parametrize("codes", [(1, 0), (1, 1)])
def test_pincheck_retries_once_and_refuses_a_persistent_failure(tmp_path, monkeypatch, codes):
    cfg = {"runs_dir": tmp_path}
    case = {"id": "case", "regression": "check"}
    cache = tmp_path / "validate/case/base-regression.json"
    cache.parent.mkdir(parents=True)
    cache.write_text('{"exit": 0}')
    results = iter(codes)

    def sh(cmd, **kwargs):
        if cmd == "check":
            return subprocess.CompletedProcess(cmd, next(results), "output", "")
        assert cmd[:3] == ["git", "clone", "-q"]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(eval_loop, "sh", sh)
    if codes[-1] == 0:
        eval_loop.suite_still_green(cfg, case, "url", tmp_path)
    else:
        with pytest.raises(eval_loop.Fail, match="pin commit turns the project's suite red"):
            eval_loop.suite_still_green(cfg, case, "url", tmp_path)
    assert (tmp_path / "pincheck-1.log").read_text().startswith("exit 1\n")
    assert (tmp_path / "pincheck-2.log").read_text().startswith(f"exit {codes[-1]}\n")


def test_a_restarted_pair_sets_both_arms_aside_and_names_a_fresh_mirror(tmp_path):
    cfg = {"mirror_prefix": "loop-eval"}
    case = {"id": "c-1"}
    for arm in ("old-s1", "new-s1", "old-s2"):
        (tmp_path / "c-1" / arm).mkdir(parents=True)
        (tmp_path / "c-1" / arm / "arm.json").write_text(json.dumps({"key": arm, "session": "x"}))

    gone = eval_loop.restart_pair(tmp_path, "c-1", 1)

    assert sorted(g["key"] for g in gone) == ["new-s1", "old-s1"]
    assert (tmp_path / "c-1/old-s1.attempt1/arm.json").exists()
    assert (tmp_path / "c-1/old-s2/arm.json").exists()  # the other seed stays
    armdir = tmp_path / "c-1/old-s1"
    assert [p.name for p in eval_loop.attempts(armdir)] == ["old-s1.attempt1"]
    assert eval_loop.mirror_name(cfg, case, "old", "full1", 1, 2) == "loop-eval-c-1-old-full1-s1-a2"
    assert eval_loop.mirror_name(cfg, case, "old", "full1", 1) == "loop-eval-c-1-old-full1-s1"
    armdir.mkdir()
    eval_loop.restart_pair(tmp_path, "c-1", 1)
    assert [p.name for p in eval_loop.attempts(armdir)] == ["old-s1.attempt1", "old-s1.attempt2"]


def test_an_issue_create_that_failed_after_filing_takes_the_filed_issue(monkeypatch):
    calls = []

    def fake_sh(cmd, **kw):
        calls.append(cmd[2])
        if cmd[2] == "create":
            return subprocess.CompletedProcess(cmd, -15, "", "")
        listed = [{"title": "t", "url": "https://github.com/o/m/issues/1"}]
        return subprocess.CompletedProcess(cmd, 0, json.dumps(listed), "")

    monkeypatch.setattr(eval_loop, "sh", fake_sh)
    assert (
        eval_loop.file_issue("o/m", {"title": "t", "body": "b"})
        == "https://github.com/o/m/issues/1"
    )
    assert calls == ["create", "list"]


def test_an_issue_create_that_filed_nothing_is_tried_once_more(monkeypatch):
    calls = []

    def fake_sh(cmd, **kw):
        calls.append(cmd[2])
        if cmd[2] == "create":
            ok = calls.count("create") == 2
            return subprocess.CompletedProcess(
                cmd, 0 if ok else 1, "https://github.com/o/m/issues/1\n" if ok else "", ""
            )
        return subprocess.CompletedProcess(cmd, 0, "[]", "")

    monkeypatch.setattr(eval_loop, "sh", fake_sh)
    assert (
        eval_loop.file_issue("o/m", {"title": "t", "body": "b"})
        == "https://github.com/o/m/issues/1"
    )
    assert calls == ["create", "list", "create"]


def test_supervisors_of_the_arm_stop_even_when_they_ignore_sigterm(tmp_path):
    """supervise outlives SIGTERM; the arm's end must still stop every supervisor on its registry, and no other."""
    ignore = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    mine = tmp_path / "a" / "leads.registry"
    other = tmp_path / "b" / "leads.registry"
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", ignore, "supervise", "--registry", str(r)],
            start_new_session=True,
        )
        for r in (mine, mine, other)
    ]
    try:
        time.sleep(0.5)
        stopped = eval_loop.stop_supervisors(mine, grace=0.5)
        assert sorted(stopped) == sorted(p.pid for p in procs[:2])
        assert all(p.wait(timeout=5) is not None for p in procs[:2])
        assert procs[2].poll() is None
    finally:
        for p in procs:
            p.kill()
            p.wait()


def test_a_lead_stuck_on_a_startup_dialog_is_reaped_and_started_again(tmp_path, monkeypatch):
    """A lead whose terminal waits on Claude Code's add-dir trust question never gets its brief; the harness
    reaps it and starts the arm's lead again, and a lead that failed for another reason is no startup dialog."""
    stuck = {
        "status": "failed",
        "last_task_error": {
            "message": "inner executor error: Claude Code is waiting for an answer in its terminal "
            "(Adding a new directory:), so the message was not delivered."
        },
    }
    infos = {"a" * 32: stuck, "b" * 32: {"status": "idle"}}

    class Og:
        def info(self, sid):
            return infos[sid]

    class Oa:
        Omnigent = Og

    starts, reaped = iter(["a" * 32, "b" * 32]), []
    monkeypatch.setattr(eval_loop, "omnigent", lambda: Oa)
    monkeypatch.setattr(eval_loop, "start_once", lambda cmd, arm, armdir: next(starts))
    monkeypatch.setattr(eval_loop, "pack_script", lambda ws, skill, script: Path("x.py"))
    monkeypatch.setattr(
        eval_loop,
        "sh",
        lambda cmd, **kw: reaped.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    (tmp_path / "ws").mkdir()
    arm = {
        "workspace": str(tmp_path / "ws"),
        "run_id": "r",
        "case": "c",
        "arm": "new",
        "seed": 1,
        "key": "k",
        "issue": 1,
        "mirror": "o/m",
        "issue_url": "u",
    }
    cfg = {"lead": {"agent": "claude"}}

    assert eval_loop.start_lead(cfg, arm, tmp_path) == "b" * 32
    assert [c[-2:] for c in reaped] == [["a" * 32, "--force"]]
    assert eval_loop.stuck_at_startup(Og(), "b" * 32) is None
    other = {"status": "failed", "last_task_error": {"message": "RuntimeError: boom"}}
    infos["c" * 32] = other
    assert eval_loop.stuck_at_startup(Og(), "c" * 32) is None


def test_a_set_aside_lead_is_archived_with_its_sub_agents_and_a_later_attempt_names_itself():
    class Og:
        def __init__(self):
            self.archived, self.kids = [], {"lead": ["v1"], "v1": ["w1"]}

        def children(self, sid):
            return self.kids.get(sid, [])

        def interrupt(self, sid):
            raise RuntimeError("idle: nothing to interrupt")

        def archive(self, sid):
            self.archived.append(sid)

    og = Og()
    assert eval_loop.retire(og, "lead") == ["w1", "v1", "lead"]
    arm = {"run_id": "full1", "case": "c", "arm": "old", "seed": 1}
    assert eval_loop.lead_title(arm) == "eval full1 c old s1"
    assert eval_loop.lead_title({**arm, "attempt": 4}) == "eval full1 c old s1 a4"


def test_a_lead_waiting_only_on_failed_sessions_is_stuck():
    dead, live = "d" * 32, "e" * 32

    class Og:
        def info(self, sid):
            return {"status": "failed" if sid == dead else "running"}

    turn = f"Worker started.\nWaits: session {dead}\nSTILL WORKING: waiting on worker {dead}"
    assert eval_loop.dead_waits(Og(), turn) == [dead]
    assert (
        eval_loop.dead_waits(
            Og(), turn.replace(f"Waits: session {dead}", f"Waits: session {dead}, session {live}")
        )
        == []
    )
    assert eval_loop.dead_waits(Og(), "STILL WORKING: waiting\nWaits: #2") == []
