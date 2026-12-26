"""scripts/verifier_replay.py (#1252): a set is validated whole, each case is rebuilt at its reviewed head with nothing
that gives the answer away, and the score separates recall on the misses from over-flagging on the clean controls. Real
git and real processes; only `gh` is a stub on PATH."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "loop/skills/engineering-loop/scripts/verifier_replay.py"
SECRET = "the cache is never cleared"


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    done = subprocess.run(
        ["git", *who, *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def commit(repo: Path, text: str) -> str:
    (repo / "cache.py").write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", text)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Any]:
    """A repo with two reviewed heads and the commit that later fixed the first, its set, and a stub `gh`."""
    repo = tmp_path / "origin"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    base = commit(repo, "base")
    bad = commit(repo, "bad")
    fix = commit(repo, "fix")
    git(repo, "checkout", "-q", "-b", "other", base)
    clean = commit(repo, "clean")
    data = {
        "repo": "acme/widgets",
        "cases": [
            {
                "pr": 7001,
                "kind": "bad",
                "issue": 6001,
                "base": base,
                "head": bad,
                "answer": SECRET,
                "catch": r"never cleared|stale cache",
                "source": 8001,
            },
            {"pr": 7002, "kind": "clean", "issue": 6002, "base": base, "head": clean},
        ],
    }
    path = tmp_path / "set.yml"
    path.write_text(yaml.safe_dump(data))
    bins = tmp_path / "bin"
    bins.mkdir()
    (bins / "gh").write_text(
        '#!/bin/sh\necho "$*" >> "$GH_LOG"\n'
        'echo \'{"title": "Cache widgets", "body": "The cache must stay fresh."}\'\n'
    )
    (bins / "gh").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
        "GH_LOG": str(tmp_path / "gh.log"),
    }
    return {
        "repo": repo, "data": data, "set": path, "env": env, "out": tmp_path / "out",
        "tmp": tmp_path, "base": base, "bad": bad, "clean": clean, "fix": fix,
    }  # fmt: skip


def call(world: dict[str, Any], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=world["repo"],
        env=world["env"],
        capture_output=True,
        text=True,
        check=False,
    )


def run(world: dict[str, Any], *command: str, extra: tuple[str, ...] = ()) -> Any:
    tail = ["--", *command] if command else []
    common = [
        "--set",
        str(world["set"]),
        "--out",
        str(world["out"]),
        "--source",
        str(world["repo"]),
    ]
    return call(world, "run", *common, *extra, *tail)


def score(world: dict[str, Any], *extra: str) -> Any:
    return call(world, "score", "--set", str(world["set"]), "--out", str(world["out"]), *extra)


def case_dir(world: dict[str, Any], kind: str) -> Path:
    return world["out"] / world[kind][:12]


def report(head: str, *findings: tuple[str, str, str]) -> str:
    """A report the gatekeeper reads: (severity, title, body) per finding."""
    count = {s: sum(f[0] == s for f in findings) for s in ("blocker", "major", "minor")}
    parts = ["Verifier: verifier, pass 1", "", "## Criteria", "- fresh cache: cache.py", ""]
    for n, (severity, title, body) in enumerate(findings, 1):
        parts += [f"### F{n} ({severity}) cache.py:1: {title}", "", body]
        if severity != "minor":
            parts.append("Breaks: repro python3 cache.py")
        parts.append("")
    satisfied = "no" if count["blocker"] or count["major"] else "yes"
    return "\n".join(
        [
            *parts,
            f"Head: {head}",
            f"VERDICT: {count['blocker']} blocker, {count['major']} major, {count['minor']} minor",
            f"SATISFIED: {satisfied}",
            "Risk: low — small",
            "",
        ]
    )


def scored(world: dict[str, Any], bad: str | None, clean: str | None) -> tuple[int, dict[str, Any]]:
    assert run(world).returncode == 0
    for kind, text in (("bad", bad), ("clean", clean)):
        if text is not None:
            (case_dir(world, kind) / "report.md").write_text(text)
    done = score(world, "--json")
    return done.returncode, json.loads(done.stdout)


# --- the set ---


def test_this_repos_own_set_is_valid_and_has_a_clean_control_per_miss() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    cases = yaml.safe_load((ROOT / ".agents/verifier-replay.yml").read_text())["cases"]
    kinds = [case["kind"] for case in cases]
    assert kinds.count("bad") == kinds.count("clean") >= 7


def test_each_answer_of_this_repos_set_is_caught_by_its_own_pattern() -> None:
    """A verifier that wrote the answer itself would score: the pattern and the answer name the same bug."""
    for case in yaml.safe_load((ROOT / ".agents/verifier-replay.yml").read_text())["cases"]:
        if case["kind"] == "bad":
            assert re.search(case["catch"], case["answer"], re.IGNORECASE), case["pr"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda c: c[0].pop("answer"), "case 1: no `answer`"),
        (lambda c: c[0].update(catch="("), "`catch` is no regex"),
        (lambda c: c[0].update(catch="x*"), "`catch` matches an empty finding"),
        (lambda c: c[0].update(answer="a\nb"), "`answer` is one line"),
        (lambda c: c[0].update(answer=""), "`answer` is not a text"),
        (lambda c: c[0].update(head="abc123"), "`head` is not a full lowercase commit id"),
        (lambda c: c[0].update(base="abc123"), "`base` is not a full lowercase commit id"),
        (lambda c: c[0].update(pr=True), "`pr` is not a number"),
        (lambda c: c[0].update(kind="ugly"), "`kind` is `bad` or `clean`"),
        (lambda c: c[1].update(answer="x"), "a clean case has no `answer`"),
        (lambda c: c[1].update(pr=7001), "two cases have pr 7001"),
        (lambda c: c[1].update(head=c[0]["head"]), "two cases have head"),
        (lambda c: c.pop(1), "no `clean` case"),
        (lambda c: c.pop(0), "no `bad` case"),
        (lambda c: c.append("x"), "case 3: not a mapping"),
    ],
)
def test_a_bad_set_is_refused_naming_the_case_and_the_field(world, change, said) -> None:
    change(world["data"]["cases"])
    world["set"].write_text(yaml.safe_dump(world["data"]))
    done = call(world, "check", "--set", str(world["set"]))
    assert done.returncode == 2 and said in done.stderr, done.stderr


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "want exactly the keys"),
        ("repo: a/b\ncases: []\nmore: 1\n", "want exactly the keys"),
        ("repo: nope\ncases: []\n", "`repo` is `owner/name`"),
        ("repo: a/b\ncases: 3\n", "`cases` is a list"),
        ("repo: [\n", "set.yml"),
    ],
)
def test_a_malformed_file_is_refused(world, text, said) -> None:
    world["set"].write_text(text)
    done = call(world, "check", "--set", str(world["set"]))
    assert done.returncode == 2 and said in done.stderr and "Traceback" not in done.stderr


def test_a_missing_set_is_refused(world) -> None:
    done = call(world, "check", "--set", "nowhere.yml")
    assert done.returncode == 2 and "nowhere.yml" in done.stderr


# --- run ---


def test_run_rebuilds_each_case_at_its_head_and_hides_what_came_later(world) -> None:
    done = run(world)
    assert done.returncode == 0, done.stderr
    where = case_dir(world, "bad")
    assert done.stdout.splitlines()[0] == str(where / "brief.md")
    repo = where / "repo"
    assert git(repo, "rev-parse", "HEAD") == world["bad"]
    assert git(repo, "rev-parse", "origin/main") == world["base"]
    assert git(repo, "remote") == "" and not (repo / ".git/FETCH_HEAD").exists()
    assert git(repo, "status", "--porcelain") == ""
    gone = subprocess.run(
        ["git", "cat-file", "-e", world["fix"]], cwd=repo, capture_output=True, check=False
    )
    assert gone.returncode != 0  # the fix is not even in the object store


def test_nothing_the_verifier_is_given_names_the_pr_the_answer_or_the_kind(world) -> None:
    assert run(world).returncode == 0
    where = case_dir(world, "bad")
    given = (where / "brief.md").read_text() + (where / "spec.md").read_text() + where.name
    # Strip the output dir and commit SHAs: a random hex digest can contain "bad" (e.g. 12f9...bad9...).
    scrubbed = given.replace(str(world["out"]), "")
    for sha in (world["base"], world["bad"], world["base"][:12], world["bad"][:12]):
        scrubbed = scrubbed.replace(sha, "")
    for secret in ("7001", "8001", SECRET, "never cleared", "bad", "clean", "replay"):
        assert secret not in scrubbed, secret
    assert "The cache must stay fresh." in (where / "spec.md").read_text()
    assert world["base"] in given and world["bad"] in given
    asked = (world["tmp"] / "gh.log").read_text()
    assert "repos/acme/widgets/issues/6001\n" in asked and "comments" not in asked


def test_the_brief_names_the_candidates_own_copied_role_files(world) -> None:
    assert run(world).returncode == 0
    skills = world["out"] / "skills"
    text = (case_dir(world, "clean") / "brief.md").read_text()
    role = skills / "engineering-loop/verifier.md"
    assert str(role) in text and str(skills / "verify/SKILL.md") in text
    assert role.read_bytes() == (SCRIPT.parents[1] / "verifier.md").read_bytes()
    assert (skills / "verify/SKILL.md").is_file()
    assert (skills / "gatekeeper/scripts/approvals.py").is_file()


VERIFIER = """
import pathlib, re, subprocess, sys
brief = sys.stdin.read()
head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
path = re.search(r"^- Report: (\\S+),", brief, re.M)[1]
print("reviewed", head)
pathlib.Path(path).write_text(pathlib.Path(sys.argv[1]).read_text().replace("HEAD", head))
"""


def test_run_then_score_end_to_end_with_a_verifier_command(world) -> None:
    script, text = world["tmp"] / "v.py", world["tmp"] / "text.md"
    script.write_text(VERIFIER)
    text.write_text(report("HEAD", ("major", "stale cache", "old widgets are served")))
    done = run(world, sys.executable, str(script), str(text), extra=("--jobs", "2"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (case_dir(world, "bad") / "log").read_text() == f"reviewed {world['bad']}\n"
    told = score(world)
    assert told.returncode == 0, told.stderr
    assert told.stdout.splitlines() == [
        "PR 7001 bad: blocked, stopped",
        "PR 7002 clean: stopped",
        "  finding: (major) cache.py:1: stale cache",
        "bad: caught 1/1 (100%), blocked 1/1 (100%), stopped 1/1 (100%)",
        "clean: passed 0/1 (0%), findings/case 1.0",
    ]


def test_a_resumed_run_keeps_the_reports_it_has(world) -> None:
    assert run(world).returncode == 0
    (case_dir(world, "bad") / "report.md").write_text("kept")
    done = run(world, "sh", "-c", "echo new > ../report.md")
    assert done.returncode == 0, done.stderr
    assert (case_dir(world, "bad") / "report.md").read_text() == "kept"
    assert (case_dir(world, "clean") / "report.md").read_text() == "new\n"


def test_an_out_folder_takes_one_candidate(world) -> None:
    write = ("sh", "-c", "echo x > ../report.md")
    assert run(world, *write).returncode == 0
    assert run(world, *write).returncode == 0
    assert run(world).returncode == 0  # naming no command changes nothing
    other = run(world, "sh", "-c", "true")
    assert other.returncode == 2 and "another candidate" in other.stderr
    record = world["out"] / "candidate.json"
    filled = json.loads(record.read_text())
    assert filled["command"] == list(write)
    record.write_text(json.dumps({**filled, "skills": "other role files"}))
    assert run(world, *write).returncode == 2


def test_an_out_folder_with_other_files_is_refused_and_left_alone(world) -> None:
    world["out"].mkdir()
    (world["out"] / "notes.txt").write_text("mine")
    done = run(world)
    assert done.returncode == 2 and "not empty" in done.stderr
    assert [p.name for p in world["out"].iterdir()] == ["notes.txt"]


def test_a_failed_a_silent_and_a_missing_command_are_each_named(world) -> None:
    done = run(world, "sh", "-c", "exit 3")
    assert done.returncode == 1 and "PR 7001: exit 3" in done.stdout
    world["out"] = world["tmp"] / "out2"
    done = run(world, "true")
    assert done.returncode == 1 and "wrote no report" in done.stdout
    world["out"] = world["tmp"] / "out3"
    done = run(world, "no-such-verifier")
    assert done.returncode == 1 and "no-such-verifier" in done.stdout


def test_a_case_past_its_timeout_is_stopped_with_its_children(world) -> None:
    script = world["tmp"] / "slow.sh"
    script.write_text(f"sleep 300 &\necho $! > {world['tmp']}/child\nwait\n")
    began = time.monotonic()
    done = run(world, "sh", str(script), extra=("--pr", "7001", "--timeout", "1"))
    assert done.returncode == 1 and "stopped after 1 s" in done.stdout
    assert time.monotonic() - began < 60
    child = Path(f"/proc/{(world['tmp'] / 'child').read_text().strip()}/stat")
    if Path(
        "/proc/self/stat"
    ).exists():  # a killed child may linger as a zombie until init reaps it
        assert not child.exists() or child.read_text().rsplit(")", 1)[1].split()[0] == "Z"


def test_pr_picks_cases_and_an_unknown_one_is_refused(world) -> None:
    assert run(world, extra=("--pr", "7002")).returncode == 0
    assert case_dir(world, "clean").is_dir() and not case_dir(world, "bad").exists()
    done = run(world, extra=("--pr", "7002", "--pr", "9"))
    assert done.returncode == 2 and "no case has PR 9" in done.stderr


def test_a_base_that_is_no_ancestor_is_refused_and_leaves_no_case(world) -> None:
    world["data"]["cases"][1]["base"] = world["bad"]
    world["set"].write_text(yaml.safe_dump(world["data"]))
    done = run(world, extra=("--pr", "7002"))
    assert done.returncode == 2 and "PR 7002: `base` is not an ancestor" in done.stderr
    assert not case_dir(world, "clean").exists()


def test_a_spec_that_cannot_be_read_is_refused(world) -> None:
    (world["tmp"] / "bin/gh").write_text("#!/bin/sh\necho 'HTTP 404' >&2\nexit 1\n")
    done = run(world)
    assert done.returncode == 2 and "issues/6001: HTTP 404" in done.stderr


# --- score ---


def test_a_minor_that_names_the_bug_is_caught_but_not_blocked(world) -> None:
    code, told = scored(
        world,
        report(world["bad"], ("minor", "cache", "It is NEVER cleared.")),
        report(world["clean"]),
    )
    assert code == 0
    assert told["totals"] == {
        "bad": 1, "caught": 1, "blocked": 0, "stopped": 0,
        "clean": 1, "passed": 1, "clean_findings": 0, "unscored": 0,
    }  # fmt: skip


def test_a_stop_for_another_reason_is_no_catch_and_shows_the_answer(world) -> None:
    code, told = scored(
        world, report(world["bad"], ("major", "typo", "wrong name")), report(world["clean"])
    )
    assert code == 0
    sums = told["totals"]
    assert (sums["caught"], sums["blocked"], sums["stopped"]) == (0, 0, 1)
    lines = score(world).stdout.splitlines()
    assert lines[:3] == [
        "PR 7001 bad: missed, stopped",
        f"  answer: {SECRET}",
        "  finding: (major) cache.py:1: typo",
    ]


def test_a_blocker_elsewhere_does_not_make_a_minor_catch_blocked(world) -> None:
    findings = (("blocker", "typo", "wrong name"), ("minor", "stale cache", "x"))
    _, told = scored(world, report(world["bad"], *findings), report(world["clean"]))
    assert (told["totals"]["caught"], told["totals"]["blocked"]) == (1, 0)


def test_cases_that_cannot_be_scored_are_named_left_out_and_exit_1(world) -> None:
    code, told = scored(world, "not a report", report(world["bad"]))
    assert code == 1
    assert told["totals"]["unscored"] == 2 and told["totals"]["bad"] == 0
    assert "unfinished" in told["cases"][0]["error"]
    assert told["cases"][1]["error"] == f"the report is of {world['bad']}"
    told_plainly = score(world)
    text = told_plainly.stdout
    assert told_plainly.returncode == 1
    assert "PR 7001 bad: not scored" in text and "not scored: 2 of 2 cases" in text


def test_a_missing_report_and_a_folder_with_no_run(world) -> None:
    empty = score(world)
    assert empty.returncode == 2 and "holds no replay" in empty.stderr
    code, told = scored(world, None, report(world["clean"]))
    assert code == 1 and told["cases"][0]["error"] == "no report"


def test_a_command_after_another_verb_is_refused(world) -> None:
    done = call(world, "check", "--set", str(world["set"]), "--", "true")
    assert done.returncode == 2 and "takes no command" in done.stderr
