"""omnigent_agent.py: the verifier's candidate harnesses, one switch on the start (#890, #4038)."""

from __future__ import annotations

import argparse
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)


def namespace(**given: str | bool | None) -> argparse.Namespace:
    args = argparse.Namespace(
        agent="codex",
        host=None,
        model=None,
        author_model=None,
        permission_mode=None,
        same_family=False,
    )
    for key, value in given.items():
        setattr(args, key, value)
    return args


def test_agy_runs_unattended_on_a_named_host() -> None:
    args = namespace(host="kris")
    omnigent_agent.apply_verifier_harness(args, "agy", explicit=True)
    assert (args.agent, args.permission_mode) == ("antigravity-native-ui", "bypassPermissions")
    with pytest.raises(omnigent_agent.Fail, match="pass --host"):
        omnigent_agent.apply_verifier_harness(namespace(), "agy", explicit=True)
    # picked from the candidates, it runs here where this host offers agy (checked by the selection)
    args = namespace()
    omnigent_agent.apply_verifier_harness(args, "agy")
    assert args.agent == "antigravity-native-ui"


def test_claude_is_same_family_on_any_model_the_author_s_included() -> None:
    for given in (
        {"model": "claude-opus-5-5", "author_model": "claude-opus-5-5"},
        {"model": "claude-opus-5-5"},
        {},
    ):
        args = namespace(**given)
        omnigent_agent.apply_verifier_harness(args, "claude")
        assert (args.agent, args.same_family) == ("claude", True), given
    # --author naming another family: a Claude verifier of a Codex PR is no same-family one
    args = namespace(author="codex")
    omnigent_agent.apply_verifier_harness(args, "claude")
    assert (args.agent, args.same_family) == ("claude", False)


def test_claude_start_on_the_author_s_own_model_starts_a_child(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    argv += [
        "--harness",
        "claude",
        "--model",
        "claude-opus-5-5",
        "--author-model",
        "claude-opus-5-5",
    ]
    assert omnigent_agent.main(argv) == 0
    assert list(og.sessions) == ["s0"]


def test_signature_names_agy() -> None:
    assert (
        omnigent_agent.signature("antigravity-native", "gemini-4-hydrogen-medium", None)
        == "agy/gemini-4-hydrogen-medium/med"
    )


def test_harness_agy_without_a_host_is_refused_by_the_start(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    brief = tmp_path / "b.md"
    brief.write_text("review\n- Budget: 40 tool calls\n")
    monkeypatch.setattr(omnigent_agent, "Omnigent", FakeOmnigent)
    monkeypatch.chdir(tmp_path)
    argv = [
        "run",
        "codex",
        "t",
        str(brief),
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main([*argv, "--harness", "agy"]) == 1
    assert "pass --host" in capsys.readouterr().err


def test_harness_agy_on_the_callers_own_host_starts_a_child(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    og.host = lambda n: {"host": og.host_id}[n]  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = ["start", "codex", "t", "b.md", str(tmp_path / "r.md")]
    argv += ["--role", role_file("verifier.md"), "--harness", "agy", "--host", "host"]
    argv += ["--model", "gemini-4-hydrogen-medium"]  # an id that carries agy's effort
    assert omnigent_agent.main(argv) == 0
    assert list(og.sessions) == ["s0"]


def test_agy_on_another_host_reads_its_brief_from_a_file_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    og.host = lambda n: {"kris": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "kris"}
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    written: dict[str, str] = {}
    og.filesystem = lambda sid, path, method, body=None: written.update({path: body["content"]})  # type: ignore[attr-defined]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review the head " * 400 + "\n- Budget: 40 tool calls\n")
    argv = ["start", "antigravity-native-ui", "t", "b.md", "/there/r.md", "--top-level"]
    argv += ["--host", "kris", "--workspace", "/there", "--permission-mode", "bypassPermissions"]
    assert omnigent_agent.main(argv) == 0
    sent = [omnigent_agent.text_of(i) for i in og.sessions["s0"] if i.get("role") == "user"]
    assert sent == ["Work on t: read /there/r.md.brief and do what it says."], sent
    assert "review the head" in written["/there/r.md.brief"]


def test_verifier_start_refuses_a_workspace_not_at_the_briefs_reviewed_head(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    shas = []
    for _ in range(2):
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
        shas.append(
            subprocess.run(
                [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
            ).stdout.strip()
        )
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)

    def start(line: str, name: str) -> int:
        (tmp_path / "b.md").write_text(f"Review it.\n{line}\n- Budget: 40 tool calls\n")
        argv = [
            "start",
            "codex",
            name,
            "b.md",
            str(tmp_path / f"{name}.md"),
            "--role",
            role_file("verifier.md"),
        ]
        return omnigent_agent.main(argv)

    assert start(f"- Reviewed head: {shas[0]}", "stale") == 1
    err = capsys.readouterr().err
    assert shas[0][:12] in err and shas[1][:12] in err and "checkout --detach" in err
    assert og.sessions == {}
    assert start(f"- Reviewed head: {shas[1]}", "same") == 0
    og.archived.extend(og.sessions)
    og.sessions.clear()
    assert start("no head line", "none") == 0
    # a --far brief makes its own worktree, so the launch workspace is at another commit by design
    og.sessions.clear()
    assert start(f"- Reviewed head: {shas[0]}\n- Worktree: first, in /x, run git", "far") == 0
    # a workspace that is no checkout is never a silent pass: one line says the check was skipped
    plain = tmp_path.parent / f"{tmp_path.name}-plain"  # outside the repo made above
    plain.mkdir()
    og.sessions.clear()
    capsys.readouterr()
    (tmp_path / "b.md").write_text(f"- Reviewed head: {shas[0]}\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "plain",
        "b.md",
        str(plain / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main([*argv, "--workspace", str(plain)]) == 0
    assert "HEAD not read" in capsys.readouterr().err


def test_a_start_with_a_pr_whose_head_moved_asks_for_a_new_brief(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
    old = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    # the PR got a push after the brief: the start's own checkout moves the workspace past it
    monkeypatch.setattr(
        omnigent_agent,
        "check_out_head",
        lambda ws, pr: subprocess.run(
            [*git, "commit", "-q", "--allow-empty", "-m", "d"], check=True
        ),
    )
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text(f"- Reviewed head: {old}\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main([*argv, "--pr", "7"]) == 1
    err = capsys.readouterr().err
    assert "`approvals.py brief 7`" in err and "checkout --detach" not in err
    assert og.sessions == {}


def test_verifier_start_on_a_remote_host_reads_no_head_and_starts(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The remote main checkout may be at any head: the verifier makes its own worktree (#4545)."""
    old, new = "a" * 40, "b" * 40
    og = FakeOmnigent()
    og.host = lambda n: {"kris": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "kris"}
    og.procs["far"] = {
        "/there/.git": "gitdir: /clone/.git/worktrees/w\n",
        "/clone/.git/worktrees/w/HEAD": "ref: refs/heads/x\n",
        "/clone/.git/worktrees/w/commondir": "../..\n",
        "/clone/.git/refs/heads/x": new + "\n",
    }
    og.others = [{"id": "x", "host_id": "far", "status": "idle"}]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)

    def start(head: str, name: str) -> int:
        (tmp_path / "b.md").write_text(f"- Reviewed head: {head}\n- Budget: 40 tool calls\n")
        argv = ["start", "codex", name, "b.md", "/there/r.md", "--role", role_file("verifier.md")]
        argv += ["--effort", "medium"]  # a far host's config is not readable from here (#2838)
        return omnigent_agent.main(
            [*argv, "--top-level", "--host", "kris", "--workspace", "/there"]
        )

    assert start(old, "stale") == 0  # another head than the checkout's: no refusal
    assert start(new, "same") == 0
    err = capsys.readouterr().err
    assert "HEAD not read" not in err and "not the brief's Reviewed head" not in err
    assert "Self-worktree (zero-SSH start)" in str(og.sessions)


def test_harness_flag_on_a_non_verifier_start_runs_that_agent_with_no_candidate_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = FakeOmnigent()
    agents: list[str] = []
    create = og.create
    og.create = lambda agent, *a, **k: (agents.append(agent), create(agent, *a, **k))[1]  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("do X\n- Budget: 40 tool calls\n")
    assert omnigent_agent.main(["start", "codex", "t", "b.md", "r.md", "--harness", "claude"]) == 0
    assert agents == ["claude"]
    assert "verifier harness" not in capsys.readouterr().err
    assert not (tmp_path / "r.md.harnesses").exists()


def test_harness_agy_on_a_far_host_starts_agy(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    og.host = lambda n: {"h": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "h"}
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    og.filesystem = lambda sid, path, method, body=None: None  # type: ignore[attr-defined]
    agents: list[str] = []
    create = og.create
    og.create = lambda agent, *a, **k: (agents.append(agent), create(agent, *a, **k))[1]  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        "/w/r.md",
        "--role",
        role_file("x/verifier.md"),
        "--top-level",
        "--host",
        "h",
        "--workspace",
        "/w",
        "--model",
        "gemini-4-hydrogen-medium",
        "--harness",
        "agy",
    ]
    assert omnigent_agent.main(argv) == 0
    assert agents == ["antigravity-native-ui"]


def test_a_start_here_sees_a_host_with_room() -> None:
    """This module imports none of test_omnigent_agent's fixtures: a gate's own load once made its starts wait 600 s
    on the real check and fail."""
    assert omnigent_agent.capacity() == (True, "")


def test_harness_agy_from_a_cloud_vm_is_refused_naming_the_coordinator(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main([*argv, "--harness", "agy", "--host", "host"]) == 1
    err = capsys.readouterr().err
    assert "have the coordinator start the verifier on a host" in err
    assert "agy_proxy_auth" in err and "--harness agy --host" in err
    assert og.sessions == {}
    with pytest.raises(omnigent_agent.Fail, match="agy_proxy_auth"):
        omnigent_agent.apply_verifier_harness(namespace(host="kris"), "agy", explicit=True)


def test_harness_agy_from_a_cloud_vm_with_the_login_names_the_cloud_pass(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#3041: where cloud_verifier.py's agy_route says same machine, the start names its agy pass."""
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    # the environment opts in to agy proxy auth (#4655)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/claude-cloud-environment.json").write_text('{"agy_proxy_auth": true}')
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    argv += ["--pr", "7", "--effort", "high", "--harness", "agy", "--host", "host"]
    assert omnigent_agent.main(argv) == 1  # no Omnigent session: the pass runs in this VM
    err = capsys.readouterr().err
    assert "cannot start from a cloud VM" not in err
    assert "cloud_verifier.py verify --pr 7 --brief b.md --harness agy --effort high" in err
    assert og.sessions == {}


def fake_gatekeeper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, said: str = ""
) -> Path:
    """An installed gatekeeper that logs its arguments and exits ``code``; the log is returned."""
    folder = tmp_path / "gk"
    folder.mkdir(exist_ok=True)
    calls = tmp_path / "gk-calls"
    monkeypatch.setattr(omnigent_agent, "installed", lambda skill: folder)
    real = subprocess.run

    def run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["uv", "run"]:
            calls.write_text(" ".join(cmd[cmd.index("record") :]))
            return subprocess.CompletedProcess(cmd, code, "", said)
        return real(cmd, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(omnigent_agent.subprocess, "run", run)
    return calls


def test_record_verdict_posts_the_report_through_record_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_gatekeeper(tmp_path, monkeypatch, 0)
    report = tmp_path / "r.md"
    report.write_text("Head: abc\nSATISFIED: yes\n")
    omnigent_agent.record_verdict(7, report)
    assert calls.read_text() == f"record verdict 7 {report}"
    assert "BLOCKED" not in report.read_text()


def test_record_verdict_that_fails_says_so_on_the_report_and_to_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gatekeeper(tmp_path, monkeypatch, 1, "refused: no Head: line")
    report = tmp_path / "r.md"
    report.write_text("SATISFIED: yes\n")
    with pytest.raises(omnigent_agent.Fail, match="^record verdict BLOCKED: exit 1: refused"):
        omnigent_agent.record_verdict(7, report)
    assert report.read_text().splitlines()[-1].startswith("record verdict BLOCKED:")


def test_agy_run_records_its_verdict_like_every_harness(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    og = FakeOmnigent(reply="done")
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    og.host = lambda n: {"host": og.host_id}[n]  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    for name in ("check_out_head", "refuse_stale_workspace"):
        monkeypatch.setattr(omnigent_agent, name, lambda *a, **k: None)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    done = "Head: abc\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\n"

    def wait(og_: object, sid: str, report: Path, *a: object, **k: object) -> str:
        report.write_text(done)
        return str(report)

    monkeypatch.setattr(omnigent_agent, "wait", wait)
    calls = fake_gatekeeper(tmp_path, monkeypatch, 0)
    argv = ["run", "codex", "t", "b.md", str(tmp_path / "r.md"), "--confirm-seconds", "0"]
    argv += ["--role", role_file("verifier.md"), "--pr", "7"]
    argv += ["--harness", "agy", "--host", "host"]
    argv += ["--model", "gemini-4-hydrogen-medium"]
    assert omnigent_agent.main(argv) == 0
    assert calls.read_text() == f"record verdict 7 {tmp_path / 'r.md'}"


def test_a_report_on_another_host_is_brought_home_before_it_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step `run` and `wait` share: a remote host's report is read through its file API, written here,
    and only then recorded, where recording it in place would find no file."""
    og = FakeOmnigent()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        omnigent_agent, "file_text", lambda og_, sid, path, far=False: "Head: abc\nSATISFIED: yes\n"
    )
    calls = fake_gatekeeper(tmp_path, monkeypatch, 0)
    omnigent_agent.record_collected(og, "s0", Path("/there/r.md"), 7, far=True)
    assert calls.read_text() == "record verdict 7 tmp/loop/r.md"
    assert (tmp_path / "tmp/loop/r.md").read_text().startswith("Head: abc")
    # on this host the report is recorded where it is
    (tmp_path / "x.md").write_text("Head: abc\n")
    omnigent_agent.record_collected(og, "s0", tmp_path / "x.md", 8, far=False)
    assert calls.read_text().startswith("record verdict 8 ")


@pytest.mark.parametrize(
    ("title", "report", "extra"),
    [
        ("t", "r.md", ["--same-family"]),
        ("Fallback verifier for PR 7", "r.md", []),
        ("t", "verifier-2.md", []),
    ],
    ids=["same-family", "title", "report"],
)
def test_fallback_verifier_start_without_the_verifier_role_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    title: str,
    report: str,
    extra: list[str],
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = ["start", "claude", title, "b.md", str(tmp_path / report), "--pr", "7", *extra]
    assert omnigent_agent.main(argv) == 1
    assert "without --role" in capsys.readouterr().err
    assert og.sessions == {}


def test_worker_start_with_a_pr_is_not_taken_for_a_verifier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = argparse.Namespace(
        pr=7, same_family=False, title="Fix the parser", report=tmp_path / "worker.md"
    )
    assert not omnigent_agent.verifier_without_role(args)


# --- the setup's default verifier: loop.yml's `agents.verifier:` block ---


def verifier_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    values: str | None,
    extra: list[str] | None = None,
    host: bool = True,
) -> list[tuple[str, str | None]]:
    """A verifier start with the given flags, no route or model unless `extra` names them; the (agent, model) each
    session create got."""
    og = FakeOmnigent()
    og.host = lambda n: {"h": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "h"}
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    og.filesystem = lambda sid, path, method, body=None: None  # type: ignore[attr-defined]
    models = og.models
    og.models = lambda agent, host_id=None: (  # type: ignore[method-assign]
        ["setup-model-medium", "flag-model-high"]
        if agent == "antigravity-native-ui"
        else models(agent, host_id)
    )
    created: list[tuple[str, str | None]] = []
    create = og.create
    og.create = lambda agent, title, model=None, *a, **k: (  # type: ignore[method-assign]
        created.append((agent, model)),
        create(agent, title, model, *a, **k),
    )[1]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.delenv("OMNIGENT_VERIFIER_ROUTE", raising=False)
    monkeypatch.chdir(tmp_path)
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text(values or "")
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    report = "/w/r.md" if host else str(tmp_path / "r.md")
    argv = ["start", "codex", "t", "b.md", report, "--role", role_file("x/verifier.md")]
    argv += ["--top-level", "--workspace", "/w", "--host", "h"] if host else []
    if host and "agy" not in (
        values or ""
    ):  # a far host's codex config is not readable from here (#2838)
        argv += ["--effort", "medium"]
    argv += extra or []
    assert omnigent_agent.main(argv) == 0
    return created


SETTING = (
    "agents:\n  verifier:\n    harness: agy\n    model: setup-model-medium\n"
    "    fallback: [{harness: codex}, {harness: claude}]\n"
)


def test_setting_harness_and_model_start_agy_on_that_model_without_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    created = verifier_start(tmp_path, monkeypatch, role_file, SETTING)
    assert created == [("antigravity-native-ui", "setup-model-medium")]
    assert (
        "verifier harness: agy (from setup)\nHarnesses: agy/setup-model-medium=selected; codex=available;"
        " claude=available" in capsys.readouterr().err
    )


def test_no_setting_keeps_the_codex_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    for values in (None, "cloud:\n  env: some-env\n"):
        created = verifier_start(tmp_path, monkeypatch, role_file, values)
        assert created == [("codex", None)]  # no setting: Codex's own config decides


def test_flags_override_the_setting_and_the_old_variable_names_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # a flag harness outranks the setting's
    created = verifier_start(
        tmp_path,
        monkeypatch,
        role_file,
        "agents:\n  verifier:\n    harness: agy\n",
        ["--harness", "claude"],
        host=False,
    )
    assert [a for a, _ in created] == ["claude"]
    # a flag model outranks the setting's
    created = verifier_start(
        tmp_path, monkeypatch, role_file, SETTING, ["--model", "flag-model-high"]
    )
    assert created == [("antigravity-native-ui", "flag-model-high")]
    # the old route variable is no longer read: the setting's one candidate, agy, can't run on this host and
    # nothing falls back to Codex
    monkeypatch.setenv("OMNIGENT_VERIFIER_ROUTE", "codex")
    (Path.home() / ".agents" / "loop.yml").write_text("agents:\n  verifier:\n    harness: agy\n")
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("x/verifier.md"),
    ]
    assert omnigent_agent.main(argv) == 1
    assert "agy (skipped: no agy on this host: needs --host)" in capsys.readouterr().err
    assert og.sessions == {}


def test_lead_md_names_no_verifier_model_and_points_to_loop_yml() -> None:
    skill = Path(__file__).parents[2] / "loop/skills/engineering-loop"
    assert "(references/placement.md), Verifier harnesses" in (skill / "lead.md").read_text()
    para = (skill / "references/placement.md").read_text().split("## Verifier harnesses", 1)[1]
    assert "gemini-" not in para and "agy models" in para
    assert "loop.yml's `agents.verifier.harness`" in para and "values file" not in para
