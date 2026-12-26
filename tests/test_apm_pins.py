"""#4919, #5350: this repo runs its own packs, so its `apm.yml` pins must keep up with its releases.

How far the real pins trail is no assertion here: a release batch and any PR touching a package's `apm.yml` run this
file, and none of them can fix the lag. `.github/workflows/self-bump.yml` opens the bump after each release and goes
red past `MAX_LAG` (tools/apm_pins.py); these tests hold that logic and its wiring, on fixture repositories."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tools import apm_pins

REPOSITORY = Path(__file__).resolve().parents[1]
WORKFLOWS = REPOSITORY / ".github/workflows"


def repository(tmp_path: Path, pinned: str, current: str) -> Path:
    (tmp_path / "apm.yml").write_text(
        "name: consumer\ndependencies:\n  apm:\n"
        f"  - git: kzarzycki/agent-skills/loop\n    ref: loop-v{pinned}-dev\n"
        f"  - git: kzarzycki/agent-skills/guards\n    ref: guards-v{pinned}-dev\n    skills: [guards]\n"
        "  - git: someone/else\n    ref: v1.0.0\n"
    )
    for package in ("loop", "guards"):
        (tmp_path / package).mkdir()
        (tmp_path / package / "apm.yml").write_text(f"version: {current}\n")
    return tmp_path


def tags(*versions: str, packages: tuple[str, ...] = ("loop", "guards")) -> list[str]:
    return [f"{package}-v{value}-dev" for package in packages for value in versions]


def test_apm_pins_name_packages_that_exist() -> None:
    """A retired package (engineering-hooks) has no folder on main, so a pin of it fails here."""
    pinned = apm_pins.pins()
    assert pinned
    for package, ref, _ in pinned:
        assert (REPOSITORY / package / "apm.yml").is_file(), f"{ref}: no {package}/ package on main"


@pytest.mark.parametrize(
    ("pinned", "current", "lagging"),
    [
        ("0.37.154", "0.37.184", False),  # MAX_LAG behind
        ("0.37.154", "0.37.185", True),
        ("0.37.154", "0.38.0", True),  # another minor line
    ],
)
def test_check_fails_only_past_the_limit(tmp_path, monkeypatch, pinned, current, lagging) -> None:
    root = repository(tmp_path, pinned, current)
    assert bool(apm_pins.too_far_behind(root)) is lagging
    monkeypatch.setattr(apm_pins, "too_far_behind", lambda: ["a pin"] if lagging else [])
    assert apm_pins.main(["check"]) == int(lagging)


@pytest.mark.parametrize(
    ("newest", "branches", "expected"),
    [
        ("0.37.163", [], ""),  # 9 behind: not yet
        ("0.37.164", [], "0.37.164"),
        ("0.38.0", [], "0.38.0"),
        ("0.37.180", ["claude/ready-pack-bump-engineering-v0.37.171-dev"], ""),  # open, 9 behind
        (
            "0.37.180",
            ["claude/ready-pack-bump-engineering-v0.37.170-dev"],
            "0.37.180",
        ),  # fallen back
    ],
)
def test_plan_opens_one_bump_and_replaces_a_stale_one(newest, branches, expected) -> None:
    pinned = [("loop", "loop-v0.37.154-dev", (0, 37, 154))]
    assert apm_pins.plan(pinned, tags(newest), branches)[0] == expected


def test_plan_takes_only_a_release_every_pinned_package_has_tagged() -> None:
    pinned = [("loop", "", (0, 37, 154)), ("guards", "", (0, 37, 175))]
    partial = [*tags("0.37.180"), "loop-v0.37.181-dev", "loop-v0.37.182"]
    assert apm_pins.plan(pinned, partial, [])[0] == "0.37.180"  # the oldest pin decides
    assert apm_pins.plan(pinned, tags("0.37.180", packages=("loop",)), [])[0] == ""


def test_bump_rewrites_only_this_repos_refs(tmp_path) -> None:
    root = repository(tmp_path, "0.37.154", "0.37.189")
    before = (root / "apm.yml").read_text()
    apm_pins.bump("0.37.189", root)
    assert (root / "apm.yml").read_text() == before.replace("0.37.154", "0.37.189")
    assert apm_pins.too_far_behind(root) == []


def test_bump_refuses_a_ref_it_cannot_rewrite(tmp_path) -> None:
    root = repository(tmp_path, "0.37.154", "0.37.189")
    path = root / "apm.yml"
    path.write_text(
        path.read_text().replace("ref: loop-v0.37.154-dev", "ref: 'loop-v0.37.154-dev'")
    )
    with pytest.raises(ValueError, match="no `ref: loop-v0.37.154-dev` line"):
        apm_pins.bump("0.37.189", root)


def _workflow(name: str) -> dict:
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def test_release_calls_the_self_bump_after_tagging() -> None:
    jobs = _workflow("release.yml")["jobs"]
    assert jobs["tag"]["outputs"] == {"tags": "${{ steps.push.outputs.tags }}"}
    assert jobs["self-bump"]["needs"] == "tag"
    assert jobs["self-bump"]["uses"] == "./.github/workflows/self-bump.yml"
    assert jobs["self-bump"]["secrets"] == {"RELEASE_TOKEN": "${{ secrets.RELEASE_TOKEN }}"}


def test_self_bump_verifies_before_it_opens_and_checks_mains_pins_last() -> None:
    steps = _workflow("self-bump.yml")["jobs"]["bump"]["steps"]
    commands = "\n".join(step.get("run", "") for step in steps)
    order = [
        "tools.apm_pins plan",
        "tools.apm_pins bump",
        "mise run agent-sync --refresh",
        "git commit",
        "mise run agent-sync --frozen",
        "reconcile-pr",
        "git checkout -q --force origin/main",
        "tools.apm_pins check",
    ]
    assert sorted(order, key=commands.index) == order
    assert steps[-1]["if"] == "${{ !cancelled() }}"
    assert all("${{" not in step.get("run", "") for step in steps)
    assert all(
        "@" in s["uses"] and len(s["uses"].split("@")[1]) == 40 for s in steps if "uses" in s
    )
