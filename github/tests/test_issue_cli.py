"""scripts/issue.py: a deny-list hit posts nothing, lint findings nudge without blocking, --strict refuses before any
write, and an edit or spec is linted as the issue will stand."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "github-tracker" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("issue_cli", SCRIPTS / "issue.py")
assert SPEC and SPEC.loader
issue = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issue)

TRACKER = """tracker:
  components:
    api: the HTTP service.
    web: the browser UI.
"""

GOOD_SPEC = """## Problem

Agents post issues with no check before the post.

## Solution

A CLI that lints each issue before posting it.

## Acceptance

### Before merge

- The CLI refuses a deny-list hit. Check: `uv run pytest tests/test_issue_cli.py`

### After merge

none

## Out of Scope

Issue forms.
"""


class Repo:
    """The issues behind the gh calls issue.py makes: reads answered from `issues`, every call logged."""

    def __init__(self, issues: dict[int, dict] | None = None, private: bool = False) -> None:
        self.issues = issues or {}
        self.private = private
        self.calls: list[tuple[str, ...]] = []

    @property
    def writes(self) -> list[tuple[str, ...]]:
        return [call for call in self.calls if "-X" in call]

    def gh(self, *args: str) -> str:
        self.calls.append(args)
        if "-X" in args:
            return "https://github.com/o/r/issues/1\n" if "--jq" in args else ""
        if args == ("api", "repos/{owner}/{repo}", "--jq", ".private"):
            return f"{str(self.private).lower()}\n"
        number = int(
            next(arg for arg in args if arg.startswith("repos/")).split("/")[4].split("?")[0]
        )
        found = self.issues[number]
        if "--paginate" in args:
            return "".join(json.dumps({"body": body}) + "\n" for body in found.get("comments", []))
        labels = [{"name": name} for name in found.get("labels", [])]
        return json.dumps(
            {
                "title": found["title"],
                "body": found["body"],
                "labels": labels,
                "created_at": "2026-12-01T00:00:00Z",
            }
        )


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> Repo:
    fake = Repo(
        {
            7: {
                "title": "Lint issues before they are posted",
                "body": "Agents post issues unchecked.",
                "labels": ["kind:enhancement", "area:api"],
                "comments": ["an earlier note"],
            },
            8: {
                "title": "Spec the issue CLI properly",
                "body": "Agents post issues unchecked.",
                "labels": ["kind:enhancement", "area:api", "size:S"],
            },
        }
    )
    monkeypatch.setattr(issue, "gh", fake.gh)
    monkeypatch.setattr(issue, "context", lambda: (TRACKER, None))
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)
    return fake


@pytest.fixture
def denied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = tmp_path / "deny"
    listed.write_text("acme-secret\n")
    monkeypatch.setenv("LOOP_DENY_LIST", str(listed))


GOOD = ["--title", "Lint issues before they are posted", "--body", "Agents post issues unchecked."]
LABELS = ["--label", "kind:enhancement", "--label", "area:api"]


def test_a_deny_list_hit_in_the_title_posts_nothing_and_calls_no_gh(repo, denied, capsys) -> None:
    code = issue.main(["create", "--title", "Leak of Acme-Secret plans", "--body", "x", *LABELS])
    assert (code, repo.calls) == (1, [])
    assert "HYG-001" in capsys.readouterr().err


def test_a_deny_list_hit_in_a_label_posts_nothing(repo, denied) -> None:
    assert issue.main(["create", *GOOD, *LABELS, "--label", "acme-secret"]) == 1
    assert repo.calls == []


def test_a_deny_list_hit_is_refused_under_dry_run_too(repo, denied, capsys) -> None:
    assert (
        issue.main(["create", "--title", "acme-secret thing here", "--body", "x", "--dry-run"]) == 1
    )
    assert "would run" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["edit", "7", "--body", "now naming acme-secret"],
        ["edit", "7", "--title", "about acme-secret here"],
        ["edit", "7", "--add-label", "acme-secret"],
        ["spec", "8", "--body", GOOD_SPEC + "\nacme-secret\n"],
    ],
)
def test_a_deny_list_hit_in_an_edit_or_spec_calls_no_gh_not_even_a_read(repo, denied, argv) -> None:
    assert issue.main(argv) == 1
    assert repo.calls == []


def test_a_deny_list_hit_in_a_spec_comment_calls_no_gh(repo, denied) -> None:
    assert issue.main(["spec", "8", "--comment", "--body", GOOD_SPEC + "\nacme-secret\n"]) == 1
    assert repo.calls == []


def test_lint_findings_are_a_nudge_and_the_issue_is_still_created(repo, capsys) -> None:
    assert issue.main(["create", *GOOD]) == 0
    err = capsys.readouterr().err
    assert "warning LBL-001" in err and "posting anyway" in err
    (call,) = repo.writes
    assert call[:4] == ("api", "-X", "POST", "repos/{owner}/{repo}/issues")
    assert "title=Lint issues before they are posted" in call


def test_a_clean_issue_is_created_with_its_labels_and_no_finding(repo, capsys) -> None:
    assert issue.main(["create", *GOOD, *LABELS]) == 0
    captured = capsys.readouterr()
    assert captured.err == "" and "https://github.com/o/r/issues/1" in captured.out
    (call,) = repo.writes
    assert "labels[]=area:api" in call and "labels[]=kind:enhancement" in call


def test_strict_refuses_a_lint_error_before_any_write(repo, capsys) -> None:
    assert issue.main(["create", "--title", "short", "--body", "x", *LABELS, "--strict"]) == 1
    err = capsys.readouterr().err
    assert "error INT-001" in err and "nothing posted" in err
    assert repo.writes == []


def test_strict_makes_a_missing_label_an_error(repo) -> None:
    assert issue.main(["create", *GOOD, "--strict"]) == 1
    assert repo.writes == []


def test_a_lint_error_without_strict_still_posts(repo, capsys) -> None:
    assert issue.main(["create", "--title", "short", "--body", "x", *LABELS]) == 0
    assert "error INT-001" in capsys.readouterr().err
    assert len(repo.writes) == 1


def test_dry_run_prints_the_call_and_writes_nothing(repo, capsys) -> None:
    assert issue.main(["create", *GOOD, *LABELS, "--dry-run"]) == 0
    assert "would run: gh api -X POST" in capsys.readouterr().out
    assert repo.writes == []


def test_dry_run_with_strict_exits_1_on_a_lint_error_and_prints_no_call(repo, capsys) -> None:
    assert issue.main(["create", "--title", "short", "--body", "x", "--strict", "--dry-run"]) == 1
    assert repo.writes == []
    assert "would run" not in capsys.readouterr().out


def test_creating_with_approved_spec_is_flagged_lbl_003(repo, capsys) -> None:
    assert issue.main(["create", *GOOD, *LABELS, "--label", "approved:spec", "--strict"]) == 1
    assert "error LBL-003" in capsys.readouterr().err


def test_an_edit_of_the_title_alone_keeps_the_body_and_labels_it_reads(repo, capsys) -> None:
    assert issue.main(["edit", "7", "--title", "Lint every issue before posting"]) == 0
    assert capsys.readouterr().err == ""
    (call,) = repo.writes
    assert call == (
        "api",
        "-X",
        "PATCH",
        "repos/{owner}/{repo}/issues/7",
        "-f",
        "title=Lint every issue before posting",
        "--jq",
        ".html_url",
    )


def test_an_edit_is_linted_with_the_labels_it_leaves(repo, capsys) -> None:
    assert issue.main(["edit", "7", "--remove-label", "area:api", "--strict"]) == 1
    assert "at least one `area:*` label" in capsys.readouterr().err
    assert repo.writes == []


def test_an_edit_adds_and_removes_labels(repo) -> None:
    assert issue.main(["edit", "7", "--add-label", "area:web", "--remove-label", "area:api"]) == 0
    assert repo.writes == [
        (
            "api",
            "-X",
            "POST",
            "repos/{owner}/{repo}/issues/7/labels",
            "-f",
            "labels[]=area:web",
            "--silent",
        ),
        ("api", "-X", "DELETE", "repos/{owner}/{repo}/issues/7/labels/area%3Aapi", "--silent"),
    ]


def test_an_edit_that_changes_nothing_writes_nothing(repo, capsys) -> None:
    assert issue.main(["edit", "7", "--add-label", "area:api"]) == 0
    assert repo.writes == []
    assert "nothing to change" in capsys.readouterr().err


def test_an_edit_of_the_body_is_linted_with_the_new_body(repo, capsys) -> None:
    assert issue.main(["edit", "7", "--body", "", "--strict"]) == 1
    assert "error INT-002" in capsys.readouterr().err
    assert repo.writes == []


def test_removing_a_label_the_issue_lacks_writes_nothing(repo) -> None:
    assert issue.main(["edit", "7", "--remove-label", "area:web"]) == 0
    assert repo.writes == []


def test_an_issue_older_than_the_policys_since_is_exempt(repo, monkeypatch) -> None:
    settings = issue.issue_lint_settings
    monkeypatch.setattr(
        issue, "issue_lint_settings", lambda loop: settings(loop) | {"since": "2026-12-05"}
    )
    assert issue.main(["edit", "7", "--remove-label", "area:api", "--strict"]) == 0
    assert len(repo.writes) == 1


def test_spec_replaces_the_body_and_is_linted_as_a_spec(repo, capsys) -> None:
    assert issue.main(["spec", "8", "--body", GOOD_SPEC]) == 0
    assert capsys.readouterr().err == ""
    (call,) = repo.writes
    assert call[:4] == ("api", "-X", "PATCH", "repos/{owner}/{repo}/issues/8")
    assert f"body={GOOD_SPEC}" in call


def test_spec_comment_posts_a_spec_heading_comment(repo, capsys) -> None:
    assert issue.main(["spec", "8", "--comment", "--body", GOOD_SPEC]) == 0
    assert capsys.readouterr().err == ""
    (call,) = repo.writes
    assert call[:4] == ("api", "-X", "POST", "repos/{owner}/{repo}/issues/8/comments")
    assert f"body=## Spec\n\n{GOOD_SPEC}" in call


def test_a_spec_comment_already_headed_gets_no_second_heading(repo) -> None:
    headed = f"## Spec\n\n{GOOD_SPEC}"
    assert issue.main(["spec", "8", "--comment", "--body", headed]) == 0
    (call,) = repo.writes
    assert f"body={headed}" in call


def test_a_soft_nudge_edit_prints_its_findings_and_still_edits(repo, capsys) -> None:
    assert issue.main(["edit", "7", "--remove-label", "area:api"]) == 0
    err = capsys.readouterr().err
    assert "warning LBL-001" in err and "posting anyway" in err
    assert len(repo.writes) == 1


def test_a_spec_missing_its_sections_is_refused_under_strict(repo, capsys) -> None:
    assert issue.main(["spec", "8", "--body", "## Problem\n\nsomething", "--strict"]) == 1
    assert "error SPEC-001" in capsys.readouterr().err
    assert repo.writes == []


def test_spec_lints_as_a_spec_on_an_issue_with_no_size_label(repo, capsys) -> None:
    assert issue.main(["spec", "7", "--body", "Agents post issues unchecked.", "--strict"]) == 1
    assert "error SPEC-001" in capsys.readouterr().err
    assert repo.writes == []


def test_a_public_repo_holds_the_body_to_hygiene(repo, capsys) -> None:
    assert (
        issue.main(
            [
                "create",
                *LABELS,
                "--title",
                "Lint issues before posting",
                "--body",
                "see /home/alice/x",
            ]
        )
        == 0
    )
    assert "HYG-002" in capsys.readouterr().err


def test_a_private_repo_is_not_held_to_hygiene(repo, capsys) -> None:
    repo.private = True
    assert (
        issue.main(
            [
                "create",
                *LABELS,
                "--title",
                "Lint issues before posting",
                "--body",
                "see /home/alice/x",
            ]
        )
        == 0
    )
    assert "HYG-002" not in capsys.readouterr().err


def test_a_repo_gh_cannot_read_counts_as_public(repo, monkeypatch, capsys) -> None:
    def unreadable(*args: str) -> str:
        if args == ("api", "repos/{owner}/{repo}", "--jq", ".private"):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 403")
        return repo.gh(*args)

    monkeypatch.setattr(issue, "gh", unreadable)
    assert (
        issue.main(
            [
                "create",
                *LABELS,
                "--title",
                "Lint issues before posting",
                "--body",
                "see /home/alice/x",
            ]
        )
        == 0
    )
    assert "HYG-002" in capsys.readouterr().err


def test_body_file_dash_reads_standard_input(repo, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Agents post issues unchecked."))
    assert issue.main(["create", "--title", GOOD[1], "--body-file", "-", *LABELS]) == 0
    assert "body=Agents post issues unchecked." in repo.writes[0]


def test_a_body_file_is_read(repo, tmp_path) -> None:
    body = tmp_path / "body.md"
    body.write_text("Agents post issues unchecked.")
    assert issue.main(["create", "--title", GOOD[1], "--body-file", str(body), *LABELS]) == 0
    assert "body=Agents post issues unchecked." in repo.writes[0]


def test_a_gh_failure_exits_1_with_its_reason(repo, monkeypatch, capsys) -> None:
    def failing(*args: str) -> str:
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 404: Not Found")

    monkeypatch.setattr(issue, "gh", failing)
    assert issue.main(["edit", "9", "--title", "Lint every issue before posting"]) == 1
    assert "HTTP 404" in capsys.readouterr().err


FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[1:3] == ["repos/{owner}/{repo}", "--jq"]:
    print("false")
elif args == ["api", "repos/{owner}/{repo}/issues/7"]:
    labels = [{"name": name} for name in ("kind:enhancement", "area:api", "size:S")]
    print(json.dumps({"title": "Lint issues before they are posted", "body": "Agents post unchecked.",
                      "labels": labels, "created_at": "2026-12-01T00:00:00Z"}))
elif "--paginate" in args:
    pass
else:
    print("https://github.com/o/r/issues/7")
"""


@pytest.mark.slow(reason="runs issue.py as a process, with a fake gh on PATH, in a git checkout")
def test_the_script_posts_through_gh_and_refuses_a_deny_list_hit_end_to_end(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    checkout = tmp_path / "repo"
    checkout.mkdir()
    (checkout / ".gatekeeper.yml").write_text(TRACKER)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    (tmp_path / "deny").write_text("acme-secret\n")
    log = tmp_path / "gh.log"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_GH_LOG": str(log),
        "LOOP_DENY_LIST": str(tmp_path / "deny"),
        "GATEKEEPER_POLICY_FROM_WORKING_TREE": "1",
    }
    script = [sys.executable, str(SCRIPTS / "issue.py")]

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*script, *args], cwd=checkout, env=env, capture_output=True, text=True, check=False
        )

    refused = run("create", "--title", "about acme-secret", "--body", "x")
    assert refused.returncode == 1 and "HYG-001" in refused.stderr
    assert not log.exists()
    posted = run(
        "create",
        "--title",
        "Lint issues before they are posted",
        "--body",
        "Agents post unchecked.",
    )
    assert posted.returncode == 0, posted.stderr
    assert "warning LBL-001" in posted.stderr
    assert "https://github.com/o/r/issues/7" in posted.stdout

    def writes() -> list[list[str]]:
        return [call for call in map(json.loads, log.read_text().splitlines()) if "-X" in call]

    assert writes()[-1][:4] == ["api", "-X", "POST", "repos/{owner}/{repo}/issues"]
    edited = run("edit", "7", "--title", "Lint every issue before posting")
    assert edited.returncode == 0, edited.stderr
    assert writes()[-1][:4] == ["api", "-X", "PATCH", "repos/{owner}/{repo}/issues/7"]
    specced = run("spec", "7", "--comment", "--body", GOOD_SPEC)
    assert specced.returncode == 0 and "issue.py:" not in specced.stderr, specced.stderr
    assert writes()[-1][:4] == ["api", "-X", "POST", "repos/{owner}/{repo}/issues/7/comments"]
    before = len(writes())
    strict = run("create", "--title", "short", "--body", "x", "--strict")
    assert strict.returncode == 1 and "error INT-001" in strict.stderr
    dry = run("edit", "7", "--title", "Lint every issue before posting", "--dry-run")
    assert dry.returncode == 0 and "would run: gh api -X PATCH" in dry.stdout
    assert len(writes()) == before


def test_create_with_optional_parent_links_native_sub_issue(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str) -> str:
        calls.append(args)
        if args == ("api", "repos/{owner}/{repo}", "--jq", ".private"):
            return "false\n"
        if "-X" in args and "repos/{owner}/{repo}/issues" in args:
            return json.dumps({"html_url": "https://github.com/o/r/issues/99", "id": 99001})
        return ""

    monkeypatch.setattr(issue, "gh", fake_gh)
    monkeypatch.setattr(issue, "context", lambda: (TRACKER, None))
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)

    code = issue.main(["create", *GOOD, *LABELS, "--parent", "42"])
    assert code == 0
    assert "https://github.com/o/r/issues/99" in capsys.readouterr().out
    writes = [c for c in calls if "-X" in c]
    assert len(writes) == 2
    assert writes[0][:4] == ("api", "-X", "POST", "repos/{owner}/{repo}/issues")
    assert writes[1] == (
        "api",
        "-X",
        "POST",
        "repos/{owner}/{repo}/issues/42/sub_issues",
        "-F",
        "sub_issue_id=99001",
        "--silent",
    )


def test_create_with_parent_dry_run_prints_both_calls_and_writes_nothing(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    code = issue.main(["create", *GOOD, *LABELS, "--parent", "42", "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "repos/{owner}/{repo}/issues" in out
    assert "repos/{owner}/{repo}/issues/42/sub_issues" in out
    assert repo.writes == []


def test_create_rejects_non_positive_parent(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    code = issue.main(["create", *GOOD, *LABELS, "--parent", "0"])
    assert code == 1
    assert "--parent must be a positive issue number" in capsys.readouterr().err
    assert repo.writes == []


def test_create_with_failed_parent_link_still_prints_created_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_gh(*args: str) -> str:
        if args == ("api", "repos/{owner}/{repo}", "--jq", ".private"):
            return "false\n"
        if "-X" in args and args[3] == "repos/{owner}/{repo}/issues":
            return json.dumps({"html_url": "https://github.com/o/r/issues/99", "id": 99001})
        if "-X" in args and args[3].endswith("/sub_issues"):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh: Not Found (HTTP 404)")
        return ""

    monkeypatch.setattr(issue, "gh", fake_gh)
    monkeypatch.setattr(issue, "context", lambda: (TRACKER, None))
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)

    code = issue.main(["create", *GOOD, *LABELS, "--parent", "99999"])
    assert code == 1
    captured = capsys.readouterr()
    assert "https://github.com/o/r/issues/99" in captured.out
    assert "only the parent link is missing" in captured.err
    assert "HTTP 404" in captured.err
