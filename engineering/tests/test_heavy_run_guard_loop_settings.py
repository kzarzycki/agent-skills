"""The heavy-run hook reads loop.md's legacy `Cloud worker: none` line itself and asks the gatekeeper's loader for
`cloud_worker` of a `## Loop settings` block (#2830): it is never looser than the loader, and fails closed where the
loader can't be loaded."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


guard = load("heavy_run_guard_2830", ROOT / "engineering-hooks" / "hooks" / "heavy_run_guard.py")
gatekeeper = load(
    "gatekeeper_2830", ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
)
BLOCK = "# Loop\n\n## Loop settings\n\n```yaml\n{body}```\n\n## Other\n\ncloud_worker: none\n"


HEADING = "# Loop\n\n## Loop settings\n\n```yaml\n{body}```\n"
CASES = [
    # (text, whether the hook keeps the run on the host)
    ("# Loop\n\nCloud worker: none, heavy runs stay on hosts\n", True),
    ("# Loop\n\nCloud worker: claude-cloud, gate test\n", False),
    ("# Loop\n\nProse only.\n", False),
    (BLOCK.format(body="cloud_worker: none\n"), True),
    (BLOCK.format(body="cloud_worker: none  # kept on hosts\n"), True),
    (BLOCK.format(body='cloud_worker: "none"\ngate: full\n'), True),
    (BLOCK.format(body="gate_cost:\n  cores: 4\n  gb: 8\ncloud_worker: none\n"), True),
    (BLOCK.format(body="cloud_worker:\n  agent: claude-cloud\n  gate: test\n"), False),
    (BLOCK.format(body="gate: full\n"), False),
    # flow, a nested value on the next line, a tag: the loader reads them as none, so the hook asks it
    (BLOCK.format(body="{cloud_worker: none}\n"), True),
    (BLOCK.format(body='{"cloud_worker": "none", gate: full}\n'), True),
    (BLOCK.format(body='"cloud_worker": none\n'), True),
    (BLOCK.format(body="cloud_worker:\n  none\n"), True),
    # prose after the closing fence is no setting (the loader reads the block only)
    ("# Loop\n\n## Loop settings\n\n```yaml\ngate: full\n```\n\ncloud_worker: none\n", False),
    # a legacy line beside a block that sets the key: the loader refuses the duplicate
    (
        "# Loop\n\nCloud worker: none\n\n"
        + BLOCK.format(body="cloud_worker:\n  agent: claude-cloud\n"),
        False,
    ),
    (
        "# Loop\n\nCloud worker: none\n\n" + BLOCK.format(body="cloud_worker: none\n"),
        False,
    ),
    # a yaml block under another heading is no setting; a second one under the same heading is refused by the loader
    (BLOCK.format(body="cloud_worker: none\n") + "\n```yaml\nafected_tests: x\n```\n", True),
    (HEADING.format(body="cloud_worker: none\n") + "\n```yaml\nafected_tests: x\n```\n", False),
    (BLOCK.format(body="cloud_worker: None\n"), False),
    # the string that holds the words is no key: the loader reads no cloud_worker
    (BLOCK.format(body='{test_report: "notes cloud_worker: none, continue"}\n'), False),
    (BLOCK.format(body='test_report: "notes cloud_worker: none, continue"\n'), False),
    (BLOCK.format(body="test_report: notes cloud_worker: none, continue\n"), False),
    # the key beside a misspelt one: the loader refuses the block
    (BLOCK.format(body="cloud_worker: none\nafected_tests: x\n"), False),
    (BLOCK.format(body="cloud_worker: none\nextra: x\n"), False),
    # the heading twice: a second block hides behind the first
    (
        HEADING.format(body="cloud_worker: none\n")
        + "\n## Loop settings\n\n```yaml\nafected_tests: x\n```\n",
        False,
    ),
    (HEADING.format(body="cloud_worker: none\n") + "\n## Loop settings\n\nProse.\n", False),
    # prose subheadings that merely start with the words are no section: the legacy line reads, as on main
    (
        "# Loop\n\nCloud worker: none\n\n### Loop settings notes\n\nx\n\n### Loop settings examples\n\ny\n",
        True,
    ),
    (
        "# Loop\n\nCloud worker: claude-cloud\n\n### Loop settings notes\n\n### Loop settings examples\n",
        False,
    ),
    # anchors, tags, duplicates, a block scalar, a quote left open
    (BLOCK.format(body="cloud_worker: none\ncloud_worker: none\n"), False),
    (BLOCK.format(body="x: &a 1\ncloud_worker: none\n"), False),
    (BLOCK.format(body="gate: |\n  full\ncloud_worker: none\n"), False),
    (BLOCK.format(body='test_report: "open\ncloud_worker: none"\n'), False),
    (BLOCK.format(body="cloud_worker: none\n---\nafected_tests: x\n"), False),
    (BLOCK.format(body="cloud_worker: !!str none\n"), True),
    # a migrated block with a nested budget beside `cloud_worker: none` (the loader reads none)
    (
        BLOCK.format(
            body="acceptance:\n  budget:\n    spec: 10\n    nightly: 90\ncloud_worker: none\n"
        ),
        True,
    ),
    (
        BLOCK.format(
            body="acceptance:\n  tests: pytest\n  budget: {spec: 10, nightly: 90}\ncloud_worker: none\n"
        ),
        True,
    ),
    # a block the loader refuses beside `cloud_worker: none`: the run stays cloud-routed
    (BLOCK.format(body="gate: bogus\ncloud_worker: none\n"), False),
    (BLOCK.format(body="gate_cost: {cores: 0, gb: 8}\ncloud_worker: none\n"), False),
    (BLOCK.format(body="acceptance:\n  bogus: 1\ncloud_worker: none\n"), False),
    (BLOCK.format(body="test_report: 42\ncloud_worker: none\n"), False),
    (
        BLOCK.format(
            body="acceptance:\n  budget:\n    spec: 10\n    nightlyy: 90\ncloud_worker: none\n"
        ),
        False,
    ),
    (
        BLOCK.format(body="acceptance:\n  budgat: {spec: 10, nightly: 90}\ncloud_worker: none\n"),
        False,
    ),
    # a key set in the block and as its legacy line
    (BLOCK.format(body="gate_base: main\ncloud_worker: none\n") + "\nGate base: dev\n", False),
    # an example of the heading inside a fence is no second heading
    (
        BLOCK.format(body="cloud_worker: none\n")
        + "\n## Examples\n\n```markdown\n## Loop settings\n```\n",
        True,
    ),
]


@pytest.mark.parametrize(("text", "hook"), CASES)
def test_the_hook_and_the_loader_agree_on_whether_workers_stay_on_hosts(
    tmp_path: Path, text: str, hook: bool
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "docs" / "agents").mkdir(parents=True)
    (tmp_path / "docs" / "agents" / "loop.md").write_text(text)
    gatekeeper.loop_block.cache_clear()
    try:
        loader_none = gatekeeper.loop_setting(text, "cloud_worker") == "none"
    except gatekeeper.Refused:
        loader_none = False  # a block the loader refuses never lets a heavy run stay on the host
    on_hosts = guard.loop_repo(tmp_path) is None
    assert on_hosts == hook
    assert not on_hosts or loader_none  # the hook is never looser than the loader
    # the hook's whole answer is the legacy line without a block, the loader's with one
    assert on_hosts == (
        loader_none if guard.LOOP_HEADING.search(text) else bool(guard.NO_CLOUD.search(text))
    )


MIGRATED = BLOCK.format(
    body="acceptance:\n  budget:\n    spec: 10\n    nightly: 90\ncloud_worker: none\n"
)


def test_a_migrated_block_with_a_nested_budget_reads_none_in_the_hook_and_the_loader() -> None:
    gatekeeper.loop_block.cache_clear()
    assert gatekeeper.loop_setting(MIGRATED, "cloud_worker") == "none"
    assert guard.on_hosts(MIGRATED) is True


def test_the_hook_fails_closed_where_the_loader_cannot_be_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / "gatekeeper.py"
    broken.write_text("import no_such_module_2830\n")
    exits = tmp_path / "exits.py"
    exits.write_text("raise SystemExit('needs PyYAML')\n")
    refuses = tmp_path / "refuses.py"
    refuses.write_text("def loop_setting(text, key):\n    raise RuntimeError('refused')\n")
    legacy = "# Loop\n\nCloud worker: none\n"
    for candidates in ([], [tmp_path / "missing.py"], [broken], [exits], [refuses]):
        monkeypatch.setattr(guard, "gatekeeper_candidates", lambda root, found=candidates: found)
        assert guard.on_hosts(MIGRATED) is False, candidates  # cloud-routed: a host run is refused
        assert guard.on_hosts(legacy) is True, (
            candidates
        )  # no block: the legacy line, no loader needed


def test_the_hook_process_finds_the_loader_beside_it_in_a_restricted_environment(
    tmp_path: Path,
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "docs" / "agents").mkdir(parents=True)
    (tmp_path / "docs" / "agents" / "loop.md").write_text(MIGRATED)
    call = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "pytest -q"}}
    env = {"PATH": "/usr/bin:/bin", "RUNNER_SERVER_URL": "http://127.0.0.1:1"}
    run = subprocess.run(
        [sys.executable, str(ROOT / "engineering-hooks" / "hooks" / "heavy_run_guard.py")],
        input=json.dumps(call),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert run.returncode == 0 and run.stderr == ""  # kept on hosts: not refused, no notice
    (tmp_path / "docs" / "agents" / "loop.md").write_text(
        MIGRATED.replace("cloud_worker: none", "gate: bogus")
    )
    run = subprocess.run(
        [sys.executable, str(ROOT / "engineering-hooks" / "hooks" / "heavy_run_guard.py")],
        input=json.dumps(call),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert run.returncode == 2
