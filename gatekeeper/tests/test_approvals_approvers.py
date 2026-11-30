"""approvals.py: `loop.approvers` says whose approval counts (#3181): logins, `org/team` slugs and `role:<permission>`
entries. The label that approves a spec, the go on a head, the break-glass and the comments that record them all ask
is_approver(); `owner`, `delegate` and `delegate_spec` are gone, and `check setup` says who counts."""

from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    LABELED,
    LOOP,
    TRACKER,
    add,
    approvals,
    issue,
    loop_md,
    note,
    pull,
    record,
    status,
)

LIST = add(LOOP, "loop", "approvers: [Octocat, acme/core, role:maintain]\n")
SPEC = ("kind:enhancement", "area:web", "size:S", "needs-owner", "approved:spec")


def labelled(actor: str, kind: str = "User") -> dict[str, Any]:
    """A spec whose `approved:spec` label `actor` added after its last edit."""
    spec = issue(1, *SPEC)
    spec["timelineItems"] = {
        "nodes": [
            {
                "__typename": "LabeledEvent",
                "createdAt": LABELED,
                "actor": {"__typename": kind, "login": actor},
                "label": {"name": "approved:spec"},
            }
        ]
    }
    return spec


@pytest.fixture
def forge(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The forge's answers about people: the team `acme/core` holds `alice`, and each login's repo permission with
    whether it is a human. Every login asked about each is counted."""
    state: dict[str, Any] = {
        "teams": {"acme/core": ["Alice"]},  # GitHub keeps a login's case; logins match without it
        "permissions": {
            "wendy": ("write", True),
            "maya": ("maintain", True),
            "rita": ("read", True),
            "robo": ("write", False),
        },
        "asked": [],
    }

    def members(team: str) -> list[str] | None:
        state["asked"].append(team)
        return state["teams"].get(team)

    def permission(login: str) -> tuple[str, bool] | None:
        state["asked"].append(login)
        if state["permissions"] is None:  # the token can't read collaborator permissions
            return None
        return state["permissions"].get(login, ("none", True))

    monkeypatch.setattr(approvals, "team_members", members)
    monkeypatch.setattr(approvals, "collaborator_permission", permission)
    monkeypatch.setattr(approvals, "viewer", lambda: "loop")
    monkeypatch.setattr(approvals, "writer", lambda login: login == "worker")
    return state


def adopt(spec: dict[str, Any], loop: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What adopting() records of `spec` under `loop`: the comments it posts, as their machine text."""
    posted: list[str] = []

    def comment(_number: int, body: str) -> None:
        posted.append(approvals.machine(body))
        spec["comments"]["nodes"].append(note(body))

    monkeypatch.setattr(approvals, "comment", comment)
    monkeypatch.setattr(approvals, "label", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(approvals, "minimize", lambda _id: None)
    monkeypatch.setattr(approvals, "issue_node", lambda _n: spec)
    approvals.adopted([spec], loop)
    return posted


def gaps(spec: dict[str, Any], loop: str) -> list[str]:
    """The lines `check spec` would say are missing from the spec's approval."""
    return approvals.approvals("#1", spec, "spec", approvals.spec_holder(spec))


# --- whose label approves a spec ---


def test_a_spec_approved_by_a_listed_login_passes_and_an_unlisted_login_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first test of #3181: on origin/main `approvers` is an unknown setting, so it fails there."""
    listed = add(LOOP, "loop", "approvers: [octocat]\n")
    # GitHub logins are case-insensitive: `Octocat` names the account `octocat`
    assert approvals.settings(add(LOOP, "loop", "approvers: [Octocat]\n"))["approvers"] == [
        "Octocat"
    ]
    spec = labelled("octocat")
    assert adopt(spec, listed, monkeypatch) == [
        f"Approved: spec\nBy: owner\nSpec: {approvals.texted(spec)}\n"
    ]
    assert gaps(spec, listed) == []
    stranger = labelled("mallory")
    assert adopt(stranger, listed, monkeypatch) == []
    assert gaps(stranger, listed) == [
        "#1 has no `Approved: spec` record by an approver",
    ]


def test_every_approver_in_the_list_counts_alike(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    both = add(LOOP, "loop", "approvers: [octocat, Hubot]\n")
    for login in ("octocat", "HUBOT"):
        assert adopt(labelled(login), both, monkeypatch) != []


def test_a_team_entry_resolves_to_its_members_through_the_api(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert adopt(labelled("Alice"), LIST, monkeypatch) != []
    assert "acme/core" in forge["asked"]
    forge["asked"].clear()
    assert adopt(labelled("bob"), LIST, monkeypatch) == []


def test_the_adapter_reads_a_teams_members_page_by_page_and_keeps_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def gh(*args: str, **_kw: Any) -> str:
        calls.append(args)
        return "alice\nbob\n"

    approvals.github.forget()
    monkeypatch.setattr(approvals.github, "gh", gh)
    assert approvals.github.team_members("acme/core") == ["alice", "bob"]
    assert approvals.github.team_members("acme/core") == ["alice", "bob"]
    [call] = calls
    assert call[:3] == ("api", "--paginate", "orgs/acme/teams/core/members?per_page=100")
    assert (
        'select(.type == "User")' in call[call.index("--jq") + 1]
    )  # a bot member never counts through a team
    assert "-X" not in call
    approvals.github.forget()


def test_a_team_github_refuses_reads_as_none_and_counts_for_no_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def gh(*_args: str, **_kw: Any) -> str:
        raise subprocess.CalledProcessError(
            1, "gh", stderr="gh: Resource not accessible (HTTP 403)"
        )

    approvals.github.forget()
    monkeypatch.setattr(approvals.github, "gh", gh)
    assert approvals.github.team_members("acme/core") is None
    assert approvals.team_logins("acme/core") is None
    monkeypatch.setattr(approvals, "viewer", lambda: "loop")
    monkeypatch.setattr(approvals, "UNREADABLE", set())
    team = add(LOOP, "loop", "approvers: [acme/core]\n")
    assert not approvals.is_approver("alice", team)
    assert "acme/core" in capsys.readouterr().err
    approvals.github.forget()


# --- role entries ---


def test_role_write_admits_a_write_collaborator_and_refuses_a_read_one_and_a_bot(
    forge: dict[str, Any],
) -> None:
    role = add(LOOP, "loop", "approvers: ['role:write']\n")
    assert approvals.is_approver("wendy", role)
    assert approvals.is_approver("maya", role)  # maintain is above write
    assert not approvals.is_approver("rita", role)
    assert not approvals.is_approver(
        "robo", role
    )  # a bot with write counts only when listed by login
    assert not approvals.is_approver("nobody", role)  # no collaborator


def test_a_bot_counts_only_when_listed_by_login_never_through_a_team_or_a_role(
    forge: dict[str, Any],
) -> None:
    both = add(LOOP, "loop", "approvers: [acme/core, 'role:write']\n")
    assert not approvals.is_approver("robo", both, bot=True)
    assert not approvals.is_approver(
        "wendy", both, bot=True
    )  # a human's permission, claimed by a bot's login
    assert not approvals.is_approver("alice", both, bot=True)  # a team member's, likewise
    assert not approvals.is_approver("robo", both)
    named = add(LOOP, "loop", "approvers: [robo, 'role:write']\n")
    assert approvals.is_approver("robo", named, bot=True)


def test_a_role_entry_orders_the_permissions_read_below_admin() -> None:
    assert approvals.ROLES == ("read", "triage", "write", "maintain", "admin")


# --- with none set ---


def test_with_no_approvers_any_human_labeler_counts_and_a_bot_does_not(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert adopt(labelled("anyone"), LOOP, monkeypatch) != []
    assert adopt(labelled("dependabot", kind="Bot"), LOOP, monkeypatch) == []


# --- the go on a head ---


def given(
    creator: str, hub: dict[str, list[dict[str, Any]]], author: str | None = None
) -> dict[str, Any]:
    """A high-risk PR with the go on its head: the status by `creator`, the record by `author`."""
    pr = pull(labels=("risk:high",))
    pr["comments"]["nodes"].append(
        note(record("merge", "owner", head=HEAD), author={"login": author or creator})
    )
    hub[HEAD] = [status("owner", f"The approver's go on {HEAD[:12]}", by=creator)]
    return pr


def test_a_go_counts_only_from_an_approver_when_the_policy_lists_them(
    forge: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    assert approvals.owner_waits(given("octocat", hub), [], LIST) == []
    assert approvals.owner_waits(given("alice", hub), [], LIST) == []  # a team member
    assert approvals.owner_waits(given("maya", hub), [], LIST) == []  # `role:maintain`
    # wendy holds write, below the listed `role:maintain`
    [held] = approvals.owner_waits(given("wendy", hub), [], LIST)
    assert held.startswith("PR #7 waits for an approver's go on its head")
    [held] = approvals.owner_waits(given("mallory", hub), [], LIST)
    assert held.startswith("PR #7 waits for an approver's go on its head")


def test_a_go_record_by_a_non_approver_is_no_go_alone(
    forge: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    pr = pull(labels=("risk:high",))
    body = f"Approved: merge\nBy: owner\nHead: {HEAD}\n{approvals.UNSTATUSED}"
    pr["comments"]["nodes"].append(
        note(approvals.fold(approvals.VOICED["owner"], "Go.", body), author={"login": "mallory"})
    )
    [held] = approvals.owner_waits(pr, [], LIST)
    assert held.startswith("PR #7 waits for an approver's go")
    pr["comments"]["nodes"].append(
        note(approvals.fold(approvals.VOICED["owner"], "Go.", body), author={"login": "octocat"})
    )
    assert approvals.owner_waits(pr, [], LIST) == []


def test_the_merge_label_into_a_feature_branch_counts_when_an_approver_added_it(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "head_pushed", lambda _pull: "2026-10-01T10:00:00Z")

    def labelled_by(login: str, kind: str = "User") -> dict[str, Any]:
        pr = pull(labels=("risk:high", "approved:merge"))
        pr["baseRefName"] = "stream"
        pr["timelineItems"]["nodes"] = [
            {
                "createdAt": LABELED,
                "actor": {"__typename": kind, "login": login},
                "label": {"name": "approved:merge"},
            }
        ]
        return pr

    assert approvals.owner_waits(labelled_by("octocat"), [], LIST) == []
    [stranger] = approvals.owner_waits(labelled_by("mallory"), [], LIST)
    assert "was added by mallory, who is not an approver" in stranger
    # with none set, whoever GitHub let label counts, never a bot
    assert approvals.owner_waits(labelled_by("anyone"), [], LOOP) == []
    assert approvals.owner_waits(labelled_by("dependabot", "Bot"), [], LOOP) != []


# --- break-glass ---


def test_break_glass_needs_the_policy_to_list_the_approver(
    forge: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "breakglass_verify", lambda *_a: approvals.Proved([], []))
    pr = pull(checks=(("qualify", "FAILURE"),))
    body = f"Approved: breakglass\nBy: owner\nHead: {HEAD}\nProof: x\nExpires: 2999-01-01T00:00:00Z\nReason: r"
    pr["comments"]["nodes"].append(note(body, author={"login": "alice"}))
    hub[HEAD] = [status("breakglass", "ok", by="alice")]
    assert "sets no `loop.approvers`" in approvals.standing(pr, loop_md()).why[0]
    team = add(LOOP, "loop", "approvers: [acme/core]\n")
    assert "sets no" not in " ".join(approvals.standing(pr, team).why)
    hub[HEAD] = [status("breakglass", "ok", by="mallory")]
    assert "no `breakglass` status on" in approvals.standing(pr, team).why[0]


# --- the removed keys ---


@pytest.mark.parametrize("key", ["owner: octocat", "delegate: all", "delegate_spec: false"])
def test_a_policy_with_a_removed_key_is_refused_naming_approvers(key: str) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(add(LOOP, "loop", key + "\n"))
    name = key.split(":")[0]
    assert f"`loop.{name}` is gone (#3181)" in str(refused.value)
    assert "`approvers`" in str(refused.value)


def test_approve_by_delegate_and_the_delegate_verb_are_gone(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for argv in (
        ["approve", "merge", "7", "--head", HEAD, "--by", "delegate"],
        ["approve", "spec", "1", "--by", "delegate"],
        ["delegate", "7"],
    ):
        with pytest.raises(SystemExit) as exited:
            approvals.main(argv)
        assert exited.value.code == 2
    assert "invalid choice: 'delegate'" in capsys.readouterr().err
    assert not hasattr(approvals, "DELEGATE") and not hasattr(approvals, "delegation")


# --- check setup ---


@pytest.fixture
def setting_up(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, ...]]:
    """`check setup` in an empty checkout whose policy is `LIST`; each GitHub call it makes is recorded."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    monkeypatch.setattr(approvals, "project", lambda **_k: (TRACKER, LIST))
    monkeypatch.setattr(approvals, "setup_problems", lambda _root: [])
    monkeypatch.setattr(approvals, "mergify_drift", lambda *_a, **_k: None)
    monkeypatch.setattr(approvals, "tree_policy", lambda _root: LIST)
    monkeypatch.setattr(approvals, "rerun_workflow_gap", lambda *_a: None)
    monkeypatch.setattr(approvals, "session_notice", lambda: ["no session field"])
    monkeypatch.setattr(approvals, "viewer", lambda: "loop")
    monkeypatch.setattr(approvals, "UNREADABLE", set())
    monkeypatch.setattr(
        approvals.github, "gh", lambda *args, **_kw: calls.append(args) or "wendy write User"
    )
    return calls


def test_check_setup_lists_who_counts_with_each_team_resolved(
    setting_up: list[tuple[str, ...]], forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.setup() == 0
    out = capsys.readouterr().out.splitlines()
    assert "approvers: Octocat".lower() in [line.lower() for line in out]
    assert "approvers: acme/core: alice" in out
    assert any(
        line.startswith("approvers: role:maintain: any account with maintain") for line in out
    )


def test_an_unreadable_team_makes_check_setup_fail_naming_the_scope(
    setting_up: list[tuple[str, ...]], forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    forge["teams"].clear()
    assert approvals.setup() == 1
    out = capsys.readouterr().out
    assert "can't read the members of team `acme/core`" in out and "`read:org`" in out
    assert "GitHub App with Members read" in out


def test_an_unreadable_role_makes_check_setup_fail_naming_what_it_needs(
    setting_up: list[tuple[str, ...]], forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    forge["permissions"] = None
    assert approvals.setup() == 1
    out = capsys.readouterr().out
    assert "can't read collaborator permissions for `role:maintain`" in out and "push access" in out


def test_check_setup_reads_approvers_and_writes_nothing(
    setting_up: list[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approvals.github.forget()
    monkeypatch.setattr(approvals, "team_members", approvals.github.team_members)
    monkeypatch.setattr(
        approvals, "collaborator_permission", approvals.github.collaborator_permission
    )
    approvals.setup()
    capsys.readouterr()
    assert setting_up, "setup asked GitHub nothing"
    for call in setting_up:
        assert call[0] == "api"
        assert not {"-X", "--method", "-f", "-F", "--field", "--input"} & set(call), call
    approvals.github.forget()


def test_check_setup_prints_a_removed_keys_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(**_k: Any) -> Any:
        return approvals.settings(add(LOOP, "loop", "owner: octocat\ndelegate: all\n"))

    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    monkeypatch.setattr(approvals, "project", refused)
    monkeypatch.setattr(approvals, "setup_problems", lambda _root: [])
    monkeypatch.setattr(approvals, "tree_policy", lambda _root: LOOP)
    monkeypatch.setattr(approvals, "session_notice", list)
    with contextlib.suppress(Exception):
        assert approvals.setup() == 1
    out = capsys.readouterr().out
    assert "`loop.owner` is gone (#3181)" in out and "`approvers`" in out


def test_the_adapter_reads_a_collaborators_permission_and_whether_it_is_a_human(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approvals.github.forget()
    answers = {"wendy": "write User", "robo": "write Bot"}

    def gh(*args: str, **_kw: Any) -> str:
        login = args[1].split("/")[-2]
        if login == "ghost":
            raise subprocess.CalledProcessError(1, "gh", stderr="gh: Not Found (HTTP 404)")
        if login == "locked":
            raise subprocess.CalledProcessError(
                1, "gh", stderr="gh: Resource not accessible (HTTP 403)"
            )
        return answers[login]

    monkeypatch.setattr(approvals.github, "gh", gh)
    assert approvals.github.collaborator_permission("wendy") == ("write", True)
    assert approvals.github.collaborator_permission("robo") == ("write", False)
    assert approvals.github.collaborator_permission("ghost") == ("none", True)
    assert approvals.github.collaborator_permission("locked") is None
    approvals.github.forget()


def test_a_label_event_that_names_no_actor_counts_only_where_none_are_listed(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "head_pushed", lambda _pull: "2026-10-01T10:00:00Z")
    pr = pull(labels=("risk:high", "approved:merge"))
    pr["baseRefName"] = "stream"
    pr["timelineItems"]["nodes"] = [{"createdAt": LABELED, "label": {"name": "approved:merge"}}]
    assert approvals.owner_waits(pr, [], LOOP) == []
    [named] = approvals.owner_waits(pr, [], LIST)
    assert "was added by someone GitHub doesn't name, who is not an approver" in named
