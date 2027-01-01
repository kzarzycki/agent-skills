"""Unit tests for hierarchy_repair.py and hierarchy-repair.yml (#5777)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "github-tracker" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("hierarchy_repair", SCRIPTS / "hierarchy_repair.py")
assert SPEC and SPEC.loader
hr = importlib.util.module_from_spec(SPEC)
sys.modules["hierarchy_repair"] = hr
SPEC.loader.exec_module(hr)


class FakeTracker:
    def __init__(self, issues: dict[int, dict[str, Any]]) -> None:
        self.issues = {k: dict(v) for k, v in issues.items()}
        self.links: list[tuple[int, int]] = []
        self.created_inboxes: list[dict[str, Any]] = []
        self._next_number = max(self.issues, default=100) + 1

    def get_issue(self, number: int) -> dict[str, Any] | None:
        return self.issues.get(number)

    def list_inbox_issues(self, label: str) -> list[dict[str, Any]]:
        low = label.lower()
        return [
            item
            for item in self.issues.values()
            if str(item.get("state") or "").upper() == "OPEN"
            and not item.get("is_pr")
            and low in {lbl.lower() for lbl in item.get("labels") or ()}
        ]

    def link_sub_issue(self, parent_number: int, child_id: int) -> None:
        self.links.append((parent_number, child_id))

    def create_inbox_issue(self, title: str, body: str, label: str) -> dict[str, Any]:
        num = self._next_number
        self._next_number += 1
        created = {
            "id": num * 1000,
            "number": num,
            "state": "OPEN",
            "is_pr": False,
            "title": title,
            "body": body,
            "labels": [label],
            "issue_type": None,
            "parent_number": None,
            "sub_issues_total": 0,
        }
        self.issues[num] = created
        self.created_inboxes.append(created)
        return created


def _issue(
    number: int,
    *,
    body: str = "",
    state: str = "OPEN",
    labels: list[str] | None = None,
    issue_type: str | None = None,
    parent_number: int | None = None,
    sub_issues_total: int = 0,
    is_pr: bool = False,
) -> dict[str, Any]:
    return {
        "id": number * 100,
        "number": number,
        "state": state,
        "is_pr": is_pr,
        "body": body,
        "labels": labels or [],
        "issue_type": issue_type,
        "parent_number": parent_number,
        "sub_issues_total": sub_issues_total,
    }


DEFAULT_SETTINGS = {
    "triage_inbox": [],
    "triage_inbox_label": "triage:inbox",
    "sub_issue_rollover_at": 90,
}


def test_existing_parent_is_left_untouched() -> None:
    client = FakeTracker({10: _issue(10, body="Part of #99", parent_number=42)})
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS)
    assert res.action == "already_parented"
    assert res.parent == 42
    assert client.links == []
    assert client.created_inboxes == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"labels": ["kind:goal"]},
        {"labels": ["kind:promise"]},
        {"labels": ["triage:inbox"]},
        {"issue_type": "Goal"},
        {"issue_type": "Promise"},
    ],
)
def test_root_issues_are_skipped(kwargs: dict[str, Any]) -> None:
    client = FakeTracker({10: _issue(10, **kwargs)})
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS)
    assert res.action == "skipped_root"
    assert client.links == []


def test_part_of_links_natively_to_open_parent() -> None:
    client = FakeTracker(
        {
            42: _issue(42, labels=["epic"], sub_issues_total=12),
            100: _issue(100, body="Some context.\n\nPart of #42\n"),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res.action == "linked_part_of"
    assert res.parent == 42
    assert client.links == [(42, 10000)]


def test_part_of_in_code_fence_or_closed_parent_falls_back_to_inbox() -> None:
    client = FakeTracker(
        {
            1: _issue(1, labels=["triage:inbox"], sub_issues_total=5),
            42: _issue(42, state="CLOSED", sub_issues_total=2),
            100: _issue(100, body="```\nPart of #999\n```\nPart of #42"),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 1
    assert client.links == [(1, 10000)]


def test_unparented_issue_links_to_active_triage_inbox() -> None:
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=20),
            101: _issue(101, body="Opened from web form with no parent."),
        }
    )
    res = hr.repair_issue(101, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 5
    assert res.rolled_over is False
    assert client.links == [(5, 10100)]


def test_triage_inbox_rolls_over_before_100_total_sub_issues() -> None:
    # Existing inbox has 90 total sub-issues (open + closed) -> must roll over to a new container
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=90),
            102: _issue(102, body="New unparented issue."),
        }
    )
    res = hr.repair_issue(102, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox_rollover"
    assert res.rolled_over is True
    assert len(client.created_inboxes) == 1
    new_inbox = client.created_inboxes[0]["number"]
    assert res.parent == new_inbox
    assert client.links == [(new_inbox, 10200)]


def test_dry_run_makes_no_writes_on_rollover_or_link() -> None:
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=95),
            103: _issue(103, body="No parent"),
        }
    )
    res = hr.repair_issue(103, client, DEFAULT_SETTINGS, dry_run=True)
    assert res.action == "linked_inbox_rollover"
    assert res.rolled_over is True
    assert client.links == []
    assert client.created_inboxes == []


def test_workflow_and_pack_template_trigger_on_issue_open() -> None:
    for rel in (
        ".github/workflows/hierarchy-repair.yml",
        "github/skills/github-tracker/hierarchy-repair.yml",
    ):
        data = yaml.safe_load((REPO_ROOT / rel).read_text(encoding="utf-8"))
        # PyYAML 1.1 reads `on` as True
        triggers = data.get("on") or data.get(True)
        assert triggers["issues"]["types"] == ["opened"]
        assert data["permissions"]["issues"] == "write"
        assert data["concurrency"]["group"] == "hierarchy-repair"
        assert data["concurrency"]["cancel-in-progress"] is False
        assert data["concurrency"]["queue"] == "max"


def test_parse_part_of_ignores_comments_inline_code_tilde_fences_and_self_link() -> None:
    assert hr.parse_part_of("<!-- Part of #7 -->", self_number=1) is None
    assert hr.parse_part_of("see `Part of #7`", self_number=1) is None
    assert hr.parse_part_of("~~~\nPart of #7\n~~~", self_number=1) is None
    assert hr.parse_part_of("```\nPart of #7\n```", self_number=1) is None
    assert hr.parse_part_of("Part of #42", self_number=42) is None
    assert hr.parse_part_of("Part of #42\nPart of #7", self_number=42) == 7
    assert hr.parse_part_of("Part of #7", self_number=1) == 7


def test_fenced_part_of_existing_issue_is_not_linked() -> None:
    client = FakeTracker(
        {
            1: _issue(1, labels=["triage:inbox"], sub_issues_total=3),
            999: _issue(999, labels=["epic"], sub_issues_total=1),
            100: _issue(100, body="```\nPart of #999\n```\nUnparented issue."),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 1
    assert client.links == [(1, 10000)]


def test_part_of_rejects_full_parent_and_pr_parent_and_skips_pr_issue() -> None:
    client = FakeTracker(
        {
            1: _issue(1, labels=["triage:inbox"], sub_issues_total=3),
            7: _issue(7, labels=["epic"], sub_issues_total=100),
            8: _issue(8, is_pr=True, sub_issues_total=0),
            100: _issue(100, body="Part of #7"),
            101: _issue(101, body="Part of #8"),
            102: _issue(102, is_pr=True),
        }
    )
    res_full = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res_full.action == "linked_inbox" and res_full.parent == 1
    res_pr_parent = hr.repair_issue(101, client, DEFAULT_SETTINGS)
    assert res_pr_parent.action == "linked_inbox" and res_pr_parent.parent == 1
    res_pr = hr.repair_issue(102, client, DEFAULT_SETTINGS)
    assert res_pr.action == "skipped_pr"


def test_choose_inbox_container_picks_newest_and_clamps_ceiling() -> None:
    candidates = [
        _issue(10, labels=["triage:inbox"], sub_issues_total=5),
        _issue(25, labels=["triage:inbox"], sub_issues_total=12),
    ]
    picked = hr.choose_inbox_container(candidates, rollover_at=90)
    assert picked is not None and picked["number"] == 25

    # Ceiling clamps rollover_at > 100 down to 100
    full_only = [_issue(30, labels=["triage:inbox"], sub_issues_total=100)]
    assert hr.choose_inbox_container(full_only, rollover_at=150) is None
    # Ceiling clamps rollover_at < 1 up to 1
    empty_only = [_issue(31, labels=["triage:inbox"], sub_issues_total=0)]
    assert hr.choose_inbox_container(empty_only, rollover_at=0) is not None


def test_configured_inbox_and_goals_are_roots_and_discovered_without_labels() -> None:
    client = FakeTracker(
        {
            50: _issue(50, labels=[], sub_issues_total=4),
            60: _issue(60, labels=[], sub_issues_total=0),
            100: _issue(100, body="No parent"),
        }
    )
    settings = DEFAULT_SETTINGS | {"triage_inbox": ["50"], "goals": ["60"]}
    assert hr.repair_issue(50, client, settings).action == "skipped_root"
    assert hr.repair_issue(60, client, settings).action == "skipped_root"
    res = hr.repair_issue(100, client, settings)
    assert res.action == "linked_inbox"
    assert res.parent == 50
    assert client.links == [(50, 10000)]


def test_dry_run_makes_no_writes_when_linking_existing_inbox() -> None:
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=10),
            100: _issue(100, body="No parent"),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS, dry_run=True)
    assert res.action == "linked_inbox"
    assert res.parent == 5
    assert client.links == []


def test_refused_part_of_link_falls_back_to_inbox() -> None:
    import subprocess

    class RefusingPartOfClient(FakeTracker):
        def link_sub_issue(self, parent_number: int, child_id: int) -> None:
            if parent_number == 7:
                raise subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 422")
            super().link_sub_issue(parent_number, child_id)

    client = RefusingPartOfClient(
        {
            1: _issue(1, labels=["triage:inbox"], sub_issues_total=2),
            7: _issue(7, labels=["epic"], sub_issues_total=5),
            10: _issue(10, body="Part of #7"),
        }
    )
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 1
    assert client.links == [(1, 1000)]


def test_gh_rest_client_api_contract_and_list_error_propagation() -> None:
    import json
    import subprocess

    calls: list[tuple[str, ...]] = []

    def runner(*args: str) -> str:
        calls.append(args)
        if args == ("api", "repos/{owner}/{repo}/issues/10"):
            return json.dumps(
                {
                    "id": 1001,
                    "number": 10,
                    "state": "open",
                    "body": "",
                    "labels": [{"name": "kind:bug"}],
                    "type": {"name": "Goal"},
                    "sub_issues_summary": {"total": 75, "completed": 10},
                }
            )
        if args == ("api", "repos/{owner}/{repo}/issues/10/parent"):
            return json.dumps({"number": 42})
        if "POST" in args and "sub_issues" in args[3]:
            return ""
        if "GET" in args and args[4] == "repos/{owner}/{repo}/issues":
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 502")
        raise AssertionError(f"unexpected gh call: {args}")

    client = hr.GhRestClient(runner)
    got = client.get_issue(10)
    assert got is not None
    assert got["parent_number"] == 42
    assert got["sub_issues_total"] == 75
    assert got["issue_type"] == "Goal"

    client.link_sub_issue(42, 1001)
    assert (
        "api",
        "-X",
        "POST",
        "repos/{owner}/{repo}/issues/42/sub_issues",
        "-F",
        "sub_issue_id=1001",
        "--silent",
    ) in calls

    with pytest.raises(subprocess.CalledProcessError):
        client.list_inbox_issues("triage:inbox")


def test_main_runs_through_stub_gh_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    import os

    log_path = tmp_path / "gh.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "gh"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['STUB_GH_LOG'], 'a') as f:\n"
        "    f.write(json.dumps(args) + '\\n')\n"
        "if args == ['api', 'repos/{owner}/{repo}/issues/20']:\n"
        "    print(json.dumps({'id': 2002, 'number': 20, 'state': 'open', 'body': 'Part of #7', 'labels': []}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/20/parent']:\n"
        "    print('gh: Not Found (HTTP 404)', file=sys.stderr); sys.exit(1)\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/7']:\n"
        "    print(json.dumps({'id': 700, 'number': 7, 'state': 'open', 'body': '', 'labels': [{'name': 'epic'}], 'sub_issues_summary': {'total': 12, 'completed': 3}}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/7/parent']:\n"
        "    print('gh: Not Found (HTTP 404)', file=sys.stderr); sys.exit(1)\n"
        "elif 'POST' in args and 'sub_issues' in args[3]:\n"
        "    pass\n"
        "else:\n"
        "    sys.exit(2)\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("STUB_GH_LOG", str(log_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(hr, "load_settings", lambda: dict(DEFAULT_SETTINGS))

    rc = hr.main(["20", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "linked_part_of"
    assert payload["parent"] == 7
    logged = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert [
        "api",
        "-X",
        "POST",
        "repos/{owner}/{repo}/issues/7/sub_issues",
        "-F",
        "sub_issue_id=2002",
        "--silent",
    ] in logged


def test_part_of_dry_run_does_not_link() -> None:
    client = FakeTracker(
        {
            7: _issue(7, labels=["epic"], sub_issues_total=3),
            10: _issue(10, body="Part of #7"),
        }
    )
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS, dry_run=True)
    assert res.action == "linked_part_of"
    assert res.parent == 7
    assert client.links == []


def test_gh_rest_client_propagates_non_404_errors_and_handles_404() -> None:
    import subprocess

    def gh_502_issue(*args: str) -> str:
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh: Bad Gateway (HTTP 502)")

    with pytest.raises(subprocess.CalledProcessError):
        hr.repair_issue(10, hr.GhRestClient(gh_502_issue), DEFAULT_SETTINGS)

    def gh_404_issue(*args: str) -> str:
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh: Not Found (HTTP 404)")

    res = hr.repair_issue(10, hr.GhRestClient(gh_404_issue), DEFAULT_SETTINGS)
    assert res.action == "not_found"

    def gh_502_parent(*args: str) -> str:
        if args[-1].endswith("/parent"):
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="gh: Bad Gateway (HTTP 502)"
            )
        return '{"id": 100, "number": 10, "state": "open", "labels": []}'

    with pytest.raises(subprocess.CalledProcessError):
        hr.GhRestClient(gh_502_parent).get_issue(10)


def test_part_of_deleted_issue_410_falls_back_to_inbox_and_502_on_issue_404_raises() -> None:
    import json
    import subprocess

    links: list[str] = []

    def gh_410_parent(*args: str) -> str:
        path = args[-1]
        if "POST" in args:
            links.append(args[3])
            return ""
        if path.endswith("issues/10"):
            return json.dumps(
                {"id": 1000, "number": 10, "state": "open", "body": "Part of #7", "labels": []}
            )
        if path.endswith("/parent"):
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="gh: No parent issue found (HTTP 404)"
            )
        if path.endswith("issues/7"):
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="gh: This issue was deleted (HTTP 410)"
            )
        return json.dumps(
            [
                {
                    "id": 100,
                    "number": 1,
                    "state": "open",
                    "labels": [{"name": "triage:inbox"}],
                    "sub_issues_summary": {"total": 1, "completed": 0},
                }
            ]
        )

    res = hr.repair_issue(10, hr.GhRestClient(gh_410_parent), DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 1
    assert links == ["repos/{owner}/{repo}/issues/1/sub_issues"]

    def gh_502_issue_404(*args: str) -> str:
        raise subprocess.CalledProcessError(
            1, ["gh", *args], stderr="gh: Bad Gateway (HTTP 502) fetching repos/o/r/issues/404"
        )

    with pytest.raises(subprocess.CalledProcessError):
        hr.GhRestClient(gh_502_issue_404).get_issue(404)
