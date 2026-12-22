"""#4948: a PR that bumps the pack across the #4755 key rename can't change the base's .gatekeeper.yml, so the base's
old keys are read under their current names with an `ignored:` line each; the working tree's copy stays refused."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from approvals_harness import approvals, git_in

OLD = """checks:
  gate: "true"
  affected: "true"
  machine_exit: 78
loop:
  local_ci_env: [GATE_TIER]
  pack_staleness: refuse
  required: true
  forge_remote: origin
  pre_land: "true"
  head_proof: {status: gate-ui, env: [GATE_UI]}
  spec_required: true
  rerun_pusher: ci[bot]
  cap: 3
  stalled_after_hours: 4
  session_required: true
  session_field_id: X
verifier:
  max_passes: 2
bot:
  "dependabot[bot]":
    paths: [uv.lock]
targets:
  dev:
    loop: {required: false, spec_required: false}
"""
NEW = 'checks:\n  full: "true"\n'


@pytest.fixture(autouse=True)
def fresh() -> None:
    for cached in (approvals.default_base, approvals.unbased, approvals.differs):
        if clear := getattr(cached, "cache_clear", None):
            clear()
    approvals.DEPRECATED.clear()


def repo_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: str, tree: str) -> Path:
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    origin.mkdir()
    repo.mkdir()
    git_in(origin, "init", "-q", "--bare", "-b", "main")
    git_in(repo, "init", "-q", "-b", "main")
    git_in(repo, "config", "user.name", "t")
    git_in(repo, "config", "user.email", "t@t")
    git_in(repo, "config", "commit.gpgsign", "false")
    git_in(repo, "remote", "add", "origin", str(origin))
    (repo / ".gatekeeper.yml").write_text(base)
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "base")
    git_in(repo, "push", "-q", "origin", "main")
    git_in(repo, "remote", "set-head", "origin", "main")
    git_in(repo, "switch", "-qc", "bump")
    (repo / ".gatekeeper.yml").write_text(tree)
    git_in(repo, "commit", "-qam", "bump")
    monkeypatch.chdir(repo)
    return repo


def test_check_setup_passes_on_a_base_in_the_old_spellings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, NEW)
    code = approvals.main(["check", "setup"])
    out = capsys.readouterr()
    assert code == 0, out.out + out.err
    old = [approvals.said_key(*key) for key in approvals.RENAMED]
    for key in [*old, "loop.cap", "verifier.max_passes", "loop.session_field_id"]:
        assert f"`{key}`" in out.err, key
    read = approvals.settings(approvals.project()[1])
    assert read["gate"] == "true" and read["affected_tests"] == "true"
    assert read["bot"] == [{"login": "dependabot[bot]", "paths": ["uv.lock"]}]
    # project() already applied main's entry, so the `dev` one is read from the whole base copy
    dev = approvals.settings(approvals.targeted(approvals.Policy(approvals.base_copy(OLD)), "dev"))
    assert dev["required"] is False and dev["spec_required"] is False


@pytest.mark.parametrize(("old", "new"), list(approvals.RENAMED.items()), ids=str)
def test_an_old_base_reads_as_the_new_one_does(old: tuple[str, str], new: tuple[str, str]) -> None:
    values = {
        "bot": {"a[bot]": {"paths": ["x"]}},
        "targets": {"dev": {"spec": {"required": False}}},
        "gate": "g",
        "affected": "a",
        "machine_exit": 78,
        "local_ci_env": ["V"],
        "pack_staleness": "warn",
        "required": False,
        "forge_remote": "fork",
        "pre_land": "p",
        "head_proof": {"status": "s", "env": ["E"]},
        "spec_required": False,
        "rerun_pusher": "r",
    }
    value = values[old[1] or old[0]]

    def read(section: str, key: str) -> dict:
        text = yaml.safe_dump({section: {key: value} if key else value})
        return approvals.settings(approvals.Policy(approvals.base_copy(text)))

    assert read(*old) == read(*new)


@pytest.mark.parametrize(
    "argv", [["lint-issue", "1"], ["record", "checks"], ["affected-tests"], ["check", "merge", "1"]]
)
def test_no_verb_refuses_the_old_base(
    argv: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, NEW)
    approvals.main(argv)  # it may stop later, on a forge this repo has not
    out = capsys.readouterr()
    assert "write it as" not in out.out + out.err
    assert "`checks.gate` is renamed (#4755): read as `checks.full`" in out.err


def test_the_working_tree_stays_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, NEW + "bot: {}\n")
    assert approvals.main(["check", "setup"]) == 1
    assert "`bot` is renamed (#4755): write it as `bot_lanes`" in capsys.readouterr().out


@pytest.mark.parametrize("both", ["checks: {gate: a, full: b}", "bot: {}\nbot_lanes: {}"])
def test_a_base_with_both_spellings_is_refused(both: str) -> None:
    with pytest.raises(approvals.Refused, match="sets both"):
        approvals.base_copy(both)
