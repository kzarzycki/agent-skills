"""#4038 acceptance: a verifier start takes its candidates from the loop config's `agents.verifier` (`harness`, then
each `fallback` entry, each a concrete harness with its own model and effort), skips one recorded unavailable (a usage
limit, a login refusal, agy's quota bucket for its model) or that can't run here, each with its reason, and records
every candidate's state beside the report (`<report>.harnesses`, `Harnesses: ...`) for the gate's
`verifier.same_family: when_unavailable`. A model only ever runs on the harness its entry names. There are no verifier
routes: no `--verifier-route`, no `$OMNIGENT_VERIFIER_ROUTE`, no host config `verifier_routes`."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from approvals_harness import HEAD, add, approvals, approved, loop_md, pull, verdict_on
from test_omnigent_agent import FakeOmnigent, omnigent_agent

CODEX_M, AGY_M, CLAUDE_M = "gpt-6.1-terra", "gemini-4-hydrogen-medium", "claude-sonnet-5-5"
CONFIG = (
    "agents:\n  verifier:\n"
    f"    harness: codex\n    model: {CODEX_M}\n    effort: high\n"
    f"    fallback:\n      - {{harness: agy, model: {AGY_M}}}\n      - {{harness: claude, model: {CLAUDE_M}}}\n"
)
T0 = 1_800_000_000.0


def loop_yml(text: str) -> None:
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text(text)


@pytest.fixture
def og(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOmnigent:
    """This host, offering codex, agy and claude; each create recorded as (agent, model, effort)."""
    fake = FakeOmnigent()
    fake.harnesses = {
        "codex": "codex-native",
        "claude": "claude-native",
        "antigravity-native-ui": "antigravity-native",
    }
    fake.levels = {CODEX_M: ["low", "medium", "high"]}
    fake.made = []  # type: ignore[attr-defined]
    create = fake.create

    def track(agent: str, title: str, model: str | None = None, *a: object, **k: object) -> str:
        sid = create(agent, title, model, *a, **k)
        fake.made.append((agent, model, fake.efforts.get(sid)))  # type: ignore[attr-defined]
        return sid

    fake.create = track  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: fake)
    monkeypatch.delenv("COS_VALUES", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    loop_yml(CONFIG)
    return fake


def start(
    og: FakeOmnigent, role_file: Callable[[str], str], name: str, *extra: str, agent: str = "codex"
) -> int:
    """A verifier start reporting to `<name>.md`; an earlier start's session is gone, so the workspace is free."""
    og.sessions.clear()
    report = Path.cwd() / f"{name}.md"
    return omnigent_agent.main(
        ["start", agent, name, "b.md", str(report), "--role", role_file("verifier.md"), *extra]
    )


def record(name: str) -> str:
    return (Path.cwd() / f"{name}.md.harnesses").read_text().strip()


def made(og: FakeOmnigent) -> list[tuple[str, str | None, str | None]]:
    return og.made  # type: ignore[attr-defined]


# --- the Before-merge check: codex first, then agy on its model, then claude on its model ---


def test_codex_first_on_its_own_model_and_effort(og, role_file) -> None:
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("codex", CODEX_M, "high")]
    assert record("v1") == (
        f"Harnesses: codex/{CODEX_M}=selected; agy/{AGY_M}=available; claude/{CLAUDE_M}=available"
    )


def test_codex_unavailable_skips_to_agy_on_its_own_model(og, role_file, monkeypatch) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("antigravity-native-ui", AGY_M, None)]
    assert og.modes["s0"] == "bypassPermissions"
    line = record("v1")
    assert line.startswith(f"Harnesses: codex/{CODEX_M}=unavailable (usage limit, resets ")
    assert f"agy/{AGY_M}=selected; claude/{CLAUDE_M}=available" in line


def test_codex_and_agy_unavailable_skip_to_claude_on_its_own_model(
    og, role_file, monkeypatch
) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "login", now=T0)
    omnigent_agent.record_agy_quota(T0 + 7200)  # the Gemini bucket, the one a gemini-* model spends
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    line = record("v1")
    assert f"codex/{CODEX_M}=unavailable (login, until " in line
    assert f"agy/{AGY_M}=unavailable (usage limit, resets " in line
    assert line.endswith(f"claude/{CLAUDE_M}=selected")


def test_no_codex_model_or_effort_ever_reaches_agy_or_claude(og, role_file, monkeypatch) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v1") == 0
    omnigent_agent.record_harness_unavailable("agy", "login", now=T0)
    assert start(og, role_file, "v2") == 0
    assert [m for _, m, _ in made(og)] == [AGY_M, CLAUDE_M]
    assert all(e != "high" for _, _, e in made(og))
    # a fallback entry that names no model runs its harness's own default, never the codex entry's
    loop_yml(
        f"agents:\n  verifier:\n    harness: codex\n    model: {CODEX_M}\n    effort: high\n"
        "    fallback: [{harness: claude}]\n"
    )
    assert start(og, role_file, "v3") == 0
    assert made(og)[-1] == ("claude", None, None)
    assert (
        record("v3")
        == f"Harnesses: codex/{CODEX_M}=unavailable (usage limit, resets 2027-01-15 09:00Z); claude=selected"
    )


def test_a_harness_that_cant_run_here_is_skipped_with_its_reason_and_stays_available(
    og, role_file, monkeypatch
) -> None:
    """agy needs an agy agent here (or --host): skipped with the reason, recorded `available` since another host
    could run it, so the gate's `when_unavailable` is never weakened by where a start ran."""
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    og.harnesses.pop("antigravity-native-ui")
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    assert f"agy/{AGY_M}=available (skipped: no agy on this host: needs --host)" in record("v1")


def test_every_candidate_unavailable_fails_naming_each_reason(
    og, role_file, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    for harness in ("codex", "agy", "claude"):
        omnigent_agent.record_harness_unavailable(harness, "usage limit", reset=T0 + 600, now=T0)
    assert start(og, role_file, "v1") == 1
    err = capsys.readouterr().err
    assert "no verifier harness is available" in err
    assert f"codex/{CODEX_M} (usage limit" in err and f"agy/{AGY_M} (usage limit" in err
    assert not og.sessions


# --- recorded unavailability: a refused start, a failed session, the reset ---


def test_a_usage_limit_at_start_is_recorded_and_skipped_until_its_reset(
    og, role_file, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    create = og.create

    def refuse_codex(agent: str, *a: object, **k: object) -> str:
        if agent == "codex":
            raise omnigent_agent.Fail("You've hit your usage limit · resets in 2h")
        return create(agent, *a, **k)

    og.create = refuse_codex  # type: ignore[method-assign]
    assert start(og, role_file, "v1") == 1
    assert "recorded verifier harness codex unavailable" in capsys.readouterr().err
    state = json.loads(omnigent_agent.harness_availability_path().read_text())
    assert (
        state["codex"]["reason"] == "usage limit" and abs(state["codex"]["until"] - (T0 + 7200)) < 2
    )
    og.create = create  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0 + 3600)
    assert start(og, role_file, "v2") == 0
    assert made(og)[-1][0] == "antigravity-native-ui"
    # past the reset Codex is used again, and its success clears its record
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0 + 7210)
    assert start(og, role_file, "v3") == 0
    assert made(og)[-1] == ("codex", CODEX_M, "high")
    assert "codex" not in json.loads(omnigent_agent.harness_availability_path().read_text())


def test_a_login_refusal_is_recorded_as_login() -> None:
    assert omnigent_agent.classify_harness_failure("codex not logged in: please log in", T0) == (
        "login",
        None,
    )
    got = omnigent_agent.classify_harness_failure(
        "You've hit your weekly limit · resets Jan 16, 6am (UTC)", T0
    )
    assert got is not None and got[0] == "usage limit" and got[1] is not None and got[1] > T0
    got = omnigent_agent.classify_harness_failure(
        "rate_limit exceeded, resets at 2027-01-16T06:00:00Z", T0
    )
    assert got is not None and got[0] == "usage limit" and got[1] is not None


@pytest.mark.parametrize(
    ("text", "iso"),
    [
        ("try again at Dec 19th, 2026 2:26 PM.", "2026-12-19T14:26"),
        ("try again at Dec 1st, 2026 9:05 AM", "2026-12-01T09:05"),
        ("try again at Dec 2nd, 2026 12:00 AM", "2026-12-02T00:00"),
        ("try again at Dec 3rd, 2026 12:30 PM", "2026-12-03T12:30"),
        ("try again at Dec 4th, 2026 11:59 PM", "2026-12-04T23:59"),
        ("try again at Dec 19, 2026 2:26 PM", "2026-12-19T14:26"),
        ("try again at Jan 5th, 3:00 AM", "2027-01-05T03:00"),  # no year: the next one after now
    ],
)
def test_codex_try_again_at_is_a_reset_in_the_host_zone(
    text: str, iso: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    now = datetime.fromisoformat("2026-11-20T12:00").timestamp()  # Warsaw
    msg = f"You've hit your usage limit. Visit https://chatgpt.com/settings/usage or {text}"
    want = datetime.fromisoformat(iso).timestamp()
    assert omnigent_agent.harness_reset_time(msg, now) == want
    assert omnigent_agent.classify_harness_failure(msg, now) == ("usage limit", want)
    monkeypatch.undo()
    time.tzset()


def test_codex_try_again_at_follows_a_dst_change_before_the_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    now = datetime.fromisoformat("2026-03-28T12:00").timestamp()  # CET
    got = omnigent_agent.harness_reset_time("try again at Apr 2nd, 2026 2:26 PM.", now)
    assert got == datetime.fromisoformat("2026-04-02T12:26:00+00:00").timestamp()  # CEST
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("hour", ["0:26 PM", "13:26 PM"])
def test_codex_try_again_at_with_an_hour_off_the_12_hour_clock_names_no_reset(hour: str) -> None:
    assert omnigent_agent.harness_reset_time(f"try again at Dec 19th, 2026 {hour}", T0) is None


def test_codex_try_again_at_in_the_past_names_no_reset() -> None:
    assert omnigent_agent.harness_reset_time("try again at Dec 19th, 2020 2:26 PM", T0) is None


def test_a_session_failing_on_its_limit_records_its_harness(tmp_path: Path, monkeypatch) -> None:
    og = FakeOmnigent()
    sid = og.create("codex", "v")
    og.info = lambda s: {  # type: ignore[method-assign]
        "id": s,
        "status": "failed",
        "harness": "codex-native",
        "last_task_error": {"message": "You've hit your weekly limit · resets in 3h"},
    }
    monkeypatch.setattr(omnigent_agent.time, "sleep", lambda _: None)
    before = time.time()
    with pytest.raises(omnigent_agent.Fail, match="weekly limit"):
        omnigent_agent.wait(og, sid, tmp_path / "r.md", timeout=5, verdict=True)
    entry = omnigent_agent.harness_unavailable("codex", None, before)
    assert entry is not None and entry["reason"] == "usage limit"


def test_agys_quota_buckets_are_read_by_its_candidates_model(og, role_file, monkeypatch) -> None:
    """agy's `gemini` and `partner` buckets stay: a partner-bucket banner holds an agy candidate on a partner model
    only, never one on a gemini-* model."""
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    omnigent_agent.record_agy_quota(T0 + 7200, group="partner")
    assert omnigent_agent.harness_unavailable("agy", AGY_M, T0) is None
    assert omnigent_agent.harness_unavailable("agy", CLAUDE_M, T0) is not None
    assert omnigent_agent.agy_model_group(AGY_M) == "gemini"
    assert omnigent_agent.agy_model_group(None) == "gemini"
    assert omnigent_agent.agy_model_group(CLAUDE_M) == "partner"
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("antigravity-native-ui", AGY_M, None)]


# --- an explicit harness, the author's family, the old route switches ---


def test_harness_flag_runs_that_candidate_on_its_own_entry_and_records_the_others(
    og, role_file
) -> None:
    assert start(og, role_file, "v1", "--harness", "claude") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    assert record("v1") == (
        f"Harnesses: codex/{CODEX_M}=available; agy/{AGY_M}=available; claude/{CLAUDE_M}=selected"
    )


def test_harness_flag_on_an_unavailable_harness_is_refused(
    og, role_file, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("claude", "login", now=T0)
    assert start(og, role_file, "v1", "--harness", "claude") == 1
    assert "verifier harness 'claude' is unavailable (login" in capsys.readouterr().err
    assert not og.sessions


def test_a_positional_non_codex_agent_is_an_explicit_request(og, role_file) -> None:
    assert start(og, role_file, "v1", agent="claude") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    assert f"claude/{CLAUDE_M}=selected" in record("v1")


def test_the_authors_own_family_is_tried_last(og, role_file) -> None:
    assert start(og, role_file, "v1", "--author", "codex") == 0
    assert made(og) == [("antigravity-native-ui", AGY_M, None)]
    assert record("v1").startswith(f"Harnesses: codex/{CODEX_M}=available; agy/{AGY_M}=selected")


def test_no_config_defaults_to_codex_then_agy_then_claude_on_their_own_models(
    og, role_file, monkeypatch
) -> None:
    loop_yml("")
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("codex", None, None)]
    assert record("v1") == "Harnesses: codex=selected; agy=available; claude=available"


def test_the_old_route_switches_are_gone(og, role_file, monkeypatch, capsys) -> None:
    with pytest.raises(SystemExit):
        start(og, role_file, "v1", "--verifier-route", "claude")
    assert "unrecognized arguments: --verifier-route" in capsys.readouterr().err
    monkeypatch.setenv("OMNIGENT_VERIFIER_ROUTE", "claude")
    xdg = Path.home() / ".config" / "engineering-loop"
    xdg.mkdir(parents=True, exist_ok=True)
    (xdg / "host").write_text("verifier_routes = claude\nverifier_routes_off = codex\n")
    assert start(og, role_file, "v2") == 0
    assert made(og) == [
        ("codex", CODEX_M, "high")
    ]  # neither the variable nor the host config picks a route
    for gone in (
        "VERIFIER_ROUTES",
        "select_verifier_route",
        "route_for_family",
        "apply_route",
        "GEMINI_AGENT",
    ):
        assert not hasattr(omnigent_agent, gone), gone
    assert "OMNIGENT_VERIFIER_ROUTE" not in omnigent_agent.SERVICE_VARIABLES


# --- the record reaches the gate ---


def test_the_record_round_trips_through_the_gate(og, role_file, monkeypatch) -> None:
    """The launcher's record lands a same-family verdict under when_unavailable only when every other-family
    candidate could not run, and holds it when agy on a gemini-* model was available."""
    judged = add(
        add(loop_md("spec:\n  auto: true\n"), "risk", "verifier: true\n"),
        "verifier",
        "same_family: when_unavailable\n",
    )
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    pr_body = "## Evidence\n\nlog\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"

    def gate(name: str) -> str | None:
        report = Path.cwd() / f"{name}.md"
        report.write_text(
            f"Verifier: cc/sonnet-5.5/?, same-family, pass 1\n\n## Criteria\n\n- Works.\n\n"
            f"Head: {HEAD}\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: high — policy\n"
        )
        heading, head, _, closing, _ = approvals.parse_report(report)
        review = verdict_on(head, "0 blocker, 0 major, 0 minor", heading=heading) | {
            "body": f"{heading} on {head[:7]}.\n\n" + "\n".join(closing) + "\n"
        }
        monkeypatch.setattr(approvals, "viewer", lambda: review["author"]["login"])
        pr = pull(reviews=(review,), labels=("approved:merge",), body=pr_body)
        return approvals.same_family(
            pr, [approved(1, "kind:bug", "area:web")], judged, approvals.passes(pr)
        )

    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    omnigent_agent.record_agy_quota(T0 + 3600)
    assert start(og, role_file, "v1") == 0
    assert made(og)[-1][0] == "claude"
    assert gate("v1") is None
    # agy on a gemini-* model available: a claude verifier asked for by --harness is held, naming agy
    omnigent_agent.clear_agy_quota()
    assert start(og, role_file, "v2", "--harness", "claude") == 0
    refusal = gate("v2")
    assert refusal is not None and f"agy/{AGY_M}" in refusal


def test_a_far_sessions_record_is_brought_home_with_its_report(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    og = FakeOmnigent()
    og.host = lambda n: {"worker-1": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "worker-1"}
    sid = og.create("claude", "v", host_id="far", workspace="/there")
    info = og.info
    og.info = lambda s: {**info(s), "host_id": "far", "status": "idle"}  # type: ignore[method-assign]
    far_report = Path("/there/v1.md")
    text = (
        f"Verifier: claude, same-family, pass 1\n\n## Criteria\n\n- ok\n\n"
        f"Head: {HEAD}\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: low — ok\n"
    )
    og.procs["far"] = {str(far_report): text}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "wait", lambda *a, **k: str(far_report))
    monkeypatch.setattr(omnigent_agent, "file_text", lambda og_, s, p, far=False: text)
    monkeypatch.chdir(tmp_path)
    stale = tmp_path / "tmp" / "loop" / "v1.md.harnesses"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("Harnesses: codex=available; claude=selected\n")
    cached = omnigent_agent.session_harnesses_path(sid)
    cached.parent.mkdir(parents=True, exist_ok=True)
    fresh = "Harnesses: codex=unavailable (usage limit); claude=selected\n"
    cached.write_text(fresh)
    assert omnigent_agent.main(["wait", sid, str(far_report), "--verdict"]) == 0
    home = Path(capsys.readouterr().out.strip().splitlines()[-1])
    assert omnigent_agent.harnesses_of(home).read_text() == fresh
    assert fresh.strip() in approvals.parse_report(home)[3]


def test_the_last_candidate_of_the_authors_own_family_starts_marked_same_family(
    og, role_file
) -> None:
    """Codex verifying a Codex-written PR needs --same-family; a start that picks it from the candidates marks it so."""
    loop_yml(f"agents:\n  verifier:\n    harness: codex\n    model: {CODEX_M}\n    effort: high\n")
    assert start(og, role_file, "v1", "--author", "codex") == 0
    assert made(og) == [("codex", CODEX_M, "high")]


def test_the_record_names_each_candidate_once_as_selected_where_either_is() -> None:
    agy = {"harness": "agy", "model": None, "effort": None, "source": "setup"}
    pinned = {"harness": "agy", "model": AGY_M, "effort": None, "source": "setup fallback"}
    states = [
        (pinned, "unavailable", "login"),
        (agy, "selected", ""),
        (pinned, "unavailable", "login"),
    ]
    assert omnigent_agent.harness_record(states, AGY_M) == f"Harnesses: agy/{AGY_M}=selected"
    states = [(agy, "selected", ""), ({**agy, "harness": "codex"}, "available", "")]
    assert omnigent_agent.harness_record(states) == "Harnesses: agy=selected; codex=available"


def test_a_model_set_with_no_harness_runs_on_the_first_default_candidate_only(
    og, role_file, monkeypatch
) -> None:
    """With no `agents.verifier.harness`, a model the config sets names no harness: Codex, the first default, takes it,
    and agy and claude after it run their harnesses' own, so it never reaches another harness."""
    loop_yml(f"agents:\n  verifier:\n    model: {CODEX_M}\n")
    assert start(og, role_file, "v1") == 0
    assert made(og)[-1][:2] == ("codex", CODEX_M)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v2") == 0
    assert made(og)[-1][0] == "antigravity-native-ui" and made(og)[-1][1] != CODEX_M
    assert record("v2").startswith(f"Harnesses: codex/{CODEX_M}=unavailable (usage limit")


# --- agy's quota bucket is read for the model that runs (#4058 F1) ---


PARTNER_M = "claude-sonnet-5-5-medium"  # a partner model agy serves, its effort in its id


def on_this_host(og: FakeOmnigent) -> None:
    og.host = lambda n: {"host": og.host_id}[n]  # type: ignore[method-assign]
    og.listed = [*og.listed, PARTNER_M]


def test_a_partner_model_fallback_runs_while_only_the_gemini_bucket_is_out(
    og, role_file, monkeypatch
) -> None:
    on_this_host(og)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    loop_yml(
        f"agents:\n  verifier:\n    harness: codex\n    model: {CODEX_M}\n    effort: high\n"
        f"    fallback: [{{harness: agy, model: {PARTNER_M}}}]\n"
    )
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    omnigent_agent.record_agy_quota(T0 + 7200)  # the gemini bucket only
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("antigravity-native-ui", PARTNER_M, None)]
    assert f"agy/{PARTNER_M}=selected" in record("v1")


def test_harness_agy_with_a_partner_model_flag_runs_while_only_the_gemini_bucket_is_out(
    og, role_file, monkeypatch
) -> None:
    on_this_host(og)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_agy_quota(
        T0 + 7200
    )  # the gemini bucket; CONFIG's agy entry is a gemini-* model
    argv = ["--harness", "agy", "--model", PARTNER_M, "--host", "host"]
    assert start(og, role_file, "v1", *argv) == 0
    assert made(og) == [("antigravity-native-ui", PARTNER_M, None)]
    assert f"agy/{PARTNER_M}=selected" in record("v1")


def test_harness_agy_with_a_gemini_model_flag_runs_while_only_the_partner_bucket_is_out(
    og, role_file, monkeypatch, capsys
) -> None:
    on_this_host(og)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    loop_yml(
        f"agents:\n  verifier:\n    harness: codex\n    model: {CODEX_M}\n    effort: high\n"
        f"    fallback: [{{harness: agy, model: {PARTNER_M}}}]\n"
    )
    omnigent_agent.record_agy_quota(T0 + 7200, group="partner")
    argv = ["--harness", "agy", "--model", AGY_M, "--host", "host"]
    assert start(og, role_file, "v1", *argv) == 0
    assert made(og) == [("antigravity-native-ui", AGY_M, None)]
    # and the partner model of the config is still refused while its bucket is out
    assert start(og, role_file, "v2", "--harness", "agy", "--host", "host") == 1
    assert "quota is out until" in capsys.readouterr().err
