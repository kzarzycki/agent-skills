"""#3195: supervise `approved:spec` handoff trigger and `direct_idle_minutes` idle wakeup."""

import json
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import GitHub, acts, fleet, omnigent_agent, run

LOOP_LOGIN = "loop-bot"  # the account the faked gatekeeper says runs the loop


def loop_account(monkeypatch: pytest.MonkeyPatch, login: str | None = LOOP_LOGIN) -> object:
    """The real gatekeeper module, as the supervisor loads it, with ``viewer`` (the account running the loop) faked,
    so its `check build` rule (``others``) runs unchanged (#3824)."""
    gk = omnigent_agent.gatekeeper_module("the test")
    monkeypatch.setattr(gk, "viewer", lambda: login)
    return gk


class RepoGitHub(GitHub):
    """``GitHub`` that also serves repo o/r's open issues and open PRs, with the loop running as ``LOOP_LOGIN``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(monkeypatch)
        self.issues: list[dict] = []
        loop_account(monkeypatch)

    def gh(self, *args: str, timeout: float = 0) -> str:
        path = next((a for a in args if a.startswith("repos/")), "")
        if path.startswith("repos/o/r/issues?state=open"):
            self.calls.append(args)
            out = json.dumps(self.issues if "page=1" in path else [])
            return f'HTTP/2.0 200 OK\nEtag: "{hash(out)}"\n\n{out}'
        return super().gh(*args, timeout=timeout)


def _issue(
    number: int,
    title: str = "Spec",
    labels: tuple[str, ...] = (),
    author: str = LOOP_LOGIN,
    assignees: tuple[str, ...] = (),
) -> dict:
    """An open issue's REST row: opened by the loop's account and unassigned unless told otherwise."""
    return {
        "number": number,
        "title": title,
        "labels": [{"name": name} for name in labels],
        "user": {"login": author},
        "assignees": [{"login": login} for login in assignees],
    }


def _pr(number: int, title: str, body: str = "") -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "draft": False,
        "head": {"sha": f"sha{number}"},
        "updated_at": "2026-11-30T00:00:00Z",
        "labels": [],
    }


# --- Part 1: approved:spec handoff trigger ---


def test_approved_spec_route_is_act_by_rule() -> None:
    event = {"kind": "approved-spec", "session": "", "last": "", "line": "x"}
    assert omnigent_agent.route(event, lambda: pytest.fail("no model"))[:2] == ("rule", "act")


def test_approved_spec_wakes_once_and_does_not_repeat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(3195, "Supervise spec", labels=("kind:enhancement", "approved:spec")),
        _issue(3196, "Unapproved issue", labels=("kind:enhancement",)),
        {**_issue(3197, "PR with label", labels=("approved:spec",)), "pull_request": {}},
    ]
    run(og, registry, monkeypatch, 3)
    told = acts(og, "approved:spec")
    assert len(told) == 1
    assert "#3195" in told[0]

    # A restarted supervisor loads state.json and does not re-wake for #3195.
    og.inbox.clear()
    run(og, registry, monkeypatch, 2)
    assert acts(og, "approved:spec") == []


def test_approved_spec_skips_issue_with_linked_open_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(101, "Has closing body PR", labels=("approved:spec",)),
        _issue(102, "Has title ref PR", labels=("approved:spec",)),
        _issue(103, "Needs build", labels=("approved:spec",)),
    ]
    gh.pulls = [
        _pr(501, "Implement feature", body="This PR closes #101."),
        _pr(502, "Build o/r#102", body="no closing keyword"),
    ]
    run(og, registry, monkeypatch, 2)
    told = acts(og, "approved:spec")
    assert len(told) == 1
    assert "#103" in told[0]
    assert "#101" not in told[0]
    assert "#102" not in told[0]


def test_approved_spec_skips_issue_with_active_lead_but_not_direct_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "lead1", "design1")
    assert omnigent_agent.mark_direct(registry, "design1")
    og = base.Leads(
        lead1=[base.told("brief", 60)],
        design1=[base.told("brief", 60)],
    )
    og.base = (
        "https://omnigent.test"  # lead_owned compares a `Session:` link's server to it (#4721)
    )
    og.snaps["lead1"] = {"title": "Build o/r#201"}
    og.snaps["design1"] = {"title": "Design o/r#202"}
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(201, "Has active build lead", labels=("approved:spec",)),
        _issue(202, "Only has direct design thread", labels=("approved:spec",)),
    ]
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        stall_repos=("o/r",),
    )
    told = acts(og, "approved:spec")
    assert len(told) == 1
    assert "#202" in told[0]
    assert "#201" not in told[0]


def test_approved_spec_clears_memo_when_label_removed() -> None:
    memo: dict = {}
    first = omnigent_agent.approved_specs(
        "o/r",
        memo,
        issues=[_issue(42, labels=("approved:spec",))],
        open_prs=[],
    )
    assert len(first) == 1 and "#42" in first[0][1]
    assert memo["told"] == [42]

    # Same tick: deduped.
    assert (
        omnigent_agent.approved_specs(
            "o/r",
            memo,
            issues=[_issue(42, labels=("approved:spec",))],
            open_prs=[],
        )
        == []
    )
    # Label removed: pruned from memo.
    assert omnigent_agent.approved_specs("o/r", memo, issues=[_issue(42)], open_prs=[]) == []
    assert memo["told"] == []


def test_approved_spec_skips_epic_containers() -> None:
    """#4327: `approved_specs` skips epic container issues (by `epic` label or sub-issues)."""
    memo: dict = {}
    epic_by_label = _issue(501, "Epic container", labels=("approved:spec", "epic"))
    epic_by_subs = {
        **_issue(502, "Parent container", labels=("approved:spec",)),
        "sub_issues_summary": {"total": 3, "completed": 1},
    }
    leaf_spec = _issue(503, "Leaf spec", labels=("approved:spec",))
    events = omnigent_agent.approved_specs(
        "o/r",
        memo,
        issues=[epic_by_label, epic_by_subs, leaf_spec],
        open_prs=[],
    )
    assert len(events) == 1
    assert "#503" in events[0][1]
    assert memo["told"] == [503]


def test_omnigent_send_delivery_queue_on_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4327: Omnigent.send forwards optional delivery='queue_on_idle' and omits it when unset."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text("host:\n  host_id: test-host\n")
    monkeypatch.setattr(omnigent_agent, "CONFIG", cfg)
    posted: list[tuple[str, str, dict]] = []
    og = omnigent_agent.Omnigent("https://example.invalid")
    monkeypatch.setattr(
        og,
        "call",
        lambda method, path, body=None, **kw: posted.append((method, path, body)) or {},
    )

    og.send("sid-1", "default msg")
    assert "delivery" not in posted[-1][2]["data"]

    og.send("sid-1", "queued msg", delivery="queue_on_idle")
    assert posted[-1][2]["data"]["delivery"] == "queue_on_idle"

    og.delivery = "queue_on_idle"
    og.send("sid-1", "inherited msg")
    assert posted[-1][2]["data"]["delivery"] == "queue_on_idle"

    with pytest.raises(omnigent_agent.Fail, match="unknown delivery mode"):
        og.send("sid-1", "bad", delivery="invalid_mode")


# --- Part 2: direct_idle_minutes ---


def test_direct_idle_route_is_act_by_rule_even_with_direct_true() -> None:
    event = {"kind": "direct-idle", "direct": True, "session": "a", "last": "", "line": "x"}
    assert omnigent_agent.route(event, lambda: pytest.fail("no model"))[:2] == ("rule", "act")


def test_direct_session_stays_silent_while_under_idle_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(
        d1=[
            base.told("let's design #3195", 300),
            base.ending("Here is option A vs B", 240),
            base.told("go with A", 120),
            base.ending("Updated spec draft", 60),
        ]
    )
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=600.0,
    )
    assert base.posted(og) == []


def test_direct_session_wakes_once_past_idle_threshold_and_resets_after_new_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(
        d1=[
            base.told("let's design #3195", 900),
            base.ending("Spec ready for approval", 660),  # 11m ago >= 10m
        ]
    )
    # Poll 1-3: should wake exactly ONCE for this idle stretch.
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=600.0,
    )
    wakes = [p for p in base.posted(og) if "direct session idle" in p]
    assert len(wakes) == 1
    assert "d1" in wakes[0]

    # Restarting while still idle on the same turn does not re-wake.
    og.inbox.clear()
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        direct_idle_after=600.0,
    )
    assert [p for p in base.posted(og) if "direct session idle" in p] == []

    # A new turn happens recently (2m ago < 10m): stays silent.
    og.histories["d1"].append(base.told("one more tweak", 150))
    og.histories["d1"].append(base.ending("Done tweaking", 120))
    og.inbox.clear()
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        direct_idle_after=600.0,
    )
    assert [p for p in base.posted(og) if "direct session idle" in p] == []

    # Now that new turn sits idle >= 10m: wakes ONCE again for the new idle stretch.
    og.histories["d1"][-2]["created_at"] -= 600
    og.histories["d1"][-1]["created_at"] -= 600
    og.inbox.clear()
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=600.0,
    )
    wakes2 = [p for p in base.posted(og) if "direct session idle" in p]
    assert len(wakes2) == 1


def test_direct_idle_zero_disables_wakeup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(d1=[base.told("brief", 3600), base.ending("done chatting", 3500)])
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        direct_idle_after=0.0,
    )
    assert base.posted(og) == []


def test_direct_idle_setting_reads_cos_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("COS_VALUES", raising=False)
    assert omnigent_agent.direct_idle_setting() is None

    (tmp_path / "cos.yml").write_text("direct_idle_minutes: 15\n")
    assert omnigent_agent.direct_idle_setting() == 15.0

    other = tmp_path / "custom.yml"
    other.write_text("direct_idle_minutes: 0  # disabled\n")
    monkeypatch.setenv("COS_VALUES", str(other))
    assert omnigent_agent.direct_idle_setting() == 0.0

    bad = tmp_path / "bad.yml"
    for value in ("-5", "soon", "true"):
        bad.write_text(f"direct_idle_minutes: {value}\n")
        monkeypatch.setenv("COS_VALUES", str(bad))
        with pytest.raises(omnigent_agent.Fail, match="non-negative"):
            omnigent_agent.direct_idle_setting()

    monkeypatch.setenv("COS_VALUES", str(tmp_path / "missing.yml"))
    with pytest.raises(omnigent_agent.Fail, match="COS_VALUES"):
        omnigent_agent.direct_idle_setting()
