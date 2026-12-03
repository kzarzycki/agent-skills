"""omnigent_agent.py: verifier routes and their availability come from the environment (#3132)."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from approvals_harness import HEAD, add, approvals, approved, loop_md, pull, verdict_on
from test_omnigent_agent import FakeOmnigent, omnigent_agent


def write_host_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    xdg = tmp_path / "xdg-config"
    path = xdg / "engineering-loop" / "host"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    return path


def setup_fake_og(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[FakeOmnigent, list[tuple[str, str | None]]]:
    og = FakeOmnigent()
    og.host = lambda n: {"host": og.host_id}[n]  # type: ignore[method-assign]
    og.host_names = {og.host_id: "host"}
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    models = og.models
    og.models = lambda agent, host_id=None: (  # type: ignore[method-assign]
        ["gemini-4-hydrogen-medium"] if agent == "antigravity-native-ui" else models(agent, host_id)
    )
    created: list[tuple[str, str | None]] = []
    create = og.create

    def track(agent: str, title: str, model: str | None = None, *a: object, **k: object) -> str:
        created.append((agent, model))
        return create(agent, title, model, *a, **k)

    og.create = track  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.delenv("OMNIGENT_VERIFIER_ROUTE", raising=False)
    monkeypatch.delenv("COS_VALUES", raising=False)
    return og, created


def test_switching_a_route_off_in_environment_file_skips_it_without_touching_repo(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Done-when #1: switching a route off in the environment file skips it on the next verifier start,
    and no repo file changes."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    (repo / "README.md").write_text("clean\n")
    subprocess.run([*git, "add", "README.md"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)

    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = gemini, codex, claude\nverifier_routes_off = gemini\n",
    )
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(repo)
    (repo / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    report = repo / "r.md"
    argv = ["start", "codex", "v1", "b.md", str(report), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv) == 0
    assert created == [("codex", None)]  # no model configured: the harness decides
    assert (repo / "r.md.routes").read_text().strip() == (
        "Routes: gemini=off; codex=selected; claude=available"
    )
    # No tracked repo file changed
    diff = subprocess.run([*git, "diff", "--name-only"], capture_output=True, text=True, check=True)
    assert diff.stdout == ""

    # Now switch codex off too: skips both gemini and codex, starts claude (same-family) without biasing brief
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = gemini, codex, claude\nverifier_routes_off = gemini, codex\n",
    )
    og.sessions.clear()
    created.clear()
    report2 = repo / "r2.md"
    argv2 = ["start", "codex", "v2", "b.md", str(report2), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv2) == 0
    assert [a for a, _ in created] == ["claude"]
    assert (repo / "r2.md.routes").read_text().strip() == (
        "Routes: gemini=off; codex=off; claude=selected"
    )
    assert "same-family" not in (repo / "r2.md.brief").read_text().lower()


def test_usage_limit_with_reset_time_skips_route_until_reset_then_uses_it_again(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Done-when #2: a route failing with a usage-limit error carrying a reset time is skipped until that time,
    then used again automatically."""
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = codex, gemini, claude\nverifier_routes_off = gemini\n",
    )
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")

    t0 = 1_800_000_000.0
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0)

    # First start: codex fails with a usage-limit error carrying a reset time (in 2h)
    real_create = og.create

    def fail_codex(
        agent: str, title: str, model: str | None = None, *a: object, **k: object
    ) -> str:
        if agent == "codex":
            raise omnigent_agent.Fail("You've hit your usage limit · resets in 2h")
        return real_create(agent, title, model, *a, **k)

    og.create = fail_codex  # type: ignore[method-assign]
    argv1 = [
        "start",
        "codex",
        "v1",
        "b.md",
        str(tmp_path / "r1.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv1) == 1
    err = capsys.readouterr().err
    assert "recorded verifier route codex unavailable" in err
    state = json.loads(omnigent_agent.route_availability_path().read_text())
    assert state["codex"]["reason"] == "usage limit"
    assert abs(state["codex"]["until"] - (t0 + 7200.0)) < 2.0

    # Before the reset time (t0 + 1h): codex is skipped, gemini is off -> claude starts automatically
    og.create = real_create  # type: ignore[method-assign]
    created.clear()
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0 + 3600.0)
    argv2 = [
        "start",
        "codex",
        "v2",
        "b.md",
        str(tmp_path / "r2.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv2) == 0
    assert [a for a, _ in created] == ["claude"]
    routes_line = (tmp_path / "r2.md.routes").read_text().strip()
    assert "codex=unavailable (usage limit, resets " in routes_line
    assert "gemini=off" in routes_line and "claude=selected" in routes_line

    # After the reset time (t0 + 2h + 10s): codex is used again automatically!
    og.sessions.clear()
    created.clear()
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0 + 7210.0)
    argv3 = [
        "start",
        "codex",
        "v3",
        "b.md",
        str(tmp_path / "r3.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv3) == 0
    assert [a for a, _ in created] == ["codex"]


def test_login_refusal_records_route_unavailable_and_skips_it(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = codex, claude\n",
    )
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    t0 = 1_800_000_000.0
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0)

    real_create = og.create

    def fail_login(
        agent: str, title: str, model: str | None = None, *a: object, **k: object
    ) -> str:
        if agent == "codex":
            raise omnigent_agent.Fail("codex not logged in: please log in")
        return real_create(agent, title, model, *a, **k)

    og.create = fail_login  # type: ignore[method-assign]
    argv1 = [
        "start",
        "codex",
        "v1",
        "b.md",
        str(tmp_path / "r1.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv1) == 1
    assert omnigent_agent.route_unavailable("codex", t0)["reason"] == "login"  # type: ignore[index]

    og.create = real_create  # type: ignore[method-assign]
    created.clear()
    argv2 = [
        "start",
        "codex",
        "v2",
        "b.md",
        str(tmp_path / "r2.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv2) == 0
    assert [a for a, _ in created] == ["claude"]
    routes_line = (tmp_path / "r2.md.routes").read_text().strip()
    assert "codex=unavailable (login," in routes_line
    assert "gemini=off" in routes_line  # omitted from verifier_routes -> recorded off for CI gate


def test_wait_failure_from_usage_limit_records_route_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    entry = omnigent_agent.route_unavailable("codex", before)
    assert entry is not None and entry["reason"] == "usage limit"
    assert abs(entry["until"] - (before + 10800.0)) < 30.0


def test_all_routes_off_or_unavailable_fails_naming_every_route(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = codex, gemini, claude\nverifier_routes_off = codex, gemini, claude\n",
    )
    setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "v",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv) == 1
    err = capsys.readouterr().err
    assert (
        "no verifier route is available" in err and "codex (off)" in err and "gemini (off)" in err
    )


def test_launcher_route_record_round_trips_through_gatekeeper_when_unavailable(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """End-to-end: launcher records routes at verifier start -> gatekeeper parse_report carries Routes: into the
    posted review -> gatekeeper proofs() lands under when_unavailable only when every other family was off/unavailable."""
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = codex, gemini, claude\nverifier_routes_off = gemini\n",
    )
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    now = time.time()
    omnigent_agent.record_route_unavailable("codex", "usage limit", reset=now + 7200.0, now=now)

    report = tmp_path / "v.md"
    argv = ["start", "codex", "v", "b.md", str(report), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv) == 0
    assert [a for a, _ in created] == ["claude"]

    report.write_text(
        f"Verifier: claude, same-family, pass 1\n\n## Criteria\n\n- Works.\n\n"
        f"Head: {HEAD}\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: high — policy\n"
    )
    heading, head, _, closing, _ = approvals.parse_report(report)
    review = verdict_on(head, "0 blocker, 0 major, 0 minor", heading=heading) | {
        "body": f"{heading} on {head[:7]}.\n\n" + "\n".join(closing) + "\n"
    }
    judged = add(
        add(loop_md("spec:\n  auto: true\n"), "risk", "verifier: true\n"),
        "verifier",
        "same_family: when_unavailable\n",
    )
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    monkeypatch.setattr(approvals, "viewer", lambda: review["author"]["login"])
    pr_body = "## Evidence\n\nlog\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"
    pr1 = pull(reviews=(review,), labels=("approved:merge",), body=pr_body)
    assert (
        approvals.same_family(
            pr1, [approved(1, "kind:bug", "area:web")], judged, approvals.passes(pr1)
        )
        is None
    )

    # Now switch gemini back on and force --verifier-route claude: Routes: records gemini=available -> gate refuses naming gemini
    write_host_config(tmp_path, monkeypatch, "verifier_routes = codex, gemini, claude\n")
    og.sessions.clear()
    report2 = tmp_path / "v2.md"
    argv2 = [
        "start",
        "codex",
        "v2",
        "b.md",
        str(report2),
        "--role",
        role_file("verifier.md"),
        "--verifier-route",
        "claude",
    ]
    assert omnigent_agent.main(argv2) == 0
    report2.write_text(
        f"Verifier: claude, same-family, pass 1\n\n## Criteria\n\n- Works.\n\n"
        f"Head: {HEAD}\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: high — policy\n"
    )
    heading2, head2, _, closing2, _ = approvals.parse_report(report2)
    review2 = verdict_on(head2, "0 blocker, 0 major, 0 minor", heading=heading2) | {
        "body": f"{heading2} on {head2[:7]}.\n\n" + "\n".join(closing2) + "\n"
    }
    pr2 = pull(reviews=(review2,), labels=("approved:merge",), body=pr_body)
    refusal = approvals.same_family(
        pr2, [approved(1, "kind:bug", "area:web")], judged, approvals.passes(pr2)
    )
    assert refusal is not None and "gemini" in refusal


def test_reset_time_formats_and_explicit_flag_refusals(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    now = 1_800_000_000.0  # 2027-01-15 08:00:00 UTC
    # Provider "resets Nov 16, 6am (UTC)" format
    got = omnigent_agent.classify_route_failure(
        "You've hit your weekly limit · resets Jan 16, 6am (UTC)", now
    )
    assert got is not None and got[0] == "usage limit" and got[1] is not None and got[1] > now
    # ISO reset format
    got_iso = omnigent_agent.classify_route_failure(
        "rate_limit exceeded, resets at 2027-01-16T06:00:00Z", now
    )
    assert got_iso is not None and got_iso[0] == "usage limit" and got_iso[1] is not None
    # Explicit flag refused when switched off in host config
    write_host_config(tmp_path, monkeypatch, "verifier_routes_off = codex\n")
    setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "v",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
        "--verifier-route",
        "codex",
    ]
    assert omnigent_agent.main(argv) == 1
    assert "switched off" in capsys.readouterr().err


def test_agy_quota_banner_causes_automatic_route_selection_to_skip_gemini(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_host_config(tmp_path, monkeypatch, "verifier_routes = gemini, codex, claude\n")
    _, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    omnigent_agent.record_agy_quota(time.time() + 3600.0)
    report = tmp_path / "r.md"
    argv = ["start", "codex", "v", "b.md", str(report), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv) == 0
    assert [a for a, _ in created] == ["codex"]
    assert "gemini=unavailable (usage limit, resets " in (tmp_path / "r.md.routes").read_text()


def test_unknown_route_in_host_config_is_refused(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_host_config(tmp_path, monkeypatch, "verifier_routes = codex, bogus\n")
    og, _ = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "v",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv) == 1
    assert "unknown verifier route 'bogus'" in capsys.readouterr().err
    assert og.sessions == {}


def test_author_family_is_tried_last_in_automatic_route_selection(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_host_config(
        tmp_path,
        monkeypatch,
        "verifier_routes = codex, gemini, claude\nverifier_routes_off = gemini\n",
    )
    _, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "v",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
        "--author",
        "codex",
    ]
    assert omnigent_agent.main(argv) == 0
    assert [a for a, _ in created] == ["claude"]


def test_host_config_loaders_agree_on_bare_empty_and_unset_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #3134 F3: gatekeeper and omnigent_agent share identical host_config_path, bare-line skipping,
    and empty `verifier_routes =` refusal."""
    write_host_config(
        tmp_path, monkeypatch, "verifier_routes\n= ignored\nverifier_routes_off = gemini\n"
    )
    assert approvals.host_config() == omnigent_agent.host_config()
    assert approvals.verifier_routes_config() == (list(approvals.VERIFIER_ROUTES), {"gemini"})
    assert omnigent_agent.verifier_routes_config() == (None, {"gemini"})

    for text in ("verifier_routes = \n", "verifier_routes = # comment\n"):
        write_host_config(tmp_path, monkeypatch, text)
        with pytest.raises(approvals.Refused, match="empty verifier_routes"):
            approvals.verifier_routes_config()
        with pytest.raises(omnigent_agent.Fail, match="empty verifier_routes"):
            omnigent_agent.verifier_routes_config()

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("HOME", raising=False)
    assert approvals.host_config_path() == str(omnigent_agent.host_config_path())


@pytest.mark.parametrize(
    ("agent", "expected_route", "extra"),
    [
        ("claude", "claude", ["--same-family"]),
        (
            "antigravity-native-ui",
            "gemini",
            ["--permission-mode", "bypassPermissions", "--model", "gemini-4-hydrogen-medium"],
        ),
    ],
)
def test_positional_non_codex_verifier_records_and_clears_its_own_route_not_codex(
    agent: str,
    expected_route: str,
    extra: list[str],
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """PR #3134 F5: without an env file or `--verifier-route`, a positional non-codex verifier start
    sets `args.verifier_route` to its own route (never leaving it as `codex`) and does not re-run `apply_route`."""
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    t0 = 1_800_000_000.0
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0)

    real_create = og.create

    def fail_limit(
        a: str, title: str, model: str | None = None, *args: object, **kwargs: object
    ) -> str:
        raise omnigent_agent.Fail("You've hit your usage limit · resets in 2h")

    og.create = fail_limit  # type: ignore[method-assign]
    argv = [
        "start",
        agent,
        "v1",
        "b.md",
        str(tmp_path / "r1.md"),
        "--role",
        role_file("verifier.md"),
        *extra,
    ]
    assert omnigent_agent.main(argv) == 1
    err = capsys.readouterr().err
    assert f"verifier route: {expected_route} (from agent)" in err
    assert f"recorded verifier route {expected_route} unavailable" in err
    state = json.loads(omnigent_agent.route_availability_path().read_text())
    assert list(state) == [expected_route]

    # On success after reset, clears only `expected_route`, leaving another route's hold untouched
    other = "gemini" if expected_route == "claude" else "claude"
    omnigent_agent.record_route_unavailable(other, "usage limit", reset=t0 + 14400.0, now=t0)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: t0 + 7300.0)
    og.create = real_create  # type: ignore[method-assign]
    created.clear()
    argv2 = [
        "start",
        agent,
        "v2",
        "b.md",
        str(tmp_path / "r2.md"),
        "--role",
        role_file("verifier.md"),
        *extra,
    ]
    assert omnigent_agent.main(argv2) == 0
    assert [a for a, _ in created] == [agent]
    after = json.loads(omnigent_agent.route_availability_path().read_text())
    assert expected_route not in after and other in after
    assert f"{expected_route}=selected" in (tmp_path / "r2.md.routes").read_text()


def test_remote_wait_verdict_without_record_pr_copies_cached_routes_sidecar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """PR #3134 F6: `wait <sid> <far-report> --verdict` without `--record-pr` copies the cached
    `session_routes_path(sid)` beside the brought-home report (overwriting any stale sidecar)."""
    og = FakeOmnigent()
    og.host = lambda n: {"worker-1": "far"}[n]  # type: ignore[method-assign]
    og.host_names = {"far": "worker-1"}
    sid = og.create("claude", "v", host_id="far", workspace="/there")
    info_orig = og.info
    og.info = lambda s: {**info_orig(s), "host_id": "far", "status": "idle"}  # type: ignore[method-assign]
    far_report = Path("/there/v1.md")
    report_text = (
        f"Verifier: claude, same-family, pass 1\n\n## Criteria\n\n- ok\n\n"
        f"Head: {HEAD}\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: low — ok\n"
    )
    og.procs["far"] = {str(far_report): report_text}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "wait", lambda *a, **k: str(far_report))
    monkeypatch.setattr(omnigent_agent, "file_text", lambda og_, s, p, far=False: report_text)
    monkeypatch.chdir(tmp_path)

    # Seed a stale sidecar at the brought-home destination to prove the session's routes replace it
    stale_dest = tmp_path / "tmp" / "loop" / "v1.md.routes"
    stale_dest.parent.mkdir(parents=True, exist_ok=True)
    stale_dest.write_text("Routes: codex=available; gemini=available; claude=selected\n")

    cached = omnigent_agent.session_routes_path(sid)
    cached.parent.mkdir(parents=True, exist_ok=True)
    fresh_routes = "Routes: codex=unavailable (usage limit); gemini=off; claude=selected\n"
    cached.write_text(fresh_routes)

    assert omnigent_agent.main(["wait", sid, str(far_report), "--verdict"]) == 0
    home_path = Path(capsys.readouterr().out.strip().splitlines()[-1])
    assert home_path.is_file()
    assert omnigent_agent.routes_of(home_path).read_text() == fresh_routes
    _, _, _, closing, _ = approvals.parse_report(home_path)
    assert fresh_routes.strip() in closing


def test_auto_selected_gemini_runs_locally_when_host_offers_agy_and_falls_through_when_not(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """PR #3134 F7: auto-selecting `gemini` without `--host` runs `antigravity-native-ui` locally when
    the host offers it, and falls through to the next route (keeping `gemini=available` in `Routes:`)
    when the local host does not offer it."""
    # Case 1: verifier_routes = gemini, codex, claude on a host offering antigravity-native-ui, no --host
    write_host_config(tmp_path, monkeypatch, "verifier_routes = gemini, codex, claude\n")
    og, created = setup_fake_og(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    r1 = tmp_path / "r1.md"
    argv1 = ["start", "codex", "v1", "b.md", str(r1), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv1) == 0
    assert created == [("antigravity-native-ui", "gemini-4-hydrogen-medium")]
    assert (tmp_path / "r1.md.routes").read_text().strip() == (
        "Routes: gemini=selected; codex=available; claude=available"
    )

    # Case 2: default codex, gemini, claude after codex hits usage limit, on host offering agy, no --host
    write_host_config(tmp_path, monkeypatch, "")
    now = time.time()
    omnigent_agent.record_route_unavailable("codex", "usage limit", reset=now + 3600.0, now=now)
    og.sessions.clear()
    created.clear()
    r2 = tmp_path / "r2.md"
    argv2 = ["start", "codex", "v2", "b.md", str(r2), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv2) == 0
    assert created == [("antigravity-native-ui", "gemini-4-hydrogen-medium")]
    assert "codex=unavailable (" in (tmp_path / "r2.md.routes").read_text()
    assert "gemini=selected" in (tmp_path / "r2.md.routes").read_text()

    # Case 3: host does NOT offer antigravity-native-ui -> skips gemini (leaving it available in Routes:) and picks codex
    omnigent_agent.clear_route_unavailable("codex")
    write_host_config(tmp_path, monkeypatch, "verifier_routes = gemini, codex, claude\n")
    og.harnesses = {}
    og.sessions.clear()
    created.clear()
    r3 = tmp_path / "r3.md"
    argv3 = ["start", "codex", "v3", "b.md", str(r3), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv3) == 0
    assert [a for a, _ in created] == ["codex"]
    assert (tmp_path / "r3.md.routes").read_text().strip() == (
        "Routes: gemini=available; codex=selected; claude=available"
    )

    # Case 4: only gemini configured on a host without antigravity-native-ui and no --host -> fails naming --host
    write_host_config(tmp_path, monkeypatch, "verifier_routes = gemini\n")
    og.sessions.clear()
    r4 = tmp_path / "r4.md"
    argv4 = ["start", "codex", "v4", "b.md", str(r4), "--role", role_file("verifier.md")]
    assert omnigent_agent.main(argv4) == 1
    assert "gemini (needs --host)" in capsys.readouterr().err
