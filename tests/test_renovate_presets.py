"""The shareable Renovate presets for the pack pin in apm.yml (#2766), and `next`, the old name of `dev` (#3334).

Renovate reads each regex with RE2 and fills `{{{group}}}` templates from the match groups; the
test applies both to fixture `apm.yml` text and fixture tags the way a lookup does, and orders
the surviving tags as Renovate's semver versioning does (a prerelease sorts below its release
and above the release before it).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "renovate"
TAGS = [
    "engineering-v0.35.12",
    "engineering-v0.35.13-next",
    "engineering-v0.35.14-next",
    "engineering-v0.35.14",
    "engineering-v0.36.0-next",
    "engineering-v0.36.1-dev",
    "omnigent-v0.1.21-next",
    "omnigent-v0.1.22-dev",
    "engineering-v0.35.12-rc1",
    "gatekeeper-v0.1.15",
    "gatekeeper-v0.1.16",
    "loop-v0.1.9-dev",
    "loop-v0.1.10",
    "gatekeeper-hooks-v0.1.0-dev",
    "github-v0.2.0",
    "github-v0.2.1-next",
]
APM = """dependencies:
  apm:
  - git: kzarzycki/agent-skills/{package}
    ref: {ref}
  mcp: []
"""


def manager(line: str) -> dict:
    return json.loads((ROOT / f"{line}.json").read_text())["customManagers"][0]


def py(regex: str) -> str:
    """RE2 names a group `(?<n>`; Python names it `(?P<n>`."""
    return re.sub(r"\(\?<(\w+)>", r"(?P<\1>", regex)


def extract(line: str, ref: str, package: str = "engineering") -> dict | None:
    for pattern in manager(line)["matchStrings"]:
        hit = re.search(py(pattern), APM.format(ref=ref, package=package), re.MULTILINE)
        if hit:
            return hit.groupdict()
    return None


def version(v: str) -> tuple:
    core, _, pre = v.partition("-")
    return (*map(int, core.split(".")), pre == "")  # a prerelease sorts below its release


def newest(line: str, package: str) -> str:
    pattern = py(manager(line)["extractVersionTemplate"].replace("{{{package}}}", package))
    found = [m.group("version") for t in TAGS if (m := re.match(pattern, t))]
    return max(found, key=version) if found else None


@pytest.mark.parametrize("line", ["stable", "dev"])
def test_preset_extracts_the_pin(line):
    m = extract(line, "engineering-v0.35.5")
    assert m
    assert (m["owner"], m["repo"], m["package"], m["currentValue"]) == (
        "kzarzycki",
        "agent-skills",
        "engineering",
        "0.35.5",
    )


PINS = [
    ("engineering", "0.35.10"),
    ("gatekeeper", "0.1.16"),
    ("loop", "0.1.10"),
    ("gatekeeper-hooks", "0.1.0"),
]


@pytest.mark.parametrize("line", ["stable", "dev"])
@pytest.mark.parametrize(("package", "current"), PINS)
def test_any_package_pin_is_extracted(line, package, current):
    m = extract(line, f"{package}-v{current}", package)
    assert m
    assert (m["owner"], m["repo"], m["package"], m["currentValue"]) == (
        "kzarzycki",
        "agent-skills",
        package,
        current,
    )


def test_dev_pin_of_a_package_with_only_dev_tags():
    assert extract("stable", "gatekeeper-hooks-v0.1.0-dev", "gatekeeper-hooks") is None
    m = extract("dev", "gatekeeper-hooks-v0.1.0-dev", "gatekeeper-hooks")
    assert m["package"] == "gatekeeper-hooks"
    assert m["currentValue"] == "0.1.0-dev"


def test_package_newest_tags_per_line():
    assert newest("stable", "gatekeeper") == newest("dev", "gatekeeper") == "0.1.16"
    assert newest("stable", "loop") == "0.1.10"
    assert newest("dev", "loop") == "0.1.10"  # the stable release sorts above its own -dev
    assert newest("stable", "gatekeeper-hooks") is None  # only a -dev tag exists
    assert newest("dev", "gatekeeper-hooks") == "0.1.0-dev"
    assert (
        newest("dev", "engineering") == "0.36.1-dev"
    )  # gatekeeper-hooks tags are not engineering's


@pytest.mark.parametrize("suffix", ["-dev", "-next"])
def test_stable_ignores_a_dev_or_next_pin(suffix):
    assert extract("stable", f"engineering-v0.35.5{suffix}") is None


def test_dev_extracts_a_dev_pin():
    assert extract("dev", "engineering-v0.35.5-dev")["currentValue"] == "0.35.5-dev"


def test_dev_extracts_an_old_next_pin_and_moves_it_to_the_newest_dev_tag():
    """#3334: a pin on a `-next` tag cut before `-dev` replaced it still matches, and the newest tag is a `-dev` one."""
    assert extract("dev", "engineering-v0.36.0-next")["currentValue"] == "0.36.0-next"
    assert version(newest("dev", "engineering")) > version("0.36.0-next")


def test_dev_follows_a_package_whose_newest_tag_is_an_old_next_one():
    """#3334: a package with no `-dev` tag since the rename still resolves to its newest `-next` tag."""
    assert newest("dev", "github") == "0.2.1-next"
    assert newest("stable", "github") == "0.2.0"


def test_stable_tags_only():
    assert newest("stable", "engineering") == "0.35.14"
    pattern = py(
        manager("stable")["extractVersionTemplate"].replace("{{{package}}}", "engineering")
    )
    assert not any(re.match(pattern, t) for t in TAGS if t.endswith(("-dev", "-next")))


def test_dev_picks_a_dev_tag_over_an_older_stable_one():
    assert newest("dev", "engineering") == "0.36.1-dev"
    older = [t for t in TAGS if t.startswith("engineering-v0.35")]
    assert (
        max(
            (t.split("-v")[1] for t in older if t.startswith("engineering-v") and "rc" not in t),
            key=version,
        )
        == "0.35.14"
    )


def test_a_package_ignores_other_packages_tags():
    assert newest("dev", "loop") == "0.1.10"
    assert newest("dev", "omnigent") == "0.1.22-dev"


def test_dev_lifts_the_unstable_filter():
    dev_rules = json.loads((ROOT / "dev.json").read_text())["packageRules"]
    stable_rules = json.loads((ROOT / "stable.json").read_text())["packageRules"]
    assert any(r.get("ignoreUnstable") is False for r in dev_rules)
    assert not any(r.get("ignoreUnstable") is False for r in stable_rules)


@pytest.mark.parametrize("line", ["stable", "dev"])
def test_presets_uncap_and_prioritize_pack_and_copier_rules(line: str):
    """#5479: both pack and copier-template packageRules uncap concurrency/hourly limits and set high prPriority."""
    rules = json.loads((ROOT / f"{line}.json").read_text())["packageRules"]

    pack_rules = [
        r
        for r in rules
        if "custom.regex" in r.get("matchManagers", []) and "apm.yml" in r.get("matchFileNames", [])
    ]
    assert len(pack_rules) == 1
    pack = pack_rules[0]
    assert pack["prConcurrentLimit"] == 0
    assert pack["prHourlyLimit"] == 0
    assert pack["prPriority"] >= 90
    assert "draftPR" not in pack
    assert "automerge" not in pack
    assert "verify" not in pack.get("addLabels", [])
    assert "verify" not in pack.get("labels", [])

    copier_rules = [r for r in rules if "copier" in r.get("matchManagers", [])]
    assert len(copier_rules) == 1
    copier = copier_rules[0]
    assert copier["prConcurrentLimit"] == 0
    assert copier["prHourlyLimit"] == 0
    assert copier["prPriority"] >= 90
    assert copier["draftPR"] is True
    assert copier["automerge"] is False
    assert pack["prPriority"] > copier["prPriority"]


def test_next_is_the_old_name_of_dev():
    """#3334: a consumer that extends `renovate/next` gets the `dev` preset, unchanged."""
    alias = json.loads((ROOT / "next.json").read_text())
    assert alias["extends"] == ["github>kzarzycki/agent-skills//renovate/dev"]
    assert set(alias) <= {"$schema", "description", "extends"}
    assert "old name" in alias["description"]


@pytest.mark.parametrize("line", ["stable", "dev"])
def test_presets_set_door_two_way_in_pr_body_notes(line: str):
    """#5779: both presets inject `**Door:** two-way` via prBodyNotes so Renovate PRs pass lint-pr."""
    preset = json.loads((ROOT / f"{line}.json").read_text())
    notes = preset.get("prBodyNotes")
    assert isinstance(notes, list)
    assert all(isinstance(note, str) and note.strip() for note in notes)
    assert "**Door:** two-way" in notes


@pytest.mark.parametrize("line", ["stable", "dev"])
def test_presets_configure_github_actions_with_7_day_cooldown(line: str):
    """#5779: both presets enable github-actions updates with a 7-day minimumReleaseAge cooldown."""
    preset = json.loads((ROOT / f"{line}.json").read_text())
    gha_manager = preset.get("github-actions")
    assert isinstance(gha_manager, dict)
    assert gha_manager.get("enabled") is True

    gha_rules = [
        r for r in preset["packageRules"] if "github-actions" in r.get("matchManagers", [])
    ]
    assert len(gha_rules) == 1
    assert gha_rules[0]["minimumReleaseAge"] == "7 days"


def _load_unique_json(path: Path) -> dict:
    def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            assert key not in result, f"duplicate JSON key {key!r} in {path.name}"
            result[key] = value
        return result

    data = json.loads(path.read_text(), object_pairs_hook=reject_duplicates)
    assert isinstance(data, dict)
    return data


@pytest.mark.parametrize("line", ["stable", "dev", "next"])
def test_presets_conform_to_renovate_json_schema(line: str):
    """#5779: every Renovate preset parses cleanly with no duplicate keys and valid Renovate schema fields."""
    preset = _load_unique_json(ROOT / f"{line}.json")
    assert preset.get("$schema") == "https://docs.renovatebot.com/renovate-schema.json"
    assert isinstance(preset.get("description"), str) and preset["description"].strip()

    allowed_top_level = {
        "$schema",
        "description",
        "extends",
        "prBodyNotes",
        "github-actions",
        "customManagers",
        "packageRules",
    }
    assert set(preset) <= allowed_top_level

    if "prBodyNotes" in preset:
        assert isinstance(preset["prBodyNotes"], list)
        assert all(isinstance(note, str) for note in preset["prBodyNotes"])

    if "github-actions" in preset:
        assert isinstance(preset["github-actions"], dict)
        assert set(preset["github-actions"]) <= {"enabled"}
        assert isinstance(preset["github-actions"].get("enabled"), bool)

    if "customManagers" in preset:
        assert isinstance(preset["customManagers"], list) and preset["customManagers"]
        for cm in preset["customManagers"]:
            assert isinstance(cm, dict)
            assert cm.get("customType") == "regex"
            assert isinstance(cm.get("managerFilePatterns"), list) and cm["managerFilePatterns"]
            assert isinstance(cm.get("matchStrings"), list) and cm["matchStrings"]

    if "packageRules" in preset:
        assert isinstance(preset["packageRules"], list) and preset["packageRules"]
        allowed_rule_keys = {
            "description",
            "matchManagers",
            "matchFileNames",
            "ignoreUnstable",
            "prConcurrentLimit",
            "prHourlyLimit",
            "prPriority",
            "draftPR",
            "automerge",
            "minimumReleaseAge",
        }
        for rule in preset["packageRules"]:
            assert isinstance(rule, dict)
            assert set(rule) <= allowed_rule_keys
            assert isinstance(rule.get("matchManagers"), list) and rule["matchManagers"]
            if "minimumReleaseAge" in rule:
                assert isinstance(rule["minimumReleaseAge"], str)
                assert re.fullmatch(r"\d+\s+days?", rule["minimumReleaseAge"])
