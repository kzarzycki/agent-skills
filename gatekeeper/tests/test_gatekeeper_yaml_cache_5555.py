"""Policy YAML parsing is cached with deep-copy isolation and uses CSafeLoader when libyaml is available (#5555)."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from approvals_harness import approvals

SAMPLE_POLICY = """\
min_pack: 0.37.0
risk:
  levels:
    - name: low
      spec: policy
      merge: gates
    - name: high
      label: risk:high
      spec: policy
      merge: go
checks:
  full: pytest
"""


@pytest.fixture(autouse=True)
def _clear_yaml_cache() -> Any:
    approvals._parse_policy_block.cache_clear()
    yield
    approvals._parse_policy_block.cache_clear()


def test_repeated_policy_reads_parse_yaml_once(monkeypatch: pytest.MonkeyPatch) -> None:
    compose_calls = 0
    load_calls = 0
    real_compose = yaml.compose
    real_load = yaml.load

    def spy_compose(*args: Any, **kwargs: Any) -> Any:
        nonlocal compose_calls
        compose_calls += 1
        return real_compose(*args, **kwargs)

    def spy_load(*args: Any, **kwargs: Any) -> Any:
        nonlocal load_calls
        load_calls += 1
        return real_load(*args, **kwargs)

    monkeypatch.setattr(yaml, "compose", spy_compose)
    monkeypatch.setattr(yaml, "load", spy_load)

    first_settings = approvals.settings(SAMPLE_POLICY)
    second_settings = approvals.settings(SAMPLE_POLICY)
    first_policy_block = approvals.policy_block(SAMPLE_POLICY)
    second_policy_block = approvals.policy_block(SAMPLE_POLICY)
    first_block = approvals.block(SAMPLE_POLICY)
    second_block = approvals.block(SAMPLE_POLICY)
    table = approvals.risk_table(SAMPLE_POLICY)
    lvls = approvals.levels(SAMPLE_POLICY)

    assert first_settings == second_settings
    assert first_policy_block == second_policy_block
    assert first_block == second_block
    assert table == lvls
    assert compose_calls == 1
    assert load_calls == 1

    info = approvals._parse_policy_block.cache_info()
    assert info.misses == 1
    assert info.hits == 7
    assert info.maxsize == 64


def test_mutating_returned_dict_does_not_corrupt_cache() -> None:
    first = approvals.block(SAMPLE_POLICY)
    assert first["min_pack"] == "0.37.0"
    first.pop("min_pack")
    first["risk"]["levels"].append({"name": "mutated"})
    first["checks"]["full"] = "mutated"

    # policy_block() also pops min_pack on its returned copy
    pb = approvals.policy_block(SAMPLE_POLICY)
    assert "min_pack" not in pb
    pb["checks"]["full"] = "mutated-again"

    fresh = approvals.block(SAMPLE_POLICY)
    assert fresh["min_pack"] == "0.37.0"
    assert fresh["checks"]["full"] == "pytest"
    assert [row["name"] for row in fresh["risk"]["levels"]] == ["low", "high"]


@pytest.mark.parametrize(
    ("text", "expected_msg"),
    [
        ("checks:\n  full: a\nchecks:\n  full: b\n", ".gatekeeper.yml's `checks` is set twice"),
        (
            "checks:\n  full: a\n  full: b\n",
            ".gatekeeper.yml's `checks.full` is set twice",
        ),
    ],
)
def test_duplicate_keys_raise_and_are_not_cached(
    text: str, expected_msg: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for use_libyaml in (True, False):
        if use_libyaml and not getattr(yaml, "__with_libyaml__", False):
            continue
        monkeypatch.setattr(yaml, "__with_libyaml__", use_libyaml)
        approvals._parse_policy_block.cache_clear()

        for _ in range(2):
            with pytest.raises(approvals.Refused, match=expected_msg):
                approvals.block(text)

        assert approvals._parse_policy_block.cache_info().currsize == 0


def test_malformed_yaml_raises_refused_and_is_not_cached() -> None:
    bad = "checks: [unclosed\n"
    for _ in range(2):
        with pytest.raises(approvals.Refused, match=r"\.gatekeeper\.yml is not YAML:"):
            approvals.block(bad)
    assert approvals._parse_policy_block.cache_info().currsize == 0


def test_yaml12_booleans_on_csafeloader_and_safeloader_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = "a: on\nb: off\nc: yes\nd: no\ne: true\nf: false\n"
    expected = {"a": "on", "b": "off", "c": "yes", "d": "no", "e": True, "f": False}

    # 1. CSafeLoader path when libyaml is available
    if getattr(yaml, "__with_libyaml__", False) and hasattr(yaml, "CSafeLoader"):
        loader = approvals.yaml12()
        assert issubclass(loader, yaml.CSafeLoader)
        assert approvals.block(doc) == expected
        # Shared class-level resolvers on CSafeLoader/SafeLoader must remain untouched
        assert yaml.load("a: on\nb: no\n", Loader=yaml.CSafeLoader) == {"a": True, "b": False}

    # 2. SafeLoader fallback path when libyaml is unavailable
    monkeypatch.setattr(yaml, "__with_libyaml__", False)
    approvals._parse_policy_block.cache_clear()
    fallback_loader = approvals.yaml12()
    assert issubclass(fallback_loader, yaml.SafeLoader)
    if hasattr(yaml, "CSafeLoader"):
        assert not issubclass(fallback_loader, yaml.CSafeLoader)
    assert approvals.block(doc) == expected
    assert yaml.load("a: on\nb: no\n", Loader=yaml.SafeLoader) == {"a": True, "b": False}


def test_policy_str_subclass_parses_with_csafeloader_and_shares_cache() -> None:
    policy_obj = approvals.Policy(SAMPLE_POLICY)
    from_policy = approvals.block(policy_obj)
    from_str = approvals.block(SAMPLE_POLICY)
    assert from_policy == from_str
    info = approvals._parse_policy_block.cache_info()
    assert info.misses == 1
    assert info.hits == 1
    assert yaml.load(policy_obj, Loader=approvals.yaml12()) == from_policy
