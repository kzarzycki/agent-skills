"""conftest.py: the scripts the tests run write no bytecode, a run stops at once naming each tool it lacks (#1022), and
the approvals stubs stay in the approvals modules (#1015)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow  # each test starts a nested pytest run, 4-5 s each (#1610)

REPOSITORY = Path(__file__).resolve().parents[1]
HERE = REPOSITORY / "engineering" / "tests"


def test_a_script_the_tests_run_writes_no_bytecode_beside_it(tmp_path: Path) -> None:
    """A skill's script that imports its sibling, as the tests run one, leaves no __pycache__ in the folder."""
    (tmp_path / "sibling.py").write_text("VALUE = 7\n")
    (tmp_path / "script.py").write_text("import sibling\nprint(sibling.VALUE)\n")
    run = subprocess.run(
        [sys.executable, str(tmp_path / "script.py")], capture_output=True, text=True, check=True
    )
    assert run.stdout == "7\n"
    assert not (tmp_path / "__pycache__").exists()


def test_a_run_started_without_the_variable_still_writes_no_bytecode() -> None:
    """The test above, in a run whose environment lacks PYTHONDONTWRITEBYTECODE, as a gate or a host starts one."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    test = f"{Path(__file__).relative_to(REPOSITORY)}::test_a_script_the_tests_run_writes_no_bytecode_beside_it"
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", test],
        cwd=REPOSITORY,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_approvals_stubs_stay_out_of_other_modules(request: pytest.FixtureRequest) -> None:
    assert "board_risks" not in request.fixturenames


def path_without(tmp_path: Path, *tools: str) -> str:
    """A PATH that holds every program the current one does but `tools`."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for folder in os.environ["PATH"].split(os.pathsep):
        if os.path.isdir(folder):
            for program in os.scandir(folder):
                if program.name not in tools and not os.path.lexists(bin_ / program.name):
                    (bin_ / program.name).symlink_to(program.path)
    return str(bin_)


def run_tests(path: str, *args: str) -> subprocess.CompletedProcess[str]:
    """A serial pytest run of `args` with `path` as PATH (`-n 0`: pyproject's addopts runs parallel, and xdist's `-q` summary drops the deselected count)."""
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "0", "-p", "no:cacheprovider", *args],
        cwd=REPOSITORY,
        env={**os.environ, "PATH": path},
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def stops(run: subprocess.CompletedProcess[str], tools: str) -> bool:
    """`run` stopped before its first test with the line naming `tools`."""
    return run.returncode == pytest.ExitCode.USAGE_ERROR and (
        f"missing tools the tests run: {tools}; put them on PATH" in run.stdout + run.stderr
    )


def test_a_run_without_apm_stops_before_its_first_test_naming_apm(tmp_path: Path) -> None:
    run = run_tests(str(tmp_path), "engineering/tests/test_consumer_e2e.py")
    assert stops(run, "apm"), run.stdout + run.stderr
    assert "passed" not in run.stdout and "failed" not in run.stdout


def test_a_run_on_xdist_without_apm_stops_the_same_way_and_no_worker_crashes(
    tmp_path: Path,
) -> None:
    """Each xdist worker collects for itself; one that exited held assigned tests, an INTERNALERROR."""
    run = run_tests(
        str(tmp_path),
        "-n",
        "2",
        "--dist",
        "loadfile",
        "engineering/tests/test_consumer_e2e.py",
        "cloud-run/tests/test_cloud_run_guard.py",
    )
    assert stops(run, "apm"), run.stdout + run.stderr
    assert "INTERNALERROR" not in run.stdout + run.stderr
    assert "passed" not in run.stdout and "failed" not in run.stdout


PACKAGE_TESTS = ("gatekeeper", "loop", "github", "chief-of-staff", "omnigent", "guards")


def at(test: str) -> str:
    """The path of a test given as `<file>::<name>`, whichever package's tests the file moved to."""
    home = {
        "test_omnigent_agent.py": "omnigent",
        "test_approvals.py": "gatekeeper",
        "test_approvals_land_batch.py": "gatekeeper",
        "test_board.py": "github",
    }
    return f"{home.get(test.split('::')[0], 'engineering')}/tests/{test}"


# A test that runs no tool, in a module whose other tests run one, beside one that runs it (V1).
TOOL_FREE = [
    (
        "apm",
        "e2e/test_static_discovery.py::test_run_agent_uses_isolated_config_without_stderr_assumptions",
    ),
    ("apm", "test_consumer_e2e.py::test_file_manifest_leaves_out_python_bytecode"),
    (
        "ssh-keygen",
        "test_approvals.py::test_the_label_rule_is_the_loops_fixed_set_plus_the_tracker_files_sections",
    ),
]
NEEDING = [
    ("apm", "e2e/test_static_discovery.py::test_installation_does_not_leak_global_catalog_content"),
    ("apm", "test_consumer_e2e.py::test_local_package_packs_and_installs_for_claude_and_codex"),
    # through the `signing` fixture
    (
        "ssh-keygen",
        "test_approvals_land_batch.py::test_land_with_the_line_refuses_a_checkout_that_signs_nothing",
    ),
    # through the `cloud_land` fixture
    ("ssh-keygen", "test_approvals.py::test_a_cloud_land_refuses_a_section_naming_no_key_variable"),
    # the test runs it itself
    (
        "ssh-keygen",
        "test_approvals.py::test_a_green_signed_batch_gives_each_pr_a_commit_of_its_own_change",
    ),
]


@pytest.mark.parametrize(("tool", "test"), TOOL_FREE)
def test_a_selected_test_that_runs_no_tool_runs_though_its_module_s_others_do(
    tmp_path: Path, tool: str, test: str
) -> None:
    run = run_tests(path_without(tmp_path, tool), at(test))
    assert run.returncode == 0 and "missing tools" not in run.stdout + run.stderr, (
        run.stdout + run.stderr
    )


@pytest.mark.parametrize(("tool", "test"), NEEDING)
def test_a_selected_test_that_runs_a_missing_tool_stops_the_run(
    tmp_path: Path, tool: str, test: str
) -> None:
    run = run_tests(path_without(tmp_path, tool), at(test), "--collect-only")
    assert stops(run, tool), run.stdout + run.stderr


def test_one_line_names_every_missing_tool_of_the_selected_tests(tmp_path: Path) -> None:
    run = run_tests(
        path_without(tmp_path, "apm", "ssh-keygen"),
        "engineering/tests/test_consumer_e2e.py",
        "gatekeeper/tests/test_approvals.py::test_a_green_signed_batch_gives_each_pr_a_commit_of_its_own_change",
        "github/tests/test_board.py",
        "--collect-only",
    )
    assert stops(run, "apm, ssh-keygen"), run.stdout + run.stderr


def test_deselecting_the_tests_that_need_a_tool_runs_the_rest(tmp_path: Path) -> None:
    """`-m "not needs_tool"` leaves out a test that needs a tool through a fixture, too."""
    run = run_tests(
        path_without(tmp_path, "ssh-keygen"),
        "gatekeeper/tests/test_approvals_land_batch.py::test_land_with_the_line_refuses_a_checkout_that_signs_nothing",
        "gatekeeper/tests/test_approvals.py::test_the_label_rule_is_the_loops_fixed_set_plus_the_tracker_files_sections",
        "-m",
        "not needs_tool",
    )
    assert run.returncode == 0 and "1 passed, 1 deselected" in run.stdout, run.stdout + run.stderr


def marked_tools(path: Path) -> dict[str, tuple[str, ...]]:
    """The tools each test function of `path` names in a `needs_tool` mark."""
    found: dict[str, tuple[str, ...]] = {}
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == (
                    "pytest.mark.needs_tool"
                ):
                    found[node.name] = tuple(ast.literal_eval(arg) for arg in decorator.args)
    return found


def test_each_test_that_runs_a_tool_itself_carries_its_mark() -> None:
    """The tests that fail without the tool, beyond those that take a fixture in conftest.py's FIXTURE_TOOLS."""
    marked = {
        f"{path.relative_to(root).as_posix()}::{name}": tools
        for root in (HERE, *(REPOSITORY / package / "tests" for package in PACKAGE_TESTS))
        for path in sorted(root.rglob("test_*.py"))
        for name, tools in marked_tools(path).items()
    }
    apm = ("apm",)
    uv = ("uv",)
    assert marked == {
        "e2e/test_static_discovery.py::test_antigravity_target_alone_receives_complete_inventory": apm,
        "e2e/test_static_discovery.py::test_apm_targets_receive_complete_canonical_inventory": apm,
        "e2e/test_static_discovery.py::test_complete_inventory_rejects_symmetric_target_mutation": apm,
        "e2e/test_static_discovery.py::test_deployed_relative_references_and_packaged_scripts_resolve": apm,
        "e2e/test_static_discovery.py::test_installation_does_not_leak_global_catalog_content": apm,
        "e2e/test_static_discovery.py::test_neutral_catalog_adapter_detects_artifact_mutation": apm,
        "e2e/test_static_discovery.py::test_wayfinder_is_byte_identical_across_canonical_and_targets": apm,
        "test_approvals.py::test_a_green_signed_batch_gives_each_pr_a_commit_of_its_own_change": (
            "ssh-keygen",
        ),
        "test_consumer_e2e.py::test_local_package_packs_and_installs_for_claude_and_codex": apm,
        "test_consumer_e2e.py::test_virtual_subdirectory_release_installs_and_replays_frozen": apm,
        "test_hook_move_upgrade.py::test_one_install_across_the_hook_move_leaves_bash_working": uv,
        "test_native_plugin_4922.py::test_the_leaf_packs_install_as_plain_skills_without_a_native_plugin": uv,
        "test_omnigent_host_read_5509.py::test_host_read_node_unit_suite": ("node",),
        "test_prototype_board.py::test_a_page_without_the_contract_is_refused": uv,
        "test_prototype_board.py::test_the_gate_names_a_harness_that_misleads": uv,
        "test_prototype_board.py::test_the_gate_names_each_fault": uv,
        "test_prototype_board.py::test_the_template_passes_its_gate": uv,
        "test_two_target_install.py::test_a_codex_only_project_gets_a_working_pre_push_guard": apm,
        "test_two_target_install.py::test_engineering_installs_into_a_two_target_project": uv,
        "test_two_target_install.py::test_engineering_installs_into_a_three_target_project": apm,
    }
