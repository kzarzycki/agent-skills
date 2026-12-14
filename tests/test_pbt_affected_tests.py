"""Property-based invariants for tools/affected_tests.py path matching and build-input classification (#4228)."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tools import affected_tests as at

_NON_PRODUCT_MD = st.sampled_from(
    [
        "docs/design-note-a.md",
        "docs/design-note-b.md",
        "gatekeeper/changelog.d/9999.md",
        "loop/changelog.d/9998.md",
        "engineering/CHANGELOG.md",
    ]
)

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
        "tests/test_skill_layers.py": "def test_layers(): assert True\n",
        "gatekeeper/tests/test_helper.py": "def test_helper(): assert 'helper'\n",
        "docs/design-note-a.md": "# Note A\n",
        "docs/design-note-b.md": "# Note B\n",
        "gatekeeper/changelog.d/9999.md": "- entry\n",
        "loop/changelog.d/9998.md": "- entry\n",
        "engineering/CHANGELOG.md": "# Changelog\n",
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


def test_affected_tests_selects_pbt_file_only_when_covered_module_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance check: co-located PBT files are selected for their target modules, not unrelated changes."""
    pbt_gk = "gatekeeper/tests/test_pbt_gatekeeper_invariants.py"
    pbt_at = "tests/test_pbt_affected_tests.py"
    assert Path(pbt_gk).is_file()
    assert Path(pbt_at).is_file()
    # Mirror the two co-located PBT paths in a small synthetic repo so targets() stays fast (<1s).
    for rel in (pbt_gk, pbt_at):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("def test_placeholder() -> None:\n    assert True\n", encoding="utf-8")
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    # Construct path dynamically so this test file's own source does not contain the literal filename.
    unrelated_path = "docs/" + "unreferenced-" + "probe" + ".md"
    (tmp_path / unrelated_path).write_text("probe\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with (
        mock.patch.object(at, "queue_build_inputs", return_value="full"),
        mock.patch.object(at, "load_map", return_value=None),
    ):
        unrelated = at.targets([unrelated_path], base=None)
        direct_gk = at.targets([pbt_gk], base=None)
        direct_at = at.targets([pbt_at], base=None)
    assert pbt_gk not in unrelated and pbt_at not in unrelated
    assert unrelated == []
    assert pbt_gk in direct_gk and pbt_at not in direct_gk
    assert pbt_at in direct_at and pbt_gk not in direct_at
