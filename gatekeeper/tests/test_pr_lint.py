"""pr_lint.py's rules on a PR body as text, and what it shares with issue_lint.py in lint_core.py (#5775). The verb, the
policy and the gate are test_approvals_pr_lint.py's."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
TEMPLATE = Path(__file__).resolve().parents[2] / ".github" / "PULL_REQUEST_TEMPLATE.md"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_for_pr_lint", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pr_lint, issue_lint, core = load("pr_lint"), load("issue_lint"), load("lint_core")

# each field in the form whose reading depends on where its line ends
TEMPLATE_LIKE = (
    "## Evidence\n\nran it\n\n## Merge Danger\n\n### **Door:**\n\ntwo-way\n\n"
    "Tokens spent: 5\nSpec deviations: none\n"
)
MISSING, EMPTY = "has no `**Door:**` line", "line is empty"
HELD_OVER, BOTH = "still the template's placeholder", "names both doors"
NEITHER, DISAGREE = "says neither `two-way` nor `one-way`", "that disagree"


@pytest.mark.parametrize(
    ("body", "door"),
    [
        ("**Door:** two-way\n", "two-way"),
        ("**Door:** one-way\n", "one-way"),
        ("Door: two-way", "two-way"),
        ("**Door**: Two-Way.\n", "two-way"),
        ("__Door:__ **one-way**\n", "one-way"),
        ("**Door:** `two-way`\n", "two-way"),
        ("**Door:** two-way; a revert restores the old text.\n", "two-way"),
        ("intro\r\n\r\n**Door:** two-way\r\n", "two-way"),
        ("### Door\r\n\r\ntwo-way\r\n", "two-way"),
        ("### Door:\r\n\r\ntwo-way\r\n", "two-way"),
        ("### **Door:**\r\n- one-way\r\n", "one-way"),
        ("### **Door:**\r- one-way\r", "one-way"),
        ("```\r\nx\r\n```\r\n| Door | two-way |\r\n", "two-way"),
        ("**Door:** two-way <!-- one-way or two-way -->\n", "two-way"),
        # nested list items
        ("- Merge Danger\n  - **Door:** two-way\n  - **Blast Radius:** ci\n", "two-way"),
        ("- Merge Danger\n    - deeper\n        - Door: one-way\n", "one-way"),
        # headings
        ("### Door\n\ntwo-way\n\n### Blast Radius\n\none\n", "two-way"),
        ("### **Door:**\n- one-way\n", "one-way"),
        ("## Door: two-way\n", "two-way"),
        ("### Door\n\n**Door:** two-way\n", "two-way"),
        ("### Door\n\n| Door | two-way |\n", "two-way"),
        # tables: a row, a row that is the header, a column
        ("| Field | Value |\n|---|---|\n| **Door** | two-way |\n", "two-way"),
        ("| Door | one-way |\n| :-- | --: |\n| Blast Radius | data |\n", "one-way"),
        ("| Door | Blast Radius |\n|---|---|\n| two-way | ci |\n\nafter\n", "two-way"),
        ("| Danger | Door: | `two-way` |\n", "two-way"),
        ("| Door: two-way | x |\n", "two-way"),
        # the other door in a later paragraph, a quote, a comment or code says nothing
        ('**Door:** two-way\n\nUnlike a "one-way" migration, a revert restores it.\n', "two-way"),
        ("**Door:** two-way\n\n> **Door:** one-way\n", "two-way"),
        ("**Door:** two-way\n\n```\nDoor: one-way\n```\n", "two-way"),
        ("**Door:** two-way\n\n    Door: one-way\n", "two-way"),
        ("<!-- **Door:** one-way -->\n**Door:** two-way\n", "two-way"),
        # neither a fence inside a comment nor a comment opened inside code hides the line
        ("<!--\n```\n-->\n**Door:** two-way\n", "two-way"),
        ("```\n<!--\n```\n**Door:** two-way\n", "two-way"),
        ("the `<!--` marker\n\n**Door:** two-way\n", "two-way"),
        # said twice alike
        ("**Door:** two-way\n\n### Door\n\ntwo-way\n", "two-way"),
    ],
)
def test_a_readable_door_is_read(body: str, door: str) -> None:
    result = pr_lint.lint(body, evidence=False, deviations=False)
    assert (result.door, result.violations) == (door, [])


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("", MISSING),
        ("This is a two-way change.\n", MISSING),
        ("The door: it is two-way.\n", MISSING),
        ("```\n**Door:** two-way\n```\n", MISSING),
        ("~~~\n**Door:** two-way\n", MISSING),
        ("Example:\n\n    **Door:** two-way\n", MISSING),
        ("- a list\n\nits end\n\n    **Door:** two-way\n", MISSING),
        ("<!-- **Door:** two-way -->\n", MISSING),
        ("<!-- never closed\n\n**Door:** two-way\n", MISSING),
        ("> **Door:** two-way\n", MISSING),
        ("**Door:**\n\ntwo-way\n", EMPTY),
        ("**Door:** <!-- two-way -->\n", EMPTY),
        ("### Door\n\n### Blast Radius\n\ntwo-way\n", EMPTY),
        ("### Door\n", EMPTY),
        ("| Field | Value |\n|---|---|\n| Door |  |\n", EMPTY),
        ("| Door |\n", EMPTY),
        ("| Blast Radius | Door |\n|---|---|\n| ci |\n", EMPTY),
        ("| Door | Blast Radius |\n|---|---|\n", EMPTY),
        ("| Part | Door |\n|---|---|\n| app | two-way |\n| data |\n", EMPTY),
        ("**Door:** <one-way or two-way>\n", HELD_OVER),
        ("**Door:** TODO\n", HELD_OVER),
        ("**Door:** ...\n", HELD_OVER),
        ("**Door:** one-way or two-way\n", BOTH),
        ("**Door:** two-way, not one-way\n", BOTH),
        ("**Door:** yes\n", NEITHER),
        ("**Door:** not two-way\n", NEITHER),
        ("**Door:** two-way?\n", NEITHER),
        ("**Door:** two-wayish\n", NEITHER),
        ("**Door:** two way\n", NEITHER),
        ("**Door:** two-way\n\n**Door:** one-way\n", DISAGREE),
        ("**Door:** two-way\n\n### Door\n\none-way\n", DISAGREE),
        ("| Door |\n|---|\n| two-way |\n| one-way |\n", DISAGREE),
        ("**Door:** two-way\n\n**Door:**\n", EMPTY),
    ],
)
def test_an_unreadable_door_is_refused_saying_what_to_write(body: str, why: str) -> None:
    result = pr_lint.lint(body, evidence=False, deviations=False)
    (found,) = result.violations
    assert (found.rule, found.severity, result.door) == ("DOOR-001", "error", None)
    assert why in found.message
    assert "write `**Door:** two-way`" in found.message and "`**Door:** one-way`" in found.message


def test_the_repos_own_template_unedited_is_refused_and_filled_in_passes() -> None:
    template = TEMPLATE.read_text()
    assert EMPTY in pr_lint.lint(template, deviations=False).errors[0].message
    filled = template.replace("**Door:** <!--", "**Door:** two-way <!--")
    assert pr_lint.lint(filled, deviations=False).door == "two-way"


def test_a_body_that_could_not_be_read_fails_closed() -> None:
    result = pr_lint.lint(None)
    assert [v.rule for v in result.errors] == ["EVD-001", "DOOR-001"]
    assert "could not be read" in result.errors[1].message


def test_an_exemption_drops_what_an_author_writes_and_keeps_the_evidence() -> None:
    result = pr_lint.lint("Bumps x.\n", exempt="`dependabot` is a bot")
    assert [v.rule for v in result.violations] == ["EVD-001"]
    clean = pr_lint.lint(None, exempt="`dependabot` is a bot", evidence=False)
    assert clean.ok and "Exempt: `dependabot` is a bot." in pr_lint.format_comment(clean)


# ---- the checks moved here


GOOD = "## Evidence\n\nran it\n\nSpec deviations: none\n\n**Door:** two-way\n"


def test_a_body_that_says_everything_passes_clean() -> None:
    result = pr_lint.lint(GOOD)
    assert result.ok and result.violations == [] and result.door == "two-way"
    assert pr_lint.payload(result, 7) == {
        "schema_version": 1,
        "item": 7,
        "door": "two-way",
        "ok": True,
        "exempt": None,
        "violations": [],
    }


@pytest.mark.parametrize(
    ("body", "held"),
    [
        ("## Evidence\n\nran it\n", True),
        ("## Evidence\r\n\r\nran it\r\n", True),
        ("## Evidence\r\rran it\r", True),
        ("## Evidence\r\n\r\n## Merge Danger\r\n\r\nx\r\n", False),
        ("## Evidence\n\n## Merge Danger\n\nx\n", False),
        ("### Evidence\n\nran it\n", False),
        ("Closes #1\n", False),
    ],
)
def test_evidence_needs_its_section_with_content(body: str, held: bool) -> None:
    assert (pr_lint.evidence_gap(body) is None) is held
    assert ("EVD-001" not in [v.rule for v in pr_lint.lint(body).errors]) is held


@pytest.mark.parametrize("end", ["\r\n", "\r"])
def test_a_body_reads_the_same_whatever_its_line_ends(end: str) -> None:
    """GitHub's web editor saves a body with `\\r\\n` (#5775)."""
    good = TEMPLATE_LIKE.replace("\n", end)
    result = pr_lint.lint(good)
    assert (result.door, result.violations) == ("two-way", [])
    assert pr_lint.section(good, "Evidence") == "\nran it\n\n"


def test_a_deviation_is_a_warning_with_the_briefs_own_words_and_no_quote_in_public() -> None:
    body = GOOD.replace("deviations: none", "deviations: drops the secret importer")
    result = pr_lint.lint(body)
    (found,) = result.warnings
    assert result.ok and found.rule == "DEV-001"
    assert found.message == pr_lint.deviations_gap(body)
    assert "drops the secret importer" in found.message
    comment = pr_lint.format_comment(result)
    assert "drops the secret importer" not in comment and "Spec deviations: none" in comment
    assert pr_lint.lint(body, deviations=False).violations == []


def test_closing_issue_parent_gaps_are_par_001_warnings_dropped_when_exempt() -> None:
    gap = "#42 has no native parent issue (repaired on open by hierarchy-repair.yml or set via --parent)"
    result = pr_lint.lint(GOOD, parent_gaps=[gap])
    (found,) = result.warnings
    assert result.ok and found.rule == pr_lint.PARENT == "PAR-001"
    assert found.message == gap
    assert pr_lint.payload(result, 7)["violations"] == [
        {"rule": "PAR-001", "severity": "warning", "message": gap, "section": None}
    ]
    comment = pr_lint.format_comment(result)
    assert (
        "0 error(s), 1 warning(s)" in comment
        and "warning PAR-001: #42 has no native parent" in comment
    )
    exempt = pr_lint.lint(GOOD, exempt="`dependabot` is a bot", parent_gaps=[gap])
    assert exempt.violations == []


# ---- what both linters share


def test_the_two_linters_import_only_the_core_and_no_tracker() -> None:
    allowed = {
        "__future__",
        "collections.abc",
        "dataclasses",
        "hashlib",
        "importlib.util",
        "pathlib",
        "re",
        "sys",
        "types",
        "typing",
    }
    for name, siblings in (("pr_lint", {"lint_core"}), ("issue_lint", {"lint_core"})):
        source = (SCRIPTS / f"{name}.py").read_text()
        assert set(re.findall(r"^(?:import|from) (\S+)", source, re.MULTILINE)) <= allowed
        assert set(re.findall(r'"(\w+)\.py"', source)) == siblings


@pytest.mark.parametrize("linter", [pr_lint, issue_lint])
def test_each_linter_finds_its_own_sticky_comment_alone(linter: ModuleType) -> None:
    other = issue_lint if linter is pr_lint else pr_lint
    assert linter.is_sticky(f"{linter.STICKY}\nx")
    assert linter.is_sticky(f"> 🤖 AI-generated\n\n{linter.STICKY}\r\nx")
    assert not linter.is_sticky(f"{other.STICKY}\nx")
    assert not linter.is_sticky(f"see {linter.STICKY}") and not linter.is_sticky("")


def test_the_sticky_comment_names_the_rule_ids_alone_where_a_deny_list_term_would_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = tmp_path / "deny"
    listed.write_text("acme-bot\n")
    monkeypatch.setenv("LOOP_DENY_LIST", str(listed))
    comment = pr_lint.format_comment(pr_lint.lint("x", exempt="`acme-bot` is a bot"))
    assert comment.startswith("<!-- pr-lint -->\nPR lint: 1 error(s), 0 warning(s)\n")
    hidden = pr_lint.format_comment(pr_lint.lint("x", exempt="`acme-bot` is a bot", evidence=False))
    assert "acme-bot" not in hidden and "deny list" in hidden


@pytest.mark.parametrize(
    ("mode", "refused", "noted"),
    [
        ("enforce", ["E-1", "E-2"], ["W-1"]),
        ("warn", ["E-1"], ["E-2", "W-1"]),
        ("off", ["E-1"], []),
    ],
)
def test_a_mode_decides_what_a_gate_refuses_and_what_it_prints(
    mode: str, refused: list[str], noted: list[str]
) -> None:
    result = pr_lint.Result()
    result.add("W-1", "a", core.WARNING)
    result.add("E-1", "b")
    result.add("E-2", "c")
    held, said = core.gated(result, mode, always=("E-1",))
    assert ([v.rule for v in held], [v.rule for v in said]) == (refused, noted)


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("Risk: high", "high"),
        ("  - **Risk:** high ", "high"),
        ("**Risk**: high", "high"),
        ("**Risk: high", None),
        ("+ Risk: high", None),
        ("The Risk: high", None),
    ],
)
def test_a_labelled_line_is_read_in_the_templates_styles(line: str, value: str | None) -> None:
    found = core.labelled("Risk").match(line)
    assert (found["value"] if found else None) == value
