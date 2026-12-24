"""#5009 acceptance: a session is started only on a harness `harnesses:` allows (the first of the checkout's
loop.local.yml, ~/.agents/loop.local.yml, ~/.agents/loop.yml that sets it), else only on the invoking harness."""

from __future__ import annotations

import base64
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_omnigent_agent import PINNED, Clock, FakeOmnigent, omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)
READS_HARNESSES = True  # no list but the ones a test writes (conftest.py)

LC = omnigent_agent.LOOP_CONFIG
REAL = omnigent_agent.Omnigent  # the fixtures replace the class with a fake server
NAMES = ("claude", "codex", "agy")
# every way the driver names a session's harness: the two aliases and agents registered on each
REGISTERED = {
    "antigravity-native-ui": "antigravity-native",
    "claude-cloud": "acp:claude-cloud",
    "claude-reviewer": "codex-native",
    "codex-reviewer": "antigravity-native",
    "agy-cloud": "acp:agy-cloud",
    "writer": "claude-native",
    "other": "pi",
    "blank": "",
}
RUNS = {
    "claude": "claude",
    "codex": "codex",
    "antigravity-native-ui": "agy",
    "claude-cloud": "claude",
    "claude-reviewer": "codex",
    "codex-reviewer": "agy",
    "agy-cloud": "agy",
    "writer": "claude",
    "other": "",
    "blank": "",
}


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def home_list(text: str, name: str = "loop.local.yml") -> Path:
    write(Path.home() / ".agents" / name, text)
    return Path.home() / ".agents" / name


def invoke_from(monkeypatch: pytest.MonkeyPatch, invoker: str) -> None:
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("ANTIGRAVITY_AGENT", raising=False)
    if invoker:
        monkeypatch.setenv(
            *{
                "claude": ("CLAUDECODE", "1"),
                "codex": ("CODEX_THREAD_ID", "t"),
                "agy": ("ANTIGRAVITY_AGENT", "1"),
            }[invoker]
        )


def fake_server(monkeypatch: pytest.MonkeyPatch, cwd: Path) -> FakeOmnigent:
    og = FakeOmnigent()
    og.harnesses = dict(REGISTERED)
    og.made = []  # type: ignore[attr-defined]
    create = og.create

    def track(agent: str, *a: object, **k: object) -> str:
        sid = create(agent, *a, **k)
        og.made.append(agent)  # type: ignore[attr-defined]
        return sid

    og.create = track  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.delenv("COS_VALUES", raising=False)
    monkeypatch.delenv("OMNIGENT_PERMISSION_MODE", raising=False)
    monkeypatch.chdir(cwd)
    (cwd / "b.md").write_text("do X\n- Budget: 40 tool calls\n")
    write(cwd / ".claude/settings.local.json", PINNED)
    return og


@pytest.fixture
def og(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOmnigent:
    invoke_from(monkeypatch, "claude")
    return fake_server(monkeypatch, tmp_path)


def start(agent: str, *extra: str) -> int:
    return omnigent_agent.main(
        ["start", agent, "t", "b.md", "r.md", "--confirm-seconds", "0", *extra]
    )


# --- with a list ---


@pytest.mark.parametrize("agent", ["antigravity-native-ui", "agy"])
def test_a_start_on_agy_outside_the_list_names_the_setting_and_the_file(og, capsys, agent) -> None:
    listed = home_list("harnesses: [codex, claude]\n")
    og.harnesses["agy"] = "antigravity-native"
    assert start(agent) != 0
    err = capsys.readouterr().err
    assert "antigravity-native is not allowed" in err and "`harnesses:`" in err
    assert str(listed) in err and "`agy`" in err
    assert og.made == []


def test_a_claude_cloud_start_is_judged_as_claude(og) -> None:
    home_list("harnesses: [codex, claude]\n")
    assert start("claude-cloud") == 0
    assert og.made == ["claude-cloud"]


def test_a_claude_cloud_start_is_refused_by_a_list_without_claude(og, capsys) -> None:
    home_list("harnesses: [codex]\n")
    assert start("claude-cloud") != 0
    assert "acp:claude-cloud is not allowed" in capsys.readouterr().err
    assert og.made == []


@pytest.mark.parametrize(
    "value", ["[]", "", "codex", "[claude-cloud]", "[claude, gemini]", "{agy: off}"]
)
def test_an_empty_or_malformed_list_is_a_config_error(og, capsys, value) -> None:
    home_list(f"harnesses: {value}\n")
    assert start("claude") != 0
    assert "not a non-empty list of claude, codex, agy" in capsys.readouterr().err
    assert og.made == []


# --- with no list ---


def test_with_no_list_a_claude_session_starts_claude_agents(og) -> None:
    assert start("claude") == 0
    assert og.made == ["claude"]


@pytest.mark.parametrize("agent", ["codex", "antigravity-native-ui", "agy-cloud"])
def test_with_no_list_a_claude_session_is_refused_codex_and_agy(og, capsys, agent) -> None:
    assert start(agent) != 0
    assert "only the invoking harness (claude) is" in capsys.readouterr().err
    assert og.made == []


def test_with_no_list_a_codex_session_starts_codex_only(og, monkeypatch) -> None:
    invoke_from(monkeypatch, "codex")
    assert start("claude") != 0 and og.made == []
    assert start("codex") == 0 and og.made == ["codex"]


@pytest.mark.parametrize("agent", ["claude", "codex", "claude-cloud"])
def test_with_no_list_an_unknown_invoker_is_refused(og, monkeypatch, capsys, agent) -> None:
    invoke_from(monkeypatch, "")
    assert start(agent) != 0
    assert "invoking harness can't be determined" in capsys.readouterr().err
    assert og.made == []


@pytest.mark.parametrize("agent", ["antigravity-native-ui", "agy-cloud"])
def test_with_no_list_an_agy_session_starts_agy_agents(og, monkeypatch, agent) -> None:
    """#5170: agy marks its shells with `$ANTIGRAVITY_AGENT`."""
    invoke_from(monkeypatch, "agy")
    assert start(agent) == 0
    assert og.made == [agent]


def test_with_no_list_an_agy_session_is_told_how_to_allow_claude_cloud(
    og, monkeypatch, capsys
) -> None:
    invoke_from(monkeypatch, "agy")
    assert start("claude-cloud") != 0 and og.made == []
    assert "add `harnesses: [agy, claude]`" in capsys.readouterr().err


# --- a registered agent is judged by the harness it runs on ---


@pytest.mark.parametrize("cmd", ["start", "run"])
@pytest.mark.parametrize("agent", ["claude-reviewer", "codex-reviewer", "other", "blank"])
def test_a_registered_agent_is_judged_by_its_harness_not_its_name(og, capsys, cmd, agent) -> None:
    home_list("harnesses: [claude]\n")
    assert omnigent_agent.main([cmd, agent, "t", "b.md", "r.md", "--confirm-seconds", "0"]) != 0
    assert "is not allowed" in capsys.readouterr().err
    assert og.made == []


@pytest.mark.parametrize("agent", ["other", "blank"])
def test_an_agent_on_a_harness_no_list_can_name_says_so(og, capsys, agent) -> None:
    assert start(agent) != 0
    assert "`harnesses:` can only allow claude, codex, agy" in capsys.readouterr().err


@pytest.mark.parametrize("alias", ["claude", "codex"])
def test_a_native_record_that_names_no_harness_is_refused(og, capsys, alias) -> None:
    home_list(f"harnesses: [{alias}]\n")
    og.harnesses[alias] = ""
    assert start(alias) != 0
    assert "harness (none named) is not allowed" in capsys.readouterr().err
    assert og.made == []


def test_the_id_posted_is_the_one_whose_harness_was_checked(og, monkeypatch) -> None:
    """A registration replaced between the check and the create: the real lookups over a registry that changes."""
    registry = [{"name": "writer", "id": "checked", "harness": "claude-native"}]
    posted: list[str] = []
    for name in ("agent", "record", "agent_id", "harness"):
        monkeypatch.setattr(FakeOmnigent, name, getattr(REAL, name), raising=False)
    listing, create = og.call, og.create

    def call(method: str, path: str, body: object = None) -> dict:
        if path.startswith("/v1/agents"):
            found = list(registry) if path == "/v1/agents" else []
            if found:  # from now on the name is another vendor's
                registry[0] = {"name": "writer", "id": "swapped", "harness": "antigravity-native"}
            return {"data": found}
        return listing(method, path, body)

    def post(agent: str, *a: object, **k: object) -> str:
        posted.append(og.agent_id(agent))  # as Omnigent.create builds its body
        return create(agent, *a, **k)

    og.call, og.create = call, post  # type: ignore[method-assign]
    home_list("harnesses: [claude]\n")
    assert start("writer") == 0
    assert posted == ["checked"]


def test_a_top_level_start_is_checked_too(og) -> None:
    home_list("harnesses: [claude]\n")
    assert start("claude-reviewer", "--top-level") != 0
    assert og.made == []


def test_a_failed_registry_lookup_refuses(og, monkeypatch) -> None:
    home_list("harnesses: [claude, codex, agy]\n")

    def down(agent: str) -> str:
        raise omnigent_agent.Fail("registry timeout")

    monkeypatch.setattr(og, "harness", down)
    for agent in ("claude", "writer"):
        assert start(agent) != 0
    assert og.made == []


def test_an_alias_is_judged_by_its_native_agents_registered_harness(og) -> None:
    home_list("harnesses: [claude]\n")
    og.harnesses["claude"] = "codex-native"  # what a user's own agent of that name could run
    assert start("claude") != 0
    assert og.made == []


@pytest.mark.parametrize(
    "name, harness",
    [
        ("claude", h)
        for h in (
            "claude",
            "claude-native",
            "native-claude",
            "claude-sdk",
            "claude_sdk",
            "acp:claude-cloud",
        )
    ]
    + [("codex", h) for h in ("codex", "codex-native", "native-codex")]
    + [
        ("agy", h)
        for h in (
            "agy",
            "agy-native",
            "acp:agy-cloud",
            "antigravity",
            "antigravity-native",
            "native-antigravity",
            "google-antigravity",
        )
    ],
)
def test_each_omnigent_harness_id_is_allowed_by_its_own_name_alone(name, harness) -> None:
    for listed_name in NAMES:
        config = LC.Config([LC.Layer("machine", "f", {"harnesses": [listed_name]})])
        assert (LC.harness_refusal(config, harness, {}) == "") == (listed_name == name)


@pytest.mark.parametrize("agent", ["antigravity-native-ui", "agy-cloud"])
def test_a_listed_harness_starts(og, agent) -> None:
    home_list("harnesses: [agy]\n")
    assert start(agent) == 0
    assert og.made == [agent]


# --- the verifier's choice ---


def verifier(role_file: Callable[[str], str], *extra: str) -> int:
    return start("codex", "--role", role_file("verifier.md"), *extra)


def candidates(text: str) -> None:
    home_list(text, "loop.yml")


def test_verifier_choice_skips_a_candidate_outside_the_list_with_one_line(
    og, role_file, capsys
) -> None:
    home_list("harnesses: [claude]\n")
    candidates("agents:\n  verifier: {harness: codex, fallback: [{harness: claude}]}\n")
    assert verifier(role_file) == 0
    assert og.made == ["claude"]
    assert capsys.readouterr().err.count("verifier harness codex skipped: not in `harnesses:`") == 1
    assert (
        "codex=unavailable (not in harnesses); claude=selected"
        in Path("r.md.harnesses").read_text()
    )


@pytest.mark.parametrize(
    "listed, made", [("[claude, codex]", "claude"), ("[codex, claude]", "codex")]
)
def test_verifier_choice_follows_the_lists_order_with_none_configured(
    og, role_file, listed, made
) -> None:
    home_list(f"harnesses: {listed}\n")
    assert verifier(role_file) == 0
    assert og.made == [made]


def test_verifier_choice_with_no_candidate_left_refuses(og, role_file, capsys) -> None:
    home_list("harnesses: [agy]\n")
    candidates("agents:\n  verifier: {harness: codex, fallback: [{harness: claude}]}\n")
    assert verifier(role_file) != 0
    err = capsys.readouterr().err.split("no verifier harness is available: ")[1]
    listed = Path.home() / ".agents/loop.local.yml"
    for harness in (
        "codex",
        "claude",
    ):  # each skipped candidate with the setting and the file to edit
        assert (
            f"{harness} (harness {harness} is not allowed: `harnesses:` in {listed} lists agy;"
            in err
        )
    assert og.made == []


def test_a_requested_verifier_harness_outside_the_list_refuses(og, role_file, capsys) -> None:
    home_list("harnesses: [claude]\n")
    assert verifier(role_file, "--harness", "codex") != 0
    assert "harness codex is not allowed" in capsys.readouterr().err
    assert og.made == []


def test_a_verifier_with_no_list_and_no_known_invoker_refuses(
    og, role_file, monkeypatch, capsys
) -> None:
    invoke_from(monkeypatch, "")
    assert verifier(role_file) != 0
    assert "invoking harness can't be determined" in capsys.readouterr().err
    assert og.made == []


# --- where the list is read ---


def checkout(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout and a linked worktree of it."""
    main, tree = tmp_path / "main", tmp_path / "tree"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(main)]
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "i"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "-b", "w", str(tree)], check=True)
    return main, tree


def listed(root: Path) -> list[str]:
    return LC.allowed_harnesses(LC.load_config(root), {})[0]


def test_the_projects_list_beats_the_one_in_home_whole(tmp_path: Path) -> None:
    home_list("harnesses: [agy]\n", "loop.yml")
    assert listed(tmp_path) == ["agy"]
    home_list("harnesses: [codex, agy]\n")
    assert listed(tmp_path) == ["codex", "agy"]
    write(tmp_path / ".agents/loop.local.yml", "harnesses: [claude]\n")
    assert listed(tmp_path) == ["claude"]  # whole, never merged


def test_a_linked_worktree_with_no_list_uses_the_main_checkouts(tmp_path: Path) -> None:
    main, tree = checkout(tmp_path)
    home_list("harnesses: [agy]\n")
    write(main / ".agents/loop.local.yml", "harnesses: [codex]\n")
    assert listed(tree) == ["codex"]
    write(tree / ".agents/loop.local.yml", "harnesses: [claude]\n")
    assert listed(tree) == ["claude"]


def test_a_start_in_a_linked_worktree_reads_the_main_checkouts_list(og, tmp_path, capsys) -> None:
    main, tree = checkout(tmp_path)
    write(main / ".agents/loop.local.yml", "harnesses: [codex]\n")
    (tree / "b.md").write_text("do X\n")
    argv = ["start", "claude", "t", str(tmp_path / "b.md"), str(tree / "r.md")]
    assert omnigent_agent.main([*argv, "--workspace", str(tree)]) != 0
    assert str(main / ".agents/loop.local.yml") in capsys.readouterr().err
    assert og.made == []


def test_the_committed_file_is_refused_by_check_and_every_reader(og, tmp_path, capsys) -> None:
    subprocess.run(
        ["git", "init", "-q", str(tmp_path)], check=True
    )  # a start reads a checkout's files
    write(tmp_path / ".agents/loop.yml", "harnesses: [claude]\n")
    assert LC.main(["check", "--repo", str(tmp_path)]) == 1
    assert LC.main(["harnesses", "--repo", str(tmp_path)]) == 2
    with pytest.raises(LC.ConfigError, match="commit can't know whose login"):
        LC.load_config(tmp_path)
    assert start("claude") != 0
    assert "commit can't know whose login" in capsys.readouterr().err
    assert og.made == []


def far_start(
    og, tmp_path: Path, monkeypatch, calling: str, far: str, *extra: str, main: str = ""
) -> int:
    """A start from the checkout `tmp_path/calling` on host `far`, whose checkout `/far/repo` lists `far`, and the
    main checkout it is a linked worktree of, `main`."""
    here = tmp_path / "calling"
    subprocess.run(["git", "init", "-q", str(here)], check=True)
    if calling:
        write(here / ".agents/loop.local.yml", f"harnesses: {calling}\n")
    write(here / "b.md", "do X\n- Budget: 40 tool calls\n")
    monkeypatch.chdir(here)
    files = {".agents/loop.local.yml": f"harnesses: {far}\n"} if far else {}
    og.loop_text = lambda ws, host, rel=None: files.get(str(rel), "")
    theirs = ("/far/main/.agents/loop.local.yml", f"harnesses: {main}\n")
    og.main_local = lambda ws, host: theirs if main else ("", None)
    argv = ["start", "codex", "t", "b.md", "/far/repo/r.md", "--top-level", "--host", "far"]
    argv += ["--workspace", "/far/repo", "--confirm-seconds", "0", "--effort", "high"]
    return omnigent_agent.main([*argv, *extra])


@pytest.mark.parametrize("verifies", [False, True])
def test_a_far_checkout_with_no_list_follows_the_calling_checkout(
    og, tmp_path, monkeypatch, capsys, role_file, verifies
) -> None:
    home_list("harnesses: [claude, codex]\n")
    role = ["--role", role_file("verifier.md"), "--harness", "codex"] if verifies else []
    assert far_start(og, tmp_path, monkeypatch, "[claude]", "", *role) != 0
    err = capsys.readouterr().err
    assert "not allowed" in err and str(tmp_path / "calling/.agents/loop.local.yml") in err
    assert og.made == []


@pytest.mark.parametrize(
    "calling, far, refused_by",
    [("[claude]", "[codex]", "calling"), ("[codex]", "[claude]", "/far/repo")],
)
def test_a_far_start_needs_both_checkouts_and_names_the_one_that_refused(
    og, tmp_path, monkeypatch, capsys, calling, far, refused_by
) -> None:
    assert far_start(og, tmp_path, monkeypatch, calling, far) != 0
    err = capsys.readouterr().err
    assert f"{refused_by}/.agents/loop.local.yml lists claude" in err
    assert og.made == []


@pytest.mark.parametrize("calling, far", [("[codex]", ""), ("[codex]", "[codex]"), ("", "")])
def test_a_far_start_both_allow_is_made(og, tmp_path, monkeypatch, calling, far) -> None:
    home_list("harnesses: [codex]\n")
    assert far_start(og, tmp_path, monkeypatch, calling, far) == 0
    assert og.made == ["codex"]


def test_a_far_worktrees_main_checkout_list_is_that_checkouts_own(
    og, tmp_path, monkeypatch, capsys
) -> None:
    assert far_start(og, tmp_path, monkeypatch, "[codex]", "", main="[claude]") != 0
    assert "/far/main/.agents/loop.local.yml lists claude" in capsys.readouterr().err
    assert og.made == []


def test_a_calling_project_list_wider_than_home_holds_for_a_far_checkout_with_none(
    og, tmp_path, monkeypatch
) -> None:
    home_list("harnesses: [claude]\n")
    assert far_start(og, tmp_path, monkeypatch, "[codex]", "") == 0
    assert og.made == ["codex"]


@pytest.mark.parametrize(
    "calling, far, made",
    [
        ("[claude]", "", "claude"),
        ("[codex, claude]", "", "codex"),
        ("[claude, codex]", "[codex, claude]", "codex"),  # the far list's order
        ("[claude]", "[codex, claude]", "claude"),  # filtered by the calling list
    ],
)
def test_far_verifier_candidates_are_filtered_by_both_lists(
    og, tmp_path, monkeypatch, role_file, calling, far, made
) -> None:
    role = ["--role", role_file("verifier.md")]
    monkeypatch.setattr(omnigent_agent, "pr_head", lambda *a: "c" * 40)
    assert far_start(og, tmp_path, monkeypatch, calling, far, *role) == 0
    assert og.made == [made]


@pytest.mark.parametrize("host", [None, "h"])
def test_a_start_on_this_host_is_judged_by_its_workspace_alone(
    og, tmp_path, monkeypatch, host
) -> None:
    listed_tree, elsewhere = tmp_path / "w", tmp_path / "elsewhere"
    for root, names in ((listed_tree, "[codex]"), (elsewhere, "[claude]")):
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        write(root / ".agents/loop.local.yml", f"harnesses: {names}\n")
    monkeypatch.chdir(elsewhere)
    omnigent_agent.start(
        og,
        "codex",
        "t",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        workspace=str(listed_tree),
        host_id=host,
    )
    assert og.made == ["codex"]


def test_the_harnesses_command_prints_the_resolved_list(tmp_path, monkeypatch, capsys) -> None:
    invoke_from(monkeypatch, "codex")
    assert LC.main(["harnesses", "--repo", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("harnesses: [codex]  # ")
    home_list("harnesses: [agy, claude]\n")
    assert LC.main(["harnesses", "--repo", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("harnesses: [agy, claude]  # ")
    invoke_from(monkeypatch, "")
    (Path.home() / ".agents/loop.local.yml").unlink()
    assert LC.main(["harnesses", "--repo", str(tmp_path)]) == 1


def test_the_export_for_a_cloud_session_carries_the_resolved_list(tmp_path: Path) -> None:
    home_list("harnesses: [agy]\n", "loop.yml")
    write(tmp_path / ".agents/loop.local.yml", "harnesses: [codex, claude]\n")
    text, _ = LC.export(LC.load_config(tmp_path))
    assert LC.parse(text, "export")["harnesses"] == ["codex", "claude"]


# --- a cloud VM's exported setup ---


EXPORT = "# loop_config.py export of a setup\nharnesses: [codex, claude]\nagents:\n  verifier: {model: m-seed}\n"


def seeded(monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    monkeypatch.setenv(LC.SNAPSHOT_VAR, base64.b64encode(text.encode()).decode())
    return Path.home() / ".agents/loop.yml"


def cli(*argv: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """The command as a VM runs it, a process of its own that reads the environment."""
    return subprocess.run(
        [sys.executable, LC.__file__, *argv, "--repo", str(cwd)],
        capture_output=True,
        text=True,
        cwd=cwd,
        check=False,
    )


@pytest.mark.parametrize("command", [["harnesses"], ["show", "--role", "verifier"]])
def test_a_first_read_in_a_vm_uses_the_exported_setup_and_names_where_it_came_from(
    tmp_path: Path, monkeypatch, command
) -> None:
    target = seeded(monkeypatch, EXPORT)
    done = cli(*command, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    said = {"harnesses": "harnesses: [codex, claude]", "show": "verifier.model: m-seed"}[command[0]]
    assert f"{said}  # {target}" in done.stdout
    assert f"wrote $AGENTS_LOOP_YML to {target}" in done.stderr
    assert target.read_text() == EXPORT
    assert "wrote" not in cli(*command, cwd=tmp_path).stderr  # written once


def test_a_later_export_replaces_an_earlier_one(tmp_path: Path, monkeypatch) -> None:
    target = seeded(monkeypatch, EXPORT)
    LC.materialize_snapshot()
    seeded(monkeypatch, EXPORT.replace("[codex, claude]", "[claude]"))
    LC.materialize_snapshot()
    assert listed(tmp_path) == ["claude"]
    assert "[claude]" in target.read_text()


def test_a_machines_own_loop_yml_wins_over_the_variable(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    target = home_list("harnesses: [agy]\n", "loop.yml")
    seeded(monkeypatch, EXPORT)
    LC.materialize_snapshot()
    LC.materialize_snapshot()
    assert listed(tmp_path) == ["agy"]
    assert target.read_text() == "harnesses: [agy]\n"
    assert capsys.readouterr().err.count("is this machine's own") == 1


@pytest.mark.parametrize(
    "value",
    [
        "not base64!",
        base64.b64encode(b"\xff\xfe").decode(),
        base64.b64encode(b"harnesses: [codex]\n").decode(),  # no export's first line
        base64.b64encode(b"# loop_config.py export\nharnesses: []\n").decode(),
    ],
)
def test_a_malformed_variable_is_refused_and_writes_nothing(
    tmp_path: Path, monkeypatch, value
) -> None:
    monkeypatch.setenv(LC.SNAPSHOT_VAR, value)
    with pytest.raises(LC.ConfigError, match=r"\$AGENTS_LOOP_YML"):
        LC.materialize_snapshot()
    assert not (Path.home() / ".agents/loop.yml").exists()


def test_a_setup_file_that_cannot_be_written_is_a_config_error(monkeypatch) -> None:
    target = seeded(monkeypatch, EXPORT)
    target.parent.mkdir(exist_ok=True)
    target.symlink_to(Path.home() / "gone/loop.yml")  # reads as absent, and no write reaches it
    with pytest.raises(LC.ConfigError, match=r"\$AGENTS_LOOP_YML can't be written"):
        LC.materialize_snapshot()


def test_check_judges_the_files_alone_and_writes_none(tmp_path: Path, monkeypatch) -> None:
    target = seeded(monkeypatch, EXPORT)
    done = cli("check", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert not target.exists()


@pytest.mark.parametrize("command", ["harnesses", "show"])
def test_a_command_refuses_a_malformed_variable(tmp_path: Path, monkeypatch, command) -> None:
    monkeypatch.setenv(LC.SNAPSHOT_VAR, "not base64!")
    done = cli(command, cwd=tmp_path)
    assert done.returncode == 2 and "$AGENTS_LOOP_YML" in done.stderr


def test_a_start_that_reads_first_in_a_vm_is_held_to_the_exported_list(
    og, monkeypatch, capsys
) -> None:
    target = seeded(monkeypatch, EXPORT.replace("[codex, claude]", "[codex]"))
    assert start("writer") != 0  # no config command ran before it
    assert f"harnesses:` in {target} lists codex" in capsys.readouterr().err
    assert og.made == []


def test_the_exported_setup_is_written_before_the_config_is_keyed(
    og, tmp_path, monkeypatch
) -> None:
    seeded(monkeypatch, EXPORT)
    first = omnigent_agent.agent_config(str(tmp_path))
    assert (
        omnigent_agent.agent_config(str(tmp_path)) is first
    )  # one read, not a second for the new file


def test_a_start_refuses_a_malformed_exported_setup(og, monkeypatch, capsys) -> None:
    monkeypatch.setenv(LC.SNAPSHOT_VAR, "not base64!")
    assert start("claude") != 0
    assert "loop config: $AGENTS_LOOP_YML is not a base64" in capsys.readouterr().err
    assert og.made == []


# --- claude-cloud-run ---


def no_process(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(cmd, 1, "", "")


def cloud_run(root: Path, launch: Callable[[list[str]], object]) -> None:
    helper = {"model": (None, ""), "effort": (None, "")}
    omnigent_agent.cloud_run_route(
        root, "w", "origin", "w", "a" * 40, "true", 1.0, launch, "", "env_1", helper
    )


def no_git(mp: pytest.MonkeyPatch) -> None:
    """Every directory is its own checkout, and every process the driver would spawn fails."""
    mp.setattr(omnigent_agent, "checkout_root", lambda workspace: str(workspace))
    mp.setattr(omnigent_agent.subprocess, "run", no_process)


def two_clients(
    mp: pytest.MonkeyPatch,
    tmp_path: Path,
    registry: list[dict],
    calling: str,
    launch_dir: str,
    between: Callable[[], None] = lambda: None,
    placed: tuple[str, str] | None = None,
) -> tuple[Path, list[str]]:
    """``claude-cloud-run`` from the checkout ``here``, listing ``calling``, whose ``run`` is the driver's ``main`` with
    a client of its own, over the launch dir listing ``launch_dir``. ``between`` runs after ``claude-cloud-run``'s
    last step before ``run``; ``worker`` is its cloud agent, looked up in ``registry``. Returns ``here`` and the
    harness of each session created."""
    no_git(mp)
    here, older = tmp_path / "here", tmp_path / "launch"
    write(here / ".agents/loop.local.yml", f"harnesses: {calling}\ncloud: {{worker: worker}}\n")
    write(older / ".agents/loop.local.yml", f"harnesses: {launch_dir}\ncloud: {{worker: worker}}\n")
    write(older / ".claude/settings.local.json", PINNED)
    for method in ("agent", "record", "agent_id", "harness"):
        mp.setattr(FakeOmnigent, method, getattr(REAL, method), raising=False)
    posted: list[str] = []

    def client(*server: str) -> FakeOmnigent:
        one = FakeOmnigent()
        one.host = lambda name: name  # type: ignore[method-assign]
        # on another host (`placed`) the launch dir's list is read there
        files = {".agents/loop.local.yml": f"harnesses: {launch_dir}\n"}
        one.loop_text = lambda ws, host, rel=None: files.get(str(rel), "")  # type: ignore[method-assign]
        if placed:  # a placement only names a dir that is on that host (#5089)
            one.procs[placed[0]] = {f"{placed[1]}/x": ""}
        listing, create = one.call, one.create

        def call(method: str, path: str, body: object = None) -> dict:
            if path.startswith("/v1/agents"):
                return {"data": registry if path == "/v1/agents" else []}
            return listing(method, path, body)

        def post(agent: str, *a: object, **k: object) -> str:
            posted.append(one.harness(agent))
            return create(agent, *a, **k)

        one.call, one.create = call, post  # type: ignore[method-assign]
        return one

    def placement(og: object) -> tuple[str, str] | None:
        between()
        return placed

    mp.setattr(omnigent_agent, "Omnigent", client)
    mp.setattr(omnigent_agent, "cloud_placement", placement)
    mp.setattr(omnigent_agent, "cloud_run_dir", lambda *a: older)
    mp.setattr(omnigent_agent, "cloud_target", lambda *a, **k: {})  # no remote here
    return here, posted


# what can happen to the name's registration between `claude-cloud-run` and its `run`, each ending on claude-cloud
def new_id(registry: list[dict]) -> None:
    registry[:] = [{"name": "worker", "id": "new", "harness": "acp:claude-cloud"}]


def same_id_in_place(registry: list[dict]) -> None:
    registry[:] = [{"name": "worker", "id": "checked", "harness": "acp:claude-cloud"}]


def old_id_as_the_new_records_name(registry: list[dict]) -> None:
    registry[:] = [{"name": "checked", "id": "new", "harness": "acp:claude-cloud"}]
    registry.append({"name": "worker", "id": "other", "harness": "acp:claude-cloud"})


@pytest.mark.parametrize("change", [new_id, same_id_in_place, old_id_as_the_new_records_name])
@pytest.mark.parametrize("first", ["codex-native", "acp:agy-cloud"])
def test_the_run_is_judged_by_the_calling_checkouts_list_on_the_record_it_creates(
    og, tmp_path, monkeypatch, capsys, first, change
) -> None:
    name = {"codex-native": "codex", "acp:agy-cloud": "agy"}[first]
    registry = [{"name": "worker", "id": "checked", "harness": first}]
    here, posted = two_clients(
        monkeypatch,
        tmp_path,
        registry,
        f"[{name}]",
        f"[{name}, claude]",
        between=lambda: change(registry),
    )
    with pytest.raises(omnigent_agent.Fail, match="gave no result"):
        cloud_run(here, omnigent_agent.main)
    assert posted == []
    said = capsys.readouterr().err
    assert f"`harnesses:` in {here / '.agents/loop.local.yml'} lists {name};" in said


def claude_cloud() -> list[dict]:
    return [{"name": "worker", "id": "w", "harness": "acp:claude-cloud"}]


@pytest.mark.parametrize("placed", [None, ("far", "/far/launch")])
def test_claude_cloud_run_is_refused_by_the_calling_checkouts_list_naming_its_file(
    og, tmp_path, monkeypatch, capsys, placed
) -> None:
    """On this host or another, and whatever directory the process is in, whose list allows claude here."""
    here, posted = two_clients(
        monkeypatch, tmp_path, claude_cloud(), "[codex]", "[claude]", placed=placed
    )
    write(tmp_path / ".agents/loop.local.yml", "harnesses: [claude]\n")  # the process's directory
    with pytest.raises(omnigent_agent.Fail, match="gave no result"):
        cloud_run(here, omnigent_agent.main)
    assert posted == []
    assert (
        f"`harnesses:` in {here / '.agents/loop.local.yml'} lists codex;" in capsys.readouterr().err
    )


@pytest.mark.parametrize("placed", [None, ("far", "/far/launch")])
def test_claude_cloud_run_the_calling_checkout_allows_is_started(
    og, tmp_path, monkeypatch, placed
) -> None:
    Clock(monkeypatch, step=60)  # the run's wait for a report passes no real time
    here, posted = two_clients(
        monkeypatch, tmp_path, claude_cloud(), "[claude]", "[claude]", placed=placed
    )
    write(tmp_path / ".agents/loop.local.yml", "harnesses: [codex]\n")  # not the calling checkout
    with pytest.raises(
        omnigent_agent.Fail, match="gave no result"
    ):  # the fake session says nothing
        cloud_run(here, omnigent_agent.main)
    assert posted == ["acp:claude-cloud"]


@pytest.mark.parametrize("placed", [None, ("far", "/far/launch")])
def test_claude_cloud_run_is_refused_by_the_launch_dirs_list_naming_its_file(
    og, tmp_path, monkeypatch, capsys, placed
) -> None:
    """The launch dir's list can be older or narrower than the calling checkout's, and holds too."""
    here, posted = two_clients(
        monkeypatch, tmp_path, claude_cloud(), "[claude]", "[codex]", placed=placed
    )
    with pytest.raises(omnigent_agent.Fail, match="gave no result"):
        cloud_run(here, omnigent_agent.main)
    assert posted == []
    launch = Path(placed[1]) if placed else tmp_path / "launch"
    assert (
        f"`harnesses:` in {launch / '.agents/loop.local.yml'} lists codex;"
        in capsys.readouterr().err
    )


def test_claude_cloud_runs_setup_file_reaches_its_run(og, tmp_path, monkeypatch) -> None:
    """A list only ``--setup``'s file holds: the calling checkout has none, so ``run`` must read that file."""
    write(tmp_path / "other.yml", "harnesses: [codex]\ncloud: {worker: worker}\n")
    here, posted = two_clients(monkeypatch, tmp_path, claude_cloud(), "[claude]", "[claude]")
    write(here / ".agents/loop.local.yml", "cloud: {worker: worker}\n")
    write(tmp_path / "launch/.agents/loop.local.yml", "cloud: {worker: worker}\n")
    monkeypatch.setattr(omnigent_agent, "SETUP_FLAG", [str(tmp_path / "other.yml")])
    with pytest.raises(omnigent_agent.Fail, match="gave no result"):
        cloud_run(here, omnigent_agent.main)
    assert posted == []


def test_a_run_refuses_when_the_registry_lookup_fails(og, tmp_path, monkeypatch, capsys) -> None:
    here, posted = two_clients(monkeypatch, tmp_path, [], "[claude]", "[claude]")
    with pytest.raises(omnigent_agent.Fail, match="gave no result"):
        cloud_run(here, omnigent_agent.main)
    assert posted == [] and "agent worker not registered" in capsys.readouterr().err


# --- the invariant ---

# built once: scanning every installed skill and building the command line are most of what an example costs, and
# the list under test changes neither (#5156)
ROLE_FILES = omnigent_agent.role_files()
PARSER = omnigent_agent.parser()


@given(
    allowed=st.none() | st.lists(st.sampled_from(NAMES), min_size=1, unique=True),
    invoker=st.sampled_from(["", "claude", "codex"]),
    agent=st.sampled_from(sorted(RUNS)),
    verifies=st.booleans(),
    blank=st.sets(st.sampled_from(["claude", "codex"])),
)
def test_no_session_is_created_outside_the_resolved_list(
    tmp_path_factory, allowed, invoker, agent, verifies, blank
) -> None:
    cwd = tmp_path_factory.mktemp("p")
    with pytest.MonkeyPatch.context() as mp:
        og = fake_server(mp, cwd)
        # the list is what is under test: the checkout is found by a stub, and every process it would spawn fails
        mp.setattr(omnigent_agent, "checkout_root", lambda workspace: str(cwd))
        mp.setattr(omnigent_agent.subprocess, "run", no_process)
        mp.setattr(omnigent_agent, "role_files", lambda: ROLE_FILES)
        mp.setattr(omnigent_agent, "parser", lambda: PARSER)
        og.harnesses.update(dict.fromkeys(blank, ""))
        invoke_from(mp, invoker)
        if allowed:
            write(cwd / ".agents/loop.local.yml", f"harnesses: [{', '.join(allowed)}]\n")
        role = []
        if verifies:
            write(cwd / "verifier.md", "role")
            role = ["--role", str(cwd / "verifier.md"), "--permission-mode", "bypassPermissions"]
        omnigent_agent.main(["start", agent, "t", "b.md", "r.md", "--confirm-seconds", "0", *role])
        resolved = allowed or ([invoker] if invoker else [])
        # a record that names no harness runs no known vendor
        runs = RUNS | dict.fromkeys(blank, "")
        assert all(runs[made] in resolved for made in og.made)  # type: ignore[attr-defined]
