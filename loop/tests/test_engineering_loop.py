"""The engineering loop is method: a project's facts live in its own files (.gatekeeper.yml, .agents/), never in the
skill, nor in the gatekeeper and GitHub skills that came out of it."""

from __future__ import annotations

import re
from pathlib import Path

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
