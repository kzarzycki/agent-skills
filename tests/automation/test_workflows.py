from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict:
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def _steps(workflow: dict) -> list[dict]:
    return [step for job in workflow["jobs"].values() for step in job.get("steps", [])]


def test_engineering_ci_runs_on_every_pr_and_all_deterministic_gates() -> None:
    workflow = _workflow("engineering-ci.yml")
    # qualify is a required check: a path-filtered PR run never reports, so the PR never merges
    assert not workflow["on"]["pull_request"]
    assert workflow["on"]["push"]["branches"] == ["main"]
    assert "paths" not in workflow["on"]["push"]
    assert workflow["on"]["schedule"]
    commands = "\n".join(step.get("run", "") for step in _steps(workflow))
    whitespace = next(
        step for step in _steps(workflow) if step.get("name") == "Check changed-file whitespace"
    )

    assert whitespace["env"]["BASE_SHA"] == (
        "${{ github.event.pull_request.base.sha || github.event.before }}"
    )
    assert "HEAD^" not in whitespace["run"]
    fast = next(st for st in _steps(workflow) if st.get("run") == "mise run check-fast")
    batch = next(st for st in _steps(workflow) if st.get("run") == "mise run test-batch")
    full = next(st for st in _steps(workflow) if st.get("run") == "mise run check")
    test_map = next(st for st in _steps(workflow) if st.get("with", {}).get("path") == ".test-map")
    # a `tests` dispatch (the break-glass proof's rerun) runs rerun-tests on those ids instead
    assert fast["if"] == (
        "github.event_name != 'schedule' && github.event_name != 'workflow_dispatch'"
        " && steps.tested.outputs.skip != 'true' && steps.record.outputs.recorded != 'true'"
    )
    # one test run per tree (#1821): only a Mergify batch's draft PR runs the tests, against its base, and only it
    # reads the test map; a PR head runs the cheap checks alone
    assert "env" not in fast
    on_a_batch = "startsWith(github.head_ref, 'mergify/merge-queue/')"
    assert test_map["if"] == on_a_batch
    assert (
        batch["if"] == f"{on_a_batch} && steps.read.outputs.red != 'read'"
    )  # a rerun's read of the red skips it
    assert batch["env"]["GATE_BASE"] == "${{ github.event.pull_request.base.sha }}"
    # a dispatch with an empty `tests` is a full run too (#3260); the map and durations steps stay schedule-only
    assert full["if"] == (
        "(github.event_name == 'schedule' || (github.event_name == 'workflow_dispatch' && inputs.tests == ''))"
        " && steps.tested.outputs.skip != 'true'"
    )
    # the prep step makes `.test-map/`, which the coverage plugin's files need under that same run
    prep = next(st for st in _steps(workflow) if "mkdir -p .test-map" in st.get("run", ""))
    assert prep["if"] == full["if"]
    map_step = next(st for st in _steps(workflow) if st.get("id") == "map")
    assert "workflow_dispatch" not in map_step["if"] and "'schedule'" in map_step["if"]
    for command in (
        "mise install",
        "uv sync --frozen",
        "mise run check-fast",
        "mise run test-batch",
        "mise run check",
        "git diff --check",
    ):
        assert command in commands


def test_the_scheduled_run_runs_acceptance_all_and_a_red_one_opens_the_nightly_issue() -> None:
    """#1386: the scheduled run runs every spec's acceptance checks, and a red one calls `nightly.py red`."""
    workflow = _workflow("engineering-ci.yml")
    jobs = workflow["jobs"]
    acceptance = jobs["acceptance"]
    assert acceptance["if"] == "github.event_name == 'schedule'"
    assert any(step.get("run", "").endswith("acceptance.py --all") for step in acceptance["steps"])
    red = jobs["nightly-red"]
    assert set(red["needs"]) == {"qualify", "acceptance", "agent-sync-frozen"}
    assert red["if"].startswith("always() && github.event_name == 'schedule'")
    for job in red["needs"]:
        assert f"needs.{job}.result == 'failure'" in red["if"]
    # the one job that writes issues; the workflow's default stays read-only
    assert red["permissions"]["issues"] == "write"
    assert "issues" not in workflow["permissions"]
    call = next(step for step in red["steps"] if "nightly.py red" in step.get("run", ""))
    for flag in ("--last-green", "--red", "--run"):
        assert flag in call["run"]


def test_the_frozen_agent_sync_runs_on_an_apm_change_and_nightly() -> None:
    """#3230: `agent-sync --frozen` runs on a PR that changes apm.yml, apm.lock.yaml or mise.toml, and nightly."""
    job = _workflow("engineering-ci.yml")["jobs"]["agent-sync-frozen"]
    assert job["if"] == "github.event_name == 'pull_request' || github.event_name == 'schedule'"
    changed = next(step for step in job["steps"] if step.get("id") == "changed")
    assert changed["if"] == "github.event_name == 'pull_request'"
    assert (
        'git diff --quiet "$BASE_SHA"...HEAD -- apm.yml apm.lock.yaml mise.toml' in changed["run"]
    )
    frozen = next(
        step for step in job["steps"] if step.get("run") == "mise run agent-sync --frozen"
    )
    # every step after the diff is skipped together, so the job still reports on a PR it does not check
    after = job["steps"][job["steps"].index(changed) + 1 :]
    assert frozen in after
    assert all(step["if"] == "steps.changed.outputs.skip != 'true'" for step in after)


def test_the_tag_step_cuts_only_dev_tags(tmp_path: Path) -> None:
    """#3334: the release run's tag step tags, checks and pushes `<pkg>-vX.Y.Z-dev` for each package, no `-next`."""
    step = next(
        st
        for st in _workflow("release.yml")["jobs"]["tag"]["steps"]
        if st.get("name", "").startswith("Tag every released package")
    )
    calls = tmp_path / "calls"
    for tool in ("git", "uv"):
        stub = tmp_path / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\n')
        stub.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "SHA": "abc123",
        "TAGS": "alpha-v1.2.3 beta-v1.2.3",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }
    subprocess.run(["bash", "-c", step["run"]], env=env, check=True, capture_output=True)
    log = calls.read_text().splitlines()
    # before the push apm can't fetch the tags, so the install half waits for the next step (#2767)
    assert all("release-check --no-install " in c for c in log if "release-check" in c)
    assert (tmp_path / "output").read_text() == "tags=alpha-v1.2.3-dev beta-v1.2.3-dev\n"
    assert [c for c in log if c.startswith("git tag")] == [
        "git tag -a alpha-v1.2.3-dev -m alpha-v1.2.3-dev abc123",
        "git tag -a beta-v1.2.3-dev -m beta-v1.2.3-dev abc123",
    ]
    assert [c.split()[-2:] for c in log if "release-check" in c] == [
        ["alpha", "alpha-v1.2.3-dev"],
        ["beta", "beta-v1.2.3-dev"],
    ]
    assert "git push origin alpha-v1.2.3-dev beta-v1.2.3-dev" in log
    assert "-next" not in calls.read_text()


def test_the_tag_job_installs_each_pushed_tag_alone_after_the_push(tmp_path: Path) -> None:
    """#2767: once the tags are pushed, the full `release-check` installs every package alone at its `-dev` tag."""
    steps = _workflow("release.yml")["jobs"]["tag"]["steps"]
    names = [st.get("name", "") for st in steps]
    tag = names.index("Tag every released package on the commit, in one push")
    install = names.index("Install each tagged package alone")
    assert install == tag + 1
    assert steps[tag]["id"] == "push"
    assert steps[install]["if"] == "steps.push.outputs.tags != ''"
    assert steps[install]["env"] == {"TAGS": "${{ steps.push.outputs.tags }}"}
    calls = tmp_path / "calls"
    stub = tmp_path / "uv"
    stub.write_text(f'#!/bin/sh\necho "uv $*" >> "{calls}"\n')
    stub.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "TAGS": "alpha-v1.2.3-dev beta-v1.2.3-dev",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    subprocess.run(["bash", "-c", steps[install]["run"]], env=env, check=True, capture_output=True)
    assert calls.read_text().splitlines() == [
        "uv run python -m capability_pack.cli release-check alpha alpha-v1.2.3-dev",
        "uv run python -m capability_pack.cli release-check beta beta-v1.2.3-dev",
    ]


def test_a_package_that_does_not_install_alone_fails_the_install_step_at_once(
    tmp_path: Path,
) -> None:
    """#2767: the step's `tee` to the summary must not hide `release-check`'s exit: the first package that doesn't
    install fails the step, and no later package is tried."""
    step = next(
        st
        for st in _workflow("release.yml")["jobs"]["tag"]["steps"]
        if st.get("name") == "Install each tagged package alone"
    )
    calls = tmp_path / "calls"
    stub = tmp_path / "uv"
    stub.write_text(
        f'#!/bin/sh\necho "uv $*" >> "{calls}"\necho "does not install alone" >&2\nexit 4\n'
    )
    stub.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "TAGS": "alpha-v1.2.3-dev beta-v1.2.3-dev",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    run = subprocess.run(["bash", "-c", step["run"]], env=env, check=False, capture_output=True)
    assert run.returncode != 0
    assert calls.read_text().splitlines() == [
        "uv run python -m capability_pack.cli release-check alpha alpha-v1.2.3-dev",
    ]


def test_tag_workflow_is_package_scoped() -> None:
    workflow = _workflow("engineering-tag-check.yml")
    commands = "\n".join(step.get("run", "") for step in _steps(workflow))
    release_check = "\n".join(
        step.get("run", "") for step in workflow["jobs"]["release-check"]["steps"]
    )

    # a `-dev` cut, or an old `-next` tag pushed again, is not a stable promotion (#3334)
    assert workflow["on"]["push"]["tags"] == [
        "engineering-v*",
        "!engineering-v*-dev",
        "!engineering-v*-next",
    ]
    assert "release-check engineering" in release_check
    assert "--skip-smoke" not in release_check  # the smoke run is on demand (#1454)
    assert "release-check engineering" not in workflow["jobs"]["qualify"]["steps"].__str__()
    assert "--skip-smoke" not in commands
    assert "mise run vendor-engineering-check" in commands
    assert "mise run test-engineering-package" in commands
    assert (
        "mise run test-slow" in commands
    )  # a release tag runs the tests `mise run test` leaves out (#1610)
    sync = workflow["jobs"]["consumer-sync"]
    # #2011: the bump waits on release-check alone, so a red qualify (suites included) does not skip it
    assert sync["needs"] == "release-check"
    assert "qualify" not in str(sync.get("needs"))
    assert "if" not in sync
    assert sync["uses"] == "./.github/workflows/engineering-consumer-sync.yml"
    assert sync["with"] == {
        "source_tag": "${{ github.ref_name }}",
        "source_commit": "${{ github.sha }}",
    }


def test_consumer_sync_is_exact_app_authenticated_and_opens_a_ready_pr() -> None:
    workflow = _workflow("engineering-consumer-sync.yml")
    commands = "\n".join(step.get("run", "") for step in _steps(workflow))
    proposal = next(
        step for step in _steps(workflow) if step.get("name") == "Reconcile exact consumer PR"
    )
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["on"]["workflow_dispatch"]["inputs"] == {
        "source_tag": {
            "description": "Exact released engineering-vX.Y.Z tag to recover",
            "required": "true",
            "type": "string",
        },
        "source_commit": {
            "description": "Commit peeled from the exact release tag",
            "required": "true",
            "type": "string",
        },
    }
    assert "prepare-consumer" in commands
    assert "agent-sync --refresh" in commands
    assert "agent-sync --frozen" in commands
    refresh_index = commands.index("agent-sync --refresh")
    commit_index = commands.index("git commit -m")
    frozen_index = commands.index("agent-sync --frozen")
    assert refresh_index < commit_index < frozen_index
    assert "git add --all" in commands
    assert "assert-engineering-codex-inventory" in commands
    assert all("${{" not in step.get("run", "") for step in _steps(workflow))
    assert (
        "resolved_tag"
        in (
            ROOT / "vendoring/skills/vendoring/scripts" / "capability_pack" / "consumer.py"
        ).read_text()
    )
    assert "reconcile-pr" in proposal["run"]
    assert "reconcile-draft-pr" not in proposal["run"]
    assert "--draft" not in proposal["run"]
    assert "claude/ready-pack-bump-$SOURCE_TAG" in proposal["run"]
    assert "--supersede-prefix claude/ready-pack-bump-" in proposal["run"]
    assert proposal["env"]["GH_TOKEN"] == "${{ steps.app-token.outputs.token }}"
    assert "peter-evans/create-pull-request" not in str(workflow)
    assert [step.get("name") for step in _steps(workflow) if "GH_TOKEN" in step.get("env", {})] == [
        "Reconcile exact consumer PR"
    ]


def test_all_actions_are_pinned_to_full_commit_shas() -> None:
    uses = [
        step["uses"]
        for path in [*WORKFLOWS.glob("engineering-*.yml"), WORKFLOWS / "bump-pack.yml"]
        for step in _steps(_workflow(path.name))
        if "uses" in step
    ]

    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", value) for value in uses)


def test_release_workflow_cuts_on_dispatch_and_tags_the_squash_commit() -> None:
    """One `gh workflow run release.yml` cuts every package and, after the merge, tags each (#1861)."""
    workflow = _workflow("release.yml")
    assert workflow["on"]["workflow_dispatch"]["inputs"]["magnitude"]["options"] == [
        "patch",
        "minor",
    ]
    assert workflow["on"]["push"]["branches"] == ["main"]
    cut, tag = workflow["jobs"]["cut"], workflow["jobs"]["tag"]
    cut_commands = "\n".join(step.get("run", "") for step in cut["steps"])
    tag_commands = "\n".join(step.get("run", "") for step in tag["steps"])
    assert "cli cut-release --magnitude" in cut_commands
    assert 'branch="release/' in cut_commands
    assert "--label loop:queued" in cut_commands
    assert "context=land" in cut_commands
    assert "startsWith(github.event.head_commit.message, 'chore(release):')" in tag["if"]
    assert "cli release-tags" in tag_commands
    assert "release-check" in tag_commands
    assert (
        "git push origin $TAGS" in tag_commands
    )  # one push: every tag is in place for each tag check
    # a push or PR made with github.token starts no workflow: no qualify on the PR, no tag check on the tags
    for job in (cut, tag):
        checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout"))
        assert checkout["with"]["token"] == "${{ secrets.RELEASE_TOKEN }}"
        assert checkout["with"]["fetch-depth"] == "0"


def test_qualify_holds_a_release_pr_to_the_fold() -> None:
    steps = _steps(_workflow("engineering-ci.yml"))
    verify = next(st for st in steps if "release-verify" in st.get("run", ""))
    assert verify["if"] == "startsWith(github.head_ref, 'release/')"
    assert verify["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"


def test_qualify_rerun_attempt_calls_rerun_tests_never_the_failed_tests_alone() -> None:
    """R5 (#1794): a rerun attempt of a red batch run reruns the red run's selection, never its failed ids alone."""
    text = (WORKFLOWS / "engineering-ci.yml").read_text()
    workflow = _workflow("engineering-ci.yml")
    steps = _steps(workflow)
    runs = [step.get("run", "") for step in steps]

    assert workflow["permissions"]["actions"] == "read"
    # the red attempt's artifact, read only on a later attempt of a batch run
    red = next(st for st in steps if st.get("id") == "red")
    assert "github.run_attempt != '1'" in red["if"]
    assert red["with"]["name"] == "failed-tests"
    assert red["continue-on-error"] == "true"
    # one rerun-tests call per path, each handing it the failed-tests file and the head
    reruns = [run for run in runs if "approvals.py rerun-tests" in run]
    assert len(reruns) == 2
    assert all(
        "--red " in run and "failed-tests.json" in run or "dispatch.json" in run for run in reruns
    )
    # a pytest run on the failed ids alone is the shortcut R5 forbids
    assert not any("pytest" in run and "TESTS" in run for run in runs)
    assert "failed alone" not in text and "to run alone" not in text
    # with a red read, the usual batch step is skipped and the rerun's pass counts as the selection
    batch = next(st for st in steps if st.get("id") == "batch")
    assert "steps.read.outputs.red != 'read'" in batch["if"]
    rerun = next(st for st in steps if st.get("id") == "rerun")
    assert rerun["if"] == "steps.read.outputs.red == 'read'"
    selection = next(st for st in steps if st.get("id") == "selection")
    assert "steps.rerun.outcome == 'success'" in selection["if"]
    # V1: the artifact handling holds under each undoing
    assert "startsWith(github.head_ref, 'mergify/merge-queue/')" in red["if"]
    read = next(st for st in steps if st.get("id") == "read")
    assert '["failed"]' in read["run"] and "sys.exit(0 if" in read["run"]
    upload = next(
        st for st in steps if st.get("with", {}).get("path") == ".qualify/failed-tests.json"
    )
    assert upload["with"]["overwrite"] == "true"


def _rerun_check(tmp_path: Path, red: list[str], ran: list[tuple[str, str]] | None):
    """Run the `rerun` step's lines after `rerun-tests` (the missing-id check) under `bash -e`, as Actions does, in a
    scratch checkout holding the red attempt's failed ids and, when `ran` is given, a JUnit file of the tests that ran."""
    step = next(st for st in _steps(_workflow("engineering-ci.yml")) if st.get("id") == "rerun")
    lines = step["run"].splitlines()
    after = lines[next(n for n, line in enumerate(lines) if "rerun-tests" in line) + 1 :]
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "failed_tests.py").write_text(
        (ROOT / "tools" / "failed_tests.py").read_text()
    )
    (tmp_path / ".qualify" / "red").mkdir(parents=True)
    (tmp_path / ".qualify" / "red" / "failed-tests.json").write_text(json.dumps({"failed": red}))
    if ran is not None:
        cases = "".join(f'<testcase classname="{c}" name="{n}"/>' for c, n in ran)
        (tmp_path / ".qualify" / "junit.xml").write_text(
            f"<testsuites><testsuite>{cases}</testsuite></testsuites>"
        )
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "python3").symlink_to(
        sys.executable
    )  # the repo's python, as mise puts it on PATH in CI
    return subprocess.run(
        ["bash", "-e", "-c", "\n".join(after)],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_rerun_passes_only_when_it_ran_every_test_the_red_attempt_failed(tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    ran = [("a.b", "t1"), ("a.b", "t[x y]"), ("a.b", "t3")]
    ok = _rerun_check(tmp_path / "ok", ["a.b::t1", "a.b::t[x y]"], ran)
    assert ok.returncode == 0, ok.stderr
    (tmp_path / "missing").mkdir()
    gone = _rerun_check(tmp_path / "missing", ["a.b::t1", "a.b::t2"], [("a.b", "t1")])
    assert gone.returncode != 0 and "a.b::t2" in gone.stderr
    (tmp_path / "none").mkdir()
    assert (
        _rerun_check(tmp_path / "none", ["a.b::t1"], None).returncode != 0
    )  # no JUnit: nothing ran
    (tmp_path / "empty").mkdir()
    assert _rerun_check(tmp_path / "empty", ["a.b::t1"], []).returncode != 0


# --- #2011: the pull-per-consumer bump -------------------------------------------------------------------------------

BUMP_TAGS = """\
aaa\trefs/tags/engineering-v0.9.0
bbb\trefs/tags/engineering-v0.36.0
ccc\trefs/tags/engineering-v0.36.1-next
ddd\trefs/tags/engineering-v0.36.1
eee\trefs/tags/engineering-v0.37.0-dev
fff\trefs/tags/gatekeeper-hooks-v9.9.9
"""


def _bump_steps() -> list[dict]:
    return _steps(_workflow("bump-pack.yml"))


def _run_noop_check(
    tmp_path: Path, *, stream: str, pin: str, tags: str = BUMP_TAGS, bump_branch_exists: str = ""
) -> tuple[subprocess.CompletedProcess[str], dict[str, str], list[str]]:
    """Run the workflow's first step in bash against a fake `git` (and a `gh` and `curl` that fail the test)."""
    step = _bump_steps()[0]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    (tmp_path / "tags.txt").write_text(tags)
    (tmp_path / "apm.yml").write_text(
        "name: consumer\ndependencies:\n  apm:\n  - git: kzarzycki/agent-skills/engineering\n"
        f"    ref: {pin}\n  mcp: []\n"
    )
    (tmp_path / "heads.txt").write_text(bump_branch_exists)
    fake = bin_dir / "git"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "git $*" >> {log}\n'
        'args=("$@")\n'
        'while [ "${args[0]}" = -c ] || [ "${args[0]}" = -C ]; do args=("${args[@]:2}"); done\n'
        'case "${args[0]}" in\n'
        f'  ls-remote) if [ "${{args[1]}}" = --heads ]; then cat {tmp_path / "heads.txt"}; else cat {tmp_path / "tags.txt"}; fi ;;\n'
        '  clone) mkdir -p "${args[${#args[@]}-1]}" ;;\n'
        "  symbolic-ref) echo main ;;\n"
        f"  show) cat {tmp_path / 'apm.yml'} ;;\n"
        '  *) echo "unexpected git $*" >&2; exit 9 ;;\n'
        "esac\n"
    )
    for name in ("gh", "curl", "mise", "uv"):
        forbidden = bin_dir / name
        forbidden.write_text(f'#!/usr/bin/env bash\necho "{name} $*" >> {log}\nexit 77\n')
    for path in bin_dir.iterdir():
        path.chmod(0o755)
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
        "STREAM": stream,
        "CONSUMER_URL": "https://example.test/consumer/repo",
        "GIT_AUTH_TOKEN": "not-a-token",
        "PACK_URL": "https://example.test/pack",
        "BUMP_PREFIX": "claude/ready-pack-bump-",
    }
    done = subprocess.run(
        ["bash", "-c", step["run"]],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    outputs = (
        dict(line.split("=", 1) for line in output.read_text().splitlines())
        if output.exists()
        else {}
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return done, outputs, calls


@pytest.mark.parametrize(
    ("stream", "pin", "expected"),
    [
        ("stable", "engineering-v0.36.0", "engineering-v0.36.1"),  # the -dev 0.37.0 is ignored
        ("dev", "engineering-v0.36.0", "engineering-v0.37.0-dev"),
        ("dev", "engineering-v0.36.1", "engineering-v0.37.0-dev"),
        ("dev", "engineering-v0.36.1-next", "engineering-v0.37.0-dev"),  # an old -next pin (#3334)
        ("stable", "engineering-v0.36.1", ""),  # newest stable already pinned
        ("dev", "engineering-v0.37.0-dev", ""),  # newest of both already pinned
        ("dev", "engineering-v0.38.0", ""),  # a pin that is already newer
        (
            "stable",
            "engineering-v0.36.1-next",
            "engineering-v0.36.1",
        ),  # the stable of the same number wins
    ],
)
def test_bump_tag_selection_by_stream(tmp_path, stream, pin, expected) -> None:
    done, outputs, _ = _run_noop_check(tmp_path, stream=stream, pin=pin)
    assert done.returncode == 0, done.stderr
    assert outputs["tag"] == expected
    assert outputs["base"] == "main"


@pytest.mark.parametrize("suffix", ["-dev", "-next"])
def test_dev_stream_does_not_move_from_a_stable_to_its_own_dev(tmp_path, suffix) -> None:
    tags = f"x\trefs/tags/engineering-v0.36.1\ny\trefs/tags/engineering-v0.36.1{suffix}\n"
    _, outputs, _ = _run_noop_check(tmp_path, stream="dev", pin="engineering-v0.36.1", tags=tags)
    assert outputs["tag"] == ""


def test_nothing_new_exits_after_the_check_with_no_checkout_install_or_api_call(tmp_path) -> None:
    steps = _bump_steps()
    done, outputs, calls = _run_noop_check(tmp_path, stream="stable", pin="engineering-v0.36.1")
    assert done.returncode == 0, done.stderr
    assert outputs["tag"] == ""
    assert "nothing to do" in (tmp_path / "summary").read_text()
    # only git protocol calls ran: no gh, curl, mise or uv, and no `git push`
    assert calls and all(call.startswith("git ") for call in calls)
    assert not any(re.search(r"\s(push|checkout)(\s|$)", call) for call in calls)
    assert any(
        "ls-remote --tags --refs https://example.test/pack engineering-v*" in c for c in calls
    )
    # the check is the first step, and every step after it only runs for a newer tag
    assert steps[0]["id"] == "check"
    assert "uses" not in steps[0]
    assert all(step["if"] == "steps.check.outputs.tag != ''" for step in steps[1:])


def test_an_open_bump_branch_for_the_tag_is_a_noop(tmp_path) -> None:
    done, outputs, _ = _run_noop_check(
        tmp_path,
        stream="stable",
        pin="engineering-v0.36.0",
        bump_branch_exists="abc\trefs/heads/claude/ready-pack-bump-engineering-v0.36.1\n",
    )
    assert done.returncode == 0, done.stderr
    assert outputs["tag"] == ""
    assert "already open" in (tmp_path / "summary").read_text()


def test_a_bad_stream_fails_before_any_network_call(tmp_path) -> None:
    done, _, calls = _run_noop_check(tmp_path, stream="nightly", pin="engineering-v0.36.0")
    assert done.returncode != 0
    assert "stream must be dev or stable" in done.stderr
    assert calls == []


def test_bump_pack_is_a_reusable_workflow_that_pulls_and_publishes_a_ready_pr() -> None:
    workflow = _workflow("bump-pack.yml")
    steps = _steps(workflow)
    commands = "\n".join(step.get("run", "") for step in steps)
    assert set(workflow["on"]) == {"workflow_call"}
    stream = workflow["on"]["workflow_call"]["inputs"]["stream"]
    assert stream["required"] == "true"
    assert stream["type"] == "string"
    assert workflow["permissions"] == {"contents": "write", "pull-requests": "write"}
    assert "git ls-remote --tags --refs" in commands
    for needle in (
        "prepare-consumer",
        "agent-sync --refresh",
        "agent-sync --frozen",
        "assert-codex-inventory",
    ):
        assert needle in commands
    assert (
        commands.index("agent-sync --refresh")
        < commands.index("git commit")
        < commands.index("agent-sync --frozen")
    )
    assert commands.index("agent-sync --frozen") < commands.index("reconcile-pr")
    assert "reconcile-pr" in commands
    assert "--ready" in commands
    assert "--draft" not in commands
    assert "--supersede-prefix" in commands
    assert "BUMP_PREFIX$TAG" in commands.replace('"$BUMP_PREFIX$TAG"', "BUMP_PREFIX$TAG")
    assert workflow["env"]["BUMP_PREFIX"] == "claude/ready-pack-bump-"
    # the caller's own token, optionally replaced by its own secret: nothing of this repository's is used
    assert "create-github-app-token" not in str(workflow)
    assert "vars." not in str(workflow)
    assert set(workflow["on"]["workflow_call"]["secrets"]) == {"token"}
    # no untrusted expression is spliced into a script
    assert all("${{" not in step.get("run", "") for step in steps)


def test_no_workflow_doc_or_tool_keeps_the_push_design() -> None:
    needle = "ENGINEERING_" + "CONSUMERS"
    roots = [
        ROOT / ".github",
        ROOT / "tools",
        ROOT / "engineering",
        ROOT / "docs",
        ROOT / "README.md",
    ]
    files = [
        path
        for root in roots
        for path in ([root] if root.is_file() else root.rglob("*"))
        if path.is_file() and path.suffix in {".yml", ".yaml", ".md", ".py", ".toml", ".sh"}
    ]
    assert files
    assert [str(p) for p in files if needle in p.read_text()] == []
    # an App token is minted for this repository only, never scoped to another one
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        text = path.read_text()
        for match in re.finditer(
            r"create-github-app-token[^\n]*\n(?P<body>(?:[ ]+[^\n]*\n?)*)", text
        ):
            assert not re.search(r"^\s*(repositories|owner):", match["body"], re.MULTILINE), (
                path.name
            )
