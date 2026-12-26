"""#5246: a gatekeeper older than the policy it reads refuses, judging and recording nothing: where `min_pack` names a
newer release (or this copy names no version), and where a top-level section or a key under `risk`, `land` or `checks`
is one it doesn't know. An unknown key anywhere else still warns."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import HEAD, SCRIPTS, approvals, git_in, pull
from test_approvals_delta_mutants import delta

CLEAN = 'checks:\n  full: "true"\n'
FLOOR = f"min_pack: 99.0.0\n{CLEAN}"
OWN = (Path(__file__).parents[2] / ".gatekeeper.yml").read_text()
UNKNOWN = {
    "top level": (f"{CLEAN}feature_flags:\n  a: 1\n", "`feature_flags`"),
    "a dotted top level": (f"{CLEAN}notes.zz:\n  a: 1\n", "`notes.zz`"),
    "a top-level scalar": (f"{CLEAN}escrow: 3\n", "`escrow`"),
    "risk": (f"{CLEAN}risk:\n  quorum: 2\n", "`risk.quorum`"),
    "a risk level": (
        f"{CLEAN}risk:\n  levels:\n    - {{name: low}}\n    - {{name: high, label: 'risk:high', approve_by_vote: true}}\n",
        "`risk.levels.approve_by_vote`",
    ),
    "land": (f"{CLEAN}land:\n  burst_budget: 9\n", "`land.burst_budget`"),
    "land.ci_affected": (
        f"{CLEAN}land:\n  ci_affected:\n    matrix: x\n",
        "`land.ci_affected.matrix`",
    ),
    "checks": (f"{CLEAN}  quarantine: x\n", "`checks.quarantine`"),
    "a branch entry's land": (
        f"{CLEAN}branches:\n  other:\n    land:\n      burst_budget: 9\n",
        "`land.burst_budget`",
    ),
}
COMMANDS: dict[str, list[str]] = {
    "check build": ["check", "build", "--issue", "12"],
    "check merge": ["check", "merge", "7"],
    "land": ["land", "7"],
    "record approval spec": ["record", "approval", "spec", "12"],
    "record approval plan": ["record", "approval", "plan", "12"],
    "record approval merge": ["record", "approval", "merge", "7", "--head", HEAD],
    "record approval --withdraw": [
        *("record", "approval", "merge", "7", "--head", HEAD, "--withdraw"),
    ],
    "record approval breakglass": [
        *("record", "approval", "breakglass", "7", "--head", HEAD, "--withdraw"),
    ],
    "record verdict": ["record", "verdict", "7", "REPORT"],
    "record checks": ["record", "checks", "--record"],
    "record checks <pr>": ["record", "checks", "7"],
}
REPORT = delta("", "0 blocker, 0 major, 0 minor")


@pytest.fixture(autouse=True)
def fresh() -> None:
    for cached in (approvals.default_base, approvals.unbased, approvals.differs):
        if clear := getattr(cached, "cache_clear", None):
            clear()
    approvals.DEPRECATED.clear()


@pytest.fixture
def acted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the command judged or wrote: each function that would is replaced by one that says so and stops there."""
    found: list[str] = []

    def stop(name: str) -> Any:
        def stopped(*_args: Any, **_kwargs: Any) -> Any:
            found.append(name)
            raise approvals.Refused(f"acted: {name}")

        return stopped

    for name in (
        *("unbuilt", "early_gaps", "host_takes_pre_land"),  # check build, check merge, land
        *(
            "approve",
            "label",
            "comment",
            "post_status",
            "post_review",
        ),  # the approvals and verdicts
        *("reusable", "run_local_ci", "publish"),  # local-ci
    ):
        monkeypatch.setattr(approvals, name, stop(name))
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.setattr(approvals, "refresh_own", lambda *_a, **_k: True)
    monkeypatch.setattr(approvals, "diff_lines", lambda _base, _head: {"app.py": [3]})
    monkeypatch.setattr(approvals, "settled_head", lambda _pr, _want: HEAD)
    return found


def based(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str, *, base: str = "main"
) -> None:
    """A clone whose `origin/<base>` holds `policy` and whose other branch holds CLEAN, PR #7 merging onto `base`."""
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    origin.mkdir()
    repo.mkdir()
    git_in(origin, "init", "-q", "--bare", "-b", "main")
    git_in(repo, "init", "-q", "-b", "main")
    for key, value in (("name", "t"), ("email", "t@t")):
        git_in(repo, "config", f"user.{key}", value)
    git_in(repo, "config", "commit.gpgsign", "false")
    git_in(repo, "remote", "add", "origin", str(origin))
    for branch in ("main", "dev"):
        git_in(repo, "switch", "-qC", branch)
        (repo / ".gatekeeper.yml").write_text(policy if branch == base else CLEAN)
        git_in(repo, "add", "-A")
        git_in(repo, "commit", "-qm", f"policy of {branch}", "--allow-empty")
        git_in(repo, "push", "-q", "origin", branch)
    git_in(repo, "remote", "set-head", "origin", "main")
    monkeypatch.chdir(repo)
    pr = pull() | {"baseRefName": base}
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "base_branch", lambda _n: base)
    monkeypatch.setattr(approvals, "land_base", lambda _pr: ([pr], base, 0))


def ran(name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    report = tmp_path / "report.md"
    report.write_text(REPORT)
    code = approvals.main([str(report) if a == "REPORT" else a for a in COMMANDS[name]])
    said = capsys.readouterr()
    return code, said.out + said.err


@pytest.mark.parametrize(
    "policy", [CLEAN, "min_pack: 0.37.0\n" + CLEAN, OWN], ids=["plain", "min_pack", "own"]
)
@pytest.mark.parametrize("command", COMMANDS)
def test_a_policy_this_gatekeeper_knows_lets_each_command_judge_or_record(
    command: str,
    policy: str,
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The refusals below stop something real: with nothing newer in the policy, the repo's own included, each command
    goes on to judge or write."""
    based(tmp_path, monkeypatch, policy)
    _, said = ran(command, tmp_path, capsys)
    assert len(acted) == 1, said
    assert "update the pack" not in said


@pytest.mark.parametrize("version", ["v0.37.195", "unversioned"])
@pytest.mark.parametrize("command", COMMANDS)
def test_min_pack_newer_than_this_gatekeeper_refuses_each_command_before_it_acts(
    command: str,
    version: str,
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(approvals, "pack_version", lambda: version)
    based(tmp_path, monkeypatch, FLOOR)
    code, said = ran(command, tmp_path, capsys)
    assert (code, acted) == (1, []), said
    assert (
        f".gatekeeper.yml needs gatekeeper v99.0.0 or newer (`min_pack`), and this one is {version}:"
        " update the pack\n"
    ) in said


@pytest.mark.parametrize("where", UNKNOWN)
@pytest.mark.parametrize("command", COMMANDS)
def test_an_unknown_gate_key_refuses_each_command_before_it_acts(
    command: str,
    where: str,
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    policy, key = UNKNOWN[where]
    based(tmp_path, monkeypatch, policy)
    code, said = ran(command, tmp_path, capsys)
    assert (code, acted) == (1, []), said
    assert key in said and "update the pack" in said and "merge main" not in said


@pytest.mark.parametrize("policy", [FLOOR, UNKNOWN["land"][0]], ids=["min_pack", "land"])
@pytest.mark.parametrize("command", [name for name, argv in COMMANDS.items() if "7" in argv])
def test_the_policy_of_the_prs_own_base_refuses_it_where_the_default_branchs_would_not(
    command: str,
    policy: str,
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    based(tmp_path, monkeypatch, policy, base="dev")
    code, said = ran(command, tmp_path, capsys)
    assert (code, acted) == (1, []), said
    assert "update the pack" in said


@pytest.mark.parametrize(
    ("policy", "key"),
    [
        ("verifier:\n  quorum: 2\n", "verifier.quorum"),
        ("select:\n  zz: 2\n", "select.zz"),
        ("issue_lint:\n  zz: 2\n", "issue_lint.zz"),
        ("tracker:\n  zz: {a: b}\n", "tracker.zz"),
        ("bot_lanes:\n  land:\n    paths: [uv.lock]\n    zz: 1\n", "bot_lanes.land.zz"),
    ],
)
def test_an_unknown_key_of_another_section_warns_and_each_command_goes_on(
    policy: str,
    key: str,
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    based(tmp_path, monkeypatch, CLEAN + policy)
    for command in ("check build", "check merge", "land", "record checks"):
        acted.clear()
        approvals.DEPRECATED.clear()  # as a run of its own
        _, said = ran(command, tmp_path, capsys)
        assert len(acted) == 1, said
        warned = [line for line in said.splitlines() if f"`{key}`" in line]
        assert len(warned) == 1 and warned[0].endswith("needs a newer pack; update the pack")


@pytest.mark.parametrize(
    ("running", "floor", "refused"),
    [
        ("v0.38.0", "0.38.0", False),
        ("v0.38.0", "v0.38.0", False),
        ("v0.38.0", "0.38.0-dev", False),  # the channel a release was tagged on
        ("v0.38.0-dev", "0.38.0", False),
        ("v0.38.0-next", "0.38.0", False),
        ("v0.38.0-alpha.2", "0.38.0", True),
        ("v0.37.9", "0.37.10", True),  # by number, never as text
        ("v0.37.10", "0.37.9", False),
        ("v0.38.0", "1.0.0", True),
        ("v1.0.0", "0.99.99", False),
        ("nightly", "0.1.0", True),
        ("unversioned", "0.0.1", True),
    ],
)
def test_the_floor_compares_releases_by_number(
    running: str, floor: str, refused: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "pack_version", lambda: running)
    policy = approvals.Policy(f"min_pack: {floor}\n{CLEAN}")
    if refused:
        with pytest.raises(approvals.Refused, match="update the pack") as said:
            approvals.settings(policy)
        assert f"needs gatekeeper v{floor.removeprefix('v')} or newer" in str(said.value)
    else:
        assert approvals.settings(policy) == {"gate": "true"}


@pytest.mark.parametrize("floor", ["0.38", "'0.38'", "latest", "", "[0.38.0]", "'0.38.0 '"])
def test_a_min_pack_that_is_no_release_is_refused(floor: str) -> None:
    with pytest.raises(approvals.Refused, match=r"`min_pack` must be a release such as `0\.38\.0`"):
        approvals.settings(approvals.Policy(f"min_pack: {floor}\n{CLEAN}"))


def test_min_pack_is_read_before_a_key_this_gatekeeper_calls_renamed() -> None:
    """A newer policy may spell a key as an old one was, so the version is the refusal that helps."""
    text = "min_pack: 99.0.0\nchecks: {gate: x, full: y}\n"
    for read in (approvals.base_copy, lambda t: approvals.settings(approvals.Policy(t))):
        with pytest.raises(approvals.Refused, match=r"needs gatekeeper v99\.0\.0"):
            read(text)


def test_min_pack_survives_the_reading_of_an_old_base_and_of_a_branch_entry() -> None:
    old = approvals.base_copy("min_pack: 0.37.0\nchecks: {gate: x}\n")
    assert approvals.settings(approvals.Policy(old)) == {"gate": "x"}
    entry = "min_pack: 0.37.0\nbranches:\n  dev:\n    checks: {full: y}\n"
    assert approvals.settings(approvals.targeted(approvals.Policy(entry), "dev")) == {"gate": "y"}


@pytest.mark.parametrize(
    "argv",
    [["check", "policy"], ["check", "setup"], ["auto-land", "7"], ["affected-tests", "--record"]],
    ids=" ".join,
)
def test_the_other_verbs_that_read_the_policy_refuse_it_too(
    argv: list[str],
    acted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`check policy` promises the refusal `land` prints; `auto-land` merges and `affected-tests --record` records."""
    based(tmp_path, monkeypatch, FLOOR)
    assert approvals.main(argv) == 1 and acted == []
    assert "needs gatekeeper v99.0.0 or newer" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("policy", "said"),
    [(FLOOR, "needs gatekeeper v99.0.0"), (UNKNOWN["land"][0], "`land.burst_budget`")],
)
def test_hold_still_stops_work_under_a_policy_too_new_for_it(
    policy: str,
    said: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    based(tmp_path, monkeypatch, policy)
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    held: list[int] = []

    def hold(number: int, *_: Any) -> int:
        approvals.project()  # as the first call of a port reads it
        held.append(number)
        return 0

    monkeypatch.setattr(approvals, "hold_verb", hold)
    assert approvals.main(["hold", "7"]) == 0 and held == [7]
    assert said in capsys.readouterr().err
    with pytest.raises(approvals.Refused):  # the next command in the process refuses again
        approvals.project()


def test_a_vendored_copy_with_no_manifest_refuses_a_policy_that_sets_min_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real script, copied as an install without `.claude-plugin/plugin.json` holds it."""
    based(tmp_path, monkeypatch, "min_pack: 0.0.1\n" + CLEAN)
    copy = tmp_path / "a/b/c/d/e/f/scripts"
    shutil.copytree(SCRIPTS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    done = subprocess.run(
        [sys.executable, str(copy / "gatekeeper.py"), "check", "policy"],
        capture_output=True,
        text=True,
        check=False,
        env={k: v for k, v in os.environ.items() if k != approvals.WORKING_TREE_POLICY},
    )
    assert done.returncode == 1, done.stderr
    assert re.search(
        r"needs gatekeeper v0\.0\.1 or newer .* unversioned: update the pack", done.stdout
    )
