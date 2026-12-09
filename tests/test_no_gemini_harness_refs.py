"""#4038: no product script or skill doc names the deleted verifier routes or the `gemini` harness alias, while
`gemini` stays where it names the model family (`gemini-*` detection for `same_family`) or agy's quota bucket
(`gemini` vs `partner`). Changelogs and tests are history and checks, not product: they are not scanned."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (
    "gatekeeper",
    "loop",
    "omnigent",
    "chief-of-staff",
    "github",
    "engineering",
    "utilities",
)
FORBIDDEN = {
    "VERIFIER_ROUTES": re.compile(r"\bVERIFIER_ROUTES?\b"),
    "verifier_routes": re.compile(r"\bverifier_routes(?:_off)?\b"),
    "--verifier-route": re.compile(r"--verifier-route\b"),
    "OMNIGENT_VERIFIER_ROUTE": re.compile(r"\bOMNIGENT_VERIFIER_ROUTE\b"),
    "--harness gemini": re.compile(r"--harness[ =]+[\"']?gemini\b"),
    "a gemini harness choice": re.compile(r"choices=\[[^\]]*[\"']gemini[\"']"),
    "the old helpers": re.compile(
        r"\b(?:gemini_route|ensure_gemini|can_run_gemini|cloud_gemini_pass|cloud_gemini_route)\b"
    ),
    "the alias mapper": re.compile(r"\broute_for_(?:family|session)\b"),
}


def product_files() -> list[Path]:
    """Every skill script and skill doc the packages ship: `<package>/skills/**` (.py, .md, .sh), and the repo's
    tools; a package's tests and changelogs are not product."""
    found: list[Path] = []
    for package in PACKAGES:
        for path in sorted((ROOT / package / "skills").rglob("*")):
            if path.suffix in (".py", ".md", ".sh") and path.is_file():
                found.append(path)
    found += sorted((ROOT / "tools").glob("*.py"))
    return found


def test_the_scan_reaches_the_three_scripts_and_their_docs() -> None:
    names = {p.relative_to(ROOT).as_posix() for p in product_files()}
    for must in (
        "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py",
        "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py",
        "loop/skills/engineering-loop/scripts/cloud_verifier.py",
        "gatekeeper/skills/gatekeeper/policy.md",
        "loop/skills/engineering-loop/SKILL.md",
        "loop/skills/engineering-loop/lead.md",
        "loop/skills/engineering-loop/references/placement.md",
        "omnigent/skills/omnigent-agents/SKILL.md",
        "tools/test_env.py",
    ):
        assert must in names, must


@pytest.mark.parametrize("what", sorted(FORBIDDEN))
def test_no_product_script_or_skill_doc_names_a_verifier_route_or_the_gemini_harness(
    what: str,
) -> None:
    hits = [
        f"{path.relative_to(ROOT)}:{n}: {line.strip()[:120]}"
        for path in product_files()
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1)
        if FORBIDDEN[what].search(line)
    ]
    assert hits == [], f"{what} is still named:\n" + "\n".join(hits)


def test_the_guard_catches_each_form() -> None:
    for sample in (
        "VERIFIER_ROUTES = ('codex',)",
        "verifier_routes = codex",
        "start --verifier-route claude",
        'os.environ.get("OMNIGENT_VERIFIER_ROUTE")',
        "cloud_verifier.py verify --harness gemini",
        'choices=["codex", "claude", "gemini"]',
        "def ensure_gemini():",
        "route_for_family(x)",
    ):
        assert any(rx.search(sample) for rx in FORBIDDEN.values()), sample
    for allowed in (
        'if model.startswith("gemini-"):',
        'AGY_GROUPS = ("gemini", "partner")',
        "--harness agy",
    ):
        assert not any(rx.search(allowed) for rx in FORBIDDEN.values()), allowed


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_gemini_stays_the_model_family_and_agys_quota_bucket() -> None:
    gatekeeper = load("gk_4038", ROOT / "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py")
    assert gatekeeper.kin("agy/gemini-4-neon-high/high") == "gemini"
    assert gatekeeper.kin("gemini-4-neon-high") == "gemini"
    assert gatekeeper.kin("agy/claude-opus-5-5/high") == "claude"
    agent = load("og_4038", ROOT / "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py")
    assert agent.AGY_GROUPS == ("gemini", "partner")
    assert (
        agent.agy_quota_group("Individual quota reached for gemini-4-hydrogen-medium.") == "gemini"
    )
    assert agent.agy_quota_group("Individual quota reached for claude-sonnet-4-6.") == "partner"
    assert agent.agy_model_group("gemini-4-hydrogen-medium") == "gemini"
    assert agent.harness_family("agy", "gemini-4-hydrogen-medium") == "gemini"
    assert agent.harness_family("agy", "claude-sonnet-5-5") == "claude"
    assert agent.harness_for("gemini") == ""  # a model family names no harness
    assert agent.harness_for("antigravity-native-ui") == "agy"
