"""scripts/loop.py: verifier angles (#5217). `angles-due` decides from the base's `.agents/loop.yml`, a real git diff,
labels and the risk rating which extra verifier passes a PR gets, and `brief --angle` and `stamp --angle` run one. Each
trigger is tested on `security` and on `migrations`, an angle no code knows, so neither name can be special."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_loop import gk, issue, loop, offline, pull, verdict_on  # noqa: F401

ANGLES = """\
verifier:
  angles:
    security:
      enabled: true
      skill: none
      triggers:
        paths: ["**/auth/**", "**/passkey*"]
        diff_patterns: ['verify\\s*=\\s*False']
        labels: [security]
        risk_levels: [critical]
      skip_label: security:skip
      model_floor: big-model
    migrations:
      enabled: true
      skill: none
      triggers:
        paths: ["db/migrations/**"]
        diff_patterns: ['(?i)drop table']
        labels: [schema]
        risk_levels: [high]
"""
POLICY = "checks:\n  full: 'true'\n"


def git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


class Repo:
    """A checkout of a bare origin, its PR branch cut from main, with the forge's PR node made from the real commits."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.work, self.monkeypatch = tmp / "work", monkeypatch
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(tmp / "o.git")], check=True
        )
        subprocess.run(["git", "clone", "-q", str(tmp / "o.git"), str(self.work)], check=True)
        for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
            git(self.work, "config", key, value)
        git(self.work, "checkout", "-q", "-b", "main")
        monkeypatch.chdir(self.work)
        monkeypatch.setenv("HOME", str(tmp / "home"))
        self.issues: list[dict[str, Any]] = []
        self.reviews: tuple[dict[str, Any], ...] = ()
        self.labels: tuple[str, ...] = ()

    def commit(self, files: dict[str, str | None]) -> str:
        for name, text in files.items():
            path = self.work / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "c", "--allow-empty")
        return git(self.work, "rev-parse", "HEAD")

    def base(self, config: str | None = ANGLES, policy: str = POLICY, **files: str) -> Repo:
        self.commit(
            {"README.md": "hi\n", ".gatekeeper.yml": policy, **files}
            | ({".agents/loop.yml": config} if config is not None else {})
        )
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "checkout", "-q", "-b", "feature")
        return self

    def pr(self, files: dict[str, str | None], *labels: str) -> Repo:
        head = self.commit(files)
        self.labels = labels
        paths = tuple(git(self.work, "diff", "--name-only", "origin/main", head).splitlines())

        def node(_number: int) -> dict[str, Any]:
            found = pull(labels=self.labels, files=paths, reviews=self.reviews)
            found["body"] = "Part of #1\nSpec deviations: none\n"
            return found | {
                "headRefOid": head,
                "baseRefOid": git(self.work, "rev-parse", "origin/main"),
            }

        self.monkeypatch.setattr(gk, "pull_request", node)
        self.monkeypatch.setattr(gk, "closing_issues", lambda _pull: self.issues)
        self.monkeypatch.setattr(gk, "merged_high", lambda _branch, _tags: [])
        self.monkeypatch.setattr(
            gk, "merge_base", lambda base, sha: git(self.work, "merge-base", f"origin/{base}", sha)
        )
        return self

    def due(self, capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, Any]]:
        capsys.readouterr()
        code = loop.main(["angles-due", "7", "--json"])
        out = capsys.readouterr().out
        assert code == 0, out
        return {row["angle"]: row for row in json.loads(out)}

    def states(self, capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
        return {name: row["state"] for name, row in self.due(capsys).items()}

    def refused(self, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
        capsys.readouterr()
        assert loop.main(list(argv) or ["angles-due", "7"]) == 1
        return capsys.readouterr().out


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    return Repo(tmp_path, monkeypatch)


# --- nothing due ---


@pytest.mark.parametrize(
    "config",
    [
        None,
        "backend: native\n",
        "verifier:\n  angles:\n",
        ANGLES.replace("enabled: true", "enabled: false"),
        ANGLES.replace("      enabled: true\n", ""),  # off is the default
    ],
)
def test_no_enabled_angle_is_due_and_reads_no_diff_or_issue(
    repo: Repo, config: str | None, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    repo.base(config).pr({"src/auth/login.py": "verify=False\n"}, "security", "risk:critical")

    def never(*_args: Any) -> None:
        raise AssertionError("read with no angle on")

    for name in ("merge_base", "closing_issues", "rating"):
        monkeypatch.setattr(gk, name, never)
    assert "triggered" not in repo.states(capsys).values()
    assert loop.main(["angles-due", "7"]) == 0
    assert capsys.readouterr().out.endswith("PR #7: angles due: none\n")


def test_a_routine_pr_is_not_triggered_for_any_angle(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"docs/authors.md": "x\n", "src/app.py": "a = 1\n"}, "docs")
    assert repo.states(capsys) == {"security": "not-triggered", "migrations": "not-triggered"}


# --- each trigger, on each angle, triggers that angle alone ---


@pytest.mark.parametrize(
    ("files", "labels", "angle", "reason"),
    [
        ({"src/auth/login.py": "x\n"}, (), "security", "path `src/auth/login.py` matches"),
        (
            {"auth/login.py": "x\n"},
            (),
            "security",
            "matches `**/auth/**`",
        ),  # `**/` is no folder too
        ({"passkey.ts": "x\n"}, (), "security", "matches `**/passkey*`"),
        ({"src/http.py": "\nget(verify = False)\n"}, (), "security", "at src/http.py:2"),
        ({"a.py": "x\n"}, ("security",), "security", "label `security`"),
        ({"a.py": "x\n"}, ("risk:critical",), "security", "risk level `critical`"),
        ({"db/migrations/1.sql": "x\n"}, (), "migrations", "matches `db/migrations/**`"),
        ({"ops/clean.sql": "DROP TABLE t;\n"}, (), "migrations", "at ops/clean.sql:1"),
        ({"a.py": "x\n"}, ("schema",), "migrations", "label `schema`"),
        ({"a.py": "x\n"}, ("risk:high",), "migrations", "risk level `high`"),
    ],
)
def test_each_trigger_holds_for_its_own_angle_alone(
    repo: Repo,
    files: dict[str, str | None],
    labels: tuple[str, ...],
    angle: str,
    reason: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = repo.base().pr(files, *labels).due(capsys)
    assert found[angle]["state"] == "triggered"
    assert reason in " ".join(found[angle]["reasons"])
    assert [name for name, row in found.items() if row["state"] == "triggered"] == [angle]


def test_a_linked_issues_label_triggers(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.base().pr({"a.py": "x\n"})
    repo.issues = [issue(1, "schema")]
    assert repo.states(capsys) == {"security": "not-triggered", "migrations": "triggered"}


def test_a_moved_or_deleted_file_triggers_by_its_old_path(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    text = "same text\n" * 20
    repo.base(**{"src/auth/a.py": text}).pr({"src/auth/a.py": None, "src/other/a.py": text})
    assert repo.states(capsys)["security"] == "triggered"


def test_a_pattern_reads_added_lines_only(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.base(**{"h.py": "a\nverify=False\nb\n"}).pr({"h.py": "a\nb\nc\n"})
    assert repo.states(capsys)["security"] == "not-triggered"


@pytest.mark.parametrize(
    "text",
    [
        "++ b/x\n-- y\n@@ -1 +1 @@\nverify=False\n",  # lines that look like a diff's own headers
        "a\x0cb\nverify=False\n",  # a form feed is no line end
    ],
)
def test_a_pattern_is_found_past_text_that_looks_like_a_diff(
    repo: Repo, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = text.split("\n").index("verify=False") + 1
    found = repo.base().pr({"h.txt": text}).due(capsys)["security"]
    assert found["reasons"] == [f"diff pattern `verify\\s*=\\s*False` at h.txt:{lines}"]


def test_the_answer_is_the_same_from_a_subfolder_and_under_a_persons_git_config(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "".join(f"{n}\n" for n in range(9))
    repo.base(**{"h.py": text}).pr(
        {"h.py": text.replace("1\n", "x\n").replace("4\n", "verify=False\n"), "auth/a.py": "x\n"}
    )
    before = repo.due(capsys)
    assert before["security"]["reasons"][1].endswith("at h.py:5")
    for key, value in (("diff.relative", "true"), ("diff.interHunkContext", "9")):
        git(repo.work, "config", key, value)
    (repo.work / "docs").mkdir()
    monkeypatch.setattr(gk, "toplevel", lambda: repo.work)
    monkeypatch.chdir(repo.work / "docs")
    assert repo.due(capsys) == before


def test_a_prs_gitattributes_hides_no_line(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.base().pr({".gitattributes": "*.py -diff\n", "h.py": "verify=False\n"})
    assert repo.states(capsys)["security"] == "triggered"


def test_the_output_names_the_place_never_the_line(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"h.py": "k = 'hunter2'; verify=False\n"})
    assert loop.main(["angles-due", "7"]) == 0
    out = capsys.readouterr().out
    assert "h.py:1" in out and "model floor: big-model" in out and "hunter2" not in out
    assert out.endswith("PR #7: angles due: security\n")


# --- the base decides ---


@pytest.mark.parametrize(
    "edit",
    [
        ANGLES.replace("enabled: true", "enabled: false"),
        ANGLES.replace('"**/auth/**", ', ""),
        "backend: native\n",
        None,
    ],
)
def test_a_pr_cannot_switch_off_the_angle_it_triggers(
    repo: Repo, edit: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"src/auth/login.py": "x\n", ".agents/loop.yml": edit})
    assert repo.states(capsys)["security"] == "triggered"


def test_a_pr_that_adds_an_angle_does_not_get_it_yet(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base("backend: native\n").pr({"src/auth/a.py": "x\n", ".agents/loop.yml": ANGLES})
    assert repo.states(capsys) == {}


# --- skip_label ---


def test_the_skip_label_skips_a_triggered_angle_and_says_what_it_skipped(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"src/auth/a.py": "x\n"}, "security:skip")
    assert repo.states(capsys) == {"security": "skipped", "migrations": "not-triggered"}
    loop.main(["angles-due", "7"])
    out = capsys.readouterr().out
    assert "security: skipped by label `security:skip` (path `src/auth/a.py`" in out
    repo.labels = ("schema", "security:skip")  # another angle's skip label skips nothing here
    assert repo.states(capsys)["migrations"] == "triggered"


def test_a_skip_label_on_the_linked_issue_skips_nothing(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"src/auth/a.py": "x\n"})
    repo.issues = [issue(1, "security:skip")]
    assert repo.states(capsys)["security"] == "triggered"


# --- the skill ---


def with_skill(name: str) -> str:
    return ANGLES.replace("skill: none", f"skill: {name}", 1)


def test_an_installed_skill_is_named_with_its_path_in_the_repo(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base(with_skill("my-review"), **{".claude/skills/my-review/SKILL.md": "x\n"})
    found = repo.pr({"src/auth/a.py": "x\n"}).due(capsys)["security"]
    assert found["skill"] == "the `my-review` skill (`.claude/skills/my-review/SKILL.md`)"


def test_a_pack_skill_is_found_by_name(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.base(with_skill("security-review")).pr({"src/auth/a.py": "x\n"})
    assert repo.due(capsys)["security"]["skill"] == "the `security-review` skill"


@pytest.mark.parametrize("path", ["review/sec", "review/sec/", "review/sec/SKILL.md"])
def test_a_skill_path_is_read_on_the_base(
    repo: Repo, path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base(with_skill(path), **{"review/sec/SKILL.md": "x\n"}).pr({"auth/a.py": "x\n"})
    assert repo.due(capsys)["security"]["skill"] == "`review/sec/SKILL.md`"


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("no-such-skill-5217", "is not installed here"),
        ("review/none", "is not on the base branch"),
        ("../elsewhere", "must be a path inside the repo"),
        ("/etc/skill", "must be a path inside the repo"),
    ],
)
def test_a_skill_nothing_holds_is_refused_only_when_its_angle_is_due(
    repo: Repo, name: str, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base(with_skill(name)).pr({"src/auth/a.py": "x\n"})
    assert said in repo.refused(capsys)
    repo.pr({"src/auth/a.py": None, "b.py": "x\n"})
    assert repo.states(capsys)["security"] == "not-triggered"


# --- a config that does not read is refused, never read as nothing due ---


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (ANGLES.replace("triggers:", "trigers:", 1), "trigers is no key of an angle"),
        (ANGLES.replace("paths:", "path:", 1), "triggers.path is no trigger"),
        (ANGLES.replace("enabled: true", "enabled: yes", 1), "enabled is 'yes'"),
        (ANGLES.replace("[security]", "security"), "triggers.labels must be a list of strings"),
        (ANGLES.replace("verify", "(verify"), "is no regular expression"),
        (ANGLES.replace("[critical]", "[severe]"), "names `severe`, no level"),
        (ANGLES.replace("    security:", "    functional:"), "the verifier's own pass"),
        (ANGLES.replace("    security:", "    Security:"), "an angle's name is lower case"),
        ("verifier: {angles: {x: {enabled: true}}}\n", "is enabled with no trigger"),
        ("verifier: {angles: [security]}\n", "`verifier.angles` must be a map"),
        ("verifier: {angles: [\n", "does not parse"),
    ],
)
def test_a_config_that_does_not_read_is_refused(
    repo: Repo, config: str, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base(config).pr({"src/auth/a.py": "x\n"})
    assert said in repo.refused(capsys)


def test_a_diff_git_cannot_read_is_refused(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.base().pr({"a.py": "x\n"})
    monkeypatch.setattr(gk, "merge_base", lambda _base, _sha: "d" * 40)
    assert "can't be fetched, so the diff can't be judged" in repo.refused(capsys)


# --- a pass of an angle ---


def briefed(repo: Repo, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    repo.monkeypatch.setattr(gk, "conflicted", lambda *_args: [])
    repo.monkeypatch.setattr(gk, "overlaps", lambda _pr: [])
    repo.monkeypatch.setattr(gk, "unforced", lambda _pull: None)
    capsys.readouterr()
    assert loop.main(["brief", "7", *argv]) == 0, capsys.readouterr().out
    return capsys.readouterr().out


def angle_verdict(head: str, angle: str, number: int) -> dict[str, Any]:
    heading = f"Angle: {angle} · Verifier (codex), pass {number}"
    return verdict_on(head, "0 blocker, 1 major, 0 minor", satisfied="no", heading=heading)


@pytest.mark.parametrize("angle", ["security", "migrations"])
def test_an_angles_brief_names_its_skill_and_counts_its_own_passes(
    repo: Repo, angle: str, capsys: pytest.CaptureFixture[str]
) -> None:
    config = ANGLES.replace("skill: none", "skill: review/sec")
    repo.base(config, **{"review/sec/SKILL.md": "x\n"}).pr({"src/auth/a.py": "x\n"})
    head = git(repo.work, "rev-parse", "HEAD")
    repo.reviews = (
        verdict_on(head, heading="Verifier (codex), pass 1"),
        verdict_on(head, heading="Verifier (codex), pass 2"),
        angle_verdict(head, angle, 1),
    )
    out = briefed(repo, capsys, "--angle", angle)
    assert "as the verifier, pass 2," in out, out
    assert f"- Angle: {angle}. Review the diff for this angle alone" in out
    base = git(repo.work, "rev-parse", "origin/main")
    assert f"follow `review/sec/SKILL.md` as the base has it (`git show {base}:review/sec" in out
    assert f"--pass 2 --angle {angle}`" in out
    assert f"- Report: tmp/loop/pr7-{angle}-v2.md" in out
    assert f"- Previous report: tmp/loop/pr7-{angle}-v1.md" in out
    assert "- Acceptance tests:" not in out and "- Gates:" not in out


def test_the_functional_brief_is_unchanged_by_an_angles_passes(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base().pr({"src/auth/a.py": "x\n"})
    before = briefed(repo, capsys)
    repo.reviews = (angle_verdict(git(repo.work, "rev-parse", "HEAD"), "security", 1),)
    assert briefed(repo, capsys) == before == briefed(repo, capsys, "--angle", "functional")
    assert "- Report: tmp/loop/pr7-v1.md" in before and "Angle" not in before


@pytest.mark.parametrize("angle", ["privacy", "migrations"])
def test_a_brief_for_an_angle_that_is_off_or_undeclared_is_refused(
    repo: Repo, angle: str, capsys: pytest.CaptureFixture[str]
) -> None:
    head, _, tail = ANGLES.partition("    migrations:")
    config = f"{head}    migrations:{tail.replace('enabled: true', 'enabled: false')}"
    repo.base(config).pr({"src/auth/a.py": "x\n"})
    monkeypatch = repo.monkeypatch
    monkeypatch.setattr(gk, "conflicted", lambda *_args: [])
    said = repo.refused(capsys, "brief", "7", "--angle", angle)
    assert "enables no such angle (enabled: security)" in said


def test_stamp_writes_the_angle_line_the_verdict_is_recorded_by(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.base()
    report = repo.work / "r.md"
    body = "## Criteria\n\n- No bypass.\n\nRisk: low — a fixture\n"
    report.write_text(body)
    argv = ["stamp", str(report), "--pass", "1", "--signature", "codex/m/high"]
    assert loop.main([*argv, "--angle", "security"]) == 0, capsys.readouterr().out
    assert report.read_text().startswith(
        "Verifier: codex/m/high, pass 1\nAngle: security\n\n## Criteria"
    )
    assert gk.report_angle(report) == "security"
    assert loop.main([*argv, "--angle", "security"]) == 0  # a restamp writes it once
    assert report.read_text().count("Angle:") == 1
    report.write_text(body)
    assert loop.main(argv) == 0 and "Angle:" not in report.read_text()


def test_no_angle_is_named_in_the_code() -> None:
    """An angle is config: the scripts that trigger, brief, record and gate one hold no angle's name."""
    config = Path(__file__).resolve().parents[2] / "agents/skills/orchestrating-agents/scripts"
    for path in (Path(loop.__file__), Path(gk.__file__), config / "loop_config.py"):
        for name in ("security", "migrations"):
            assert f'"{name}"' not in path.read_text(), f"{path.name} names {name}"
