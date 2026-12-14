from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "hygiene.py"
)
TODAY = "2026-11-25"


def run(home: Path, *args: str) -> subprocess.CompletedProcess:
    registry = home / "hosts.json"
    if registry.exists():
        args = ("--hosts-json", str(registry), *args)
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "--home", str(home), "--today", TODAY, *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
    )


def scan(home: Path, *args: str) -> tuple[int, dict]:
    if "--installed-cmd" not in args:  # a host is reached: it has nothing installed
        empty = home / "empty-installed.py"
        empty.write_text("print('{}')\n")
        repo = home / "empty-pack.git"
        if not repo.exists():
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        args += ("--pack-repo", str(repo), "--installed-cmd", f"{sys.executable} {empty}")
    r = run(home, "--json", *args)
    assert r.returncode in (0, 1), r.stderr
    return r.returncode, json.loads(r.stdout)


def old(path: Path, text: str = "x", days: int = 30) -> Path:
    path.write_text(text)
    ts = (date(2026, 11, 25) - date(1970, 1, 1)).days * 86400 - days * 86400
    os.utime(path, (ts, ts))
    return path


@pytest.fixture
def home(tmp_path):
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "tmp" / "loop" / "chief-of-staff.md").write_text("# Board\n")
    return tmp_path


def values(home: Path, text: str) -> None:
    (home / "cos.yml").write_text(text)


def hosts(home: Path, *online: str, offline: tuple[str, ...] = ()) -> None:
    """Omnigent's host registry rows for the scan, as `omnigent_agent.py hosts --json` prints them."""
    rows = [{"name": h, "host_id": f"id-{h}", "status": "online"} for h in online]
    rows += [{"name": h, "host_id": f"id-{h}", "status": "offline"} for h in offline]
    (home / "hosts.json").write_text(json.dumps({"hosts": rows}))


def test_clean_setup_exits_zero_and_reports_none(home):
    code, rep = scan(home)
    assert code == 0
    assert rep["board"] == rep["retention"] == rep["decisions"] == rep["not reached"] == []


def test_board_over_4kb_is_reported_and_never_rewritten(home):
    board = home / "tmp" / "loop" / "chief-of-staff.md"
    board.write_text("x" * 5000)
    before = (board.read_bytes(), board.stat().st_mtime_ns)
    code, rep = scan(home)
    assert code == 1
    assert "5000" not in rep["board"][0] and "4 KB" in rep["board"][0]
    assert (board.read_bytes(), board.stat().st_mtime_ns) == before
    assert not list(board.parent.glob("*archive*"))


def test_old_report_of_a_reaped_lead_is_archived(home):
    rep_dir = home / "tmp" / "loop"
    gone = old(rep_dir / "lead-1-report.md", "done")
    fresh = rep_dir / "lead-2-report.md"
    fresh.write_text("new")
    code, _ = scan(home)
    assert code == 1
    assert not gone.exists() and (rep_dir / "archive" / "lead-1-report.md").read_text() == "done"
    assert fresh.exists()


def test_report_a_registry_names_is_never_archived(home):
    rep_dir = home / "tmp" / "loop"
    live = old(rep_dir / "lead-live-report.md", "running")
    (rep_dir / "leads.registry").write_text(f"session-1={live}\tbrief.md\tfollow\n")
    _, rep = scan(home)
    assert live.exists() and not (rep_dir / "archive").exists()
    assert rep["retention"] == []


def test_report_a_managers_registry_or_state_names_is_never_archived(home):
    rep_dir = home / "tmp" / "loop"
    a = old(rep_dir / "managed-report.md")
    b = old(rep_dir / "state-report.md")
    (rep_dir / "repo-a-leads.registry").write_text(f"session-2={a.name}\n")
    (rep_dir / "leads.state.json").write_text(json.dumps({"session-3": {"report": b.name}}))
    values(home, "managers:\n  - {scope: [repo-a], registry: repo-a-leads.registry, board: b.md}\n")
    scan(home)
    assert a.exists() and b.exists()


def test_unreadable_registry_archives_nothing(home):
    rep_dir = home / "tmp" / "loop"
    f = old(rep_dir / "lead-1-report.md")
    reg = rep_dir / "leads.registry"
    reg.write_text("session-1=other.md\n")
    reg.chmod(0)
    if os.access(reg, os.R_OK):  # running as root: permissions do not apply
        reg.unlink()
        reg.mkdir()  # a directory in the registry's place cannot be read as a file
    _, rep = scan(home)
    assert f.exists() and "nothing archived" in rep["retention"][0]


def test_no_archive_reports_and_moves_nothing(home):
    f = old(home / "tmp" / "loop" / "lead-1-report.md")
    _, rep = scan(home, "--no-archive")
    assert f.exists() and "would archive" in rep["retention"][0]


def test_decisions_past_their_end_date_are_named_and_the_file_is_unchanged(home):
    text = (
        "budget:\n  weekly_limit: 100\n  until: 2026-01-31\n"
        "parked:\n  - {item: cleanup, until: 2026-06-01}\n  - {item: later, until: 2030-01-01}\n"
        "  - {item: open-ended}\n"
    )
    values(home, text)
    code, rep = scan(home)
    joined = "\n".join(rep["decisions"])
    assert code == 1
    assert "budget: ended 2026-01-31" in joined
    assert "cleanup" in joined and "later" not in joined
    assert "open-ended" in joined and "no end date" in joined
    assert (home / "cos.yml").read_text() == text


def make_pack_repo(root: Path, tags: list[str]) -> Path:
    repo = root / "pack.git"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    for cmd in (
        ["git", "init", "-q"],
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e.invalid",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        *(["git", "tag", t] for t in tags),
    ):
        subprocess.run(cmd, cwd=repo, check=True, env=env, capture_output=True)
    return repo


def installer(root: Path, versions: dict[str, dict]) -> str:
    """A command printing each host's installed versions; host `down` fails."""
    f = root / "installed.py"
    f.write_text(
        "import json, sys\n"
        f"v = {versions!r}\n"
        "h = sys.argv[1]\n"
        "sys.exit(3) if h not in v else print(json.dumps(v[h]))\n"
    )
    return f"{sys.executable} {f} {{host}}"


def test_pack_lag_names_any_package_behind_its_latest_release(home, tmp_path):
    pack = make_pack_repo(tmp_path, ["engineering-v0.2.0", "engineering-v0.10.0", "loop-v1.0.0"])
    hosts(home, "host-1")
    cmd = installer(tmp_path, {"host-1": {"engineering": "0.2.0", "loop": "1.0.0", "other": "1"}})
    code, rep = scan(home, "--pack-repo", str(pack), "--installed-cmd", cmd)
    assert code == 1
    assert rep["pack lag"] == ["host-1: engineering 0.2.0 is behind the release 0.10.0"]
    assert rep["not reached"] == []


def test_a_host_the_scan_did_not_reach_is_named(home, tmp_path):
    pack = make_pack_repo(tmp_path, ["engineering-v1.0.0"])
    hosts(home, "host-1", "down")
    cmd = installer(tmp_path, {"host-1": {"engineering": "1.0.0"}})
    code, rep = scan(home, "--pack-repo", str(pack), "--installed-cmd", cmd)
    assert code == 1  # a skipped host never looks like a clean one
    assert rep["pack lag"] == []
    assert len(rep["not reached"]) == 1 and rep["not reached"][0].startswith("down ")


def test_without_an_installed_command_every_host_is_not_reached(home):
    hosts(home, "host-1", "host-2")
    r = run(home, "--json")
    code, rep = r.returncode, json.loads(r.stdout)
    assert code == 1
    assert [h.split()[0] for h in rep["not reached"]] == ["host-1", "host-2"]


RULE = "A lead never merges its own change without the proof the gate asks for on the forge."


def test_setup_file_restating_a_pack_rule_is_reported(home, tmp_path):
    pack = tmp_path / "pack"
    (pack / "plug" / "skills" / "loop-skill").mkdir(parents=True)
    (pack / "plug" / "skills" / "loop-skill" / "SKILL.md").write_text(
        f"---\nname: loop-skill\n---\n\n# T\n\n{RULE} Short line.\n"
    )
    co = tmp_path / "checkouts"
    (co / "repo-a" / ".agents").mkdir(parents=True)
    (co / "repo-a" / ".agents" / "loop.md").write_text(f"- **{RULE.lower()}**\n")
    (co / "repo-a" / "CLAUDE.md").write_text("Our own rule: ship on Fridays.\n")
    values(home, "hygiene:\n  repos: [owner-a/repo-a, owner-a/repo-b]\n")
    code, rep = scan(home, "--pack", str(pack), "--checkouts", str(co))
    assert code == 1
    assert len(rep["restate"]) == 1
    assert ".agents/loop.md restates the loop-skill skill" in rep["restate"][0]
    assert [r.split()[0] for r in rep["not reached"]] == ["owner-a/repo-b"]


def _pack_with_rule(tmp_path: Path) -> Path:
    pack = tmp_path / "pack"
    (pack / "plug" / "skills" / "loop-skill").mkdir(parents=True)
    (pack / "plug" / "skills" / "loop-skill" / "SKILL.md").write_text(
        f"---\nname: loop-skill\n---\n\n# T\n\n{RULE} Short line.\n"
    )
    return pack


def test_board_standing_decisions_restating_a_pack_rule_are_reported(home, tmp_path):
    pack = _pack_with_rule(tmp_path)
    board = home / "tmp" / "loop" / "chief-of-staff.md"
    board.write_text(
        f"# Board\n\n## Standing decisions\n- {RULE.lower()}\n\n## Needs the owner\n- x\n"
    )
    code, rep = scan(home, "--pack", str(pack))
    assert code == 1
    assert (
        len(rep["restate"]) == 1
        and "board: Standing decisions restate the loop-skill" in rep["restate"][0]
    )


def test_board_standing_decisions_that_restate_nothing_are_not_reported(home, tmp_path):
    pack = _pack_with_rule(tmp_path)
    board = home / "tmp" / "loop" / "chief-of-staff.md"
    # the rule sits outside the standing decisions section, so it is not read
    board.write_text(
        f"# Board\n\n## Standing decisions\n- merge on green\n\n## Needs the owner\n- {RULE}\n"
    )
    code, rep = scan(home, "--pack", str(pack))
    assert code == 0 and rep["restate"] == []


def test_manager_node_file_copying_a_role_file_sentence_is_reported(home, tmp_path):
    """#2701: a role file's sentence copied into a manager node's AGENTS.md is reported."""
    pack = tmp_path / "pack"
    (pack / "plug" / "skills" / "loop-skill" / "roles").mkdir(parents=True)
    (pack / "plug" / "skills" / "loop-skill" / "roles" / "pm.md").write_text(f"# PM\n\n{RULE}\n")
    node = home / "projects" / "repo-a"
    node.mkdir(parents=True)
    (node / "AGENTS.md").write_text(f"- {RULE.lower()}\n")
    (node / "board.md").write_text("# Board\n")
    values(
        home,
        "managers:\n  - {scope: [repo-a], registry: r.registry, board: ../../projects/repo-a/board.md}\n",
    )
    code, rep = scan(home, "--pack", str(pack))
    assert code == 1
    assert len(rep["restate"]) == 1
    assert "manager node repo-a: AGENTS.md restates the loop-skill skill" in rep["restate"][0]


def test_values_with_no_hosts_reach_nothing_and_exit_zero(home):
    values(home, "hygiene:\n  repos: []\n")
    r = run(home)
    assert r.returncode == 0, r.stdout
    assert "## not reached\n- none" in r.stdout


def test_a_host_set_and_unreachable_is_still_reported(home):
    hosts(home, "host-1")
    r = run(home, "--json")
    assert r.returncode == 1 and json.loads(r.stdout)["not reached"] == ["host-1"]


def test_an_offline_host_is_not_reached_without_running_the_command(home, tmp_path):
    pack = make_pack_repo(tmp_path, ["engineering-v1.0.0"])
    hosts(home, "host-1", offline=("asleep",))
    cmd = installer(
        tmp_path, {"host-1": {"engineering": "1.0.0"}, "asleep": {"engineering": "0.1"}}
    )
    code, rep = scan(home, "--pack-repo", str(pack), "--installed-cmd", cmd)
    assert code == 1 and rep["pack lag"] == []
    assert rep["not reached"] == ["asleep (offline in Omnigent's host registry)"]


def test_an_unreadable_host_registry_is_not_reached(home):
    (home / "hosts.json").write_text("not json")
    code, rep = scan(home)
    assert code == 1
    assert len(rep["not reached"]) == 1 and rep["not reached"][0].startswith("hosts (")


def test_models_tiers_in_the_values_file_is_refused(home):
    values(home, "models:\n  tiers:\n    lead: model-a\n")
    r = run(home)
    assert r.returncode == 2 and "loop.yml `agents:`" in r.stderr


def test_the_values_file_is_the_only_source_of_settings(home):
    values(home, "hygiene:\n  board_max_kb: 100\n")
    r = run(home)
    assert r.returncode == 2 and "board_max_kb" in r.stderr


def test_pack_lag_reads_every_package_in_the_lock_transitive_ones_too(home, tmp_path):
    """#2706: a sibling the lock holds at an old ref is reported, not only the direct package."""
    pack = make_pack_repo(tmp_path, ["engineering-v1.0.0", "omnigent-v2.0.0"])
    hosts(home, "host-1")
    lock = tmp_path / "apm.lock.yaml"
    lock.write_text(
        "dependencies:\n- name: engineering\n  version: 1.0.0\n- name: omnigent\n  version: 1.0.0\n"
    )
    cmd = f"cat {lock}"
    code, rep = scan(home, "--pack-repo", str(pack), "--installed-cmd", cmd)
    assert code == 1
    assert rep["pack lag"] == ["host-1: omnigent 1.0.0 is behind the release 2.0.0"]


def _setup_wip_repo(home: Path, tmp_path: Path, *repos: str) -> tuple[Path, Path]:
    pack = tmp_path / "empty-pack"
    pack.mkdir(exist_ok=True)
    co = tmp_path / "checkouts"
    for r in repos:
        (co / r.rsplit("/", 1)[-1]).mkdir(parents=True, exist_ok=True)
    repo_list = ", ".join(repos)
    values(home, f"hygiene:\n  repos: [{repo_list}]\n")
    return pack, co


def test_wip_detects_all_four_drift_classes(home, tmp_path):
    """#4153: stalled draft PRs, orphaned claims, stale/closed In-Progress cards, 100%-closed epics."""
    pack, co = _setup_wip_repo(home, tmp_path, "org/app")
    wip_file = tmp_path / "wip.json"
    wip_file.write_text(
        json.dumps(
            {
                "org/app": {
                    "pull_requests": [
                        {
                            "number": 101,
                            "title": "Stalled draft",
                            "is_draft": True,
                            "updated_at": "2026-11-18T00:00:00Z",
                            "head_ref": "feat/101-stalled",
                        },
                        {
                            "number": 102,
                            "title": "Fresh draft",
                            "is_draft": True,
                            "updated_at": "2026-11-24T00:00:00Z",
                        },
                        {
                            "number": 104,
                            "title": "Exact boundary draft",
                            "is_draft": True,
                            "updated_at": "2026-11-22T00:00:00Z",
                        },
                        {
                            "number": 103,
                            "title": "Ready PR",
                            "is_draft": False,
                            "updated_at": "2026-11-10T00:00:00Z",
                            "body": "Closes #202",
                        },
                    ],
                    "issues": [
                        {
                            "number": 201,
                            "title": "Orphaned assigned issue",
                            "updated_at": "2026-11-19T00:00:00Z",
                            "assignees": ["dev"],
                        },
                        {
                            "number": 202,
                            "title": "Claimed but has open PR",
                            "updated_at": "2026-11-19T00:00:00Z",
                            "labels": ["status:in-progress"],
                        },
                        {
                            "number": 203,
                            "title": "Orphaned claim comment",
                            "updated_at": "2026-11-19T00:00:00Z",
                            "claim_comments": [
                                {"body": "Claim: https://example.invalid/c/dead-session"}
                            ],
                        },
                        {
                            "number": 301,
                            "title": "Done epic (GraphQL summary)",
                            "updated_at": "2026-11-24T00:00:00Z",
                            "sub_issues": {"total": 4, "completed": 4},
                        },
                        {
                            "number": 302,
                            "title": "Done epic (tasklist)",
                            "updated_at": "2026-11-24T00:00:00Z",
                            "body": "- [x] #10\n- [X] #11\n",
                        },
                        {
                            "number": 303,
                            "title": "In-progress epic",
                            "updated_at": "2026-11-24T00:00:00Z",
                            "sub_issues": {"total": 4, "completed": 3},
                        },
                    ],
                    "board_items": [
                        {
                            "number": 401,
                            "kind": "issue",
                            "title": "Closed but still In progress",
                            "status": "In progress",
                            "state": "CLOSED",
                            "updated_at": "2026-11-25T00:00:00Z",
                        },
                        {
                            "number": 402,
                            "kind": "issue",
                            "title": "Idle In progress item",
                            "status": "In progress",
                            "state": "OPEN",
                            "updated_at": "2026-11-15T00:00:00Z",
                        },
                        {
                            "number": 403,
                            "kind": "issue",
                            "title": "Done column closed item",
                            "status": "Done",
                            "state": "CLOSED",
                            "updated_at": "2026-11-15T00:00:00Z",
                        },
                    ],
                }
            }
        )
    )
    code, rep = scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(wip_file))
    assert code == 1
    assert rep["not reached"] == []
    joined = "\n".join(rep["wip"])
    assert "org/app PR #101 (draft, idle 7d, no active lead): Stalled draft" in joined
    assert "org/app PR #104 (draft, idle 3d, no active lead): Exact boundary draft" in joined
    assert "#102" not in joined and "#103" not in joined
    assert "org/app issue #201 (orphaned claim, idle 6d, no open PR or active lead)" in joined
    assert "#202" not in joined  # has open PR #103 closing it
    assert "org/app issue #203 (orphaned claim, idle 6d, no open PR or active lead)" in joined
    assert "org/app epic #301 (100% of 4 sub-issues closed, still open)" in joined
    assert "org/app epic #302 (100% of 2 sub-issues closed, still open)" in joined
    assert "#303" not in joined
    assert "org/app board item #401 (In progress on board, but closed)" in joined
    assert "org/app board item #402 (In progress on board, idle 10d, no active lead)" in joined
    assert "#403" not in joined


def test_wip_active_lead_suppresses_in_flight_items_but_reaped_state_does_not(home, tmp_path):
    pack, co = _setup_wip_repo(home, tmp_path, "org/app")
    rep_dir = home / "tmp" / "loop"
    (rep_dir / "leads.registry").write_text("live-sess=live.md\tbrief.md\tfollow\n")
    (rep_dir / "leads.state.json").write_text(
        json.dumps(
            {
                "live-sess": {"title": "Lead #101 feat/101-live", "issue": "#402"},
                "reaped-sess": {"title": "Lead #201"},
            }
        )
    )
    wip_file = tmp_path / "wip.json"
    wip_file.write_text(
        json.dumps(
            {
                "org/app": {
                    "pull_requests": [
                        {
                            "number": 101,
                            "title": "Active draft",
                            "is_draft": True,
                            "updated_at": "2026-11-10T00:00:00Z",
                            "head_ref": "feat/101-live",
                        }
                    ],
                    "issues": [
                        {
                            "number": 201,
                            "title": "Reaped lead claim",
                            "updated_at": "2026-11-10T00:00:00Z",
                            "claim_comments": [
                                {"body": "Claim: https://example.invalid/c/reaped-sess"}
                            ],
                        },
                        {
                            "number": 202,
                            "title": "Live lead claim",
                            "updated_at": "2026-11-10T00:00:00Z",
                            "claim_comments": [
                                {"body": "Claim: https://example.invalid/c/live-sess"}
                            ],
                        },
                    ],
                    "board_items": [
                        {
                            "number": 402,
                            "kind": "issue",
                            "title": "Live lead board item",
                            "status": "In progress",
                            "state": "OPEN",
                            "updated_at": "2026-11-10T00:00:00Z",
                        }
                    ],
                }
            }
        )
    )
    code, rep = scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(wip_file))
    assert code == 1
    assert len(rep["wip"]) == 1
    assert "org/app issue #201 (orphaned claim" in rep["wip"][0]


def test_wip_cmd_normalizes_graphql_and_reports_unreachable_repo(home, tmp_path):
    pack, co = _setup_wip_repo(home, tmp_path, "org/ok", "org/fail")
    cmd_script = tmp_path / "wip-cmd.py"
    graphql_snap = {
        "pullRequests": {
            "nodes": [
                {
                    "number": 55,
                    "title": "Old GraphQL draft",
                    "isDraft": True,
                    "updatedAt": "2026-11-10T00:00:00Z",
                    "headRefName": "feat/55",
                    "body": "",
                    "closingIssuesReferences": {"nodes": []},
                }
            ]
        },
        "issues": {"nodes": []},
        "projectsV2": {"nodes": []},
    }
    cmd_script.write_text(
        "import json, sys\n"
        f"snap = {graphql_snap!r}\n"
        "if sys.argv[1] == 'org/ok': print(json.dumps(snap))\n"
        "else: sys.stderr.write('boom\\n'); sys.exit(1)\n"
    )
    code, rep = scan(
        home,
        "--pack",
        str(pack),
        "--checkouts",
        str(co),
        "--wip-cmd",
        f"{sys.executable} {cmd_script} {{repo}}",
    )
    assert code == 1
    assert rep["wip"] == ["org/ok PR #55 (draft, idle 15d, no active lead): Old GraphQL draft"]
    assert rep["not reached"] == ["org/fail (boom)"]


def test_wip_negative_stale_days_exits_two(home):
    r = run(home, "--stale-days", "-1")
    assert r.returncode == 2 and "--stale-days" in r.stderr


def test_wip_truncated_graphql_page_is_reported_in_not_reached(home, tmp_path):
    """M1: a truncated GraphQL connection never looks clean."""
    pack, co = _setup_wip_repo(home, tmp_path, "org/big")
    cmd_script = tmp_path / "wip-trunc.py"
    snap = {
        "pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": []},
        "issues": {"pageInfo": {"hasNextPage": True}, "nodes": []},
        "projectsV2": {"pageInfo": {"hasNextPage": False}, "nodes": []},
    }
    cmd_script.write_text(f"import json; print(json.dumps({snap!r}))\n")
    code, rep = scan(
        home,
        "--pack",
        str(pack),
        "--checkouts",
        str(co),
        "--wip-cmd",
        f"{sys.executable} {cmd_script} {{repo}}",
    )
    assert code == 1
    assert rep["wip"] == []
    assert rep["not reached"] == ["org/big (truncated: issues has more than one page)"]


def test_wip_malformed_counts_and_short_branch_and_empty_repos(home, tmp_path):
    """m1, m2, m4: malformed sub_issues goes to not reached, short head_ref uses token boundaries, empty repos flagged."""
    # m4: --wip with no hygiene.repos configured
    code0, rep0 = scan(home, "--wip")
    assert code0 == 1
    assert rep0["not reached"] == ["wip (no hygiene.repos configured)"]

    # m1 + m2
    pack, co = _setup_wip_repo(home, tmp_path, "org/bad", "org/branch")
    (home / "tmp" / "loop" / "leads.registry").write_text("abc=/r/prefix-report.md\n")
    wip_file = tmp_path / "wip-edge.json"
    wip_file.write_text(
        json.dumps(
            {
                "org/bad": {
                    "issues": [
                        {
                            "number": 1,
                            "title": "bad",
                            "updated_at": "2026-11-01T00:00:00Z",
                            "sub_issues": {"total": "x", "completed": "y"},
                        }
                    ]
                },
                "org/branch": {
                    "pull_requests": [
                        {
                            "number": 9,
                            "title": "Short branch draft",
                            "is_draft": True,
                            "updated_at": "2026-11-01T00:00:00Z",
                            "head_ref": "fix",
                        }
                    ]
                },
            }
        )
    )
    code, rep = scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(wip_file))
    assert code == 1
    assert any(r.startswith("org/bad (") for r in rep["not reached"])
    assert rep["wip"] == ["org/branch PR #9 (draft, idle 24d, no active lead): Short branch draft"]
