"""Property-based invariants for tools/affected_tests.py path matching and build-input classification (#4228)."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tools import affected_tests as at

# Build synthetic non-product paths dynamically so this test file contains no literal repo paths
# that tools/affected_tests.py's path-read scanner could match against unrelated repo changes.
_SYN_DOCS = [f"docs/syn-note-{tag}.md" for tag in ("a", "b")]
_SYN_CHANGELOG_D = [
    f"{pkg}/changelog.d/{num}.md" for pkg, num in (("gatekeeper", 9999), ("loop", 9998))
]
_SYN_CHANGELOG = f"{'engineering'}/{'CHANGELOG'}.md"
_NON_PRODUCT_PATHS = [*_SYN_DOCS, *_SYN_CHANGELOG_D, _SYN_CHANGELOG]
_NON_PRODUCT_MD = st.sampled_from(_NON_PRODUCT_PATHS)

_MINI_PRODUCT_FILES = st.sampled_from(
    [
        "tools/alpha.py",
        "tools/beta.py",
        "gatekeeper/skills/gatekeeper/scripts/helper.py",
        "tests/test_alpha.py",
        "gatekeeper/tests/test_helper.py",
    ]
)


@pytest.fixture(scope="module")
def mini_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Small synthetic repo so targets() exercises real glob/name/import logic in sub-millisecond time."""
    root = tmp_path_factory.mktemp("pbt_affected")
    files = {
        "tools/alpha.py": "def alpha(): return 1\n",
        "tools/beta.py": "from tools.alpha import alpha\ndef beta(): return alpha() + 1\n",
        "gatekeeper/skills/gatekeeper/scripts/helper.py": "def helper(): return True\n",
        "tests/test_alpha.py": "from tools.alpha import alpha\ndef test_a(): assert alpha() == 1\n",
        "tests/test_beta.py": "from tools.beta import beta\ndef test_b(): assert beta() == 2\n",
        "tests/test_syn_layers.py": "def test_layers(): assert True\n",
        "gatekeeper/tests/test_helper.py": "def test_helper(): assert 'helper'\n",
        **{p: "# Synthetic non-product doc\n" for p in _NON_PRODUCT_PATHS},
    }
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    return root


@given(build_input=st.sampled_from(at.BUILD_INPUTS))
def test_build_inputs_are_never_classified_as_non_product(build_input: str) -> None:
    assert not at.non_product(build_input)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    build_input=st.sampled_from(at.BUILD_INPUTS),
    extra_non_product=st.lists(_NON_PRODUCT_MD, min_size=0, max_size=3, unique=True),
)
def test_build_input_takes_precedence_over_non_product_in_full_mode(
    mini_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    build_input: str,
    extra_non_product: list[str],
) -> None:
    monkeypatch.chdir(mini_repo)
    files = [build_input, *extra_non_product]
    with (
        mock.patch.object(at, "queue_build_inputs", return_value="full"),
        mock.patch.object(at, "load_map", return_value=None),
    ):
        selected = at.targets(files, base=None)
    assert selected == list(at.ALL)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(docs=st.lists(_NON_PRODUCT_MD, min_size=1, max_size=4, unique=True))
def test_pure_unreferenced_non_product_paths_select_zero_tests(
    mini_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    docs: list[str],
) -> None:
    monkeypatch.chdir(mini_repo)
    with (
        mock.patch.object(at, "queue_build_inputs", return_value="full"),
        mock.patch.object(at, "load_map", return_value=None),
    ):
        selected = at.targets(docs, base=None)
    assert selected == []


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    subset_a=st.lists(_MINI_PRODUCT_FILES, min_size=1, max_size=3, unique=True),
    subset_b=st.lists(
        st.one_of(_MINI_PRODUCT_FILES, _NON_PRODUCT_MD), min_size=0, max_size=3, unique=True
    ),
)
def test_targets_selection_is_monotone_under_file_union(
    mini_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    subset_a: list[str],
    subset_b: list[str],
) -> None:
    monkeypatch.chdir(mini_repo)
    union = list(dict.fromkeys([*subset_a, *subset_b]))
    with (
        mock.patch.object(at, "queue_build_inputs", return_value="full"),
        mock.patch.object(at, "load_map", return_value=None),
    ):
        sel_a = set(at.targets(subset_a, base=None))
        sel_union = set(at.targets(union, base=None))
    assert sel_a <= sel_union


def test_affected_tests_selects_pbt_file_for_covered_modules() -> None:
    """Acceptance check: changing covered modules selects their co-located PBT file."""
    pbt_gk = "gatekeeper/tests/test_pbt_gatekeeper_invariants.py"
    pbt_at = "tests/test_pbt_affected_tests.py"
    assert Path(pbt_gk).is_file()
    assert Path(pbt_at).is_file()
    with mock.patch.object(at, "load_map", return_value=None):
        sel_pbt_plugin = at.targets(["tools/pbt_plugin.py"], base=None, build_inputs="floor")
        sel_loop_cfg = at.targets(
            ["agents/skills/orchestrating-agents/scripts/loop_config.py"],
            base=None,
            build_inputs="floor",
        )
        sel_gk_full = at.targets(
            ["gatekeeper/skills/gatekeeper/scripts/gatekeeper.py"],
            base=None,
            build_inputs="full",
        )
        sel_at_full = at.targets(["tools/affected_tests.py"], base=None, build_inputs="full")
    assert pbt_gk in sel_pbt_plugin
    # loop_config.py's PBT invariants moved beside its stage_skills tests with `practice.test` (#4681)
    assert "omnigent/tests/test_loop_config_stage_skills.py" in sel_loop_cfg
    assert sel_gk_full == list(at.ALL) and sel_at_full == list(at.ALL)


def test_affected_tests_ignores_unrelated_files_for_pbt() -> None:
    """Acceptance check: unrelated docs, changelogs, and sibling test files do not select PBT files."""
    pbt_gk = "gatekeeper/tests/test_pbt_gatekeeper_invariants.py"
    pbt_at = "tests/test_pbt_affected_tests.py"
    unrelated_changelog = _SYN_CHANGELOG
    unrelated_doc = f"docs/unreferenced-{'probe'}.md"
    unrelated_test = f"tests/test_skill_{'layers'}.py"
    with mock.patch.object(at, "load_map", return_value=None):
        sel_unrelated = at.targets(
            [unrelated_changelog, unrelated_doc, unrelated_test],
            base=None,
            build_inputs="floor",
        )
    assert pbt_gk not in sel_unrelated and pbt_at not in sel_unrelated
