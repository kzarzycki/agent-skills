"""The engineering loop is method: a project's facts live in its own files (.gatekeeper.yml, .agents/), never in the
skill, nor in the gatekeeper and GitHub skills that came out of it."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]
LOOP = Path(__file__).resolve().parents[1] / "skills" / "engineering-loop"
METHOD = (
    LOOP,
    REPOSITORY / "gatekeeper" / "skills" / "gatekeeper",
    REPOSITORY / "github" / "skills" / "github-tracker",
)
# Terms of the project the loop was ported from; `ta/` only as a path start, so `data/` is no hit.
PROJECT_TERMS = re.compile(r"(?<![\w.-])ta/|bin/dev|IBKR|trinity", re.IGNORECASE)


def hits(root: Path) -> list[str]:
    return [
        f"{path.relative_to(root)}:{number}: {line.strip()}"
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1)
        if PROJECT_TERMS.search(line)
    ]


def test_the_loop_names_no_project() -> None:
    for root in METHOD:
        assert root.is_dir() and hits(root) == []


def test_the_check_catches_each_term_but_not_a_lookalike(tmp_path: Path) -> None:
    lines = ["run ta/x", "bin/dev up", "IBKR fills", "Trinity's", "~/dev/trinity", "data/ meta/"]
    (tmp_path / "f.md").write_text("\n".join(lines))
    assert [hit.split(": ", 1)[1] for hit in hits(tmp_path)] == lines[:-1]


def loop_sections() -> list[str]:
    """Section names in SKILL.md's .agents/loop.md row, up to the sentence after them."""
    row = next(
        line
        for line in (LOOP / "SKILL.md").read_text().splitlines()
        if line.startswith("| `.agents/loop.md` |")
    )
    cell = row.split("|")[2].split(". ")[0]
    return [re.sub(r"\(.*?\)", "", part).split(",")[0].strip() for part in cell.split(";")]


def test_every_cited_loop_section_is_listed() -> None:
    sections = loop_sections()
    assert "Approvals" in sections and "Owner" in sections
    unlisted = [
        f"{path.relative_to(LOOP)}: § {cited}"
        for path in sorted(LOOP.rglob("*.md"))
        for cited in re.findall(
            r"loop\.md`? § (\S+(?: \S+){0,3})", " ".join(path.read_text().split())
        )
        if not any(re.match(rf"{re.escape(name)}\b", cited) for name in sections)
    ]
    assert unlisted == []


# A bare CLI child (`codex exec -C <dir> "..."` in a code block, or inline with its prompt) runs
# outside any backend, so nothing lists, watches or closes it, and dotagents hosts deny it (#278).
BARE_CHILD = re.compile(
    r"^\s*(?:claude -p|codex exec|omp -p|gemini -p|agy -p)\s"
    r"|`(?:claude -p|codex exec|omp -p|gemini -p|agy -p) [^`]*[\"<]"
)


def bare_children(root: Path) -> list[str]:
    return [
        f"{path.relative_to(root)}:{number}: {line.strip()}"
        for path in sorted(root.rglob("*.md"))
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1)
        if BARE_CHILD.search(line)
    ]


def test_no_skill_starts_a_bare_cli_child() -> None:
    assert bare_children(LOOP.parent) == []


def test_the_bare_child_check_catches_a_start_but_not_a_mention(tmp_path: Path) -> None:
    starts = ['codex exec -C <worktree> "Read b.md."', 'claude -p "Read b.md."', '`gemini -p "go"`']
    mentions = ["never start it with `claude -p` or `codex exec`", "one `claude -p --model"]
    (tmp_path / "f.md").write_text("\n".join(starts + mentions))
    assert [hit.split(": ", 1)[1] for hit in bare_children(tmp_path)] == starts


def section_of(text: str, heading: str) -> str:
    """The body of the `## <heading>` section, joined onto one line."""
    return " ".join(text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0].split())


def test_the_cloud_is_the_default_and_none_opts_out() -> None:
    """No `cloud.worker` means claude-cloud with the policy's gate; `none` means host workers (#1119)."""
    skill = (LOOP / "SKILL.md").read_text().splitlines()
    section = section_of((LOOP / "references/cloud-worker.md").read_text(), "Cloud worker")
    assert section.startswith(
        "With `.agents/loop.yml`'s `cloud.worker: <agent>` (and optionally `cloud.gate: <task>`)"
    )
    assert (
        "Without `cloud.worker` the same holds with `claude-cloud` as the agent and the policy's"
        " `checks.full` as the gate" in section
    )
    assert "Without `cloud.worker` nothing" not in section  # the opt-in it replaced
    assert (
        "`cloud.worker: none`, with the project's reason in a comment beside it, keeps workers on hosts"
        in section
    )
    assert "`cloud.env: <name>` names the project's cloud environment" in section
    assert "`omnigent_agent.py cloud-env <checkout>`" in section
    # the policy's keys are stated in policy.md only: the .gatekeeper.yml row points there, the runbook's row is prose
    policy = next(line for line in skill if line.startswith("| `.gatekeeper.yml` |"))
    assert "the gatekeeper skill's policy.md has every key" in policy
    row = next(line for line in skill if line.startswith("| `.agents/loop.md` |"))
    assert "Prose only" in row
    assert "`Cloud worker:" not in row and "loop-migrate" not in row and "Gate cost" not in row


def test_placement_is_stated_once_and_the_role_files_point_to_it() -> None:
    """Every run by any role goes where one section says (#1119, #2469); the rule, its order, the report line and a lead's
    own run's recipe (#1233) reaching the lead are tests/test_loop_rule_registry.py's (placement, lead-own-run). Each
    role file points there and restates none of it."""
    assert "\n## Where work runs\n" in (LOOP / "SKILL.md").read_text()
    for role in ("lead.md", "worker.md", "verifier.md", "proof-run.md"):
        text = " ".join((LOOP / role).read_text().split())
        assert "SKILL.md, Where work runs" in text, role
        assert (
            "else `claude-cloud`" not in text and "under the start's capacity check" not in text
        ), role


def test_no_lead_line_runs_a_suite_to_sort_failures() -> None:
    """A lead and its verifier both ran the suite on the same two heads (waste audit, finding 9, #1872); the rule is
    tests/test_loop_rule_registry.py's lead-runs-no-suite."""
    lead = " ".join((LOOP / "lead.md").read_text().split())
    assert "a suite to sort failures" not in lead and "Your own test or check run" not in lead


def test_no_role_waits_with_a_blocking_call_that_prints_only_the_outcome() -> None:
    """A wait or a repro per short call re-reads the whole context each time (waste audit, finding 1); one wake per run
    and the repros from one script are tests/test_loop_rule_registry.py's (one-wake-wait, repros-one-script)."""
    for role in ("worker.md", "lead.md"):
        text = " ".join((LOOP / role).read_text().split())
        assert "blocks close to the tool limit and prints only the outcome" not in text, role


def test_owner_questions_end_the_turn_rather_than_wait_in_a_tool() -> None:
    """A tool that waits for the owner's answer holds the turn open, and Omnigent delivers input
    only at turn end, so every relay and supervisor event queues behind the question (#658). The lead's copy is
    tests/test_loop_rule_registry.py's owner-question-card."""
    cos = " ".join(
        (REPOSITORY / "chief-of-staff" / "skills" / "chief-of-staff" / "SKILL.md")
        .read_text()
        .split()
    )
    # the chief of staff asks on a card where it has one, and as text otherwise
    assert "ask as text at the end of your turn" in cos
    assert "Never use a tool that waits for the answer" in cos
    assert "(Claude Code's AskUserQuestion, Codex's requestUserInput)" in cos


def test_no_verifier_line_lets_real_data_into_the_report() -> None:
    """The report is posted as the PR review (tests/test_loop_rule_registry.py, real-data-out-of-review)."""
    verifier = " ".join((LOOP / "verifier.md").read_text().split())
    assert "Real data you see may go in your report" not in verifier


def test_no_verifier_line_widens_a_selection_into_the_suite() -> None:
    """A bare `pytest` took 4,895 s against 223 s through the task (waste audit, finding 2; the rule is
    tests/test_loop_rule_registry.py's project-test-task); over half the suite runs as picked (#1872)."""
    verifier = " ".join((LOOP / "verifier.md").read_text().split())
    assert "A selection of more than half the suite runs as the whole suite" not in verifier


def test_no_loop_file_sorts_work_into_heavy_and_light_runs() -> None:
    """One placement rule, no classification: no heavy or light run, no old section name (#2469)."""
    # ponytail: the host queue (resources' heavy, behind GATEKEEPER_RUN_PREFIX) and cloud_run_guard.py
    # with its LOOP_HOST_RUN escape keep their names; only the "heavy run" definition goes.
    old_name = "Where heavy " + "steps run"
    for path in sorted(LOOP.parents[1].rglob("*")):
        if path.suffix not in (".md", ".py") or not path.is_file() or "CHANGELOG" in path.name:
            continue
        if path.name == "test_engineering_loop.py" or "changelog.d" in path.parts:
            continue
        text = " ".join(path.read_text().split())
        assert old_name not in text, path
        assert "A heavy run is any of these" not in text, path
        assert "The light work stays where the lead is" not in text, path


def test_one_shot_verifier_flags_silent_test_mode_seam_bypasses() -> None:
    """#4150: one-shot verifier checklist also flags production test-mode bypasses as P1."""
    text = " ".join((LOOP / "one-shot-verifier.md").read_text().split())
    assert "`#if DEBUG`" in text
    assert "`inMemory`" in text
    assert "P1" in text
    assert "shipped signing/entitlement profile" in text


def test_practice_test_and_pbt_role_hooks() -> None:
    """#4227: engineering-loop wires Test stage to workflow.stage_skills.test (practice.test before #4681) and keeps PBT
    role hooks skill-agnostic."""
    skill = " ".join((LOOP / "SKILL.md").read_text().split())
    lead = " ".join((LOOP / "lead.md").read_text().split())
    standards = " ".join((LOOP / "coding-standards.md").read_text().split())
    worker = " ".join((LOOP / "worker.md").read_text().split())
    verifier = " ".join((LOOP / "verifier.md").read_text().split())

    assert "workflow.stage_skills.test" in skill and "| Test," in skill
    assert "financial/math/aggregation" in lead and "sync/merge/idempotency" in lead
    assert "priorities-<pr>.md" in lead and "critical spec invariants" in lead
    assert "checks.changed" in standards and "timeouts.test_budget" in standards
    assert "shrunk counterexample" in standards
    assert "workflow.stage_skills" in worker and "`pr` profile" in worker and "mutate.py" in worker
    assert "spec-declared invariant" in verifier and "`verify` profile" in verifier
    for name in ("SKILL.md", "lead.md", "coding-standards.md", "worker.md", "verifier.md"):
        body = (LOOP / name).read_text().lower()
        for tool in ("hypothesis", "fast-check", "swiftcheck"):
            assert tool not in body, f"{name} must stay skill-agnostic (found {tool})"


def test_coding_standards_requires_offline_test_fixture_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#5507: coding-standards.md '## Tests and evidence' requires offline test isolation and its isolated_env snippet
    actually hides host/checkout-local Git config, inherited GIT_* vars, global/system config, templates, and host PATH."""
    raw = (LOOP / "coding-standards.md").read_text()
    section_match = re.search(r"(?ms)^## Tests and evidence\s*\n(.*?)(?=^## |\Z)", raw)
    assert section_match is not None, "coding-standards.md missing '## Tests and evidence' section"
    section = section_match.group(1)

    code_matches = [
        m
        for m in re.finditer(r"```python\n(.*?)```", section, flags=re.DOTALL)
        if "def isolated_env(" in m.group(1)
    ]
    assert len(code_matches) == 1, (
        "expected one isolated_env Python block in '## Tests and evidence'"
    )
    prose_before_code = " ".join(section[: code_matches[0].start()].split())

    for required in (
        "MUST isolate host state",
        "HOME",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "GIT_*",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_*",
        "GIT_CONFIG_VALUE_*",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_NOSYSTEM",
        "GIT_CONFIG_SYSTEM",
        "GIT_TEMPLATE_DIR",
        "GIT_CEILING_DIRECTORIES",
        "GIT_TERMINAL_PROMPT",
        "PATH",
        "~/.agents/loop.yml",
        "separate temporary repository under `tmp_path`",
    ):
        assert required in prose_before_code, (
            f"coding-standards.md '## Tests and evidence' prose before code block missing {required!r}"
        )

    fixture_code = textwrap.dedent(code_matches[0].group(1))
    snippet_path = tmp_path / "isolated_env_snippet.py"
    snippet_path.write_text(
        "import os\n"
        "from pathlib import Path\n"
        "import types\n"
        "import pytest as _pytest\n"
        "pytest = types.SimpleNamespace(fixture=lambda fn: fn, MonkeyPatch=_pytest.MonkeyPatch)\n\n"
        + fixture_code
    )
    spec = importlib.util.spec_from_file_location("isolated_env_snippet", snippet_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    isolated_env = module.isolated_env
    assert callable(isolated_env)

    git_bin = shutil.which("git")
    assert git_bin is not None, "git must be available to verify isolated_env behavior"

    # Set up a hostile synthetic host: fake global/system/dev gitconfig, rejecting hooks, template marker, fake adb,
    # and a developer repo with gpgsign=true.
    host = tmp_path / "host"
    fake_home = host / "home"
    fake_home.mkdir(parents=True)
    (fake_home / ".gitconfig").write_text(
        "[user]\n\tname = Host Leak User\n\temail = host-leak@example.com\n[commit]\n\tgpgsign = true\n"
    )
    fake_system_config = host / "system-gitconfig"
    fake_system_config.write_text("[core]\n\tcommentChar = %\n")
    fake_dev_config = host / "dev-gitconfig"
    fake_dev_config.write_text("[commit]\n\tgpgsign = true\n[user]\n\tname = Dev Config User\n")
    fake_hooks = host / "reject-hooks"
    fake_hooks.mkdir()
    reject_pre_commit = fake_hooks / "pre-commit"
    reject_pre_commit.write_text("#!/bin/sh\necho 'host hook leaked' >&2\nexit 1\n")
    reject_pre_commit.chmod(0o755)
    fake_templates = host / "host-templates"
    fake_templates.mkdir()
    (fake_templates / "template-marker").write_text("leaked-from-host-template\n")
    fake_bin = host / "bin"
    fake_bin.mkdir()
    fake_adb = fake_bin / "adb"
    fake_adb.write_text("#!/bin/sh\necho leaked-adb\n")
    fake_adb.chmod(0o755)

    dev_repo = host / "dev-repo"
    dev_repo.mkdir()
    setup_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(fake_home),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    subprocess.run([git_bin, "init", "-q", str(dev_repo)], check=True, env=setup_env)
    subprocess.run(
        [git_bin, "-C", str(dev_repo), "config", "--local", "commit.gpgsign", "true"],
        check=True,
        env=setup_env,
    )
    subprocess.run(
        [git_bin, "-C", str(dev_repo), "config", "--local", "user.name", "Dev Checkout User"],
        check=True,
        env=setup_env,
    )
    subprocess.run(
        [
            git_bin,
            "-C",
            str(dev_repo),
            "config",
            "--local",
            "user.email",
            "dev-checkout@example.com",
        ],
        check=True,
        env=setup_env,
    )

    injected_git_vars = (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG",
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(fake_home / ".cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_home / ".gitconfig"))
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM", raising=False)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(fake_system_config))
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(fake_templates))
    monkeypatch.setenv("GIT_DIR", str(dev_repo / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(dev_repo))
    monkeypatch.setenv("GIT_COMMON_DIR", str(dev_repo / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(dev_repo / ".git" / "index"))
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(dev_repo / ".git" / "objects"))
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES", str(dev_repo / ".git" / "objects"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.hooksPath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(fake_hooks))
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'commit.gpgsign=true'")
    monkeypatch.setenv("GIT_CONFIG", str(fake_dev_config))
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.chdir(dev_repo)

    # Confirm the hostile environment leaks before applying isolated_env.
    assert shutil.which("adb") == str(fake_adb)
    pre_dev_cfg = subprocess.run(
        [git_bin, "config", "--get", "user.name"], capture_output=True, text=True, check=False
    )
    assert pre_dev_cfg.returncode == 0 and pre_dev_cfg.stdout.strip() == "Dev Config User"
    env_without_git_config = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG"}
    pre_gpgsign = subprocess.run(
        [git_bin, "config", "--get", "commit.gpgsign"],
        env=env_without_git_config,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pre_gpgsign.returncode == 0 and pre_gpgsign.stdout.strip() == "true"
    pre_hooks = subprocess.run(
        [git_bin, "config", "--get", "core.hooksPath"],
        env=env_without_git_config,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pre_hooks.returncode == 0 and pre_hooks.stdout.strip() == str(fake_hooks)
    pre_system = subprocess.run(
        [git_bin, "config", "--get", "core.commentChar"],
        env=env_without_git_config,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pre_system.returncode == 0 and pre_system.stdout.strip() == "%"

    # Place isolated_root inside dev_repo so both chdir and GIT_CEILING_DIRECTORIES are verified.
    isolated_root = dev_repo / "isolated"
    isolated_root.mkdir()
    returned_home = isolated_env(monkeypatch, isolated_root)
    assert returned_home == Path(os.environ["HOME"])

    for env_var in ("HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "GIT_TEMPLATE_DIR"):
        assert Path(os.environ[env_var]).is_relative_to(isolated_root), (
            f"{env_var} must be inside tmp_path"
        )
    for env_var in injected_git_vars:
        assert env_var not in os.environ, f"{env_var} must be cleared by isolated_env"
    assert shutil.which("adb") is None

    for key in ("commit.gpgsign", "core.hooksPath", "core.commentChar", "user.name", "user.email"):
        probe = subprocess.run(
            [git_bin, "config", "--get", key], capture_output=True, text=True, check=False
        )
        assert probe.returncode != 0 and probe.stdout.strip() == "", (
            f"{key} leaked: {probe.stdout!r}"
        )

    # Even with a system config file present, GIT_CONFIG_NOSYSTEM=1 must prevent reading it.
    system_probe = subprocess.run(
        [git_bin, "config", "--get", "core.commentChar"],
        env={**os.environ, "GIT_CONFIG_SYSTEM": str(fake_system_config)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert system_probe.returncode != 0 and system_probe.stdout.strip() == "", (
        f"system config leaked despite GIT_CONFIG_NOSYSTEM: {system_probe.stdout!r}"
    )

    # A fresh temporary repo under tmp_path inherits no host config, hooks, templates, or signing, and can commit.
    temp_repo = isolated_root / "temp-repo"
    subprocess.run([git_bin, "init", "-q", str(temp_repo)], check=True)
    assert not (temp_repo / ".git" / "template-marker").exists(), (
        "inherited GIT_TEMPLATE_DIR marker leaked into temp repo"
    )
    assert list((temp_repo / ".git" / "hooks").iterdir()) == [], (
        "default host git templates leaked into temp repo hooks"
    )
    for key in ("commit.gpgsign", "core.hooksPath", "core.commentChar", "user.name", "user.email"):
        probe = subprocess.run(
            [git_bin, "-C", str(temp_repo), "config", "--get", key],
            capture_output=True,
            text=True,
            check=False,
        )
        assert probe.returncode != 0 and probe.stdout.strip() == "", (
            f"{key} leaked into temp repo: {probe.stdout!r}"
        )

    (temp_repo / "sample.txt").write_text("isolated commit\n")
    subprocess.run([git_bin, "-C", str(temp_repo), "add", "sample.txt"], check=True)
    commit = subprocess.run(
        [
            git_bin,
            "-C",
            str(temp_repo),
            "-c",
            "user.name=Test User",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "test isolated commit",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert commit.returncode == 0, f"git commit failed under isolated_env: {commit.stderr}"


def test_recurring_finding_class_triggers_design_rethink() -> None:
    """#5508: when the same finding class returns in a second review pass, stop stacking point guards and rethink the design."""
    triage = section_of((LOOP / "SKILL.md").read_text(), "Triage")
    worker = " ".join((LOOP / "worker.md").read_text().split())

    assert "same class of finding returns in a second review pass" in triage
    assert "stop stacking point guards" in triage
    assert "rethink the underlying design" in triage
    assert "unify single-source validators" in triage
    assert "narrow the state machine" in triage

    assert "same class of finding returns in a second review pass" in worker
    assert "stop stacking point guards" in worker
    assert "(SKILL.md, Triage)" in worker


def test_pre_pass_1_concurrency_interleaving_checklist() -> None:
    """#5565: both lead.md and worker.md list the pre-Pass-1 concurrency/stateful interleaving orderings and require a
    deterministic test per ordering before Pass 1."""
    required_orderings = ("crash", "timeout", "retry", "disconnect", "delete", "two at once")
    for role in ("lead.md", "worker.md"):
        text = " ".join((LOOP / role).read_text().split()).lower()
        assert "before handing off to pass 1 verification on concurrent or stateful code" in text, (
            f"{role} missing pre-Pass-1 handoff trigger"
        )
        for ordering in required_orderings:
            assert ordering in text, f"{role} missing interleaving ordering {ordering!r}"
        assert "deterministic test per ordering" in text, (
            f"{role} missing deterministic test per ordering requirement"
        )
