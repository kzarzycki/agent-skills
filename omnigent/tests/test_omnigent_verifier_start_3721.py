"""#3721: a followed cloud lead's `READY FOR VERIFIER: PR #<n> head <sha>` makes the supervisor start the
verifier itself (once per head, on the setup's verifier host), and send the lead the report's text."""

import json
import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import ending, no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import omnigent_agent

SHA = "a" * 40
OTHER = "b" * 40
READY = f"READY FOR VERIFIER: PR #12 head {SHA}"
SETTING = ("host-1", "/srv/checkouts/r", "/srv/checkouts/r")


def route(text: str, **event: object) -> tuple[str, str, str]:
    plan, started = omnigent_agent.verifier_plan(text, "o/r", SETTING, {})
    return omnigent_agent.route(
        {
            "kind": "ended",
            "last": text,
            "verifier_start": plan,
            "verifier_started": started,
            **event,
        },
        lambda: ("none", "fake"),
    )


def test_a_ready_line_starts_a_verifier_not_a_hand_back() -> None:
    """Without the change the route is `act`: hands back to its manager."""
    assert route(READY)[:2] == ("rule", "verify")


def test_the_ready_line_is_read_from_the_turns_last_line_only() -> None:
    assert omnigent_agent.ready_of(f"done.\n{READY}\n") == (12, SHA)
    assert omnigent_agent.ready_of(f"{READY}\nand more") is None
    assert omnigent_agent.ready_of("STILL WORKING: waiting on CI") is None


def test_the_same_head_twice_starts_nothing() -> None:
    ledger = {"o/r#12": {SHA: {"lead": "a"}}}
    plan, started = omnigent_agent.verifier_plan(READY, "o/r", SETTING, ledger)
    assert plan and started
    event = {"kind": "ended", "last": READY, "verifier_start": plan, "verifier_started": started}
    assert omnigent_agent.route(event, lambda: ("none", "x"))[1] == "record"
    # a new head of the same PR is a new pass
    again = omnigent_agent.verifier_plan(READY.replace(SHA, OTHER), "o/r", SETTING, ledger)
    assert again[0] and not again[1]


def test_with_no_verifier_host_configured_the_route_is_todays_hand_back() -> None:
    plan, _ = omnigent_agent.verifier_plan(READY, "o/r", None, {})
    assert plan is None
    got = omnigent_agent.route({"kind": "ended", "last": READY}, lambda: ("none", "x"))
    assert got[:2] == ("rule", "act") and "hands back to its manager" in got[2]
    # a checkout that is no absolute path is no setting
    values = {"verifier_host": "h", "verifier_checkout": "relative/path"}
    assert omnigent_agent.verifier_values(values.get) is None


def test_the_host_and_checkout_come_from_the_values_file(tmp_path, monkeypatch) -> None:
    values = tmp_path / "v.yml"
    values.write_text("verifier_host: host-9  # the box\nverifier_checkout: '/srv/x'\nother: 1\n")
    monkeypatch.setenv(omnigent_agent.VALUES_ENV, str(values))
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) == (
        "host-9",
        "/srv/x",
        "/srv/x",
    )
    values.write_text(
        "verifier_host: h\nverifier_checkout: /srv/x\nverifier_local_checkout: /me/x\n"
    )
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) == ("h", "/srv/x", "/me/x")
    values.write_text("verifier_host: host-9\n")  # no checkout: no start
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) is None


def test_the_report_text_is_what_the_lead_is_sent() -> None:
    text = omnigent_agent.verdict_message({"pr": 12, "head": SHA}, "VERDICT: pass\nHead: " + SHA)
    assert "VERDICT: pass" in text and "PR #12" in text and "approvals.py verdict" in text


def supervise(tmp_path, monkeypatch, og, registry, starts, polls=2, values=True, fail=False):
    values_file = tmp_path / "values.yml"
    values_file.write_text(
        "verifier_host: host-1\nverifier_checkout: /srv/checkouts/r\n" if values else ""
    )
    monkeypatch.setenv(omnigent_agent.VALUES_ENV, str(values_file))

    def start(plan: dict, reg: Path) -> tuple[str, str]:
        if fail:
            raise omnigent_agent.Fail("start exit 1: no host")
        starts.append(plan)
        return "v1", "/srv/checkouts/r/tmp/loop/r.md"

    monkeypatch.setattr(omnigent_agent, "start_verifier", start)
    if not hasattr(og, "offset"):  # one clock skew per test, however many supervisor runs
        og.offset = base.skewed(monkeypatch)
    offset = og.offset
    base.supervised(
        og,
        registry,
        monkeypatch,
        polls,
        lambda p: offset.__setitem__(0, offset[0] + 301.0),
        notify="cos",
        console=True,
    )


def cloud_lead(tmp_path, *lines):
    registry = base.following(tmp_path)
    og = base.Lead(base.told("brief", 9000), *lines)
    og.snap = {
        "labels": {"omni.pr": "o/r#12", "omni.role": "lead"},
        "agent_name": "claude-cloud",
    }
    return registry, og


def test_the_supervisor_starts_one_verifier_per_head_across_a_restart(
    tmp_path, monkeypatch
) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert [(p["pr"], p["head"], p["host"], p["checkout"]) for p in starts] == [
        (12, SHA, "host-1", "/srv/checkouts/r")
    ]
    assert not [t for t in base.posted(og) if "hands back" in t]  # the manager is not told
    # a restarted supervisor reads the same head again, in a new turn: the ledger is in the state file
    og.histories["a"].append(ending(READY + "\n", 10))
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert len(starts) == 1
    og.histories["a"].append(ending(READY.replace(SHA, OTHER), 5))
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert [p["head"] for p in starts] == [SHA, OTHER]


def test_with_no_verifier_host_the_supervisor_hands_back_to_the_manager(
    tmp_path, monkeypatch
) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts, values=False)
    assert starts == []
    assert [t for t in base.posted(og) if "hands back to its manager" in t]


def test_a_failed_start_hands_back_to_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    supervise(tmp_path, monkeypatch, og, registry, [], fail=True)
    assert [t for t in base.posted(og) if "its verifier did not start" in t]


def test_the_ended_verifiers_report_text_reaches_the_lead(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts)
    # the verifier v1 ended DONE; its report is a file on its host
    report = "/srv/checkouts/r/tmp/loop/r.md"
    og.files[report] = f"Head: {SHA}\nVERDICT: pass\nfinding text"
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report " + report, 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    supervise(tmp_path, monkeypatch, og, registry, starts)
    got = [t for s, t in og.inbox if s == "a" and "finding text" in t]
    assert len(got) == 1 and "VERDICT: pass" in got[0]


def test_lead_text_and_the_cloud_brief_say_the_supervisor_starts_it() -> None:
    root = Path(__file__).resolve().parents[2]
    # lead.md's cloud rules live in cloud-lead.md since #3588 split them out
    lead = "".join(
        (root / "loop/skills/engineering-loop" / name).read_text()
        for name in ("lead.md", "cloud-lead.md")
    )
    brief = omnigent_agent.CLOUD_LEAD_VERIFIER
    assert "Your manager, the session that started you, runs your verifier" not in brief
    assert "the manager that started you runs it" not in lead
    assert "the manager that started it runs the verifier" not in lead
    assert "supervisor" in brief and "report text" in brief
    assert "the supervisor that follows you starts it" in " ".join(lead.split())


# ---- the real start_verifier, with only the subprocess boundary faked (the brief and start command lines) ----


def brief_text(
    head: str = SHA, pr: int = 12, number: int = 1, checkout: str = "/srv/checkouts/r"
) -> str:
    """The lines of ``loop.py brief <pr> --far <checkout>`` start_verifier reads, as loop.py prints them."""
    loop_dir = f"{checkout}/tmp/loop"
    lines = [
        f"Review PR #{pr} as the verifier, pass {number}, following {checkout}/verifier.md.",
        f"- Reviewed head: {head}",
        f"- Report: {loop_dir}/pr{pr}-v{number}.md",
    ]
    if number > 1:
        lines.append(
            f"- Previous report: {loop_dir}/pr{pr}-v{number - 1}.md, on {OTHER}: review the diff"
        )
    return "\n".join(lines) + "\n"


class Boundary:
    """A fake ``subprocess.run``: answers the brief and the start command lines, and keeps each call."""

    def __init__(
        self,
        brief: str = "",
        fail_start: bool = False,
        origin: str = "git@host:o/r.git",
        only: str = "",
    ) -> None:
        self.brief, self.fail_start, self.calls = brief or brief_text(), fail_start, []
        self.origin = origin  # the checkout's `origin` remote, "" for none
        self.only = (
            only  # the one folder here that is a clone: git -C anywhere else fails, "" for all
        )

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[0] == "git":  # the checkout's remote: which repository it is a clone of
            code = 0 if self.origin and (not self.only or cmd[2] == self.only) else 2
            return type(
                "Done", (), {"returncode": code, "stdout": self.origin + "\n", "stderr": ""}
            )()
        out = self.brief if "brief" in cmd else "v1\n"
        code = 1 if self.fail_start and "start" in cmd else 0
        return type("Done", (), {"returncode": code, "stdout": out, "stderr": ""})()

    def of(self, word: str) -> list:
        return [(c, kw) for c, kw in self.calls if word in c and c[0] != "git"]


PLAN = {"pr": 12, "head": SHA, "repo": "o/r", "host": "host-1", "checkout": "/srv/checkouts/r"}


def launch(tmp_path, boundary, plan=PLAN):
    registry = tmp_path / "registry"
    return omnigent_agent.start_verifier(plan, registry, run=boundary)


def test_the_launcher_passes_the_report_path_the_brief_names(tmp_path) -> None:
    boundary = Boundary()
    sid, report = launch(tmp_path, boundary)
    assert (sid, report) == ("v1", "/srv/checkouts/r/tmp/loop/pr12-v1.md")
    start, _ = boundary.of("start")[0]
    assert report in start  # the verifier writes where the supervisor reads
    assert "verify-pr12-" not in report


def test_a_delta_pass_uses_its_own_report_path(tmp_path) -> None:
    boundary = Boundary(brief_text(number=3))
    _, report = launch(tmp_path, boundary)
    assert report == "/srv/checkouts/r/tmp/loop/pr12-v3.md" and report in boundary.of("start")[0][0]


def test_the_brief_is_scoped_to_the_leads_repository(tmp_path) -> None:
    boundary = Boundary(brief_text(pr=7), origin="https://github.com/x/y.git")
    other = {**PLAN, "pr": 7, "repo": "x/y"}
    launch(tmp_path, boundary, other)
    assert boundary.of("brief")[0][1]["env"]["GH_REPO"] == "x/y"


def test_the_brief_runs_in_the_configured_checkout_of_the_leads_repository(tmp_path) -> None:
    """The brief reads local Git (policy, the PR ref, the diff): its cwd is the checkout, with GH_REPO kept."""
    boundary = Boundary()
    launch(tmp_path, boundary)
    _, kw = boundary.of("brief")[0]
    assert kw["cwd"] == "/srv/checkouts/r" and kw["env"]["GH_REPO"] == "o/r"
    # the repo of the READY is the checkout's: asked of its own origin remote
    assert boundary.calls[0][0][:3] == ["git", "-C", "/srv/checkouts/r"]


def test_a_ready_of_another_repo_than_the_checkouts_starts_nothing(tmp_path) -> None:
    boundary = Boundary(brief_text(pr=7))
    other = {**PLAN, "pr": 7, "repo": "x/y"}
    with pytest.raises(omnigent_agent.Fail, match="not a clone of x/y"):
        launch(tmp_path, boundary, other)
    assert boundary.of("brief") == [] and boundary.of("start") == []


def test_a_checkout_with_no_origin_starts_nothing(tmp_path) -> None:
    boundary = Boundary(origin="")
    with pytest.raises(omnigent_agent.Fail, match="no origin remote"):
        launch(tmp_path, boundary)
    assert boundary.of("brief") == []


def test_a_ready_of_another_repo_hands_back_to_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    boundary = Boundary(origin="https://github.com/x/y")
    real_start(monkeypatch, boundary)
    run_supervisor(tmp_path, monkeypatch, og, registry)
    assert [t for t in base.posted(og) if "its verifier did not start" in t and "not a clone" in t]
    assert boundary.of("brief") == [] and boundary.of("start") == []


def test_a_changed_head_starts_nothing(tmp_path) -> None:
    boundary = Boundary(brief_text(head=OTHER))
    with pytest.raises(omnigent_agent.HeadChanged, match="new READY"):
        launch(tmp_path, boundary)
    assert boundary.of("start") == []


def test_a_brief_with_no_report_path_starts_nothing(tmp_path) -> None:
    boundary = Boundary("Review PR #12\n- Reviewed head: " + SHA + "\n")
    with pytest.raises(omnigent_agent.Fail, match="report path"):
        launch(tmp_path, boundary)
    assert boundary.of("start") == []


REAL_START = omnigent_agent.start_verifier


def real_start(monkeypatch, boundary) -> None:
    real = REAL_START
    monkeypatch.setattr(
        omnigent_agent, "start_verifier", lambda plan, reg: real(plan, reg, run=boundary)
    )


def run_supervisor(tmp_path, monkeypatch, og, registry, polls=2, between=None) -> None:
    values = tmp_path / "values.yml"
    values.write_text("verifier_host: host-1\nverifier_checkout: /srv/checkouts/r\n")
    monkeypatch.setenv(omnigent_agent.VALUES_ENV, str(values))
    if not hasattr(og, "offset"):
        og.offset = base.skewed(monkeypatch)
    offset = og.offset

    def step(p: int) -> None:
        offset.__setitem__(0, offset[0] + 301.0)
        if between:
            between(p)

    base.supervised(og, registry, monkeypatch, polls, step, notify="cos", console=True)


def test_a_head_that_changed_hands_back_and_drops_the_reservation(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    boundary = Boundary(brief_text(head=OTHER))
    real_start(monkeypatch, boundary)
    run_supervisor(tmp_path, monkeypatch, og, registry)
    assert [t for t in base.posted(og) if "its verifier did not start" in t and "new READY" in t]
    assert boundary.of("start") == []
    state = json.loads(next(tmp_path.glob("*.state.json")).read_text())
    assert state["verifier_starts"].get("o/r#12", {}) == {}  # a new READY may start again


def test_an_unreadable_report_is_not_told_as_a_verdict(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    real_start(monkeypatch, Boundary())
    run_supervisor(tmp_path, monkeypatch, og, registry)
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report /x/pr12-v1.md", 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=2)  # one read: pending, nobody told
    assert not [t for s, t in og.inbox if s == "a" and "ended" in t]
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=omnigent_agent.REPORT_TRIES + 1)
    got = [t for s, t in og.inbox if s == "a" and "your verifier for PR #12" in t]
    assert len(got) == 1 and "no verdict text" in got[0] and "pr12-v1.md" in got[0]
    assert "DONE" not in got[0]  # the ending line is no verdict


def test_the_report_at_the_brief_path_reaches_the_lead(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    real_start(monkeypatch, Boundary())
    run_supervisor(tmp_path, monkeypatch, og, registry)
    path = "/srv/checkouts/r/tmp/loop/pr12-v1.md"
    og.files[path] = f"Head: {SHA}\nVERDICT: pass\nreal finding"
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report " + path, 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    run_supervisor(tmp_path, monkeypatch, og, registry)
    assert len([t for s, t in og.inbox if s == "a" and "real finding" in t]) == 1


# ---- a restart during launch ----


def pending_state(tmp_path, og, registry, monkeypatch, at=None) -> Path:
    """A state a crash left: the reservation saved (pending, no session) before the subprocess ended."""
    real_start(monkeypatch, Boundary())
    run_supervisor(tmp_path, monkeypatch, og, registry)
    path = next(tmp_path.glob("*.state.json"))
    state = json.loads(path.read_text())
    entry = state["verifier_starts"]["o/r#12"][SHA]
    entry.update(state="pending", verifier="", report="")
    if at is not None:
        entry["at"] = at
    path.write_text(json.dumps(state))
    return path


def rows_of(og, rows) -> None:
    og.call = lambda method, path, body=None: {"data": rows}


def test_a_restart_before_a_session_existed_retries_the_start(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    path = pending_state(tmp_path, og, registry, monkeypatch)
    rows_of(og, [])
    boundary = Boundary()
    real_start(monkeypatch, boundary)
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=2)
    assert len(boundary.of("start")) == 1
    entry = json.loads(path.read_text())["verifier_starts"]["o/r#12"][SHA]
    assert entry["state"] == "started" and entry["verifier"] == "v1"


def test_a_restart_after_registration_adopts_the_registered_session(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    path = pending_state(tmp_path, og, registry, monkeypatch)
    report = tmp_path / "pr12-v1.md"
    with registry.open("a") as f:
        f.write(f"v7={report}\t{tmp_path / 'v7.brief'}\tfollow\n")
    rows_of(
        og,
        [
            {
                "id": "v7",
                "title": f"verify-pr12-{SHA[:12]} verifier",
                "labels": {"omni.pr": "o/r#12", "omni.role": "verifier"},
            }
        ],
    )
    og.histories["v7"] = [base.told("brief", 900)]
    boundary = Boundary()
    real_start(monkeypatch, boundary)
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=2)
    assert boundary.of("start") == []  # no second verifier
    entry = json.loads(path.read_text())["verifier_starts"]["o/r#12"][SHA]
    assert (
        entry["state"] == "started" and entry["verifier"] == "v7" and entry["report"] == str(report)
    )


def test_an_old_pending_start_is_handed_back_not_suppressed(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    old = time.time() - omnigent_agent.PENDING_START_SECONDS - 600
    path = pending_state(tmp_path, og, registry, monkeypatch, at=old)
    rows_of(og, [])
    boundary = Boundary()
    real_start(monkeypatch, boundary)
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=2)
    assert boundary.of("start") == []
    assert [t for t in base.posted(og) if "restart left its start unsettled" in t]
    assert json.loads(path.read_text())["verifier_starts"].get("o/r#12", {}) == {}


# ---- a verifier's own DONE is consumed by its delivery to the lead (F4) ----


def manager_events(og) -> list[str]:
    """What the manager (the notify target) was told about the verifier."""
    return [t for t in base.posted(og) if "v1" in t and "turn ended" in t]


def ended_verifier(tmp_path, monkeypatch, report_text: str | None):
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    real_start(monkeypatch, Boundary())
    run_supervisor(tmp_path, monkeypatch, og, registry)
    path = "/srv/checkouts/r/tmp/loop/pr12-v1.md"
    if report_text is not None:
        og.files[path] = report_text
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report " + path, 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    return registry, og


def test_a_successful_verifier_done_reaches_the_lead_not_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = ended_verifier(tmp_path, monkeypatch, f"Head: {SHA}\nVERDICT: pass\nthe text")
    run_supervisor(tmp_path, monkeypatch, og, registry)
    assert len([t for s, t in og.inbox if s == "a" and "the text" in t]) == 1
    assert manager_events(og) == []
    assert not [t for t in base.posted(og) if "v1" in t and "DONE" in t]


def test_an_empty_report_still_reaches_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = ended_verifier(tmp_path, monkeypatch, None)
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=omnigent_agent.REPORT_TRIES + 1)
    assert [t for t in base.posted(og) if "v1" in t]  # unread: the manager hears of the end


def test_a_failed_delivery_still_reaches_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = ended_verifier(tmp_path, monkeypatch, f"Head: {SHA}\nVERDICT: pass\nthe text")
    real_send = og.send if hasattr(og, "send") else None
    assert real_send, "the fake has a send to break"

    def refuse(sid, *a, **k):
        if sid == "a":
            raise omnigent_agent.Fail("no route to the lead")
        return real_send(sid, *a, **k)

    og.send = refuse
    run_supervisor(tmp_path, monkeypatch, og, registry)
    assert [t for t in base.posted(og) if "not delivered" in t or "v1" in t]


# ---- the verifier host's clone and the supervisor's own clone are two paths (F1) ----

SEPARATE = {**PLAN, "local": "/home/me/r"}


def test_a_separate_local_checkout_is_the_probe_and_cwd_the_far_paths_stay_the_hosts(
    tmp_path,
) -> None:
    boundary = Boundary(brief_text(), only="/home/me/r")
    launch(tmp_path, boundary, SEPARATE)
    assert boundary.calls[0][0][:3] == ["git", "-C", "/home/me/r"]
    brief, kw = boundary.of("brief")[0]
    assert kw["cwd"] == "/home/me/r" and brief[brief.index("--far") + 1] == "/srv/checkouts/r"
    start, _ = boundary.of("start")[0]
    assert start[start.index("--workspace") + 1] == "/srv/checkouts/r"
    assert "/home/me/r" not in start


def test_a_clone_only_on_the_verifier_host_hands_back_instead_of_starting(tmp_path) -> None:
    boundary = Boundary(only="/somewhere/else")  # nothing at the supervisor's path
    with pytest.raises(omnigent_agent.Fail, match="local checkout /home/me/r"):
        launch(tmp_path, boundary, SEPARATE)
    assert boundary.of("brief") == [] and boundary.of("start") == []


def test_a_separate_local_clone_of_another_repo_starts_nothing(tmp_path) -> None:
    boundary = Boundary(origin="https://github.com/x/y.git", only="/home/me/r")
    with pytest.raises(omnigent_agent.Fail, match="not a clone of o/r"):
        launch(tmp_path, boundary, SEPARATE)
    assert boundary.of("brief") == []


def test_a_separate_local_clone_with_a_changed_head_starts_nothing(tmp_path) -> None:
    boundary = Boundary(brief_text(head=OTHER), only="/home/me/r")
    with pytest.raises(omnigent_agent.HeadChanged):
        launch(tmp_path, boundary, SEPARATE)
    assert boundary.of("start") == []


def test_the_local_checkout_defaults_to_the_verifier_checkout_and_is_validated() -> None:
    values = {"verifier_host": "h", "verifier_checkout": "/srv/x"}
    assert omnigent_agent.verifier_values(values.get) == ("h", "/srv/x", "/srv/x")
    assert omnigent_agent.verifier_values(
        {**values, "verifier_local_checkout": "/home/me/x"}.get
    ) == (
        "h",
        "/srv/x",
        "/home/me/x",
    )
    assert omnigent_agent.verifier_values({**values, "verifier_local_checkout": "rel"}.get) is None
    plan, _ = omnigent_agent.verifier_plan(READY, "o/r", ("h", "/srv/x", "/home/me/x"), {})
    assert plan and plan["checkout"] == "/srv/x" and plan["local"] == "/home/me/x"


# ---- a lead that is offline when its verifier's report is ready (F4) ----


def lead_verifier_ended(tmp_path, monkeypatch):
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    real_start(monkeypatch, Boundary())
    run_supervisor(tmp_path, monkeypatch, og, registry)
    path = "/srv/checkouts/r/tmp/loop/pr12-v1.md"
    og.files[path] = f"Head: {SHA}\nVERDICT: pass\nreal finding"
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report " + path, 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    return registry, og


def lead_offline(og, down: list) -> None:
    was = og.info
    og.info = lambda sid: (
        {**was(sid), "host_online": False, "host_resumable": False}
        if sid == "a" and down[0]
        else was(sid)
    )


def entry_of(tmp_path) -> dict:
    state = json.loads(next(tmp_path.glob("*.state.json")).read_text())
    return state["verifier_starts"]["o/r#12"][SHA]


def test_an_offline_lead_is_sent_the_report_at_a_later_poll(tmp_path, monkeypatch) -> None:
    registry, og = lead_verifier_ended(tmp_path, monkeypatch)
    down = [True]
    lead_offline(og, down)
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=1)
    assert not [t for s, t in og.inbox if s == "a" and "real finding" in t]
    entry = entry_of(tmp_path)
    assert not entry.get("told") and not entry.get("clean")  # pending, not consumed
    assert not [t for t in base.posted(og) if "v1" in t and "DONE" in t]  # no early manager DONE
    down[0] = False
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=1)
    assert len([t for s, t in og.inbox if s == "a" and "real finding" in t]) == 1
    entry = entry_of(tmp_path)
    assert entry["told"] and entry["clean"]


def test_a_lead_offline_throughout_is_escalated_to_the_manager_not_lost(
    tmp_path, monkeypatch
) -> None:
    registry, og = lead_verifier_ended(tmp_path, monkeypatch)
    lead_offline(og, [True])
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=omnigent_agent.OFFLINE_TRIES - 1)
    assert not [t for t in base.posted(og) if "could not be sent" in t]
    assert not entry_of(tmp_path).get("told")
    run_supervisor(tmp_path, monkeypatch, og, registry, polls=2)
    got = [t for t in base.posted(og) if "could not be sent" in t and "PR #12" in t]
    assert len(got) == 1 and "pr12-v1.md" in got[0]
    entry = entry_of(tmp_path)
    assert entry["told"] and entry["escalated"] and not entry.get("clean")
    assert not [s for s, t in og.inbox if s == "a" and "real finding" in t]
