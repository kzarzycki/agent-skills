from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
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
    assert rep["not reached"] == ["org/big (truncated: issues has more pages)"]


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


# WIP blind spots (#5035) -----------------------------------------------------------------------

OLD, FRESH = "2026-11-10T00:00:00Z", "2026-11-25T00:00:00Z"
LINK = "https://agents.example.invalid/c/"


def wip(home: Path, tmp_path: Path, snapshot: dict, *args: str) -> dict:
    """The report of a scan of ``org/app`` holding ``snapshot``."""
    pack, co = _setup_wip_repo(home, tmp_path, "org/app")
    f = tmp_path / "wip.json"
    f.write_text(json.dumps({"org/app": snapshot}))
    return scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(f), *args)[1]


def status_cmd(tmp_path: Path, **states: str) -> tuple[str, str]:
    """``--session-status-cmd`` answering from ``states``; a session not in it fails the lookup."""
    f = tmp_path / "status.py"
    f.write_text(
        f"import sys\ns = {states!r}.get(sys.argv[1])\nprint(s) if s else sys.exit('server down')\n"
    )
    return "--session-status-cmd", f"{sys.executable} {f} {{session}}"


def claimed(*bodies: str, updated: str = FRESH, number: int = 7) -> dict:
    return {
        "number": number,
        "title": "Claimed",
        "updated_at": updated,
        "claim_comments": [{"body": b} for b in bodies],
    }


def claim(sid: str) -> str:
    return f"Assigned: @dev\n\n<details>\n\nBy: claim\nSession: {LINK}{sid}\n\n</details>"


FAKE_GH = """\
import json, os, sys
args = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
typed = {a.split("=", 1)[0] for flag, a in zip(sys.argv, sys.argv[1:]) if flag == "-F"}
if any(args.get(k, "false") != "false" or (k in args and k not in typed) for k in ("prs", "issues", "boards")):
    sys.exit("a Boolean variable needs -F and a JSON value")
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps({k: v for k, v in args.items() if k != "query"}) + "\\n")
last, fail = int(os.environ["GH_PAGES"]), os.environ.get("GH_FAIL_AFTER")

def conn(after, node):
    page = int(after or 1)
    if fail and page > int(fail):
        sys.exit("HTTP 502")
    return {"pageInfo": {"hasNextPage": page < last, "endCursor": str(page + 1)}, "nodes": [node(page)]}

old = "2026-11-10T00:00:00Z"
def item(p):
    return {"fieldValueByName": {"name": "In progress"}, "session": None, "content": {
        "__typename": "Issue", "number": 300 + p, "title": "b", "state": "OPEN", "updatedAt": old,
        "repository": {"nameWithOwner": "org/app"}}}
if "id" in args:
    data = {"node": {"items": conn(args.get("after"), item)}}
else:
    repo = {}
    if args.get("prs") != "false":
        repo["pullRequests"] = conn(args.get("prAfter"), lambda p: {
            "number": 100 + p, "title": "p", "isDraft": True, "updatedAt": old, "body": f"Closes #{200 + p}"})
    if args.get("issues") != "false":
        repo["issues"] = conn(args.get("issueAfter"), lambda p: {
            "number": 200 + p, "title": "i", "updatedAt": old, "assignees": {"nodes": [{"login": "dev"}]}})
    if args.get("boards") != "false":
        repo["projectsV2"] = {"nodes": [{"id": "P1", "items": conn(None, item)}]}
    data = {"repository": repo}
print(json.dumps({"data": data}))
"""


def gh_scan(home: Path, tmp_path: Path, monkeypatch, pages: int, **env: str) -> tuple[dict, list]:
    """A real ``--wip`` run against a fake ``gh`` whose every connection has ``pages`` pages."""
    pack, co = _setup_wip_repo(home, tmp_path, "org/app")
    bin_dir, log = tmp_path / "bin", tmp_path / "gh.log"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(f"#!{sys.executable}\n{FAKE_GH}")
    gh.chmod(0o755)
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    given = {"GH_PAGES": str(pages), "GH_LOG": str(log), **env}
    real = subprocess.run

    def with_env(cmd, **kw):
        if "env" in kw:
            kw["env"] = {**kw["env"], "PATH": path, **given}
        return real(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", with_env)
    rep = scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip")[1]
    return rep, [json.loads(line) for line in log.read_text().splitlines()]


def test_wip_reads_every_page_of_every_connection(home, tmp_path, monkeypatch):
    rep, calls = gh_scan(home, tmp_path, monkeypatch, pages=3)
    joined = "\n".join(rep["wip"])
    assert rep["not reached"] == []
    assert [n for n in (101, 102, 103) if f"PR #{n} " not in joined] == []
    assert [n for n in (301, 302, 303) if f"board item #{n} " not in joined] == []
    assert "orphaned claim" not in joined  # each issue is closed by the PR on its page
    assert [c["issues"] for c in calls if "prAfter" in c] == ["false", "false"]
    assert len(calls) == 1 + 2 * 3  # one first page for all, then two more per connection


def test_wip_stops_at_ten_pages_and_says_so(home, tmp_path, monkeypatch):
    rep, calls = gh_scan(home, tmp_path, monkeypatch, pages=11)
    assert rep["not reached"] == [
        "org/app (truncated: pullRequests, issues, board_items has more pages)"
    ]
    assert "PR #110 " in "\n".join(rep["wip"]) and "PR #111 " not in "\n".join(rep["wip"])
    assert len(calls) == 1 + 9 * 3


def test_wip_ten_pages_are_not_truncated(home, tmp_path, monkeypatch):
    rep, _ = gh_scan(home, tmp_path, monkeypatch, pages=10)
    assert rep["not reached"] == [] and len(rep["wip"]) == 20


def test_wip_a_failed_later_page_keeps_the_pages_read_and_reports_truncated(
    home, tmp_path, monkeypatch
):
    rep, _ = gh_scan(home, tmp_path, monkeypatch, pages=3, GH_FAIL_AFTER="2")
    assert "PR #102 " in "\n".join(rep["wip"])
    assert rep["not reached"] == [
        "org/app (truncated: pullRequests, issues, board_items has more pages)"
    ]


def epic(*open_subs: dict, total: int | None = None) -> dict:
    total = 2 + len(open_subs) if total is None else total
    return {
        "number": 50,
        "title": "Epic",
        "updated_at": FRESH,
        "sub_issues": {"total": total, "completed": 2, "open": list(open_subs)},
    }


def test_wip_partial_epic_with_every_open_sub_issue_stalled_is_reported(home, tmp_path):
    subs = [{"number": 11, "updated_at": OLD}, {"number": 12, "updated_at": OLD, "repo": "org/lib"}]
    assert wip(home, tmp_path, {"issues": [epic(*subs)]})["wip"] == [
        (
            "org/app epic #50 (2 of 4 sub-issues closed, every open one idle 3d or more with no open PR"
            " or active lead: #11, org/lib#12): Epic"
        )
    ]


@pytest.mark.parametrize(
    "case",
    ["fresh sub", "closing PR", "registry lead", "lead by comment", "uncounted", "none done"],
)
def test_wip_partial_epic_that_still_moves_is_not_reported(home, tmp_path, case):
    first, second = {"number": 11, "updated_at": OLD}, {"number": 12, "updated_at": OLD}
    snap: dict = {"issues": [epic(first, second)]}
    if case == "fresh sub":
        second["updated_at"] = FRESH
    elif case == "closing PR":
        snap["pull_requests"] = [{"number": 1, "body": "Fixes #12"}]
    elif case == "registry lead":
        (home / "tmp/loop/leads.registry").write_text("s1=lead #12.md\n")
    elif case == "lead by comment":
        (home / "tmp/loop/leads.registry").write_text("s1=lead.md\n")
        snap["issues"].append(claimed(claim("s1"), number=12))
    elif case == "uncounted":  # an open sub-issue the snapshot does not list may be the moving one
        snap["issues"] = [epic(first, second, total=5)]
    else:
        snap["issues"][0]["sub_issues"].update(total=2, completed=0)
    assert wip(home, tmp_path, snap)["wip"] == []


def test_wip_partial_tasklist_epic_reads_its_unchecked_issues(home, tmp_path):
    parent = {"number": 60, "title": "List", "updated_at": FRESH}
    parent["body"] = "- [x] #10\n- [ ] #11 after #10\n"
    sub = {"number": 11, "title": "s", "updated_at": OLD}
    assert len(wip(home, tmp_path, {"issues": [parent, sub]})["wip"]) == 1
    sub["updated_at"] = FRESH
    assert wip(home, tmp_path, {"issues": [parent, sub]})["wip"] == []


def test_wip_graphql_sub_issues_keep_only_the_open_ones(home, tmp_path):
    def sub(number: int, state: str) -> dict:
        repo = {"nameWithOwner": "org/app"}
        return {"number": number, "state": state, "updatedAt": OLD, "repository": repo}

    node = {"number": 50, "title": "Epic", "updatedAt": FRESH}
    node["subIssuesSummary"] = {"total": 2, "completed": 1}
    node["subIssues"] = {"nodes": [sub(10, "CLOSED"), sub(11, "OPEN")]}
    (line,) = wip(home, tmp_path, {"pullRequests": {}, "issues": {"nodes": [node]}})["wip"]
    assert "(1 of 2 sub-issues closed" in line and "active lead: #11)" in line


@pytest.mark.parametrize("state", ["archived", "missing"])
def test_wip_a_claim_of_a_dead_session_is_reported_at_once(home, tmp_path, state):
    rep = wip(home, tmp_path, {"issues": [claimed(claim("s1"))]}, *status_cmd(tmp_path, s1=state))
    assert rep["wip"] == [
        f"org/app issue #7 (dead-session claim: session s1 {state}, no open PR or active lead): Claimed"
    ]


@pytest.mark.parametrize(
    ("bodies", "states"),
    [
        ([claim("live")], {"live": "running"}),
        ([claim("live")], {"live": "idle"}),
        (
            [claim("dead"), f"Handover: @dev\n\nFrom: {LINK}dead\nSession: {LINK}live"],
            {"live": "idle"},
        ),
        ([claim("dead"), f"Resumed.\nSession: {LINK}live"], {"live": "idle"}),
        ([claim("dead"), f"Released: @dev\n\nSession: {LINK}dead"], {}),
        ([claim("dead"), f"I read {LINK}dead"], {"dead": "idle"}),
        ([f"I read {LINK}dead"], {}),
    ],
    ids=["running", "idle", "handover", "later session", "released", "idle claim", "mention"],
)
def test_wip_a_fresh_claim_no_dead_session_holds_is_not_reported(home, tmp_path, bodies, states):
    cmd = status_cmd(tmp_path, **{"dead": "archived", **states})
    assert wip(home, tmp_path, {"issues": [claimed(*bodies)]}, *cmd)["wip"] == []


def test_wip_a_handover_to_a_dead_session_is_reported(home, tmp_path):
    bodies = claim("live"), f"Handover: @dev\n\nFrom: {LINK}live\nSession: {LINK}dead"
    cmd = status_cmd(tmp_path, live="idle", dead="archived")
    (line,) = wip(home, tmp_path, {"issues": [claimed(*bodies)]}, *cmd)["wip"]
    assert "session dead archived" in line and "live" not in line


def test_wip_a_dead_claim_with_a_closing_pr_or_an_active_lead_is_not_reported(home, tmp_path):
    cmd = status_cmd(tmp_path, s1="archived")
    snap = {"issues": [claimed(claim("s1"))], "pull_requests": [{"number": 1, "body": "Closes #7"}]}
    assert wip(home, tmp_path, snap, *cmd)["wip"] == []
    (home / "tmp/loop/leads.registry").write_text("s2=lead #7.md\n")
    assert wip(home, tmp_path, {"issues": snap["issues"]}, *cmd)["wip"] == []


def test_wip_an_old_claim_of_a_running_session_is_not_orphaned(home, tmp_path):
    snap = {"issues": [claimed(claim("s1"), updated=OLD)]}
    assert wip(home, tmp_path, snap, *status_cmd(tmp_path, s1="running"))["wip"] == []
    (line,) = wip(home, tmp_path, snap, *status_cmd(tmp_path, s1="idle"))["wip"]
    assert "orphaned claim, idle 15d" in line


def test_wip_a_failed_lookup_falls_back_to_age_and_is_named(home, tmp_path):
    issues = [claimed(claim("s1")), claimed(claim("s2"), updated=OLD, number=8)]
    rep = wip(home, tmp_path, {"issues": issues}, *status_cmd(tmp_path))
    assert len(rep["wip"]) == 1 and "issue #8 (orphaned claim, idle 15d" in rep["wip"][0]
    assert rep["not reached"] == ["session s1 (server down)", "session s2 (server down)"]


def test_wip_a_down_server_is_asked_three_times_not_once_per_claim(home, tmp_path):
    issues = [claimed(claim(f"s{n}"), number=n) for n in range(1, 9)]
    rep = wip(home, tmp_path, {"issues": issues}, *status_cmd(tmp_path))
    assert rep["wip"] == [] and len(rep["not reached"]) == 3


def board_item(**over: str) -> dict:
    item = {"number": 7, "kind": "issue", "title": "Card", "status": "In progress"}
    return {**item, "updated_at": FRESH, "repo": "org/app", **over}


def test_wip_an_in_progress_item_of_a_dead_session_is_reported_once(home, tmp_path):
    cmd = status_cmd(tmp_path, s1="archived")
    snap: dict = {"board_items": [board_item(session=f"{LINK}s1")]}
    dead = (
        "(In progress on board, dead-session claim: session s1 archived, no open PR or active lead)"
    )
    assert wip(home, tmp_path, snap, *cmd)["wip"] == [f"org/app board item #7 {dead}: Card"]
    # the issue's own line already names the session
    snap["issues"] = [claimed(claim("s1"))]
    (line,) = wip(home, tmp_path, snap, *cmd)["wip"]
    assert line.startswith("org/app issue #7 (dead-session claim")


def test_wip_graphql_board_item_of_a_merged_pr_is_reported(home, tmp_path):
    content = {"__typename": "PullRequest", "number": 9, "title": "Card", "prState": "MERGED"}
    item = {"fieldValueByName": {"name": "In progress"}, "content": content}
    snap = {"pullRequests": {}, "projectsV2": {"nodes": [{"items": {"nodes": [item]}}]}}
    assert wip(home, tmp_path, snap)["wip"] == [
        "org/app board item #9 (In progress on board, but merged): Card"
    ]


def test_wip_an_in_progress_item_that_is_covered_is_not_reported(home, tmp_path):
    cmd = status_cmd(tmp_path, s1="archived", s2="running")
    for item, prs in (
        (board_item(session=f"{LINK}s1"), [{"number": 1, "closing_issues": [7]}]),
        (board_item(session=f"{LINK}s1", repo="org/other"), []),
        (board_item(session=f"{LINK}s1", kind="pullrequest"), []),
        (board_item(session=f"{LINK}s2", updated_at=OLD), []),
    ):
        snap = {"board_items": [item], "pull_requests": prs}
        assert wip(home, tmp_path, snap, *cmd)["wip"] == [], item


@pytest.mark.parametrize("body", ["Refs #7", "Out of Scope: #7", "Ref #7", "prefix #7"])
def test_wip_a_passing_mention_does_not_link_a_pr(home, tmp_path, body):
    snap = {"issues": [claimed(claim("s1"), updated=OLD)]}
    snap["pull_requests"] = [{"number": 1, "body": body}]
    (line,) = wip(home, tmp_path, snap)["wip"]
    assert "issue #7 (orphaned claim" in line


@pytest.mark.parametrize("body", ["Closes #7", "closed: #7", "Fixes #7", "fix #7", "Resolves #7"])
def test_wip_a_closing_keyword_links_a_pr(home, tmp_path, body):
    snap = {"issues": [claimed(claim("s1"), updated=OLD)]}
    snap["pull_requests"] = [{"number": 1, "body": body}]
    assert wip(home, tmp_path, snap)["wip"] == []


@pytest.fixture
def server():
    """A loopback stand-in for the agent server: ``routes`` maps a path to (status, JSON body)."""
    routes: dict[str, tuple[int, object]] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            code, body = routes.get(self.path, (404, {"error": "not found"}))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *a: object) -> None:
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", routes
    httpd.shutdown()
    httpd.server_close()


def test_wip_asks_the_setups_server_for_its_own_sessions_only(home, tmp_path, server):
    url, routes = server
    hosts(home)
    routes["/v1/sessions/arch"] = (200, {"archived": True, "status": "idle"})
    routes["/v1/sessions/live"] = (200, {"archived": False, "status": "running"})
    routes["/v1/sessions/err"] = (500, {"error": "boom"})
    issues = [
        claimed(f"Assigned: @dev\nSession: {base}/c/{sid}", number=n)
        for n, base, sid in (
            (1, url, "arch"),
            (2, url, "gone"),
            (3, url, "live"),
            (4, url, "err"),
            (5, "https://other.example.invalid", "gone2"),
        )
    ]
    pack, co = _setup_wip_repo(home, tmp_path, "org/app")
    values(home, f"server: {url}\nhygiene:\n  repos: [org/app]\n")
    f = tmp_path / "wip.json"
    f.write_text(json.dumps({"org/app": {"issues": issues}}))
    rep = scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(f))[1]
    assert [line.split(", no open PR")[0] for line in rep["wip"]] == [
        "org/app issue #1 (dead-session claim: session arch archived",
        "org/app issue #2 (dead-session claim: session gone missing",
    ]
    assert rep["not reached"] == ["session err (HTTP 500: boom)"]


# watchdog (#5035) ------------------------------------------------------------------------------

NOW = ("--now", "2026-11-25T12:00:00+00:00")


def tasks(tmp_path: Path, **states: str) -> tuple[str, str]:
    f = tmp_path / "tasks.json"
    rows = [{"id": f"id-{n}", "name": n, "state": s} for n, s in states.items()]
    f.write_text(json.dumps({"scheduled_tasks": rows}))
    return "--tasks-json", str(f)


@pytest.mark.parametrize(("hours", "stale"), [(1, False), (36, False), (37, True)])
def test_watchdog_reports_a_hygiene_report_over_36_hours_old(home, tmp_path, hours, stale):
    report = tmp_path / "nightly.md"
    report.write_text("x")
    written = 1795608000 - hours * 3600  # NOW less the age
    os.utime(report, (written, written))
    code, rep = scan(home, *NOW, "--report-file", str(report))
    want = [f"nightly.md: the hygiene report is {hours}h old, over 36h"] if stale else []
    assert (code, rep["watchdog"]) == (int(stale), want)


def test_watchdog_reports_a_missing_report(home, tmp_path):
    (line,) = scan(home, "--report-file", str(tmp_path / "none.md"))[1]["watchdog"]
    assert line.startswith("none.md: no hygiene report there")


def test_watchdog_reports_a_required_task_that_is_paused_or_gone(home, tmp_path):
    fixture = tasks(tmp_path, nightly="active", sweep="paused", other="paused")
    need = [a for n in ("nightly", "id-sweep", "lost") for a in ("--require-task", n)]
    code, rep = scan(home, *fixture, *need)
    assert (code, rep["not reached"]) == (1, [])
    assert rep["watchdog"] == [
        "required task 'id-sweep' is paused",
        "required task 'lost' is not among the scheduled tasks",
    ]
    assert scan(home, *fixture, "--require-task", "nightly")[0] == 0


def test_watchdog_reads_the_tasks_from_the_server_or_says_it_could_not(home, server):
    url, routes = server
    hosts(home)
    need = ("--require-task", "nightly")
    assert scan(home, *need)[1]["not reached"] == [
        "scheduled tasks (no server set and no --tasks-json)"
    ]
    values(home, f"server: {url}\n")
    routes["/v1/scheduled-tasks"] = (200, {"data": [{"name": "nightly", "state": "paused"}]})
    assert scan(home, *need)[1]["watchdog"] == ["required task 'nightly' is paused"]
    routes["/v1/scheduled-tasks"] = (401, {"error": "no"})
    rep = scan(home, *need)[1]
    assert (rep["watchdog"], rep["not reached"]) == ([], ["scheduled tasks (HTTP 401)"])


# untracked epics and closed board references (#5045) --------------------------------------------

IDLE_30, IDLE_29 = "2026-10-26T00:00:00Z", "2026-10-27T00:00:00Z"


def idle_epic(**over: object) -> dict:
    subs = {"total": 1, "completed": 0, "open": [{"number": 11, "updated_at": IDLE_30}]}
    return {"number": 50, "title": "Epic", "updated_at": IDLE_30, "sub_issues": subs, **over}


def test_untracked_epic_idle_for_30_days_is_reported(home, tmp_path):
    snap = {"issues": [idle_epic()], "board_items": [board_item(repo="org/other", number=50)]}
    line = "org/app epic #50 (untracked: on no project board, idle 30d, {} sub-issues closed): Epic"
    assert wip(home, tmp_path, snap)["wip"] == [line.format("0 of 1")]
    # the label alone makes an epic, and an unchecked item whose issue is closed holds nothing back
    for body, count in (("", "0 of 0"), ("- [ ] #12", "0 of 1")):
        snap["issues"] = [idle_epic(sub_issues={}, labels=["epic"], body=body)]
        assert wip(home, tmp_path, snap)["wip"] == [line.format(count)]


@pytest.mark.parametrize(
    "over",
    [
        {"updated_at": IDLE_29},
        {"sub_issues": {"total": 1, "open": [{"number": 11, "updated_at": IDLE_29}]}},
        {"labels": ["needs-owner"]},
        {"labels": ["Parked"]},
        {"sub_issues": {}},
    ],
    ids=["29 days", "moving sub-issue", "needs-owner", "parked label", "no epic"],
)
def test_untracked_epic_exemptions_on_the_issue(home, tmp_path, over):
    snap = {"issues": [idle_epic(**over)], "board_items": []}
    assert wip(home, tmp_path, snap)["wip"] == []


@pytest.mark.parametrize(
    "extra",
    [
        {"board_items": [board_item(number=50, status="Backlog")]},
        {"truncated": ["board_items"]},
        {"truncated": ["projectsV2"]},
        {"pull_requests": [{"number": 1, "body": "Closes #50"}]},
    ],
    ids=["on the board", "board cut short", "projects cut short", "closing PR"],
)
def test_untracked_epic_exemptions_around_the_issue(home, tmp_path, extra):
    assert wip(home, tmp_path, {"issues": [idle_epic()], "board_items": [], **extra})["wip"] == []


def test_untracked_epic_needs_a_snapshot_that_holds_the_board(home, tmp_path):
    assert wip(home, tmp_path, {"issues": [idle_epic()]})["wip"] == []


def test_untracked_epic_that_is_partly_done_gets_only_the_stalled_line(home, tmp_path):
    subs = {"total": 2, "completed": 1, "open": [{"number": 11, "updated_at": IDLE_30}]}
    (line,) = wip(home, tmp_path, {"issues": [idle_epic(sub_issues=subs)], "board_items": []})[
        "wip"
    ]
    assert "every open one idle" in line


def scan_values(home: Path, tmp_path: Path, text: str, snapshots: dict) -> list[str]:
    """The ``wip`` findings of a scan with ``text`` as the values file."""
    pack, co = _setup_wip_repo(home, tmp_path, *snapshots)
    values(home, text)
    f = tmp_path / "wip.json"
    f.write_text(json.dumps(snapshots))
    return scan(home, "--pack", str(pack), "--checkouts", str(co), "--wip-json", str(f))[1]["wip"]


@pytest.mark.parametrize(
    ("item", "parked"),
    [("epic #50", True), ("org/app#50", True), ("org/other#50", False), ("epic #5", False)],
)
def test_untracked_epic_a_parked_entry_names_is_exempt(home, tmp_path, item, parked):
    text = f"hygiene: {{repos: [org/app]}}\nparked: [{{item: '{item}', until: 2027-01-01}}]\n"
    snap = {"org/app": {"issues": [idle_epic()], "board_items": []}}
    assert (scan_values(home, tmp_path, text, snap) == []) is parked


OPEN_ONE = {"issues": [{"number": 1, "title": "Open", "updated_at": FRESH}]}
OPEN_ONE["pull_requests"] = [{"number": 2, "title": "Open PR"}]


def test_board_ref_to_what_is_no_longer_open_is_reported(home, tmp_path):
    (home / "tmp/loop/chief-of-staff.md").write_text(
        "# Board\nDoing #1, (#2), #9 and #9 again, org/app#8, app#7, org/other#6, sub/app-x#5\n"
        "- [ ] https://github.com/org/app/pull/4\n- [x] #3\n"
        "## Standing decisions\nAs #10 says\n## Next\n#11\n"
    )
    assert wip(home, tmp_path, OPEN_ONE)["wip"] == [
        "chief-of-staff.md names what is no longer open in org/app: #4, #7, #8, #9, #11"
    ]


@pytest.mark.parametrize(
    "snapshot",
    [
        {**OPEN_ONE, "truncated": ["issues"]},
        {**OPEN_ONE, "truncated": ["pullRequests"]},
        {"issues": []},
        {"pull_requests": []},
    ],
    ids=["issues cut", "PRs cut", "no PRs", "no issues"],
)
def test_board_ref_is_not_judged_on_part_of_a_repo(home, tmp_path, snapshot):
    (home / "tmp/loop/chief-of-staff.md").write_text("#9\n")
    assert wip(home, tmp_path, snapshot)["wip"] == []


def test_board_ref_with_no_repo_counts_only_where_one_repo_is_possible(home, tmp_path):
    (home / "tmp/loop/chief-of-staff.md").write_text("#9 and lib#8\n")
    (home / "app.md").write_text("#7\n")
    text = (
        "hygiene: {repos: [org/app, org/lib]}\n"
        f"managers: [{{scope: [org/app], registry: a.registry, board: {home / 'app.md'}}}]\n"
    )
    assert scan_values(home, tmp_path, text, {"org/app": OPEN_ONE, "org/lib": OPEN_ONE}) == [
        "chief-of-staff.md names what is no longer open in org/lib: #8",
        "app.md names what is no longer open in org/app: #7",
    ]
