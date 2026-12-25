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


def mention(name: str, plain_word: bool = False) -> re.Pattern[str]:
    if plain_word:
        # a name that is also a label, a profile or a route (`verify`): only the invoked `/verify`, `verify skill`
        # or a `skills/verify/` path is the skill, a bare backticked word is not
        word = re.escape(name)
        return re.compile(
            rf"(?<![\w.)/-])/{word}(?![\w-])|(?<![\w.-])`?{word}`? skill\b|skills/{word}/"
        )
    if "-" in name:
        return re.compile(rf"(?<![\w.-]){re.escape(name)}(?![\w-])")
    # A one-word name is often a plain word (`pr`, `implement`), so only a reference to the skill counts;
    # a docstring's ``pr`` is a Python literal, a parameter or a key, not a skill.
    word = re.escape(name)
    return re.compile(rf"(?<!`)`/?{word}`(?!`)|(?<![\w.-]){word} skill\b|/{word}/")


def problems(root: Path, data: dict) -> list[str]:
    found = skills(root)
    entries = data["skills"]
    plane: dict[str, str | None] = {}
    out = []
    for name, entry in entries.items():
        value = entry.get("plane") if isinstance(entry, dict) else None
        if isinstance(value, str) and value in ALLOWED:
            plane[name] = value
        else:
            plane[name] = None
            out.append(f"{name}: unknown plane {value!r}, one of {', '.join(ALLOWED)}")
        implements = entry.get("implements", []) if isinstance(entry, dict) else []
        if not isinstance(implements, list) or not all(
            isinstance(port, str) for port in implements
        ):
            out.append(f"{name}: implements is not a list of skill names")
        elif implements and plane[name] != "adapters":
            out.append(f"{name}: only an adapter implements a port")
    out += [f"{name}: no plane in the map" for name in found if name not in entries]
    out += [f"{name}: in the map, but no such skill" for name in entries if name not in found]
    forbidden: set[str] = set()
    for skill, folder in found.items():
        if plane.get(skill) is None:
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
            forbidden |= {
                f"{skill} -> {name}"
                for name in barred
                if mention(name, bool(entries[name].get("plain_word"))).search(text)
            }
    implemented = {
        f"{name} -> {port}"
        for name, entry in entries.items()
        if isinstance(entry, dict) and isinstance(entry.get("implements", []), list)
        for port in entry.get("implements", [])
        if isinstance(port, str)
    }
    out += [f"{pair}: stale implements, remove it" for pair in sorted(implemented - forbidden)]
    forbidden -= implemented
    exceptions = data.get("exceptions") or {}
    out += [
        f"{pair}: names a plane it may not name" for pair in sorted(forbidden - exceptions.keys())
    ]
    out += [f"{pair}: stale exception, remove it" for pair in sorted(exceptions.keys() - forbidden)]
    return out


# The plane each local plugin's skills belong to, so a skill moved to another plane without a
# mention to catch it still fails. A named skill that sits in another plane than its plugin is
# listed with it, since the map alone cannot say why.
PLUGIN_PLANE = {
    "gatekeeper": "enforcement",
    "guards": "adapters",
    "agents": "craft",
    "cloud-run": "adapters",
    "loop": "flow",
    "chief-of-staff": "supervision",
    "github": "adapters",
    "omnigent": "adapters",
    "resources": "adapters",
    "vendoring": "tooling",
    "engineering": "craft",
    "research": "craft",
    "content": "craft",
    "utilities": "craft",
    "experimental": "craft",
}
SKILL_PLANE = {
    "overnight-run": "supervision",  # the chief of staff's procedure, shipped in experimental
}


def misplaced(root: Path, data: dict) -> list[str]:
    """A skill whose mapped plane is not its plugin's (or its named exception's)."""
    entries = data["skills"]
    out = []
    for name, folder in skills(root).items():
        plugin = folder.relative_to(root).parts[0]
        expected = SKILL_PLANE.get(name) or PLUGIN_PLANE.get(plugin)
        actual = entries.get(name, {}).get("plane") if isinstance(entries.get(name), dict) else None
        if expected is None:
            out.append(f"{name}: plugin {plugin} has no expected plane, add it to PLUGIN_PLANE")
        elif actual != expected:
            out.append(f"{name}: plane {actual!r} but {plugin} holds {expected!r} skills")
    return out


def section(text: str, heading: str) -> str:
    match = re.search(
        rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert match, f"no `## {heading}` section"
    return match.group(1)


def undocumented(root: Path, note: str) -> list[str]:
    """A top-level package with an apm.yml and no skills (a hooks package) the package map omits."""
    table = section(note, "Package map")
    return [
        f"{path.parent.name}: a package without skills, missing from the package map"
        for path in sorted(root.glob("*/apm.yml"))
        if not path.parent.name.startswith(".")
        and not list(path.parent.glob("skills/*/SKILL.md"))
        and f"`{path.parent.name}`" not in table
    ]


# a file name a script mentions, outside a path (`docs/agents/loop.md` is the project's)
FILE = re.compile(r"(?<![\w./-])([\w-]+\.md)\b")


# a file named after the skill the script resolves at run time (`{LOOP}'s verifier.md`, `@LOOP@` in a template), which
# a script that may not spell that skill's name writes
COMPUTED = re.compile(r"(?:\{LOOP\}|@LOOP@)'s [\w-]+\.md")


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
            text = COMPUTED.sub("", text)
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


def test_every_skill_is_in_its_plugins_plane() -> None:
    data = layer_map(NOTE)
    assert misplaced(REPOSITORY, data) == []
    assert SKILL_PLANE.keys() <= skills(REPOSITORY).keys()


def test_every_package_without_skills_is_in_the_package_map() -> None:
    note = NOTE.read_text()
    assert undocumented(REPOSITORY, note) == []
    row = next(
        line for line in section(note, "Package map").splitlines() if "`guards-hooks`" in line
    )
    assert "`adapters`" in row


def test_the_note_puts_host_resource_management_in_adapters() -> None:
    boundary = section(NOTE.read_text(), "Repo policy and machine runtime")
    assert "`heavy`" in boundary and "`GATEKEEPER_RUN_PREFIX`" in boundary
    assert "`job.py`" in boundary
    assert "`adapters`" in boundary
    assert "`.gatekeeper.yml`" in boundary


def test_the_note_lists_the_six_planes() -> None:
    table = section(NOTE.read_text(), "Planes")
    assert [p for p in ALLOWED if f"| `{p}` |" not in table] == []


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
    tree(
        tmp_path,
        {"p/skills/gate/scripts/gate.py": 'f"{LOOP}\'s verifier.md"; "@LOOP@\'s verifier.md"'},
    )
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
EVERY = {"craft", "enforcement", "adapters", "flow", "supervision", "tooling"}
# Written out apart from `ALLOWED`, so a change to the table is a change here too: the planes
# a skill of the key may name besides the port it implements.
EXPECTED = {
    "craft": {"craft", "tooling"},
    "enforcement": {"enforcement", "tooling"},
    "adapters": {"adapters", "enforcement", "tooling"},
    "flow": {"flow", "craft", "enforcement", "adapters", "tooling"},
    "supervision": EVERY,
    "tooling": {"tooling"},
}


def pair(tmp_path: Path, source: str, target: str, **extra: object) -> list[str]:
    """`problems` for a skill `a` of plane `source` that names a skill `b` of plane `target`."""
    tree(tmp_path, {"p/skills/a/SKILL.md": MENTION.format(name="b"), "p/skills/b/SKILL.md": ""})
    data = {"skills": {"a": {"plane": source, **extra}, "b": {"plane": target}}}
    return problems(tmp_path, data)


MAP = {"skills": {"loop": {"plane": "flow"}, "craft": {"plane": "craft"}}}


@pytest.mark.parametrize("source", PLANES)
@pytest.mark.parametrize("target", PLANES)
def test_an_edge_is_allowed_exactly_where_the_dag_says(
    tmp_path: Path, source: str, target: str
) -> None:
    expect = [] if target in EXPECTED[source] else ["a -> b: names a plane it may not name"]
    assert pair(tmp_path, source, target) == expect


def test_the_dag_has_the_edges_the_spec_names() -> None:
    forbidden = [("craft", "enforcement"), ("enforcement", "craft"), ("enforcement", "flow")]
    forbidden += [("craft", "flow"), ("adapters", "flow")]
    allowed = [("adapters", "enforcement"), ("supervision", "flow"), ("supervision", "adapters")]
    allowed += [("flow", t) for t in ("craft", "enforcement", "adapters")]
    allowed += [(p, "tooling") for p in PLANES]
    assert [e for e in forbidden if e[1] in EXPECTED[e[0]]] == []
    assert [e for e in allowed if e[1] not in EXPECTED[e[0]]] == []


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


@pytest.mark.parametrize("bad", [["craft"], {"craft": 1}, None, 3])
def test_a_malformed_plane_is_a_problem_not_a_crash(tmp_path: Path, bad: object) -> None:
    tree(tmp_path, {"p/skills/loop/SKILL.md": "", "p/skills/craft/SKILL.md": "the `loop` skill"})
    data = {"skills": {"loop": {"plane": bad}, "craft": {"plane": "craft"}}}
    [message] = problems(tmp_path, data)
    assert message.startswith("loop: unknown plane")
    assert problems(tmp_path, {"skills": {"loop": "flow", "craft": {"plane": "craft"}}}) == [
        "loop: unknown plane None, one of " + ", ".join(ALLOWED)
    ]


def test_a_malformed_implements_is_a_problem_not_a_crash(tmp_path: Path) -> None:
    tree(tmp_path, {"p/skills/a/SKILL.md": "", "p/skills/b/SKILL.md": ""})
    for bad in ("b", {"b": 1}, [["b"]]):
        data = {"skills": {"a": {"plane": "adapters", "implements": bad}, "b": {"plane": "flow"}}}
        assert problems(tmp_path, data) == ["a: implements is not a list of skill names"]


def test_a_skill_in_another_plane_than_its_plugin_is_flagged(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {"gatekeeper/skills/gate/SKILL.md": "", "content/skills/voice/SKILL.md": ""},
    )
    right = {"skills": {"gate": {"plane": "enforcement"}, "voice": {"plane": "craft"}}}
    assert misplaced(tmp_path, right) == []
    moved = {"skills": {"gate": {"plane": "enforcement"}, "voice": {"plane": "supervision"}}}
    assert misplaced(tmp_path, moved) == [
        "voice: plane 'supervision' but content holds 'craft' skills"
    ]
    assert problems(tmp_path, moved) == []  # no mention catches it: only this check does


def test_a_named_exception_keeps_its_plane_and_an_unknown_plugin_is_flagged(tmp_path: Path) -> None:
    tree(tmp_path, {"experimental/skills/overnight-run/SKILL.md": "", "new/skills/x/SKILL.md": ""})
    data = {"skills": {"overnight-run": {"plane": "supervision"}, "x": {"plane": "craft"}}}
    assert misplaced(tmp_path, data) == [
        "x: plugin new has no expected plane, add it to PLUGIN_PLANE"
    ]
    data["skills"]["overnight-run"] = {"plane": "craft"}
    assert (
        misplaced(tmp_path, data)[0]
        == "overnight-run: plane 'craft' but experimental holds 'supervision' skills"
    )


NOTE_TEXT = "## Package map\n\n| `hooks` | `adapters` |\n\n## Next\n\n`other`\n"


def test_a_package_without_skills_must_be_in_the_package_map(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {
            "hooks/apm.yml": "",
            "other/apm.yml": "",
            "withskill/apm.yml": "",
            "withskill/skills/s/SKILL.md": "",
        },
    )
    assert undocumented(tmp_path, NOTE_TEXT) == [
        "other: a package without skills, missing from the package map"
    ]
    assert undocumented(tmp_path, NOTE_TEXT.replace("`hooks`", "`hooks` `other`")) == []


def test_no_exception_points_at_closed_4235():
    exceptions = layer_map(NOTE).get("exceptions") or {}
    stale = sorted(pair for pair, entry in exceptions.items() if entry.get("removed_by") == "#4235")
    assert not stale, f"exceptions still removed_by #4235: {stale}"


# The gatekeeper names no agent runner, its script lookup, its env vars, its chat-link allowance or an agent role
# (#4683): a gate that knew the runner crept back one fix at a time while nothing refused it. Its CHANGELOG.md keeps the
# releases that did, since rewriting them would lose history.
# folders tools write and git ignores; a tracked dot folder such as .claude-plugin/ is guarded
TOOL_CACHES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv"})
RUNNER_TERMS = re.compile(r"omnigent|agent_script|OMNIGENT_|AGENT_ROLE|SESSION_LINK", re.IGNORECASE)


def runner_terms(root: Path) -> list[str]:
    """Each `file:line` under `root`/gatekeeper/ (its CHANGELOG.md and TOOL_CACHES aside) naming a RUNNER_TERMS
    term, with the line."""
    package = root / "gatekeeper"
    out = []
    for file in sorted(package.rglob("*")):
        parts = file.relative_to(package).parts
        if not file.is_file() or parts == ("CHANGELOG.md",):
            continue
        if any(part in TOOL_CACHES for part in parts[:-1]):
            continue
        for number, line in enumerate(file.read_text(errors="ignore").splitlines(), 1):
            if RUNNER_TERMS.search(line):
                out.append(f"{file.relative_to(root)}:{number}: {line.strip()}")
    return out


def test_the_gatekeeper_names_no_agent_runner() -> None:
    assert runner_terms(REPOSITORY) == []


@pytest.mark.parametrize(
    "line",
    ["see Omnigent", "agent_script()", "OMNIGENT_SERVER", "agent_role", "denylist.SESSION_LINK"],
)
@pytest.mark.parametrize(
    "where",
    [
        "skills/gatekeeper/scripts/gatekeeper.py",
        "skills/gatekeeper/policy.md",
        "tests/x.py",
        "changelog.d/1.md",
        ".claude-plugin/plugin.json",
    ],
)
def test_a_runner_term_anywhere_in_the_gatekeeper_is_named_by_file_and_line(
    tmp_path: Path, where: str, line: str
) -> None:
    tree(
        tmp_path,
        {f"gatekeeper/{where}": f"fine\n{line}\n", "gatekeeper/CHANGELOG.md": "- omnigent: old\n"},
    )
    assert runner_terms(tmp_path) == [f"gatekeeper/{where}:2: {line}"]


def test_the_changelog_and_other_packages_may_name_the_runner(tmp_path: Path) -> None:
    tree(
        tmp_path,
        {
            "gatekeeper/CHANGELOG.md": "- Omnigent's host rows (#4040)\n",
            "gatekeeper/skills/gatekeeper/SKILL.md": "the agent runner\n",
            "omnigent/skills/omnigent-agents/SKILL.md": "Omnigent\n",
            "gatekeeper/tests/.pytest_cache/README.md": "omnigent\n",
        },
    )
    assert runner_terms(tmp_path) == []


# the repo's loop config, the loop's workflow (#4755): the gatekeeper (enforcement) and a guard never open it, so a
# team that installs them without the loop keeps every merge rule in .gatekeeper.yml alone. the hook that sends a heavy run to the cloud (`cloud_run_guard`) has its own
# setting, `.agents/cloud-run.yml`, and reads no loop config (#4758).
# the checkout's own layer over it too; a bare `loop.local.yml` is also the machine layer's name, whose `host:` map is a
# host's config the gatekeeper reads for `land.needs` (~/.agents/loop.local.yml), not the loop's workflow
LOOP_CONFIG_NAMES = frozenset({".agents/loop.yml", "loop.yml", ".agents/loop.local.yml"})
CLAUDE_CLOUD = "cloud-run/skills/cloud-run/scripts/claude_cloud.py"


def refusal_look() -> set[str]:
    """The one allowed read: `loop.yml` named inside `claude_cloud.py`'s `list_file`."""
    import ast

    tree = ast.parse((REPOSITORY / CLAUDE_CLOUD).read_text())
    [look] = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "list_file"]
    return {
        f"{CLAUDE_CLOUD}:{line}: 'loop.yml'" for line in range(look.lineno, look.end_lineno + 1)
    }


def loop_config_reads(path: Path) -> list[str]:
    """Each place `path`'s code names the repo's loop config (a string constant of LOOP_CONFIG_NAMES, as a path or a
    `git show <ref>:<path>` part) or imports omnigent-agents' loader of it, `loop_config`."""
    import ast

    found = []
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in LOOP_CONFIG_NAMES or node.value.endswith(
                (":.agents/loop.yml", ":.agents/loop.local.yml")
            ):
                found.append(f"{path.relative_to(REPOSITORY)}:{node.lineno}: {node.value!r}")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            named = [alias.name for alias in node.names] + [getattr(node, "module", None) or ""]
            if any(name.split(".")[0] == "loop_config" for name in named):
                found.append(f"{path.relative_to(REPOSITORY)}:{node.lineno}: imports loop_config")
    return found


def test_neither_the_gatekeeper_nor_a_guard_reads_the_loop_config() -> None:
    scripts = [
        *sorted((REPOSITORY / "gatekeeper/skills/gatekeeper/scripts").glob("*.py")),
        *sorted((REPOSITORY / "guards/skills/guards/scripts").glob("*.py")),
        *sorted((REPOSITORY / "guards-hooks/hooks").glob("*.py")),
        *sorted((REPOSITORY / "cloud-run-hooks/hooks").glob("*.py")),
        *sorted((REPOSITORY / "cloud-run/skills/cloud-run/scripts").glob("*.py")),
    ]
    assert len(scripts) > 5  # the folders are where this test looks
    reads = [read for path in scripts for read in loop_config_reads(path)]
    # #5010: without omnigent-agents' reader, cloud-run looks for the `harnesses:` key in the text of the files that
    # reader would read, only to refuse; it takes no setting from them
    assert sorted(set(reads) - refusal_look()) == []


def test_the_loop_config_scan_finds_a_read() -> None:
    """The scan above finds what it forbids: the loop's own reader names the file."""
    assert loop_config_reads(REPOSITORY / "loop/skills/engineering-loop/scripts/cloud_verifier.py")


def test_a_plain_word_name_counts_only_as_an_invoked_skill() -> None:
    plain = mention("verify", plain_word=True)
    assert not plain.search("the `verify` label and a `verify` profile")
    assert plain.search("run `/verify` by hand") and plain.search("run /verify by hand")
    assert plain.search("the verify skill") and plain.search("see the `verify` skill")
    assert not plain.search("https://example.com/verify")
    assert not plain.search("$(mktemp -d)/verify")
    assert plain.search("loop/skills/verify/SKILL.md")
