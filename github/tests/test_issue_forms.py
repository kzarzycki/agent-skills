"""scripts/issue_forms.py: the component and category dropdowns of .github/ISSUE_TEMPLATE/*.yml follow
docs/agents/issue-tracker.md, rewritten in place with every comment kept, and --check names each drift."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "github-tracker" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("issue_forms", SCRIPTS / "issue_forms.py")
assert SPEC and SPEC.loader
issue_forms = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issue_forms)

BUG_FORM = """# a form the repo keeps by hand, but for its synced dropdowns
name: Bug report
description: Something is wrong
labels: ["kind:bug"]
body:
  - type: markdown
    attributes:
      value: Thanks for reporting.
  # which part of the repo
  - type: dropdown
    id: component
    attributes:
      label: Component
      description: Where it happens
      options:  # synced by issue_forms.py
        # the oldest component
        - area:legacy
        - area:web   # the browser UI
    validations:
      required: true
  - type: dropdown
    id: category
    attributes:
      label: Kind
      options: ["kind:bug"]

  - type: dropdown
    id: severity
    attributes:
      label: Severity
      options:
        - low
        - high
  - type: textarea
    id: what
    attributes:
      label: What happened
"""
CONFIG = "blank_issues_enabled: false  # forms only\ncontact_links: []\n"


def tracker(components: list[str], categories: list[str] = ()) -> str:
    lines = [
        "Tracker: GitHub (github-tracker's github.md)",
        "",
        "## Settings",
        "",
        "```yaml",
        "components:",
    ]
    lines += [f"  {name}: the {name} part." for name in components]
    if categories:
        lines += ["categories:", *(f"  {name}: {name} work." for name in categories)]
    return "\n".join([*lines, "```", ""])


@pytest.fixture
def root(tmp_path: Path) -> Path:
    forms = tmp_path / ".github" / "ISSUE_TEMPLATE"
    forms.mkdir(parents=True)
    (forms / "bug.yml").write_text(BUG_FORM)
    (forms / "config.yml").write_text(CONFIG)
    (tmp_path / "docs" / "agents").mkdir(parents=True)
    (tmp_path / "docs" / "agents" / "issue-tracker.md").write_text(
        tracker(["web", "api"], ["security"])
    )
    return tmp_path


def run(root: Path, mode: str) -> int:
    return issue_forms.main([mode, "--root", str(root)])


def options(root: Path, name: str = "bug.yml") -> dict[str, list[str]]:
    data = yaml.safe_load((root / ".github" / "ISSUE_TEMPLATE" / name).read_text())
    return {
        field["id"]: field["attributes"]["options"]
        for field in data["body"]
        if field["type"] == "dropdown"
    }


WANT = {
    "component": ["area:api", "area:web"],
    "category": [
        "kind:bug",
        "kind:enhancement",
        "kind:chore",
        "kind:documentation",
        "kind:security",
    ],
    "severity": ["low", "high"],
}


def test_sync_lists_the_trackers_components_and_categories(root: Path) -> None:
    assert run(root, "--sync") == 0
    assert options(root) == WANT


def test_sync_keeps_every_comment_and_the_unmanaged_fields(root: Path) -> None:
    run(root, "--sync")
    text = (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text()
    for kept in (
        "# a form the repo keeps by hand, but for its synced dropdowns",
        "  # which part of the repo",
        "      options:  # synced by issue_forms.py\n        # the oldest component\n        - area:api",
        "      options:  # synced by issue_forms.py",
        "        - area:web   # the browser UI",
        "      description: Where it happens",
        "        - low\n        - high",
        "\n\n  - type: dropdown\n    id: severity",
    ):
        assert kept in text
    assert "area:legacy" not in text
    assert (root / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text() == CONFIG


def test_a_second_sync_changes_nothing(root: Path) -> None:
    run(root, "--sync")
    first = (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text()
    assert run(root, "--sync") == 0
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == first
    assert run(root, "--check") == 0


def test_check_names_each_drifting_form_field_and_option_and_writes_nothing(
    root: Path, capsys
) -> None:
    assert run(root, "--check") == 1
    out = capsys.readouterr().out
    assert ".github/ISSUE_TEMPLATE/bug.yml: component drifts" in out
    assert "missing area:api" in out and "unlisted area:legacy" in out
    assert "category drifts" in out and "kind:security" in out
    assert "config.yml" not in out
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


def test_adding_a_component_to_the_tracker_is_drift_until_synced(root: Path, capsys) -> None:
    run(root, "--sync")
    (root / "docs" / "agents" / "issue-tracker.md").write_text(
        tracker(["web", "api", "cli"], ["security"])
    )
    assert run(root, "--check") == 1
    assert "missing area:cli" in capsys.readouterr().out
    assert run(root, "--sync") == 0
    assert options(root)["component"] == ["area:api", "area:cli", "area:web"]


def test_removing_a_component_or_category_is_drift_until_synced(root: Path, capsys) -> None:
    run(root, "--sync")
    (root / "docs" / "agents" / "issue-tracker.md").write_text(tracker(["api"]))
    assert run(root, "--check") == 1
    out = capsys.readouterr().out
    assert "unlisted area:web" in out and "unlisted kind:security" in out
    assert run(root, "--sync") == 0
    assert options(root)["component"] == ["area:api"]
    assert options(root)["category"] == WANT["category"][:4]


def test_an_option_out_of_order_is_drift(root: Path, capsys) -> None:
    run(root, "--sync")
    path = root / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
    path.write_text(
        path.read_text().replace("- area:api\n        - area:web", "- area:web\n        - area:api")
    )
    assert run(root, "--check") == 1
    assert "out of order" in capsys.readouterr().out


def test_no_issue_template_folder_is_in_sync(tmp_path: Path) -> None:
    assert run(tmp_path, "--check") == 0
    assert run(tmp_path, "--sync") == 0


def test_a_managed_dropdown_without_a_tracker_file_is_refused(root: Path, capsys) -> None:
    (root / "docs" / "agents" / "issue-tracker.md").unlink()
    assert run(root, "--sync") == 1
    assert "has nothing to list" in capsys.readouterr().out
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


def test_a_form_that_is_not_yaml_is_reported(root: Path, capsys) -> None:
    (root / ".github" / "ISSUE_TEMPLATE" / "broken.yaml").write_text("body: [\n")
    assert run(root, "--check") == 1
    assert "broken.yaml: not valid YAML" in capsys.readouterr().out


def test_a_dropdown_whose_id_opens_its_item_is_synced(root: Path) -> None:
    form = "name: Task\ndescription: A task\nbody:\n- id: component\n  type: dropdown\n  attributes:\n    label: Area\n    options:\n    - area:old\n"
    (root / ".github" / "ISSUE_TEMPLATE" / "task.yml").write_text(form)
    assert run(root, "--sync") == 0
    assert options(root, "task.yml")["component"] == WANT["component"]
    assert (
        "\n    - area:api\n    - area:web\n"
        in (root / ".github" / "ISSUE_TEMPLATE" / "task.yml").read_text()
    )


def test_a_rewrite_that_does_not_read_back_is_not_written(root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        issue_forms, "rewritten", lambda text, field_id, options: text + "\n# changed\n"
    )
    assert run(root, "--sync") == 1
    assert "does not read back as the form" in capsys.readouterr().out
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


def test_a_flow_list_over_several_lines_becomes_a_block_list(root: Path) -> None:
    form = (
        "name: Task\ndescription: A task\nbody:\n  - type: dropdown\n    id: component\n    attributes:\n"
        '      label: Area\n      options: [\n        "area:old",  # a ] in a comment\n        \'it\'\'s ]\',\n        "a \\"]\\" b",\n'
        "        {area: api}\n      ]\n    validations:\n      required: true\n"
    )
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(form)
    assert run(root, "--check") == 1
    assert run(root, "--sync") == 0
    assert options(root, "task.yml")["component"] == WANT["component"]
    text = path.read_text()
    assert "      options:\n        - area:api\n        - area:web\n    validations:\n" in text
    assert run(root, "--check") == 0


def test_a_dropdown_whose_options_cannot_be_found_is_refused_with_the_file_untouched(
    root: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(issue_forms, "options_span", lambda text, field_id: None)
    assert run(root, "--sync") == 1
    assert "nothing written" in capsys.readouterr().out
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


def test_a_rewrite_that_is_not_yaml_is_not_written(root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(issue_forms, "rewritten", lambda text, field_id, options: text + "\n]\n")
    assert run(root, "--sync") == 1
    assert "does not read back as the form" in capsys.readouterr().out
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


@pytest.mark.parametrize("option", ["area: api", "[area, api]"])
def test_an_option_that_reads_as_a_mapping_or_list_is_drift_and_is_replaced(
    root: Path, option: str, capsys
) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
    path.write_text(BUG_FORM.replace("        - area:legacy\n", f"        - {option}\n"))
    assert run(root, "--check") == 1
    assert "unlisted" in capsys.readouterr().out
    assert run(root, "--sync") == 0
    assert options(root)["component"] == WANT["component"]
    assert "        # the oldest component\n        - area:api" in path.read_text()
    assert run(root, "--check") == 0


def test_a_form_with_one_field_refused_is_not_written_at_all(root: Path, capsys) -> None:
    (root / "docs" / "agents" / "issue-tracker.md").write_text(tracker([], ["security"]))
    assert run(root, "--sync") == 1
    out = capsys.readouterr().out
    assert "component dropdown has nothing to list" in out
    assert "does not read back" not in out  # refused once, for its reason, never rewritten
    assert (root / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_text() == BUG_FORM


def test_a_dropdown_with_no_options_key_is_refused_with_the_file_untouched(
    root: Path, capsys
) -> None:
    form = "name: Task\ndescription: A task\nbody:\n  - type: dropdown\n    id: component\n    attributes:\n      label: Area\n"
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(form)
    assert run(root, "--sync") == 1
    assert "task.yml: the component dropdown has no options: list" in capsys.readouterr().out
    assert path.read_text() == form


def test_a_category_only_form_without_a_tracker_file_is_refused(root: Path, capsys) -> None:
    (root / "docs" / "agents" / "issue-tracker.md").unlink()
    form = "name: Task\ndescription: A task\nbody:\n  - type: dropdown\n    id: category\n    attributes:\n      label: Kind\n      options:\n        - kind:custom\n"
    path = root / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
    path.write_text(form)
    assert run(root, "--check") == 1
    assert run(root, "--sync") == 1
    assert "category dropdown has nothing to list" in capsys.readouterr().out
    assert path.read_text() == form


def task_form(options: str, after: str = "") -> str:
    """A form whose component dropdown's options are written as `options`, with unmanaged fields after it."""
    return (
        "name: Task\ndescription: A task\nbody:\n  - type: dropdown\n    id: component\n    attributes:\n"
        f"      label: Area\n      options: {options}\n{after}"
        "  - type: textarea\n    id: details\n    attributes:\n      label: Details\n"
        "      description: See [the repo's docs](https://example.com) first.\n"
        "  - type: textarea\n    id: repro\n    attributes:\n      label: Repro\n"
    )


@pytest.mark.parametrize(
    "options",
    [
        "[area:old, don't know]",
        '[area:old, 5" screen]',
        "[area:old, [nested, item]]",
        "[area:old, [nested,\n        item]]",
        "[\n        area:old, [nested,\n          item],\n      ]",
        "[area:old, don't know]  # trailing ] and ' in a comment",
    ],
)
def test_a_flow_list_is_read_as_yaml_reads_it_and_later_fields_survive(
    root: Path, options: str
) -> None:
    form = task_form(options)
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(form)
    before = yaml.safe_load(form)
    assert run(root, "--sync") == 0
    after = yaml.safe_load(path.read_text())
    assert after["body"][1:] == before["body"][1:]
    assert [field["id"] for field in after["body"]] == ["component", "details", "repro"]
    assert options_of(after) == WANT["component"]
    assert run(root, "--check") == 0


def test_a_comment_after_a_flow_lists_close_stays_on_the_options_line(root: Path) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(task_form("[area:old]  # synced"))
    assert run(root, "--sync") == 0
    assert "      options:  # synced\n        - area:api\n        - area:web\n" in path.read_text()


def test_an_empty_options_key_is_filled(root: Path) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(task_form("[]").replace("options: []", "options:  # synced"))
    assert run(root, "--sync") == 0
    assert (
        "      options:  # synced\n        - area:api\n        - area:web\n  - type: textarea"
        in path.read_text()
    )


def test_a_comment_after_the_last_block_option_stays_after_the_list(root: Path) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(task_form("\n        - area:old\n        # keep me\n"))
    assert run(root, "--sync") == 0
    assert "        - area:web\n        # keep me\n" in path.read_text()


@pytest.mark.parametrize(
    "damage",
    [
        lambda text: text.replace("label: Repro", "label: Steps"),
        lambda text: text.replace(
            "  - type: textarea\n    id: repro\n    attributes:\n      label: Repro\n", ""
        ),
        lambda text: text.replace("name: Task", "name: Chore"),
    ],
)
def test_a_rewrite_that_changes_anything_but_the_options_is_not_written(
    root: Path, monkeypatch, damage, capsys
) -> None:
    form = task_form("[area:old]")
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(form)
    synced = issue_forms.rewritten
    monkeypatch.setattr(
        issue_forms,
        "rewritten",
        lambda text, field_id, options: damage(synced(text, field_id, options)),
    )
    assert run(root, "--sync") == 1
    assert "does not read back as the form" in capsys.readouterr().out
    assert path.read_text() == form


@pytest.mark.parametrize(
    "last",
    [
        "- area: api",
        "- [area,\n          api]",
        "- - area\n          - api",
        "- |\n          area:api",
    ],
)
def test_a_last_option_that_is_a_mapping_list_or_block_scalar_leaves_the_next_key(
    root: Path, last: str
) -> None:
    form = task_form(f"\n        - area:old\n        {last}\n\n        # after the list\n").replace(
        "  - type: textarea\n    id: details",
        "    validations:\n      required: true\n  - type: textarea\n    id: details",
        1,
    )
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(form)
    assert run(root, "--sync") == 0
    text = path.read_text()
    assert (
        "        - area:web\n\n        # after the list\n\n    validations:\n      required: true\n"
        in text
    )
    assert yaml.safe_load(text)["body"][0]["validations"] == {"required": True}


def test_an_option_whose_value_starts_on_the_line_after_its_dash_is_synced(root: Path) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(task_form("\n        -\n          area:old\n"))
    assert run(root, "--sync") == 0
    assert (
        "      options:\n        - area:api\n        - area:web\n\n  - type: textarea"
        in path.read_text()
    )


def test_a_form_ending_in_its_options_without_a_newline_is_synced(root: Path) -> None:
    path = root / ".github" / "ISSUE_TEMPLATE" / "task.yml"
    path.write_text(
        "name: Task\ndescription: A task\nbody:\n  - type: dropdown\n    id: component\n    attributes:\n"
        "      label: Area\n      options:\n        - area:old"
    )
    assert run(root, "--sync") == 0
    assert path.read_text().endswith("      options:\n        - area:api\n        - area:web")


def options_of(data: dict) -> list:
    return next(
        field["attributes"]["options"] for field in data["body"] if field.get("id") == "component"
    )


def test_an_option_yaml_would_misread_is_quoted() -> None:
    assert issue_forms.scalar("area:web") == "area:web"
    assert issue_forms.scalar("yes") == '"yes"'
    assert issue_forms.scalar("a: b") == '"a: b"'
