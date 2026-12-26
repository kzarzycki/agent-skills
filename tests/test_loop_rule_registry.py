"""Every load-bearing loop rule reaches each role that acts on it, as a sentence, not just a marker.

A rule is marked `<!-- rule: <id> -->` where it is stated once, and `<!-- ref-rule: <id> -->` where a role file restates it
for a reader that does not load the canonical file. A marker starts its line (after a list bullet or a bold lead-in), and
the text it heads is the rest of that line: RULES names, for each id, the roles that must see it and the words every
copy's line must hold, so deleting a rule's sentence fails here even when its marker stays. What a role sees is what its
launch gives it, in each venue (`role@host`, `role@cloud`; a bare role means every venue): a host lead SKILL.md and
lead.md, a cloud lead cloud-lead.md too, a verifier verifier.md, a worker worker.md, each with its launch preamble. A
rule only one venue needs may be stated in that venue's preamble (omnigent_agent.py) instead of a role file: it reaches
the venue when its words are in that preamble.
"""

from __future__ import annotations

import functools
import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop/skills/engineering-loop"
DRIVER = REPOSITORY / "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py"
MARKER = re.compile(r"<!-- (rule|ref-rule): ([a-z0-9-]+) -->")
# where a marker may stand: a line's indent, a list bullet, a bold lead-in, other markers
LEAD_IN = re.compile(
    r"^\s*(?:[-*] |\d+\. )?(?:\*\*[^*]+\*\*[,.:]?\s*)?(?:<!-- (?:rule|ref-rule): [a-z0-9-]+ -->\s*)*"
)
ALL = {"lead", "worker", "verifier"}
# each id: (the roles that must see it, the words every copy holds[, {file: the words that file's copy holds too}]); a
# clause a retired test guarded gets a word of its own, so deleting it fails even when its copy keeps the other words
RULES: dict[str, tuple[Any, ...]] = {
    # A lead read a call held for the owner's approval as a hang and made the change over REST (#696).
    "held-approval": (ALL, ("by another route",)),
    "stop-on-repeated-failure": (ALL, ("Three", "in a row")),
    "no-whole-suite": (
        ALL,
        ("suite",),
        {
            "SKILL.md": ("No role runs the whole suite", "the nightly does"),
            "lead.md": ("You run no test suite",),
            "worker.md": ("never the whole suite",),
            "verifier.md": ("Never widen it into a whole-suite run",),
        },
    ),
    # One tracked wait as long as the run, never a loop of short waits (waste audit, finding 1).
    "one-wake-wait": (
        ALL,
        ("wake", "--budget"),
        {
            "verifier.md": (
                "one wake",
                "Never a short `wait-for`, an `until grep` or a `sleep` loop",
            )
        },
    ),
    # Fallback reruns once by R5 (approvals.py rerun-tests), never a retry hidden in the test (#2177, #1482).
    "flaky-and-known-red": (
        ALL,
        ("retry",),
        {
            "SKILL.md": ("never a sleep, wait or retry in the test", "`Flaky: <test id>`", "third"),
            "lead.md": ("`Flaky:` issue", "third"),
            "worker.md": (
                "Never add a sleep, wait loop or retry inside a test",
                "skip linking a new issue",
            ),
            "verifier.md": ("no waiver", "expected-failures list"),
        },
    ),
    "nothing-private-on-github": (ALL, ("host", "private project")),
    # A bare pytest pass took 4,895 s against 223 s through the task (waste audit, finding 2).
    "project-test-task": ({"worker", "verifier"}, ("bare runner", "`pytest`")),
    "proof-log-head": ({"worker", "verifier"}, ("`git rev-parse HEAD`",)),
    # Network fakes never silently bypass local OS persistence/entitlements (#4150).
    "no-silent-seam-bypass": (
        {"worker", "verifier"},
        ("entitlement",),
        {
            "worker.md": (
                "never silently switch local OS persistence",
                "relaunch/reload round-trip",
                "flagless smoke check",
            ),
            "verifier.md": (
                "`#if DEBUG`",
                "`inMemory`",
                "**major**",
                "shipped signing/entitlement",
            ),
        },
    ),
    "mutation-one-at-a-time": ({"worker", "verifier"}, ("condition, branch or value", "mutate.py")),
    "spec-deviations": ({"worker", "lead"}, ("Spec deviations:",)),
    "how-not-whether": ({"worker", "lead"}, ("never whether",)),
    # A cloud worker's brief (PR_PREAMBLE) tells it the branch; a host worker never needs the line.
    "cloud-push-own-branch": ({"worker@cloud", "lead"}, ("`claude/…`",)),
    # A host worker's runs take its lead's lock (HOST_RUN_NOTE), so the lead's parallel workers run one heavy step (#497).
    "lead-heavy-lock": (
        {"worker@host"},
        ("`LOOP_HEAVY_LOCK=<path>", "$GATEKEEPER_RUN_PREFIX", "test:changed"),
    ),
    # Resolving a thread is GraphQL, which answers 403 in a cloud session (PR_PREAMBLE).
    "cloud-thread-resolution": ({"worker@cloud"}, ("review thread", "leave it to the lead")),
    "stop-own-processes": ({"worker", "lead"}, ("top only", "started")),
    # The verifier writes its criteria from the spec before it reads the worker's report (#1157).
    "criteria-first": (
        {"verifier"},
        ("Before reading the worker's report", "spec alone", "`## Criteria`", "no line covers"),
    ),
    "verifier-no-memory": ({"verifier"}, ("memory",)),
    "verifier-tree-hygiene": ({"verifier"}, ("`git status --porcelain`",)),
    # The report is posted as the PR review, so real data stays in a local evidence file.
    "real-data-out-of-review": (
        {"verifier"},
        ("no real data", "`tmp/loop/`", "without the values"),
    ),
    "verifier-one-question": ({"verifier"}, ("`<report>.question`", "New in the answer")),
    "satisfied-follows-counts": ({"verifier"}, ("`SATISFIED: yes`",)),
    "brief-silent-on-author": ({"lead"}, ("who wrote the code", "shares its family")),
    "agents-never-approve": ({"lead"}, ("approv", "never")),
    "search-before-filing": ({"lead"}, ("search", "fil")),
    # A hand-written setsid or nohup left processes and locks behind (loop/tests/test_job.py pins job.py itself).
    "job-helper": ({"lead", "worker", "verifier"}, ("job.py", "stop --record")),
    "real-exit-codes": ({"lead"}, ("real exit code",)),
    "remove-dont-append": ({"lead"}, ("as if it never existed",)),
    "turn-endings": ({"lead"}, ("`DONE`", "`USER NEEDED`")),
    # A lead and its verifier both ran the suite on the same heads (waste audit, finding 9; #1872).
    "lead-runs-no-suite": ({"lead"}, ("You run no test suite", "read their logs")),
    "standing-decisions": ({"lead"}, ("Standing decisions:", "git fetch")),
    # A tool that waits for the owner's answer holds the turn and queues every relay behind it (#658).
    "owner-question-card": ({"lead"}, ("`sys_ask_user_question`", "question card")),
    "read-answer-before-acting": ({"lead"}, ("`sys_read_answer`", "`answered`")),
    # Workers and verifiers route questions to their caller; owner cards belong to leads/PMs/coordinators (#5167).
    "no-worker-owner-cards": (
        {"worker", "verifier"},
        ("`sys_ask_user_question`", "report/reply", "<report>.question", "sys_session_message"),
    ),
    # The claim runs at take-up, before any PR, so the dashboard links the session (#2825).
    "claim-issue": ({"lead"}, ("loop.py claim <issue>",)),
    "token-and-impl-lines": ({"lead"}, ("Token estimate:", "Impl:")),
    # The verifier's priority checks are written once, pasted into worker briefs as text, never a verdict.
    "priorities-file": (
        {"lead", "worker"},
        ("the verifier will check",),
        {
            "lead.md": ("never a verdict, review text or the verifier's report",),
            "worker.md": ("own head",),
        },
    ),
    # A proof is stale by its inputs, not by the commit its log names (R4).
    "stale-proof-by-inputs": ({"lead"}, ("stale by its inputs",)),
    # An instructions change runs its layer's checks, never the product suite, and keeps its review (R2, #2446).
    "instructions-are-code": ({"lead"}, ("Instructions are code",)),
    "merge-main-only-on-conflict": (
        {"lead"},
        ("`Conflicts in the landing batch`", "LOOP_MERGE_MAIN", "voids the verdict"),
    ),
    "land-only": ({"lead"}, ("approvals.py land <pr> --wait", "gh pr merge")),
    "hold-label": ({"lead"}, ("`loop:hold`",)),
    "revert-first": ({"lead"}, ("git revert", "Reverts #<pr>")),
    "waits-line": (
        {"lead"},
        ("sys_session_subscribe", "sys_pr_watch", "loop:dequeued", "sys_reminder_set"),
    ),
    # The check rule, stated once with its exceptions (#2174, #2301).
    "check-rule-exceptions": (
        {"lead"},
        (
            "The base moved and the check reads it",
            "Flaky or time-dependent",
            "Environment-dependent",
            "Secrets and network",
            "never reused",
        ),
    ),
    # A run that can't tell runs the narrowest set it can name, never nothing (#2217); over half runs as picked (#1872).
    "never-select-nothing": ({"lead"}, ("never nothing", "0 selected")),
    # A push used to run test:changed and check:secrets again on a tree the worker's run passed (once per tree).
    "r1-once-per-tree": (
        {"lead", "verifier"},
        ("tree", "record"),
        {
            "SKILL.md": ("No test set runs again", "lint"),
            "verifier.md": ("gate-record", "run nothing"),
        },
    ),
    # R1's CI line and R2's layer scope; an unclassified file is a build input.
    "r2-scope-by-layer": ({"lead"}, ("build input", "layer", "runs no product suite")),
    "r3-affected-only": ({"lead"}, ("per-test map",)),
    # A fix round once selected against the PR's base, and later passes reran every repro.
    "r4-fix-round-delta": (
        {"lead", "worker", "verifier"},
        ("round",),
        {
            "SKILL.md": ("last head its run passed on", "`NOT FIXED`"),
            "worker.md": ("--base <the last head its run passed on>",),
            "verifier.md": ("diff since its head", "`NOT FIXED`", "never skipped"),
        },
    ),
    # Both reruns, the verb that makes them, and only a failed test the change did not reselect is a flake (#2966).
    "r5-rerun-once": (
        {"lead"},
        (
            "the failed tests plus what the fix reaches",
            "same order and environment",
            "approvals.py rerun-tests",
            "never the failed tests alone",
            "never a sleep, wait loop or retry added to the test",
            "did not reselect",
        ),
    ),
    # The queue's floor, refusal and fallback (#2143, #2362); approvals.py queue-select holds the mechanics.
    "r6-queue-cross-change": ({"lead"}, ("`approvals.py queue-select`", "floor", "is refused")),
    # Step 9 reads the queue's run instead of waiting on a push run that tests nothing.
    "r7-after-merge-untested": ({"lead"}, ("the queue tested",)),
    # gatekeeper.md risk.levels[].rerun, off by default.
    "independent-rerun": ({"lead"}, ("`risk.levels[].rerun`",)),
    # A clean catch-up carries the verdict and the go with no setting (#2966).
    "carried-verdict": ({"lead"}, ("Carried verdicts",)),
    "cap-line": ({"lead"}, ("`workflow.max_passes`", "3 passes by default")),
    # Every run goes to the cloud first, one rule in one place (#1119, #2469); the report says where each went.
    "placement": ({"lead"}, ("cloud", "host")),
    # A lead's own run is one claude-cloud-run call; LOOP_HOST_RUN only past it (#1233).
    "lead-own-run": ({"lead"}, ("claude-cloud-run", "LOOP_HOST_RUN")),
    # The pre-queue run is the Affected tests: selection, never the changed test files (#2455).
    "pre-queue-run": ({"lead", "verifier"}, ("pre-queue run",)),
    # A queue's second run repeats the whole check R5 rules out: read the red's log at once.
    "read-red-at-once": ({"lead"}, ("read the red's log at once",)),
    # A spec's acceptance is a Before merge and an After merge list; the proof runs one, step 9 the other.
    "acceptance-two-lists": ({"lead"}, ("Before merge", "After merge")),
    # Each Before merge line names the check that runs it or is a Manual: line with its evidence.
    "acceptance-checks": ({"lead", "worker"}, ("`Manual:`", "acceptance")),
    # The verifier counts Before merge lines only and lists After merge lines apart.
    "before-merge-only": (
        {"verifier"},
        ("Before merge line run", "`After merge: none`", "never counted as run or not run"),
    ),
    # The four conditions for a verifier in the worker's worktree (#1157).
    "shared-worktree": (
        {"lead"},
        (
            "pushed head under review",
            "`git status --porcelain` is empty",
            "seed step",
            "session is stopped",
            "runs nothing beside the pass",
        ),
    ),
    "verifier-session-reuse": ({"lead"}, ("`Verifier session: reuse or fresh`",)),
    "after-merge-to-kept-verifier": ({"lead"}, ("kept verifier", "After merge list")),
    "epic-handoff-note": (
        {"lead"},
        (
            "last open sub-issue",
            "acceptance checks",
            "After merge results",
            "what the next nightly must confirm",
        ),
    ),
    # loop.py brief exits 1 on a conflicted head: merge the base in first.
    "brief-refusals": ({"lead"}, ("exits 1", "`--allow-conflict`", "merge the base in first")),
    "spec-comments": ({"worker"}, ("comments",)),
    # The worker's one recorded run on its final head; a red run or no Affected tests: line records nothing (#2361).
    "final-head-records": ({"worker"}, ("local-ci --record", "affected-tests --record")),
    "edge-inputs": ({"verifier"}, ("empty, missing, malformed",)),
    "verifier-runs-own-checks": ({"verifier"}, ("never rely on the worker's test log",)),
    # A fix round's reruns go together from one script (waste audit, finding 1).
    "repros-one-script": ({"verifier"}, ("one script",)),
    # The lead writes its estimate on the draft PR and the measured spend at landing.
    "tokens-spent": ({"lead"}, ("Tokens spent:", "usage <session>")),
    "run-notes": ({"lead"}, ("scratchpad", "session id")),
    # A detached run never wakes a claude-cloud session, so it waits in the foreground (#2593, #2611).
    "cloud-foreground-wait": ({"lead@cloud", "worker@cloud"}, ("foreground", "detached run")),
    "verifier-harnesses": ({"lead"}, ("references/placement.md", "Verifier harnesses")),
    # A verifier beats its wait ref often enough that a long run never reads as dead.
    "verifier-beat": ({"verifier"}, ("half your longest wait",)),
}
# lead.md's numbered step each lead.md marker of a rule stands in, so a rule can't drift out of the step that acts on it
STEPS = {
    "claim-issue": {1},
    "owner-question-card": {1},
    "acceptance-two-lists": {2, 9},
    "token-and-impl-lines": {3},
    "run-notes": {3},
    "acceptance-checks": {2, 6},
    "shared-worktree": {7},
    "brief-refusals": {7},
    "tokens-spent": {8},
    "land-only": {8},
    "revert-first": {9},
    "after-merge-to-kept-verifier": {9},
    "epic-handoff-note": {9},
}


def files() -> dict[str, str]:
    return {p.relative_to(SKILL).as_posix(): p.read_text() for p in sorted(SKILL.rglob("*.md"))}


@functools.cache
def driver():
    spec = importlib.util.spec_from_file_location("omnigent_agent_registry", DRIVER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VENUES = {"lead": ("lead@host", "lead@cloud"), "worker": ("worker@host", "worker@cloud")}


def loads(venue: str) -> tuple[str, str]:
    """(the files, the launch preamble) a role loads in a venue: a host lead SKILL.md and lead.md, a cloud lead
    cloud-lead.md too (its brief inlines all three, test_a_brief_inlines_each_file_a_role_loads), a worker worker.md (a
    cloud worker reports on its PR, so its preamble is the PR one), a verifier verifier.md, which cloud_verifier.py
    hands over with no preamble."""
    text, oa = files(), driver()
    if venue == "verifier":
        return text["verifier.md"], ""
    role, where = venue.split("@")
    cloud = where == "cloud"
    preamble = oa.first_message(
        cloud, role == "lead", 12 if cloud and role == "worker" else None, "r.md", None, ""
    )
    if role == "worker":
        return text["worker.md"], preamble
    return text["SKILL.md"] + (text["cloud-lead.md"] if cloud else "") + text["lead.md"], preamble


@pytest.mark.parametrize(
    ("role", "cloud", "loads"),
    [
        ("lead", True, ("SKILL.md", "cloud-lead.md", "lead.md")),
        ("lead", False, ("SKILL.md", "lead.md")),
        ("worker", True, ("worker.md",)),
    ],
)
def test_a_brief_inlines_each_file_a_role_loads(
    role: str, cloud: bool, loads: tuple[str, ...]
) -> None:
    """What a cloud or far-host child gets in its first message: each file it loads, markers stripped, and no other."""
    oa = driver()
    brief = oa.first_message(
        cloud, role == "lead", None, "r.md", str(SKILL / f"{role}.md"), "", inline_role=True
    )
    for name in loads:
        assert oa.bare(oa.FRONTMATTER.sub("", files()[name], count=1)) in brief, name
    assert not MARKER.search(brief)
    if not cloud:
        assert "# Cloud lead" not in brief


def copies() -> list[tuple[str, int, str, str, str]]:
    """(file, line, kind, id, the text the marker heads) for every marker."""
    found = []
    for name, text in files().items():
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            marks = list(MARKER.finditer(line))
            if not marks:
                continue
            start = LEAD_IN.match(line)
            assert start and all(m.start() < start.end() for m in marks), (
                f"{name}:{number}: a marker mid-line"
            )
            # a marker alone on its line heads the next one
            body = " ".join((line[start.end() :] or lines[number]).split())
            found += [(name, number, m[1], m[2], body) for m in marks]
    return found


def test_each_rule_is_stated_once_and_every_copy_has_one() -> None:
    stated = [rid for _, _, kind, rid, _ in copies() if kind == "rule"]
    assert sorted(rid for rid in set(stated) if stated.count(rid) > 1) == []
    refs = {rid for _, _, kind, rid, _ in copies() if kind == "ref-rule"}
    assert sorted(refs - set(stated)) == []
    assert sorted(set(stated) - set(RULES)) == []  # every marked rule is registered
    # every registered one is marked, unless only some venues need it and their preambles state it
    unmarked = set(RULES) - set(stated)
    assert sorted(r for r in unmarked if not all("@" in role for role in RULES[r][0])) == []


def test_every_copy_holds_its_rule_s_words() -> None:
    missing = [
        (f"{name}:{number}", rid, word)
        for name, number, _, rid, body in copies()
        for word in (*RULES[rid][1], *(RULES[rid][2:] or [{}])[0].get(name, ()))
        if word not in body
    ]
    assert missing == []


def test_each_file_s_words_name_a_file_holding_that_rule() -> None:
    marked = {(name, rid) for name, _, _, rid, _ in copies()}
    assert [
        (n, rid)
        for rid, (_, _, *by) in RULES.items()
        for n in (by or [{}])[0]
        if (n, rid) not in marked
    ] == []


@pytest.mark.parametrize("rule", sorted(RULES))
def test_a_rule_reaches_every_role_that_acts_on_it(rule: str) -> None:
    for role in sorted(RULES[rule][0]):
        for venue in VENUES.get(role, (role,)):
            text, preamble = loads(venue)
            said = " ".join(preamble.split())
            marked = rule in {m[2] for m in MARKER.finditer(text)}
            # only a venue-scoped role may take a rule from its preamble: a bare role's rule is marked in the files it
            # loads, so a preamble that happens to hold the words never stands in for a deleted copy
            stated = "@" in role and all(word in said for word in RULES[rule][1])
            assert marked or stated, (rule, venue)


def test_a_venue_only_rule_stays_out_of_the_other_venue() -> None:
    """A venue-scoped rule is that venue's alone, in the files the other venue loads and in its preamble: a host
    worker hears nothing of a cloud branch, a host worker or lead nothing of a foreground wait, a cloud one nothing of
    a host lock."""
    for venue, rules in {
        "worker@host": (
            "cloud-push-own-branch",
            "cloud-foreground-wait",
            "cloud-thread-resolution",
        ),
        "worker@cloud": ("lead-heavy-lock",),
        "lead@host": ("cloud-foreground-wait",),  # a lead resolves review threads itself
        "lead@cloud": ("lead-heavy-lock",),
    }.items():
        said = " ".join(" ".join(loads(venue)).split())
        assert [r for r in rules if RULES[r][1][0] in said] == [], venue


def test_lead_rules_stand_in_their_step() -> None:
    steps: dict[str, set[int]] = {}
    step = 0
    lead = files()["lead.md"]
    for line in lead[
        : lead.index("\n**Waiting.**")
    ].splitlines():  # the numbered steps end where Waiting starts
        if m := re.match(r"(\d+)\. \*\*", line):
            step = int(m[1])
        for mark in MARKER.finditer(line):
            steps.setdefault(mark[2], set()).add(step)
    assert {rid: steps.get(rid) for rid in STEPS} == STEPS


def test_the_verifier_writes_criteria_before_it_reads_the_worker_s_evidence() -> None:
    verifier = files()["verifier.md"]
    criteria = verifier.index("<!-- rule: criteria-first -->")
    assert (
        criteria < verifier.index("## Method") < verifier.index("<!-- ref-rule: proof-log-head -->")
    )


def test_placement_keeps_its_order_and_a_lead_s_own_run_names_no_launch_dir() -> None:
    skill = files()["SKILL.md"]
    rule = skill[skill.index("## Where work runs") : skill.index("## Rules for every role")]
    order = [
        "1. A Claude cloud session",
        "2. Else a host",
        "3. A step that needs a particular machine",
    ]
    assert [rule.index(s) for s in order] == sorted(rule.index(s) for s in order)
    own = next(body for _, _, _, rid, body in copies() if rid == "lead-own-run")
    assert "launch-dir" not in own
