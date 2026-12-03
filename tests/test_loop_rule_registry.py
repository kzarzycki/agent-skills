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
    "held-approval": ALL,
    "stop-on-repeated-failure": ALL,
    "no-whole-suite": ALL,
    "one-wake-wait": ALL,
    "flaky-and-known-red": ALL,
    "nothing-private-on-github": ALL,
    "project-test-task": {"worker", "verifier"},
    "proof-log-head": {"worker", "verifier"},
    "mutation-one-at-a-time": {"worker", "verifier"},
    "spec-deviations": {"worker", "lead"},
    "how-not-whether": {"worker", "lead"},
    "cloud-push-own-branch": {"worker", "lead"},
    "stop-own-processes": {"worker", "lead"},
    "criteria-first": {"verifier"},
    "verifier-no-memory": {"verifier"},
    "verifier-tree-hygiene": {"verifier"},
    "real-data-out-of-review": {"verifier"},
    "verifier-one-question": {"verifier"},
    "satisfied-follows-counts": {"verifier"},
    "brief-silent-on-author": {"lead"},
    "agents-never-approve": {"lead"},
    "search-before-filing": {"lead"},
    "job-helper": {"lead"},
    "real-exit-codes": {"lead"},
    "remove-dont-append": {"lead"},
    "turn-endings": {"lead"},
    "lead-runs-no-suite": {"lead"},
    "standing-decisions": {"lead"},
    "owner-question-card": {"lead"},
    "read-answer-before-acting": {"lead"},
    "claim-issue": {"lead"},
    "token-and-impl-lines": {"lead"},
    "priorities-file": {"lead"},
    "stale-proof-by-inputs": {"lead"},
    "instructions-are-code": {"lead"},
    "merge-main-only-on-conflict": {"lead"},
    "land-only": {"lead"},
    "hold-label": {"lead"},
    "revert-first": {"lead"},
    "waits-line": {"lead"},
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
