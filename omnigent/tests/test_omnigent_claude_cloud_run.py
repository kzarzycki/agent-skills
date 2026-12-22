"""`claude-cloud-run` runs one command in a Claude cloud session on the checkout's pushed HEAD and exits with
its code; a host child is told the heavy-run hook's prefix, a cloud one is not (#1233)."""

import subprocess
from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    CloudFake,
    FakeOmnigent,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

FAILED = omnigent_agent.CLOUD_RUN_FAILED
REAL_CAPACITY = omnigent_agent.capacity  # before conftest's fixture that always finds room


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(checkout: Path, name: str) -> str:
    (checkout / name).write_text(name)
    git("add", name, cwd=checkout)
    git("commit", "-qm", name, cwd=checkout)
    return git("rev-parse", "HEAD", cwd=checkout)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout of a bare remote, its branch ``main`` pushed, with no environment lookup."""
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    work = tmp_path / "work"
    git("clone", "-q", f"file://{remote}", str(work), cwd=tmp_path)
    git("config", "user.email", "t@example.com", cwd=work)
    git("config", "user.name", "t", cwd=work)
    git("checkout", "-qb", "main", cwd=work)
    commit(work, "a.txt")
    git("push", "-q", "-u", "origin", "main", cwd=work)
    monkeypatch.setattr(
        omnigent_agent, "resolve_environment", lambda env, repo: ("env_1", "the-env")
    )
    for name in ("CLAUDE_CODE_REMOTE", "LOOP_DENY_LIST"):
        monkeypatch.delenv(name, raising=False)
    (Path.home() / ".agents").mkdir(
        exist_ok=True
    )  # the setup's helper: a cheap model; its cloud environment
    (Path.home() / ".agents" / "loop.yml").write_text(
        "agents:\n  helper:\n    model: haiku\n    effort: low\ncloud:\n  env: the-env\n"
    )
    return work


class RunFake(CloudFake):
    """A cloud server whose project lists ``projected`` (session rows) and whose hosts are ``online``."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.projected: list[dict] = []
        self.online = {"h": "host"}
        self.ready: dict[
            str, dict
        ] = {}  # each host's configured_harnesses, as GET /v1/hosts lists them

    def home(self, name: str) -> dict:
        return {"id": "p1", "name": "proj"}

    def project(
        self, name: str
    ) -> dict:  # the repository's project, which the launch dirs file under
        return {"id": "p1", "name": "proj"}

    def host(self, name: str) -> str:
        return next(i for i, n in self.hosts().items() if name in (i, n))

    def call(self, method: str, path: str, body: object = None) -> dict:
        if (method, path) == ("GET", "/v1/sessions?kind=default&project=proj&limit=100"):
            return {"data": self.projected}
        if (method, path) == ("GET", "/v1/hosts"):
            return {
                "hosts": [
                    {
                        "host_id": i,
                        "name": n,
                        "status": "online",
                        "configured_harnesses": self.ready.get(i),
                    }
                    for i, n in self.online.items()
                ]
            }
        return super().call(method, path, body)


def cloud(monkeypatch: pytest.MonkeyPatch, reply: str) -> RunFake:
    og = RunFake(reply=reply)
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    return og


def bridge(og: RunFake, workspace: str = "/srv/repo-cloud", pinned: bool = True) -> None:
    """The project's cloud lead on host ``b`` (online), from ``workspace`` there."""
    og.online["b"] = "bridge"
    og.host_names["b"] = "bridge"
    og.projected.append(
        {
            "id": "lead",
            "agent_name": "claude-cloud",
            "host_id": "b",
            "workspace": workspace,
            "created_at": 5,
        }
    )
    og.others.append(
        {"id": "lead", "host_id": "b", "status": "idle"}
    )  # live: files read through it
    files = {f"{workspace}/.git/HEAD": "ref", "/proc/meminfo": "MemAvailable: 99999999 kB\n"}
    if pinned:
        files[f"{workspace}/.claude/settings.local.json"] = (
            '{"remote": {"defaultEnvironmentId": "env_1"}}'  # what the start's pin check reads (#838)
        )
    og.procs["b"] = files


def cloud_run(checkout: Path, *command: str) -> int:
    return omnigent_agent.main(
        ["claude-cloud-run", "--checkout", str(checkout), "--timeout", "30", "--", *command]
    )


@pytest.mark.parametrize("unpushed", [False, True])
def test_it_refuses_tracked_changes_and_an_unpushed_head_before_any_session_exists(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    unpushed: bool,
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    if unpushed:
        commit(checkout, "b.txt")
    else:
        (checkout / "a.txt").write_text("changed")
    assert cloud_run(checkout, "pytest") == FAILED
    err = capsys.readouterr().err
    assert "git push" in err
    assert ("is not on origin/main" if unpushed else "has tracked changes (a.txt)") in err
    assert "LOOP_HOST_RUN=<reason> pytest" in err  # the host fallback too (verifier m4)
    assert og.sessions == {}  # no session was made
    assert not (checkout.parent / "claude-cloud-run-remote-main").exists()


def test_it_runs_the_command_with_the_helper_model_auto_and_no_keep_and_exits_with_its_code(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 3\n5 passed, 3 failed\nFAILED tests/test_a.py::test_x")
    launched: list[list[str]] = []
    real = omnigent_agent.command
    monkeypatch.setattr(
        omnigent_agent, "command", lambda argv, ended: launched.append(argv) or real(argv, ended)
    )
    head = git("rev-parse", "HEAD", cwd=checkout)
    assert cloud_run(checkout, "uv run pytest -q") == 3
    run = launched[1]  # the first is claude-cloud-run's own
    assert run[:2] == ["run", "claude-cloud"]
    place = checkout.parent / "claude-cloud-run-remote-main"
    assert run[run.index("--workspace") + 1] == str(place)
    assert "--no-keep" in run
    assert run[run.index("--model") + 1] == "haiku" and run[run.index("--effort") + 1] == "low"
    assert run[run.index("--permission-mode") + 1] == "bypassPermissions"
    brief = omnigent_agent.text_of(og.sessions["s0"][1])
    assert f"git checkout --detach {head}" in brief and "```sh\nuv run pytest -q\n```" in brief
    assert "`EXIT: <n>`" in brief
    assert omnigent_agent.PACK_URL in brief and omnigent_agent.POLICY_CHECK not in brief  # #5085
    assert og.overrides["s0"] == "haiku" and og.archived == ["s0"]  # finished: --no-keep
    out = capsys.readouterr().out
    report = Path(run[4])
    assert report.read_text().startswith("EXIT: 3") and str(report) in out
    assert f"exited 3 on {head[:12]}" in out


def test_a_second_run_reuses_the_launch_dir_and_points_it_at_the_new_head(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0\n1 passed")
    made: list[Path] = []
    real = omnigent_agent.launch_dir
    monkeypatch.setattr(
        omnigent_agent,
        "launch_dir",
        lambda remote, branch, env, path, **kw: (
            made.append(path) or real(remote, branch, env, path, **kw)
        ),
    )
    assert cloud_run(checkout, "pytest") == 0
    place = checkout.parent / "claude-cloud-run-remote-main"
    head = commit(checkout, "b.txt")
    git("push", "-q", cwd=checkout)
    assert cloud_run(checkout, "pytest", "-q") == 0
    assert made == [place]  # made once, then reused
    assert git("rev-parse", "HEAD", cwd=place) == head
    assert not (place / "a.txt").exists()  # still no files checked out


def test_a_failed_launch_exits_with_its_own_code_and_prints_the_host_fallback(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    og.fail.add("send")
    assert cloud_run(checkout, "mise run check") == FAILED
    err = capsys.readouterr().err
    assert "the cloud session gave no result" in err
    assert "LOOP_HOST_RUN=<reason> mise run check" in err


def test_cloud_run_capacity_message_names_the_retry_and_no_host_fallback(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *a, **k: (False, "pressure"))
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    assert cloud_run(checkout, "mise run check") == FAILED
    err = capsys.readouterr().err
    assert "wait a few minutes and run the same claude-cloud-run again" in err
    assert "LOOP_HOST_RUN" not in err
    assert og.sessions == {}


def test_needs_mb_flag_reaches_the_cloud_run_start(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    monkeypatch.setattr(omnigent_agent, "capacity", REAL_CAPACITY)
    monkeypatch.setattr(omnigent_agent, "local_mac_sample", lambda: None)
    monkeypatch.setattr(omnigent_agent, "available_mb", lambda: 1000.0)
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    argv = [
        "claude-cloud-run",
        "--checkout",
        str(checkout),
        "--needs-mb",
        "1000001",
        "--",
        "pytest",
    ]
    assert omnigent_agent.main(argv) == FAILED
    assert "needs 1000001 MB, 1000 MB available" in capsys.readouterr().err
    assert og.sessions == {}


def test_needs_mb_flag_and_the_retry_line_hold_on_the_second_attempt(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    for check in ("delivered", "started_late"):  # the first brief misses
        monkeypatch.setattr(omnigent_agent, check, lambda *_a: False)
    needs: list[object] = []

    def room(*_a: object, needs_mb: float | None = None, **_k: object) -> tuple[bool, str]:
        needs.append(needs_mb)
        return len(needs) == 1, f"needs {needs_mb} MB, 100 MB available"

    monkeypatch.setattr(omnigent_agent, "host_capacity", room)
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    argv = ["claude-cloud-run", "--checkout", str(checkout), "--needs-mb", "700", "--", "pytest"]
    assert omnigent_agent.main(argv) == FAILED
    err = capsys.readouterr().err
    assert needs == [700, 700]
    assert "wait a few minutes and run the same claude-cloud-run again" in err
    assert "LOOP_HOST_RUN" not in err


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "512.5", "1" * 310])
@pytest.mark.parametrize("command", ["claude-cloud-run", "start", "run"])
def test_needs_mb_flag_takes_whole_megabytes_only(
    command: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    rest = ["--", "pytest"] if command == "claude-cloud-run" else ["claude", "t", "b", "r.md"]
    with pytest.raises(SystemExit) as stop:
        omnigent_agent.main([command, f"--needs-mb={value}", *rest])
    assert stop.value.code == 2
    assert "--needs-mb" in capsys.readouterr().err


def test_the_repos_loop_yml_names_another_helper_model(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    (checkout / ".agents").mkdir()
    (checkout / ".agents" / "loop.yml").write_text("agents:\n  helper:\n    model: sonnet\n")
    assert cloud_run(checkout, "pytest") == 0
    assert og.overrides["s0"] == "sonnet"


def test_a_report_without_an_exit_line_is_a_failed_route_not_a_pass(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: none, the clone had no such commit")
    assert cloud_run(checkout, "pytest") == FAILED
    assert "names no `EXIT: <n>` line" in capsys.readouterr().err


def test_a_host_child_is_told_the_prefix_and_a_cloud_child_or_a_lead_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)
    note = "`LOOP_HOST_RUN=placed `"
    og = FakeOmnigent()
    child = tmp_path / "child.md"
    omnigent_agent.start(og, "claude", "t", "do X", child, None, 0)
    assert note in omnigent_agent.brief_of(child).read_text()
    lead = tmp_path / "lead.md"
    omnigent_agent.start(og, "claude", "l", "do X", lead, None, 0, top_level=True)
    assert note not in omnigent_agent.brief_of(lead).read_text()
    og = CloudFake()
    sid, _ = omnigent_agent.start(og, "claude-cloud", "c", "do X", tmp_path / "c.md", None, 0)
    assert note not in omnigent_agent.text_of(og.sessions[sid][1])


@pytest.mark.parametrize("where", ["client", "launch"])
def test_any_failure_of_the_route_exits_with_its_own_code_and_the_fallback(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    """The verifier's m3: an exception that is no Fail (a missing Omnigent config, a write that
    fails) is still the route's failure, never read as the command's exit 1."""

    def broken(*_a: object, **_k: object) -> None:
        raise FileNotFoundError("~/.omnigent/config.yaml")

    if where == "client":
        monkeypatch.setattr(omnigent_agent, "Omnigent", broken)
    else:
        cloud(monkeypatch, "REPORT\nEXIT: 0")
        monkeypatch.setattr(omnigent_agent, "cloud_run_brief", broken)
    assert cloud_run(checkout, "pytest") == FAILED
    err = capsys.readouterr().err
    assert "FileNotFoundError" in err and "LOOP_HOST_RUN=<reason> pytest" in err


def launched_argv(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    launched: list[list[str]] = []
    real = omnigent_agent.command
    monkeypatch.setattr(
        omnigent_agent, "command", lambda argv, ended: launched.append(argv) or real(argv, ended)
    )
    return launched


def test_a_caller_on_a_host_without_the_cloud_harness_starts_on_the_bridge_host_from_its_launch_dir(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1664: the placement is read from the server, the project's cloud lead's host and workspace,
    and the session is parentless there (a child would take the caller's runner, which answers 412);
    its report still lands under the caller's checkout, where the exit is read."""
    og = cloud(monkeypatch, "REPORT\nEXIT: 4\n1 failed")
    bridge(og)
    og.ready["h"] = {
        omnigent_agent.CLOUD_HARNESS: "binary-missing"
    }  # listed, not ready: not offered
    launched = launched_argv(monkeypatch)
    assert cloud_run(checkout, "pytest") == 4
    run = launched[1]
    assert run[run.index("--host") + 1] == "b"
    assert run[run.index("--workspace") + 1] == "/srv/repo-cloud"
    assert "--top-level" not in run  # a runner, not a lead: the child preamble
    assert og.hosts_of["s0"] == "b" and og.workspaces[0] == "/srv/repo-cloud"
    assert og.top_level == [True]  # no parent session: placed on the host --host names
    brief = omnigent_agent.text_of(og.sessions["s0"][1])
    assert "opening with its ending line" not in brief  # no lead preamble
    report = Path(run[4])
    assert report.parent == checkout / "tmp" / "loop" and report.read_text().startswith("EXIT: 4")
    assert not (checkout.parent / "claude-cloud-run-remote-main").exists()  # no local launch dir
    assert "exited 4" in capsys.readouterr().out


@pytest.mark.parametrize("why", ["here", "harness", "unpinned", "offline", "none"])
def test_without_a_usable_bridge_elsewhere_it_starts_here_from_the_local_launch_dir(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    if why == "here":  # this host runs the project's cloud sessions itself
        og.projected.append(
            {
                "id": "x",
                "agent_name": "claude-cloud",
                "host_id": "h",
                "workspace": "/a",
                "created_at": 9,
            }
        )
        bridge(og)
    elif why == "harness":  # this host offers the harness, with no cloud session of the project yet
        bridge(og)
        og.ready["h"] = {omnigent_agent.CLOUD_HARNESS: True}
        og.ready["b"] = {omnigent_agent.CLOUD_HARNESS: True}
    elif why != "none":
        bridge(og, pinned=True)  # pinned, so only the online check turns the offline one away
        if why == "offline":
            del og.online["b"]
        else:
            og.procs["b"].pop("/srv/repo-cloud/.claude/settings.local.json", None)
    launched = launched_argv(monkeypatch)
    assert cloud_run(checkout, "pytest") == 0
    run = launched[1]
    assert "--host" not in run
    assert run[run.index("--workspace") + 1] == str(
        checkout.parent / "claude-cloud-run-remote-main"
    )
    assert og.top_level == [False]


def test_run_host_is_refused_for_a_host_agent_without_top_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = RunFake()
    og.host_names["b"] = "bridge"
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    brief = tmp_path / "b.md"
    brief.write_text("do X")
    code = omnigent_agent.main(
        [
            "run",
            "claude",
            "t",
            str(brief),
            str(tmp_path / "r.md"),
            "--host",
            "b",
            "--workspace",
            "/w",
        ]
    )
    assert (
        code != 0
        and "--host needs --top-level, or a cloud agent"
        in capsys.readouterr().err  # #838's wording
    )
    assert og.sessions == {}


def test_a_host_row_without_harnesses_is_read_from_the_callers_own_session_record(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hosts listing may name no harnesses: the record of the session this runs in names its host's."""
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    bridge(og)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "me")
    real = og.info
    monkeypatch.setattr(
        og,
        "info",
        lambda sid: (
            {"configured_harnesses": {omnigent_agent.CLOUD_HARNESS: True}}
            if sid == "me"
            else real(sid)
        ),
    )
    launched = launched_argv(monkeypatch)
    assert cloud_run(checkout, "pytest") == 0
    assert "--host" not in launched[1]


def test_the_env_flag_names_the_runs_environment_over_the_loop_configs(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4037: `--env` (or `--cloud-env`) beats the setup's `cloud.env` (`the-env` here) for the run's session."""
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    monkeypatch.setattr(
        omnigent_agent, "resolve_environment", lambda env, repo: (f"env_{env}", env)
    )
    launched = launched_argv(monkeypatch)
    assert cloud_run(checkout, "pytest") == 0
    assert launched[1][launched[1].index("--cloud-env") + 1] == "env_the-env"
    argv = [
        "claude-cloud-run",
        "--checkout",
        str(checkout),
        "--timeout",
        "30",
        "--env",
        "flagged",
        "--",
        "pytest",
    ]
    assert omnigent_agent.main(argv) == 0
    assert launched[-1][launched[-1].index("--cloud-env") + 1] == "env_flagged"


LOG_LINES = 'FAILED tests/test_a.py::test_x - assert 1 == 2\n  | a line with `ticks` and "quotes" {braces}\nE   AssertionError'


def test_the_log_tail_in_the_report_comes_back_verbatim_next_to_the_exit_code(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4337: the failing output reaches the caller as the session copied it, not as a summary of it."""
    og = cloud(monkeypatch, f"REPORT\nEXIT: 1\nLOG-TAIL-BEGIN\n{LOG_LINES}\nLOG-TAIL-END\nnote")
    assert cloud_run(checkout, "uv run pytest -q") == 1
    out = capsys.readouterr().out
    assert LOG_LINES in out
    assert out.index(LOG_LINES) < out.index("exited 1 on")  # the exit line follows the log
    brief = omnigent_agent.text_of(og.sessions["s0"][1])
    assert "LOG-TAIL-BEGIN" in brief and "LOG-TAIL-END" in brief
    assert f"last {omnigent_agent.CLOUD_RUN_TAIL} lines" in brief


def test_a_report_with_no_log_tail_says_so_and_keeps_the_commands_exit_code(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 2\n3 passed, 1 failed")
    assert cloud_run(checkout, "pytest") == 2
    captured = capsys.readouterr()
    assert "carries no LOG-TAIL block" in captured.err and "LOG-TAIL" not in captured.out


def test_the_last_log_tail_block_wins_when_a_report_holds_two(tmp_path: Path) -> None:
    report = tmp_path / "r.md"
    assert omnigent_agent.cloud_run_log(report) is None
    report.write_text(
        "EXIT: 1\nLOG-TAIL-BEGIN\nold\nLOG-TAIL-END\nLOG-TAIL-BEGIN\nnew\nLOG-TAIL-END\n"
    )
    assert omnigent_agent.cloud_run_log(report) == "new\n"


RECORD = "uv run gatekeeper.py affected-tests --record"


def run_at(checkout: Path, command: str, *model: str) -> int:
    """``claude-cloud-run`` of ``command`` on ``checkout``, with ``--model <model>`` when one is given."""
    flags = ["--model", model[0]] if model else []
    argv = ["claude-cloud-run", "--checkout", str(checkout), "--timeout", "30", *flags]
    return omnigent_agent.main([*argv, "--", command])


def with_worker(model: str = "big") -> None:
    """The setup's helper stays the small ``haiku``; its worker runs ``model``."""
    (Path.home() / ".agents" / "loop.yml").write_text(
        "agents:\n  helper:\n    model: haiku\n    effort: low\n"
        f"  worker:\n    model: {model}\n    effort: high\ncloud:\n  env: the-env\n"
    )


def test_record_model_a_recording_run_takes_the_workers_model_over_a_small_helper(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4482: a setup's helper may be its small model, which refuses a record (#4377), so the worker's runs it."""
    with_worker()
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, RECORD) == 0
    assert og.overrides["s0"] == "big"
    assert "ignored" not in capsys.readouterr().err


def test_record_model_a_run_that_records_nothing_still_takes_the_helper(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_worker()
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, "uv run pytest -q") == 0
    assert og.overrides["s0"] == "haiku"


def test_record_model_a_larger_model_than_the_helper_is_kept_for_a_recording_run(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4482: an explicit --model is never replaced by a smaller one on a recording run."""
    with_worker()
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, RECORD, "largest") == 0
    assert og.overrides["s0"] == "largest" and "ignored" not in capsys.readouterr().err


def test_record_model_the_helpers_own_model_named_by_model_gives_way_to_the_worker_with_one_warning(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4377: a caller that passes the helper's small model to a recording run gets the worker's, and a warning."""
    with_worker()
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, RECORD, "haiku") == 0
    assert og.overrides["s0"] == "big"
    warnings = [
        line for line in capsys.readouterr().err.splitlines() if "--model haiku ignored" in line
    ]
    assert len(warnings) == 1 and "big" in warnings[0]


def test_record_model_a_worker_on_another_harness_lends_its_claude_fallback(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (Path.home() / ".agents" / "loop.yml").write_text(
        "agents:\n  helper:\n    model: haiku\n  worker:\n    harness: codex\n    model: other\n"
        "    fallback:\n      - harness: claude-cloud\n        model: big\ncloud:\n  env: the-env\n"
    )
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, RECORD) == 0
    assert og.overrides["s0"] == "big"


def test_record_model_with_no_worker_model_a_recording_run_keeps_the_helper(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert run_at(checkout, RECORD) == 0
    assert og.overrides["s0"] == "haiku"


def test_record_model_a_run_that_records_nothing_keeps_the_callers_model(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert (
        omnigent_agent.main(
            [
                "claude-cloud-run",
                "--checkout",
                str(checkout),
                "--timeout",
                "30",
                "--model",
                "tiny",
                "--",
                "pytest",
            ]
        )
        == 0
    )
    assert og.overrides["s0"] == "tiny" and "ignored" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("command", "records"),
    [
        ("uv run gatekeeper.py affected-tests --record", True),
        ("uv run approvals.py local-ci --record", True),
        ("uv run gatekeeper.py record checks 5", True),
        ("uv run pytest -q", False),
        ("uv run approvals.py verdict 3 record.md", False),
        ("gatekeeper.py check build 1 && echo record", False),
    ],
)
def test_record_model_which_commands_write_a_gate_record(command: str, records: bool) -> None:
    assert omnigent_agent.cloud_run_records(command) is records


def test_no_exit_shows_report_a_refusal_with_no_exit_line_is_printed_under_the_failure(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4377: the refusal reaches the caller, so it does not read "result unknown" as a flaky route and retry."""
    refusal = (
        "I won't run this: it writes a gate record to the forge, which needs your confirmation."
    )
    cloud(monkeypatch, f"REPORT\n{refusal}")
    assert cloud_run(checkout, "uv run gatekeeper.py affected-tests --record") == FAILED
    err = capsys.readouterr().err
    assert "names no `EXIT: <n>` line" in err and refusal in err
    assert err.index("names no `EXIT: <n>` line") < err.index(refusal)


def test_no_exit_shows_report_only_its_last_lines_and_says_when_there_is_none(
    tmp_path: Path,
) -> None:
    report = tmp_path / "r.md"
    assert omnigent_agent.cloud_run_report_tail(report) == "(no report was written)"
    report.write_text("\n".join(f"line {i}" for i in range(50)) + "\n")
    tail = omnigent_agent.cloud_run_report_tail(report).splitlines()
    assert len(tail) == omnigent_agent.CLOUD_RUN_REPORT_TAIL and tail[-1] == "line 49"
