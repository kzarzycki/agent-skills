from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
NOTE = REPOSITORY / "docs/layers.md"
# Each plane, and the planes a skill of it may name. `tooling` sits outside the DAG: it names
# nothing else, and any plane may name it. An adapter also names the skill whose port it
# implements (the map's `implements:`), which is no entry here since the port is per skill.
ALLOWED: dict[str, frozenset[str]] = {
    "craft": frozenset({"craft", "tooling"}),
    "enforcement": frozenset({"enforcement", "tooling"}),
    "adapters": frozenset({"adapters", "enforcement", "tooling"}),
    "flow": frozenset({"flow", "craft", "enforcement", "adapters", "tooling"}),
    "supervision": frozenset(
        {"supervision", "flow", "craft", "enforcement", "adapters", "tooling"}
    ),
    "tooling": frozenset({"tooling"}),
}


def layer_map(note: Path) -> dict:
    """The note's fenced YAML block that holds `skills:`."""
    for block in re.findall(r"^```yaml\n(.*?)^```", note.read_text(), re.MULTILINE | re.DOTALL):
        data = yaml.safe_load(block)
        if isinstance(data, dict) and "skills" in data:
            return data
    raise AssertionError(f"{note}: no yaml block with `skills:`")


def skills(root: Path) -> dict[str, Path]:
    # Plugin skills only: dot directories hold generated copies.
    found: dict[str, Path] = {}
    for path in sorted(root.glob("*/skills/*/SKILL.md")):
        if path.parts[len(root.parts)].startswith("."):
            continue
        assert path.parent.name not in found, f"two skills named {path.parent.name}"
        found[path.parent.name] = path.parent
    return found


def mention(name: str) -> re.Pattern[str]:
    if "-" in name:
        return re.compile(rf"(?<![\w.-]){re.escape(name)}(?![\w-])")
    # A one-word name is often a plain word (`pr`, `implement`), so only a reference to the skill counts;
    # a docstring's ``pr`` is a Python literal, a parameter or a key, not a skill.
    word = re.escape(name)
    return re.compile(rf"(?<!`)`/?{word}`(?!`)|(?<![\w.-]){word} skill\b|/{word}/")


def problems(root: Path, data: dict) -> list[str]:
    found = skills(root)
    entries = data["skills"]
    plane = {name: entry.get("plane") for name, entry in entries.items()}
    out = [f"{name}: no plane in the map" for name in found if name not in entries]
    out += [f"{name}: in the map, but no such skill" for name in entries if name not in found]
    out += [
        f"{name}: unknown plane {value!r}, one of {', '.join(ALLOWED)}"
        for name, value in plane.items()
        if value not in ALLOWED
    ]
    out += [
        f"{name}: only an adapter implements a port"
        for name, entry in entries.items()
        if entry.get("implements") and plane[name] != "adapters"
    ]
    forbidden: set[str] = set()
    for skill, folder in found.items():
        if plane.get(skill) not in ALLOWED:
            continue
        barred = [
            name
            for name in found
            if name != skill
            and plane.get(name) in ALLOWED
            and plane[name] not in ALLOWED[plane[skill]]
        ]
        for file in folder.rglob("*"):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            text = file.read_text(errors="ignore")
            forbidden |= {f"{skill} -> {name}" for name in barred if mention(name).search(text)}
    implemented = {
        f"{name} -> {port}"
        for name, entry in entries.items()
        for port in entry.get("implements", [])
    }
    out += [f"{pair}: stale implements, remove it" for pair in sorted(implemented - forbidden)]
    forbidden -= implemented
    exceptions = data.get("exceptions") or {}
    out += [
        f"{pair}: names a plane it may not name" for pair in sorted(forbidden - exceptions.keys())
    ]
    out += [f"{pair}: stale exception, remove it" for pair in sorted(exceptions.keys() - forbidden)]
    return out


# a file name a script mentions, outside a path (`docs/agents/loop.md` is the project's)
FILE = re.compile(r"(?<![\w./-])([\w-]+\.md)\b")


def unnamed(root: Path) -> list[str]:
    """A script's mention of a file another skill ships, without that skill's name, since a bare
    `verifier.md` reads as the script's own and leads nowhere once the packages install apart."""
    found = skills(root)
    owners: dict[str, set[str]] = {}
    for skill, folder in found.items():
        for file in folder.rglob("*.md"):
            owners.setdefault(file.name, set()).add(skill)
    out = []
    for skill, folder in found.items():
        for script in sorted(folder.glob("scripts/**/*.py")):
            text = script.read_text(errors="ignore")
            for name in sorted(set(FILE.findall(text))):
                others = owners.get(name, set()) - {skill}
                if skill in owners.get(name, set()) or not others:
                    continue
                for other in others:
                    named = rf"`?{re.escape(other)}`?(?: skill)?'s `?{re.escape(name)}"
                    text = re.sub(named, "", text)
                if name in FILE.findall(text):
                    where = script.relative_to(root)
                    out.append(
                        f"{where}: {name} names no skill ({', '.join(sorted(others))} ships it)"
                    )
    return out


def test_no_skill_names_a_plane_it_may_not() -> None:
    assert problems(REPOSITORY, layer_map(NOTE)) == []


def test_a_script_names_the_skill_of_another_skills_file() -> None:
    assert unnamed(REPOSITORY) == []


def test_a_bare_file_of_another_skill_is_flagged(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {
            "p/skills/loop/SKILL.md": "",
            "p/skills/loop/verifier.md": "",
            "p/skills/loop/scripts/brief.py": "# verifier.md, its own",
            "p/skills/gate/SKILL.md": "",
            "p/skills/gate/scripts/gate.py": "# the format of verifier.md; docs/agents/loop.md",
        },
    )
    assert unnamed(tmp_path) == [
        "p/skills/gate/scripts/gate.py: verifier.md names no skill (loop ships it)"
    ]
    tree(tmp_path, {"p/skills/gate/scripts/gate.py": "# `loop`'s verifier.md, loop's verifier.md"})
    assert unnamed(tmp_path) == []


def test_the_check_sees_the_plugins() -> None:
    assert {"engineering-loop", "tdd", "find-conversation"} <= skills(REPOSITORY).keys()


def tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


PLANES = list(ALLOWED)
MENTION = "see the `{name}` skill"


def pair(tmp_path: Path, source: str, target: str, **extra: object) -> list[str]:
    """`problems` for a skill `a` of plane `source` that names a skill `b` of plane `target`."""
    tree(tmp_path, {"p/skills/a/SKILL.md": MENTION.format(name="b"), "p/skills/b/SKILL.md": ""})
    data = {"skills": {"a": {"plane": source, **extra}, "b": {"plane": target}}}
    return problems(tmp_path, data)


MAP = {"skills": {"loop": {"plane": "flow"}, "craft": {"plane": "craft"}}}


def test_the_table_matches_the_dag() -> None:
    assert ALLOWED == {
        "craft": {"craft", "tooling"},
        "enforcement": {"enforcement", "tooling"},
        "adapters": {"adapters", "enforcement", "tooling"},
        "flow": {"flow", "craft", "enforcement", "adapters", "tooling"},
        "supervision": {"supervision", "flow", "craft", "enforcement", "adapters", "tooling"},
        "tooling": {"tooling"},
    }


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("craft", "enforcement"),
        ("enforcement", "craft"),
        ("enforcement", "flow"),
        ("craft", "flow"),
        ("adapters", "flow"),
        ("adapters", "craft"),
        ("craft", "adapters"),
        ("enforcement", "adapters"),
        ("flow", "supervision"),
        ("tooling", "craft"),
    ],
)
def test_a_disallowed_edge_is_flagged(tmp_path: Path, source: str, target: str) -> None:
    assert pair(tmp_path, source, target) == ["a -> b: names a plane it may not name"]


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("adapters", "enforcement"),
        ("flow", "craft"),
        ("flow", "enforcement"),
        ("flow", "adapters"),
        ("supervision", "flow"),
        ("supervision", "adapters"),
        ("supervision", "craft"),
        ("supervision", "enforcement"),
        *[(plane, "tooling") for plane in PLANES if plane != "tooling"],
        *[(plane, plane) for plane in PLANES if plane != "tooling"],
    ],
)
def test_an_allowed_edge_is_accepted(tmp_path: Path, source: str, target: str) -> None:
    assert pair(tmp_path, source, target) == []


def test_every_edge_follows_the_table(tmp_path: Path) -> None:
    for source in PLANES:
        for target in PLANES:
            expect = [] if target in ALLOWED[source] else ["a -> b: names a plane it may not name"]
            assert pair(tmp_path, source, target) == expect, (source, target)


def test_an_upward_mention_is_flagged(tmp_path: Path) -> None:
    tree(
        tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "see the `loop` skill"}
    )
    assert problems(tmp_path, MAP) == ["craft -> loop: names a plane it may not name"]


def test_a_downward_mention_and_a_plain_word_are_accepted(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"p/skills/loop/SKILL.md": "uses `craft`", "p/skills/craft/SKILL.md": "a loop of steps"},
    )
    assert problems(tmp_path, MAP) == []


def test_a_stale_exception_is_refused(tmp_path: Path) -> None:
    tree(tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": ""})
    stale = {**MAP, "exceptions": {"craft -> loop": {"reason": "gone", "removed_by": "#1"}}}
    assert problems(tmp_path, stale) == ["craft -> loop: stale exception, remove it"]


def test_an_exception_for_a_now_legal_edge_is_stale(tmp_path: Path) -> None:
    tree(tmp_path, {"p/skills/loop/SKILL.md": "uses `craft`", "p/skills/craft/SKILL.md": ""})
    legal = {**MAP, "exceptions": {"loop -> craft": {"reason": "was", "removed_by": "#1"}}}
    assert problems(tmp_path, legal) == ["loop -> craft: stale exception, remove it"]


def test_an_exception_excuses_its_edge(tmp_path: Path) -> None:
    tree(
        tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "see the `loop` skill"}
    )
    kept = {**MAP, "exceptions": {"craft -> loop": {"reason": "now", "removed_by": "#1"}}}
    assert problems(tmp_path, kept) == []


def test_an_unmapped_skill_is_refused(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "", "p/skills/new/SKILL.md": ""},
    )
    assert problems(tmp_path, MAP) == ["new: no plane in the map"]


def test_a_mapped_name_without_a_skill_is_refused(tmp_path: Path) -> None:
    tree(tmp_path, {"p/skills/loop/SKILL.md": ""})
    assert problems(tmp_path, MAP) == ["craft: in the map, but no such skill"]


def test_an_unknown_plane_is_refused(tmp_path: Path) -> None:
    tree(tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": ""})
    for entry in ({"plane": "layer 3"}, {"layer": 3}):
        data = {"skills": {"loop": entry, "craft": {"plane": "craft"}}}
        [message] = problems(tmp_path, data)
        assert message.startswith("loop: unknown plane")


def test_an_unknown_plane_is_no_basis_for_mentions(tmp_path: Path) -> None:
    tree(
        tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "see the `loop` skill"}
    )
    data = {"skills": {"loop": {"plane": "bogus"}, "craft": {"plane": "craft"}}}
    assert [m.split(":")[0] for m in problems(tmp_path, data)] == ["loop"]


def test_an_adapter_names_the_port_it_implements(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"p/skills/craft/SKILL.md": "", "p/skills/adapter/SKILL.md": "../craft/scripts/run.py"},
    )
    data = {
        "skills": {
            "craft": {"plane": "craft"},
            "adapter": {"plane": "adapters", "implements": ["craft"]},
        }
    }
    assert problems(tmp_path, data) == []
    data["skills"]["adapter"] = {"plane": "adapters"}
    assert problems(tmp_path, data) == ["adapter -> craft: names a plane it may not name"]
    tree(tmp_path, {"p/skills/adapter/SKILL.md": ""})
    data["skills"]["adapter"] = {"plane": "adapters", "implements": ["craft"]}
    assert problems(tmp_path, data) == ["adapter -> craft: stale implements, remove it"]


def test_an_adapter_implements_a_flow_port(tmp_path: Path) -> None:
    assert pair(tmp_path, "adapters", "flow", implements=["b"]) == []


def test_an_implements_of_an_allowed_plane_is_stale(tmp_path: Path) -> None:
    # an adapter may name an enforcement skill outright, so a port there needs no `implements:`
    assert pair(tmp_path, "adapters", "enforcement", implements=["b"]) == [
        "a -> b: stale implements, remove it"
    ]


def test_an_implements_does_not_excuse_another_skill(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {
            "p/skills/a/SKILL.md": "the `b` skill and the `c` skill",
            "p/skills/b/SKILL.md": "",
            "p/skills/c/SKILL.md": "",
        },
    )
    data = {
        "skills": {
            "a": {"plane": "adapters", "implements": ["b"]},
            "b": {"plane": "flow"},
            "c": {"plane": "craft"},
        }
    }
    assert problems(tmp_path, data) == ["a -> c: names a plane it may not name"]


@pytest.mark.parametrize("plane", [p for p in PLANES if p != "adapters"])
def test_only_an_adapter_implements_a_port(tmp_path: Path, plane: str) -> None:
    tree(tmp_path, {"p/skills/a/SKILL.md": "", "p/skills/b/SKILL.md": ""})
    data = {"skills": {"a": {"plane": plane, "implements": ["b"]}, "b": {"plane": "flow"}}}
    assert "a: only an adapter implements a port" in problems(tmp_path, data)


def test_a_slash_invocation_of_a_one_word_skill_counts(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "Use `/loop` to run it."},
    )
    assert problems(tmp_path, MAP) == ["craft -> loop: names a plane it may not name"]


def test_a_docstring_literal_of_a_one_word_name_is_not_a_mention(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "With ``loop``, it repeats."},
    )
    assert problems(tmp_path, MAP) == []
