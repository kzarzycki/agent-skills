"""#5094: omnigent_agent.py compares no `omni.role` session label against a literal role name."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
SCRIPT = Path(omnigent_agent.__file__)
ROLE_LITERALS = {"lead", "worker", "verifier", "cos", "pm"}


def _is_omni_role_lookup(node: ast.AST) -> bool:
    """Whether `node` is a `.get("omni.role", ...)` or `["omni.role"]` lookup."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "omni.role"
    ):
        return True
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == "omni.role"
    )


def _literal_strings(node: ast.AST) -> set[str]:
    """All literal string constants directly in `node` (a constant or a tuple/set/list of constants)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return {
            elt.value
            for elt in node.elts
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
        }
    return set()


def test_no_omni_role_label_is_compared_against_a_literal_role_name() -> None:
    """Acceptance (#5094): omnigent_agent.py compares no `omni.role` value against a literal role name."""
    tree = ast.parse(SCRIPT.read_text())
    assert not hasattr(omnigent_agent, "LEAN_ROLES")
    assert not hasattr(omnigent_agent, "MANAGER_ROLES")

    # Track local variable names assigned directly from an `omni.role` lookup within each function
    offenders: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            role_vars: set[str] = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign) and _is_omni_role_lookup(sub.value):
                    for target in sub.targets:
                        if isinstance(target, ast.Name):
                            role_vars.add(target.id)
                elif isinstance(sub, ast.Compare):
                    sides = [sub.left, *sub.comparators]
                    uses_role = any(
                        _is_omni_role_lookup(s) or (isinstance(s, ast.Name) and s.id in role_vars)
                        for s in sides
                    )
                    if uses_role:
                        lits = set().union(*(_literal_strings(s) for s in sides)) & ROLE_LITERALS
                        if lits:
                            offenders.append(
                                (sub.lineno, f"{node.name}: compares omni.role to {sorted(lits)}")
                            )
    assert offenders == []


def test_existing_loop_and_manager_roles_keep_being_recognised() -> None:
    """Acceptance (#5094): sessions already running keep being recognised as the same roles."""
    assert set(omnigent_agent.roles_with("leads")) == {"lead"}
    assert set(omnigent_agent.roles_with("lean")) == {"worker", "verifier"}
    assert set(omnigent_agent.roles_with("reviews")) == {"verifier"}
    assert set(omnigent_agent.roles_with("one-per-pr")) == {"worker", "verifier"}
    assert set(omnigent_agent.roles_with("manager")) == {"cos", "pm"}

    assert omnigent_agent._is_lead({"labels": {"omni.role": "lead"}})
    assert not omnigent_agent._is_lead({"labels": {"omni.role": "worker"}})
    assert omnigent_agent.held_by({"labels": {"omni.role": "verifier", "omni.pr": "o/r#7"}}) == ""
    assert (
        omnigent_agent.held_by({"labels": {"omni.role": "worker", "omni.pr": "o/r#7"}}) == "o/r#7"
    )
    assert omnigent_agent.is_manager("cos")
    assert omnigent_agent.is_manager("pm")
    assert not omnigent_agent.is_manager("lead")
    assert omnigent_agent.lean("worker")
    assert omnigent_agent.lean("verifier")
    assert not omnigent_agent.lean("lead")


def test_custom_roles_declared_in_frontmatter_work_without_hardcoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A custom role file declaring `leads`, `manager`, `lean`, or `reviews` is recognised by label checks."""
    skill = tmp_path / "custom"
    skill.mkdir()
    (skill / "captain.md").write_text("---\nrole: captain\nleads: true\n---\nCaptain.\n")
    (skill / "director.md").write_text("---\nrole: director\nmanager: true\n---\nDirector.\n")
    (skill / "auditor.md").write_text(
        "---\nrole: auditor\ntools: Read\nlean: true\none-per-pr: true\nreviews: true\n---\nAuditor.\n"
    )
    monkeypatch.setattr(omnigent_agent, "skill_roots", lambda: [tmp_path])

    assert omnigent_agent._is_lead({"labels": {"omni.role": "captain"}})
    assert not omnigent_agent._is_lead({"labels": {"omni.role": "lead"}})
    assert omnigent_agent.is_manager("director")
    assert not omnigent_agent.is_manager("cos")
    assert omnigent_agent.lean("auditor")
    assert omnigent_agent.held_by({"labels": {"omni.role": "auditor", "omni.pr": "o/r#9"}}) == ""
    assert omnigent_agent.roles_with("manager") == ("director",)
