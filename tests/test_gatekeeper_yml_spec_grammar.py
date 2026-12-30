"""#5711: the pre-commit check (`loop_config.py check`) reads the one `spec` grammar as the gatekeeper does."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name: str, path: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / "gatekeeper/skills/gatekeeper/scripts"))
gk = load("spec_grammar_gatekeeper", "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py")
loop_config = load(
    "spec_grammar_loop_config", "omnigent/skills/omnigent-agents/scripts/loop_config.py"
)

LISTED = ["bug", {"paths": ["docs/**"]}]


@pytest.mark.parametrize(
    ("written", "read"),
    [("auto", True), ("approval", False), (LISTED, LISTED)],
    ids=["auto", "approval", "list"],
)
def test_both_read_each_way_of_writing_a_spec_value_alike(written: Any, read: Any) -> None:
    for spec in (written, {"default": written}, {"auto": read}):
        data = {"spec": spec, "branches": {"dev": {"spec": spec}}}
        checked = loop_config.validate_gatekeeper(data, "p")
        assert checked["spec"]["auto"] == checked["branches"]["dev"]["spec"]["auto"] == read
    levels = [{"name": "low"}, {"name": "high", "spec": written}]
    loop_config.validate_gatekeeper({"risk": {"levels": levels}}, "p")


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"spec": {"auto": True, "default": "auto"}}, "both .?spec.auto.? and .?spec.default"),
        ({"spec": "policy"}, "spec.* must be"),
        ({"spec": {"default": True}}, "spec.default.* must be"),
        ({"spec": {"default": None}}, "spec.default.* must be"),
        ({"spec": ["bugs"]}, "spec.auto"),
        ({"branches": {"dev": {"spec": "never"}}}, "branches.dev.*spec.* must be"),
        ({"branches": {"dev": {"spec": {"auto": [], "default": []}}}}, "branches.dev.*both"),
        ({"risk": {"levels": [{"name": "low"}, {"name": "high", "spec": True}]}}, "spec"),
        ({"risk": {"levels": [{"name": "low"}, {"name": "high", "spec": ["bugs"]}]}}, "spec"),
    ],
)
def test_both_refuse_a_conflicting_or_unknown_spec(data: dict[str, Any], said: str) -> None:
    with pytest.raises(loop_config.ConfigError, match=said):
        loop_config.validate_gatekeeper(data, "p")
    with pytest.raises(gk.Refused, match=said):
        gk.settings(gk.Policy(gk.yaml.safe_dump(data)))
