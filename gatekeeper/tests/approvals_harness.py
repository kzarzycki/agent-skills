"""The shared harness of the approvals.py tests, for a test module beside test_approvals.py.

A new module, `test_approvals_<topic>.py`, imports what it uses from here by name. It imports none
of the fixtures in AUTOUSE: conftest.py turns each one on for every module whose name starts with
`test_approvals`, as for test_approvals.py, so a fixture added here reaches every module, the ones
main gained since, without an edit there (#1015). They are plain fixtures, not autouse ones, since
conftest.py imports them and an autouse fixture there would stub approvals.py for every module.
The other names live in test_approvals.py, which this re-exports. Nothing here starts with
`test_`, so pytest collects no test twice.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
from approvals_repos import build_template, committed, git_in
from test_approvals import (
    APP,
    AS_WRITTEN,
    AUTO,
    BARE,
    BASE,
    ENV_LOOP,
    GITHUB_RULE,
    HEAD,
    HEAD_PROOF,
    HELD,
    LABELED,
    LOOP,
    NAME,
    OUTSIDE,
    OWNED,
    POLICY,
    PROJECT,
    PUSHED,
    REF,
    REPO,
    REPOSITORY,
    SCRIPTS,
    SIGNED_LAND,
    TEXTED,
    TRACKER,
    TREE,
    VERDICT,
    VERIFIED,
    WRITTEN,
    Cloud,
    add,
    approvals,
    approved,
    at,
    authored,
    board,
    by,
    caller,
    carried_pull,
    carrying,
    check_by_run,
    checkout,
    cloud,
    gate,
    gate_faked,
    gated,
    gatekeeper_md,
    gating,
    github,
    held,
    issue,
    judged_pr,
    judging,
    labelled,
    landed_note,
    landing,
    lands,
    lock_commit,
    loop_md,
    merge,
    node,
    note,
    polled,
    posts,
    published_on_a,
    pull,
    pushed_pass,
    put_policy,
    put_tracker,
    record,
    rest_comment,
    run,
    sh,
    specced,
    status,
    verdict_on,
    verified,
    writers,
)

# The fixtures every test of approvals.py runs under, defined below; conftest.py turns each on.
AUTOUSE = (
    "repo_template",
    "attached",
    "pushed",
    "others_open",
    "hub",
    "refs",
    "required",
    "added",
    "assigned",
    "board_risks",
    "graphql_answers",
    "merging",
    "reran",
    "green_base",
    "no_asks",
    "recorded_alone",
    "current_checkout",
    "door_unasked",
)


@pytest.fixture
def door_unasked(monkeypatch: pytest.MonkeyPatch) -> None:
    """`pr_lint` off where a test's policy sets no mode: these modules judge the gate's other rules, on PR bodies that
    name no `Door`. test_approvals_pr_lint.py holds the real default (#5775)."""
    monkeypatch.setitem(approvals.PR_LINT_DEFAULTS, "mode", "off")


@pytest.fixture
def current_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scripts under test read as up to date: a merge to `gatekeeper.py` while a suite runs would otherwise make
    `main()` warn, and refuse under `pack_staleness: refuse` (#5763). pack_behind still probes every other path."""
    real = approvals.pack_behind
    monkeypatch.setattr(
        approvals,
        "pack_behind",
        lambda script: None if str(script) in approvals.RUNNING else real(script),
    )


@pytest.fixture
def no_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    """No ask store to read or close in, which would be a process of its own; the ask tests say otherwise."""
    monkeypatch.setattr(approvals, "ASKS", {})
    monkeypatch.setattr(approvals, "ask_py", lambda *_args: None)


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The one committed repo `committed` copies, built once per session; under xdist each worker's tmp_path_factory
    is its own, so no two workers share a copy, and a test changes only its own."""
    return build_template(tmp_path_factory.mktemp("repo-template") / "repo")


def unborn_dir(factory: pytest.TempPathFactory, name: str) -> Path:
    """A fresh folder's path that exists only once a test writes into it: a test's own HOME or XDG folder, which most
    tests never touch, so the run creates no empty folder per test (#4748)."""
    return factory.getbasetemp() / f"{name}-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def attached(monkeypatch: pytest.MonkeyPatch) -> None:
    """local-ci runs in the test's process, as in a session of its own; the detached tests run the script."""
    monkeypatch.setattr(approvals, "leads_its_session", lambda: True)


@pytest.fixture
def pushed(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """The head was pushed at PUSHED, before the PR's labels were added (LABELED), and the directory a test runs in
    is the checkout's root; a test says otherwise. The machine is the test's own, standalone: its
    ~/.agents/loop.local.yml (approvals.machine_file(), absent until a test writes it) lives in a fresh folder, never
    the live home's, so a host's capabilities never change what a test checks (#4040)."""
    machine = unborn_dir(tmp_path_factory, "machine")
    monkeypatch.setattr(approvals, "machine_file", lambda: machine / ".agents" / "loop.local.yml")
    monkeypatch.setattr(approvals, "head_pushed", lambda _pull: PUSHED)
    # a test left at the repository's root reads the fixture project's policy, never the live repo's, whose next edit
    # would change what these tests check
    monkeypatch.setattr(
        approvals, "toplevel", lambda: PROJECT if Path.cwd() == REPOSITORY else Path.cwd()
    )
    monkeypatch.setattr(approvals, "viewer", lambda: "loop")
    monkeypatch.setattr(approvals, "merged_high", lambda _branch, _tags: [])
    # the checkout under test is not the one judged against origin/<base>: test_approvals_base_judges.py covers it
    monkeypatch.setattr(approvals, "judge_with_base", lambda _base, fetch=False, rules=True: None)
    monkeypatch.setattr(approvals, "base_policy", lambda _base, checkout: checkout)


@pytest.fixture
def others_open(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The repo's open PRs `check build` compares a PR with: none, unless a test adds one."""
    found: list[dict[str, Any]] = []
    monkeypatch.setattr(approvals, "open_pulls", lambda: found, raising=False)
    return found


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dict[str, Any]]]:
    """GitHub's commit statuses by commit, newest first: what statuses() reads and post_status() writes as `loop`."""
    found: dict[str, list[dict[str, Any]]] = {}

    def post(head: str, context: str, description: str, state: str = "success") -> None:
        found.setdefault(head, []).insert(0, status(context, description, state=state))

    monkeypatch.setattr(approvals, "statuses", lambda head: found.get(head, []))
    monkeypatch.setattr(approvals, "post_status", post)
    return found


@pytest.fixture
def refs(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    """origin's record branches as publish() pushes a pass to them, by name, and record_ref() reads them: a record
    counts for the tree, command and env it was pushed with. The ref tests put the real functions back on real
    repos."""
    pushed: dict[str, dict[str, Any]] = {}

    def push(record: dict[str, Any]) -> str:
        name = approvals.record_name(record["tree"], record["command"])
        pushed[name] = {**record, "env": record.get("env", approvals.gate()[2])}
        return approvals.RECORD_REF.format(name)

    def read(
        held: str,
        command: str,
        env: dict[str, str],
        why: list[str] | None = None,
        inputs: str | None = None,
        direct_only: bool = False,
        where: str | None = None,
    ) -> dict[str, Any] | None:
        found = pushed.get(approvals.record_name(held, command))
        if found is None or (found["tree"], found["command"], found["env"]) != (held, command, env):
            return None
        if inputs is not None and found.get("inputs") != inputs:
            return None
        ref = approvals.RECORD_REF.format(approvals.record_name(held, command))
        record = {**found, "exit": 0, "published": True, "ref": ref}
        if direct_only and record.get("reused_from"):
            if why is not None:
                why.append(
                    f"origin holds the record branch {ref}, but it was reused from"
                    f" {record['reused_from']}, not run directly on tree {held}"
                )
            return None
        if where is not None and not approvals.runner_satisfies(record, where):
            if why is not None:
                who = record.get("runner") or (
                    "cloud fallback" if where == "host" else "an unknown runner"
                )
                why.append(
                    f"origin holds the record branch {ref}, but it ran on"
                    f" {who}, which does not satisfy `where: {where}`"
                )
            return None
        return record

    monkeypatch.setattr(approvals, "record_ref", read)
    monkeypatch.setattr(approvals, "push_record", push)
    monkeypatch.setattr(approvals, "drop_records", lambda _heads: None)
    # the upgrade sweep reaches origin and GitHub: only its own tests run it, on a fixture origin (#2821)
    monkeypatch.setattr(approvals, "upgrade_sweep", lambda force=False: None)
    return pushed


@pytest.fixture
def required(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The base branch requires no checks, instead of reading its rules; the list holds each base asked about."""
    asked: list[str] = []
    monkeypatch.setattr(approvals, "required_checks", lambda base: asked.append(base) or set())
    return asked


@pytest.fixture
def added(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str, bool]]:
    """Every label approvals.py adds or removes, instead of making the call; `github` records them with the rest."""
    calls: list[tuple[int, str, bool]] = []
    monkeypatch.setattr(
        approvals, "label", lambda number, name, add: calls.append((number, name, add))
    )
    return calls


@pytest.fixture
def merging(monkeypatch: pytest.MonkeyPatch) -> None:
    """The adapter's merge finds every required check green on the head, instead of reading them: its gh stub has no route
    for them. test_approvals_no_bypass.py puts the real read back."""
    monkeypatch.setattr(approvals.github, "red_checks", lambda _number, _head: [])


@pytest.fixture
def reran(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every head the gate reads holds the independent rerun its level asks (levels' `rerun`, #2240), instead of
    reading origin's record branches and the forge's pushes; test_approvals_rerun.py puts the real check back."""
    monkeypatch.setattr(approvals, "rerun_gap", lambda _pull, _issues, _loop: None)


@pytest.fixture
def green_base(monkeypatch: pytest.MonkeyPatch) -> None:
    """The base's latest push run is green, instead of read from the forge (red_base, #2565); test_approvals_red_base.py
    puts the real read back."""
    monkeypatch.setattr(approvals, "red_base", lambda _base, _loop=None: ([], []))


@pytest.fixture
def recorded_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A recorded pass looks up no PR of the branch to refresh its statuses; test_approvals_refresh_own.py puts the real
    call back."""
    monkeypatch.setattr(approvals, "refresh_recorded", lambda _head: None)


@pytest.fixture
def board_risks(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The repo's board as board.py reads and sets it over gh, instead of GitHub: a `Risk` field whose option for
    each PR on the board is in `values`, every option set in `set` (which leaves `values`, so a test that checks
    a PR twice reads the board it set up), no linked board once `linked` is False, and `refused` the stderr each gh
    call fails with."""
    state: dict[str, Any] = {"values": {}, "set": [], "linked": True, "refused": None}
    items: dict[str, int] = {}

    def graphql(query: str, **values: Any) -> Any:
        if state["refused"]:
            raise subprocess.CalledProcessError(1, "gh", stderr=state["refused"])
        if query == board.LOOKUP:
            number, said = values["issue"], state["values"].get(values["issue"])
            on = (
                []
                if said is None
                else [{"project": {"id": "P"}, "fieldValueByName": {"name": said}}]
            )
            field = {
                "id": "F",
                "options": [{"id": f"o-{o}", "name": o} for o in ("Low", "Medium", "High")],
            }
            boards = [{"id": "P", "field": field}] if state["linked"] else []
            return {
                "repository": {
                    "issueOrPullRequest": {"id": f"N{number}", "projectItems": {"nodes": on}},
                    "projectsV2": {"nodes": boards},
                }
            }
        if query == board.ADD:
            items[f"I-{values['issue']}"] = int(values["issue"][1:])
            return {"addProjectV2ItemById": {"item": {"id": f"I-{values['issue']}"}}}
        assert query == board.SET, query
        state["set"].append((items[values["item"]], values["option"].removeprefix("o-")))
        return {}

    monkeypatch.setattr(board, "_graphql", graphql)
    monkeypatch.setattr(approvals, "board", lambda: board)
    return state


@pytest.fixture
def assigned(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every assignee approvals.py adds or removes, and the `Assigned:` record engineering-loop's claim comments
    (loop.py, run against this module by loop/tests/loop_claims.py), instead of making the call."""
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        approvals, "assign", lambda number, login, add: calls.append((number, login, add))
    )
    real = approvals.comment

    def comment(number: int, body: str) -> None:
        if body.startswith("Assigned: @"):
            calls.append((number, approvals.machine(body)))
        else:
            real(number, body)

    monkeypatch.setattr(approvals, "comment", comment)
    return calls


@pytest.fixture
def graphql_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts as a run that has not seen GraphQL refused."""
    monkeypatch.setattr(approvals.github, "_rest_only", False)


__all__ = [
    "APP",
    "AS_WRITTEN",
    "AUTO",
    "AUTOUSE",
    "BARE",
    "BASE",
    "ENV_LOOP",
    "GITHUB_RULE",
    "HEAD",
    "HEAD_PROOF",
    "HELD",
    "LABELED",
    "LOOP",
    "NAME",
    "OUTSIDE",
    "OWNED",
    "POLICY",
    "PROJECT",
    "PUSHED",
    "REF",
    "REPO",
    "REPOSITORY",
    "SCRIPTS",
    "SIGNED_LAND",
    "TEXTED",
    "TRACKER",
    "TREE",
    "VERDICT",
    "VERIFIED",
    "WRITTEN",
    "Cloud",
    "add",
    "added",
    "approvals",
    "approved",
    "assigned",
    "at",
    "attached",
    "authored",
    "board",
    "board_risks",
    "by",
    "caller",
    "carried_pull",
    "carrying",
    "check_by_run",
    "checkout",
    "cloud",
    "committed",
    "current_checkout",
    "door_unasked",
    "gate",
    "gate_faked",
    "gated",
    "gatekeeper_md",
    "gating",
    "git_in",
    "github",
    "graphql_answers",
    "green_base",
    "held",
    "hub",
    "issue",
    "judged_pr",
    "judging",
    "labelled",
    "landed_note",
    "landing",
    "lands",
    "lock_commit",
    "loop_md",
    "merge",
    "merging",
    "no_asks",
    "node",
    "note",
    "others_open",
    "polled",
    "posts",
    "published_on_a",
    "pull",
    "pushed",
    "pushed_pass",
    "put_policy",
    "put_tracker",
    "record",
    "recorded_alone",
    "refs",
    "repo_template",
    "required",
    "reran",
    "rest_comment",
    "run",
    "sh",
    "specced",
    "status",
    "unborn_dir",
    "verdict_on",
    "verified",
    "writers",
]
