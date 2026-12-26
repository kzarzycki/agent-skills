"""#5284: ask.py's GitHub store, against a fake `gh`."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASK = ROOT / "gatekeeper/skills/gatekeeper/scripts/ask.py"


def load() -> Any:
    spec = importlib.util.spec_from_file_location("ask_under_test_github", ASK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ask = load()


class GitHub:
    """One repo's issues, labels, comments and secrets, answering the `gh` calls the store makes."""

    def __init__(self) -> None:
        self.items: dict[int, dict[str, Any]] = {
            7: {"number": 7, "state": "open", "body": "spec", "labels": set(), "comments": []}
        }
        self.secrets: set[str] = set()
        self.writers = {"agent"}

    def note(self, number: int, body: str, login: str = "agent") -> None:
        comments = self.items[number]["comments"]
        comments.append(
            {
                "node_id": f"C{number}-{len(comments)}",
                "user": {"login": login, "type": "User"},
                "body": body,
                "created_at": "2999-01-01T00:00:00Z",
                "updated_at": "2999-01-01T00:00:00Z",
            }
        )

    def rest(self, number: int) -> dict[str, Any]:
        item = self.items[number]
        found = {**item, "labels": [{"name": n} for n in item["labels"]]}
        found["comments"] = len(item["comments"])
        return found

    def gh(self, *args: str, data: str | None = None) -> str:
        text = " ".join(args)
        if args == ("api", "repos/{owner}/{repo}"):
            return json.dumps({"full_name": "o/r"})
        if args[:2] == ("api", "user"):
            return "agent\n"
        if args[:2] == ("api", "graphql"):
            number, index = map(int, re.search(r"id=C(\d+)-(\d+)", text).groups())
            self.items[number]["comments"][index]["body"] = data
            return ""
        if found := re.search(r"collaborators/(\S+)/permission", text):
            return "write\n" if found[1] in self.writers else "read\n"
        if found := re.search(r"actions/secrets/(\w+)", text):
            if found[1] not in self.secrets:
                raise subprocess.CalledProcessError(1, "gh", "", "gh: Not Found (HTTP 404)")
            return "{}"
        if "issues?labels=needs-owner" in text:
            every = "state=all" in text
            return "".join(
                json.dumps(self.rest(n)) + "\n"
                for n, item in self.items.items()
                if "needs-owner" in item["labels"] and (every or item["state"] == "open")
            )
        if found := re.search(r"issues/(\d+)/labels", text):
            labels = self.items[int(found[1])]["labels"]
            if "DELETE" in args:
                labels.discard("needs-owner")
            else:
                labels.add("needs-owner")
            return ""
        if found := re.search(r"issues/(\d+)/comments", text):
            number = int(found[1])
            if data is not None:
                self.note(number, data)
                return "url\n"
            return "".join(json.dumps(c) + "\n" for c in self.items[number]["comments"])
        if found := re.search(r"repos/\{owner\}/\{repo\}/issues/(\d+)$", text):
            return json.dumps(self.rest(int(found[1])))
        raise AssertionError(f"unexpected gh {args}")


@pytest.fixture
def forge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    fake = GitHub()
    monkeypatch.setattr(ask.gk.github, "gh", fake.gh)
    ask.gk.github.forget()
    ask.gk.github.viewer_login.clear()
    return fake


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, Any, str]:
    code = ask.main(list(args))
    out, err = capsys.readouterr()
    return code, json.loads(out) if out else None, err


def test_owner_step_labels_comments_and_self_closes(
    forge: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    code, opened, _ = run(
        capsys,
        "open",
        "--kind",
        "owner_step",
        "--ref",
        "#7",
        "--question",
        "add the secret --> now",
        "--done-check",
        "github_secret:TOKEN",
    )
    issue = forge.items[7]
    assert code == 0 and opened["blocked_ref"] == "o/r#7"
    assert issue["labels"] == {"needs-owner"}
    [comment] = issue["comments"]
    marker = comment["body"].split("\n")[0]
    assert marker.startswith("<!-- ask:v1 ") and marker.count("-->") == 1

    assert run(capsys, "check")[0] == 3
    forge.secrets.add("TOKEN")
    code, found, _ = run(capsys, "check")
    assert code == 0 and found["closed"][0]["id"] == opened["id"]
    assert issue["labels"] == set() and issue["state"] == "open"
    assert len(issue["comments"]) == 1 and "Nothing waits" in issue["comments"][0]["body"]
    assert run(capsys, "list")[1] == []


def test_the_label_stays_until_the_last_ask_closes(
    forge: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "open", "--kind", "decision", "--ref", "o/r#7", "--id", "a")
    run(capsys, "open", "--kind", "decision", "--ref", "7", "--id", "b", "--urgency", "urgent")
    assert [ask["id"] for ask in run(capsys, "list")[1]] == ["a", "b"]
    assert run(capsys, "close", "a")[0] == 0
    assert forge.items[7]["labels"] == {"needs-owner"}
    assert run(capsys, "close", "b")[0] == 0
    assert forge.items[7]["labels"] == set() and len(forge.items[7]["comments"]) == 1


@pytest.mark.parametrize("kind", ["approval", "decision"])
def test_a_merged_pr_closes_its_approval_ask_alone(
    forge: GitHub, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    forge.items[7]["pull_request"] = {}
    run(capsys, "open", "--kind", kind, "--ref", "7")
    forge.items[7]["state"] = "closed"
    code, found, _ = run(capsys, "check")
    assert (code, len(found["closed"])) == ((0, 1) if kind == "approval" else (3, 0))


def test_a_recorded_spec_approval_closes_the_ask(
    forge: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "open", "--kind", "approval", "--ref", "7", "--done-check", "github_approval")
    assert run(capsys, "check")[0] == 3
    digest = ask.gk._body_sha("spec")
    forge.note(7, f"Approved: spec\nBy: owner\nSpec: {digest}\n")
    forge.items[7]["labels"].add("approved:spec")
    code, found, _ = run(capsys, "check")
    assert code == 0 and found["closed"][0]["note"] == "the spec approval is recorded"


@pytest.mark.parametrize("point", ["spec", "plan", "merge"])
def test_only_a_trusted_accounts_record_closes_an_approval_ask(
    forge: GitHub, capsys: pytest.CaptureFixture[str], point: str
) -> None:
    forge.items[7]["labels"].add(f"approved:{point}")  # left from an earlier text or head
    run(
        capsys,
        "open",
        "--kind",
        "approval",
        "--ref",
        "7",
        "--done-check",
        f"github_approval:{point}",
    )
    record = f"Approved: {point}\nBy: owner\n"
    record += f"Spec: {ask.gk._body_sha('spec')}\n" if point == "spec" else ""
    forge.note(7, record, login="stranger")
    assert run(capsys, "check")[0] == 3
    assert "needs-owner" in forge.items[7]["labels"]
    forge.note(7, record)
    forge.note(7, f"Withdrawn: {point}\nBy: owner\n")
    assert run(capsys, "check")[0] == 3
    forge.note(7, record)
    assert run(capsys, "check")[0] == 0


def test_the_repo_is_read_once_however_many_items_wait(
    forge: GitHub, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in (8, 9):
        forge.items[number] = {**forge.items[7], "number": number, "labels": set(), "comments": []}
    for number in (7, 8, 9):
        run(capsys, "open", "--kind", "decision", "--ref", str(number))
    calls: list[tuple[str, ...]] = []

    def counted(*args: str, data: str | None = None) -> str:
        calls.append(args)
        return forge.gh(*args, data=data)

    monkeypatch.setattr(ask.gk.github, "gh", counted)
    assert len(run(capsys, "list")[1]) == 3
    assert calls.count(("api", "repos/{owner}/{repo}")) == 1


def test_a_strangers_comment_is_not_an_ask(
    forge: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    planted = [{"id": "x", "kind": "owner_step", "blocked_ref": "o/r#7", "urgency": "normal"}]
    forge.note(7, f"<!-- ask:v1 {json.dumps(planted)} -->\n", login="stranger")
    forge.items[7]["labels"].add("needs-owner")
    assert run(capsys, "list")[1] == []


def test_another_repos_ref_is_refused(forge: GitHub, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "open", "--kind", "decision", "--ref", "other/repo#7")
    assert code == 1 and "not in this checkout's repo" in err and not forge.items[7]["labels"]
