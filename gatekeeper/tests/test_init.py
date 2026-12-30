"""#4598: init.py scaffolds the policy of each rung additively, idempotently and fail-closed."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "gatekeeper/skills/gatekeeper/scripts/init.py"
POLICY = ".gatekeeper.yml"


def init(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", str(INIT), *args, "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    return work


@pytest.mark.parametrize("rung", ["1", "2", "3", "gatekeeper", "solo", "team"])
def test_a_fresh_repo_scaffolds_and_validates(repo: Path, rung: str) -> None:
    done = init(repo, "--rung", rung)
    assert done.returncode == 0, done.stderr
    checked = init(repo, "--rung", rung, "--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_the_rungs_write_what_each_adds(repo: Path) -> None:
    init(repo, "--rung", "1", "--gate-cmd", "make test")
    text = (repo / POLICY).read_text()
    assert "full: make test" in text and "reviewed_by: person" in text
    init(repo, "--rung", "3")
    text = (repo / POLICY).read_text()
    assert "cross_family: required" in text
    policy = yaml.safe_load(text)
    assert policy["spec"]["auto"] is True
    low, high = policy["risk"]["levels"]
    assert (low["spec"], low["merge"]) == ("policy", "gates")
    assert (high["label"], high["spec"], high["merge"]) == ("risk:high", "approval", "gates")


def test_rung_3_keeps_the_spec_and_level_keys_a_repo_set(repo: Path) -> None:
    (repo / POLICY).write_text(
        "spec:\n  auto: [bug]\nrisk:\n  levels:\n    - name: low\n      spec: approval\n"
        "    - name: high\n      label: needs-care\n      merge: go\n"
    )
    assert init(repo, "--rung", "3").returncode == 0
    policy = yaml.safe_load((repo / POLICY).read_text())
    assert policy["spec"]["auto"] == ["bug"]
    low, high = policy["risk"]["levels"]
    assert (low["spec"], low["merge"]) == ("approval", "gates")
    assert (high["label"], high["spec"], high["merge"]) == ("needs-care", "approval", "go")


def test_solo_takes_either_review(repo: Path) -> None:
    init(repo, "--rung", "solo")
    assert "reviewed_by: either" in (repo / POLICY).read_text()


def test_upgrading_keeps_what_the_repo_set(repo: Path) -> None:
    (repo / POLICY).write_text(
        "# my policy\nchecks:\n  full: just ci   # mine\nspec:\n  required: false\n"
        "risk:\n  levels:\n    - name: low\n      merge: approval\n      reviewed_by: none\n"
    )
    for rung in ("1", "2", "3"):
        assert init(repo, "--rung", rung, "--allow-downgrade").returncode == 0
    text = (repo / POLICY).read_text()
    assert "# my policy" in text and "full: just ci   # mine" in text
    assert "required: false" in text and "merge: approval" in text and "reviewed_by: none" in text


@pytest.mark.parametrize("rung", ["1", "2", "3"])
def test_rerunning_a_rung_changes_nothing(repo: Path, rung: str) -> None:
    init(repo, "--rung", rung)
    before = (repo / POLICY).read_text()
    done = init(repo, "--rung", rung)
    assert done.returncode == 0 and "nothing to change" in done.stdout
    assert (repo / POLICY).read_text() == before


@pytest.mark.parametrize("ask", ["1", "2"])
def test_a_lower_rung_refuses_unless_allowed(repo: Path, ask: str) -> None:
    init(repo, "--rung", "3")
    before = (repo / POLICY).read_text()
    refused = init(repo, "--rung", ask)
    assert refused.returncode == 1 and "downgrade" in refused.stderr
    assert (repo / POLICY).read_text() == before
    assert init(repo, "--rung", ask, "--allow-downgrade").returncode == 0
    after = (repo / POLICY).read_text().splitlines()
    assert all(line in after for line in before.splitlines())  # additive: nothing is removed


def test_dry_run_writes_nothing(repo: Path) -> None:
    done = init(repo, "--rung", "3", "--dry-run")
    assert done.returncode == 0 and "would write: .gatekeeper.yml" in done.stdout
    assert not (repo / POLICY).exists()


@pytest.mark.parametrize("bad", ["- a\n- b\n", "key: [unclosed\n"])
def test_a_malformed_policy_refuses_and_touches_nothing(repo: Path, bad: str) -> None:
    (repo / POLICY).write_text(bad)
    done = init(repo, "--rung", "3")
    assert done.returncode == 1 and "nothing written" in done.stderr
    assert (repo / POLICY).read_text() == bad


def test_check_fails_on_a_bad_policy(repo: Path) -> None:
    (repo / POLICY).write_text("nonsense_section: 1\n")
    assert init(repo, "--rung", "2", "--check").returncode == 1


@pytest.mark.parametrize("risk", ["1", "null", "[a]"])
def test_a_non_mapping_risk_section_refuses_cleanly(repo: Path, risk: str) -> None:
    (repo / POLICY).write_text(f"risk: {risk}\n")
    done = init(repo, "--rung", "3")
    assert (
        done.returncode == 1 and "Traceback" not in done.stderr and "nothing written" in done.stderr
    )
    assert (repo / POLICY).read_text() == f"risk: {risk}\n"
