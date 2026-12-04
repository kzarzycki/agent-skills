"""Every load-bearing loop rule reaches each role that acts on it.

A rule is a paragraph or list item marked `<!-- rule: <id> -->` where it is stated once, and `<!-- ref-rule: <id> -->`
where a role file restates it for a reader that does not load the canonical file. RULES names, for each id, the roles
that must see it: the lead loads SKILL.md and lead.md, the verifier verifier.md, and the worker worker.md, which a cloud
child gets inlined in its first message. The test checks ids and reachability only, never wording, so a rule can be
rewritten freely but not dropped from a reader.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop/skills/engineering-loop"
DRIVER = REPOSITORY / "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py"
MARKER = re.compile(r"<!-- (rule|ref-rule): ([a-z0-9-]+) -->")
ALL = {"lead", "worker", "verifier"}
RULES: dict[str, set[str]] = {
    # A lead read a call held for the owner's approval as a hang and made the change over REST (#696).
    "held-approval": ALL,
    "stop-on-repeated-failure": ALL,
    "no-whole-suite": ALL,
    # One tracked wait as long as the run, never a loop of short waits (waste audit, finding 1).
    "one-wake-wait": ALL,
    # Fallback reruns once by R5 (approvals.py rerun-tests), never a retry hidden in the test (#2177, #1482).
    "flaky-and-known-red": ALL,
    "nothing-private-on-github": ALL,
    # A bare pytest pass took 4,895 s against 223 s through the task (waste audit, finding 2).
    "project-test-task": {"worker", "verifier"},
    "proof-log-head": {"worker", "verifier"},
    "mutation-one-at-a-time": {"worker", "verifier"},
    "spec-deviations": {"worker", "lead"},
    "how-not-whether": {"worker", "lead"},
    "cloud-push-own-branch": {"worker", "lead"},
    "stop-own-processes": {"worker", "lead"},
    # The verifier writes its criteria from the spec before it reads the worker's report (#1157).
    "criteria-first": {"verifier"},
    "verifier-no-memory": {"verifier"},
    "verifier-tree-hygiene": {"verifier"},
    # The report is posted as the PR review, so real data stays in a local evidence file.
    "real-data-out-of-review": {"verifier"},
    "verifier-one-question": {"verifier"},
    "satisfied-follows-counts": {"verifier"},
    "brief-silent-on-author": {"lead"},
    "agents-never-approve": {"lead"},
    "search-before-filing": {"lead"},
    # A hand-written setsid or nohup left processes and locks behind (loop/tests/test_job.py pins job.py itself).
    "job-helper": {"lead", "verifier"},
    "real-exit-codes": {"lead"},
    "remove-dont-append": {"lead"},
    "turn-endings": {"lead"},
    # A lead and its verifier both ran the suite on the same heads (waste audit, finding 9; #1872).
    "lead-runs-no-suite": {"lead"},
    "standing-decisions": {"lead"},
    # A tool that waits for the owner's answer holds the turn and queues every relay behind it (#658).
    "owner-question-card": {"lead"},
    "read-answer-before-acting": {"lead"},
    # The claim runs at take-up, before any PR, so the dashboard links the session (#2825).
    "claim-issue": {"lead"},
    "token-and-impl-lines": {"lead"},
    # The verifier's priority checks are written once, pasted into worker briefs as text, never a verdict.
    "priorities-file": {"lead", "worker"},
    # A proof is stale by its inputs, not by the commit its log names (R4).
    "stale-proof-by-inputs": {"lead"},
    # An instructions change runs its layer's checks, never the product suite, and keeps its review (R2, #2446).
    "instructions-are-code": {"lead"},
    "merge-main-only-on-conflict": {"lead"},
    "land-only": {"lead"},
    "hold-label": {"lead"},
    "revert-first": {"lead"},
    "waits-line": {"lead"},
    # The check rule, stated once with its exceptions (#2174, #2301).
    "check-rule-exceptions": {"lead"},
    # A run that can't tell runs the narrowest set it can name, never nothing (#2217); over half runs as picked (#1872).
    "never-select-nothing": {"lead"},
    # A push used to run test:changed and check:secrets again on a tree the worker's run passed (once per tree).
    "r1-once-per-tree": {"lead", "verifier"},
    # R1's CI line and R2's layer scope; an unclassified file is a build input.
    "r2-scope-by-layer": {"lead"},
    "r3-affected-only": {"lead"},
    # A fix round once selected against the PR's base, and later passes reran every repro.
    "r4-fix-round-delta": {"lead", "worker", "verifier"},
    # Both reruns, the verb that makes them, and only a failed test the change did not reselect is a flake (#2966).
    "r5-rerun-once": {"lead"},
    # The queue's floor, refusal and fallback (#2143, #2362); approvals.py queue-select holds the mechanics.
    "r6-queue-cross-change": {"lead"},
    # Step 9 reads the queue's run instead of waiting on a push run that tests nothing.
    "r7-after-merge-untested": {"lead"},
    # gatekeeper.md levels.<level>.rerun, off by default.
    "independent-rerun": {"lead"},
    # A clean catch-up carries the verdict and the go with no setting (#2966).
    "carried-verdict": {"lead"},
    "cap-line": {"lead"},
    # Every run goes to the cloud first, one rule in one place (#1119, #2469); the report says where each went.
    "placement": {"lead"},
    # A lead's own run is one claude-cloud-run call; LOOP_HOST_RUN only past it (#1233).
    "lead-own-run": {"lead"},
    # The pre-queue run is the Affected tests: selection, never the changed test files (#2455).
    "pre-queue-run": {"lead", "verifier"},
    # A queue's second run repeats the whole check R5 rules out: read the red's log at once.
    "read-red-at-once": {"lead"},
    # A spec's acceptance is a Before merge and an After merge list; the proof runs one, step 9 the other.
    "acceptance-two-lists": {"lead"},
    # Each Before merge line names the check that runs it or is a Manual: line with its evidence.
    "acceptance-checks": {"lead", "worker"},
    # The verifier counts Before merge lines only and lists After merge lines apart.
    "before-merge-only": {"verifier"},
    # The four conditions for a verifier in the worker's worktree (#1157).
    "shared-worktree": {"lead"},
    "verifier-session-reuse": {"lead"},
    "after-merge-to-kept-verifier": {"lead"},
    "epic-handoff-note": {"lead"},
    # loop.py brief exits 1 on a conflicted head: merge the base in first.
    "brief-refusals": {"lead"},
    "spec-comments": {"worker"},
    # The worker's one recorded run on its final head; a red run or no Affected tests: line records nothing (#2361).
    "final-head-records": {"worker"},
    "edge-inputs": {"verifier"},
    "verifier-runs-own-checks": {"verifier"},
    # A fix round's reruns go together from one script (waste audit, finding 1).
    "repros-one-script": {"verifier"},
    # The lead writes its estimate on the draft PR and the measured spend at landing.
    "tokens-spent": {"lead"},
    "run-notes": {"lead"},
    # A detached run never wakes a claude-cloud session, so it waits in the foreground (#2593, #2611).
    "cloud-foreground-wait": {"lead", "worker"},
    "verifier-routes": {"lead"},
}


def files() -> dict[str, str]:
    return {p.relative_to(SKILL).as_posix(): p.read_text() for p in sorted(SKILL.rglob("*.md"))}


def reachable(role: str) -> list[str]:
    """The text each role loads; the worker's twice, as a host reads it and as a cloud brief inlines it."""
    text = files()
    if role == "lead":
        return [text["SKILL.md"] + text["lead.md"]]
    if role == "verifier":
        return [text["verifier.md"]]
    spec = importlib.util.spec_from_file_location("omnigent_agent_registry", DRIVER)
    assert spec and spec.loader
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    inlined = driver.role_line(str(SKILL / "worker.md"), inline=True)
    return [text["worker.md"], inlined]


def ids(text: str) -> set[str]:
    return {m[2] for m in MARKER.finditer(text)}


def test_each_rule_is_stated_once_and_every_copy_has_one() -> None:
    canonical = [
        (name, m[2]) for name, t in files().items() for m in MARKER.finditer(t) if m[1] == "rule"
    ]
    stated = [rid for _, rid in canonical]
    assert sorted(rid for rid in set(stated) if stated.count(rid) > 1) == []
    copies = {m[2] for t in files().values() for m in MARKER.finditer(t) if m[1] == "ref-rule"}
    assert sorted(copies - set(stated)) == []
    assert (
        sorted(set(stated) ^ set(RULES)) == []
    )  # every marked rule is registered, every registered one marked


@pytest.mark.parametrize("rule", sorted(RULES))
def test_a_rule_reaches_every_role_that_acts_on_it(rule: str) -> None:
    for role in sorted(RULES[rule]):
        for text in reachable(role):
            assert rule in ids(text), (rule, role)


def test_every_marker_heads_text() -> None:
    for name, text in files().items():
        for m in MARKER.finditer(text):
            after = MARKER.sub("", text[m.end() :].split("\n\n", 1)[0]).strip()
            assert len(after) > 20, (name, m[0])
