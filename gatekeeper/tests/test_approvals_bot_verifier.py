"""gatekeeper.py: `bot_lanes.<login>.verifier` decouples a bot lane's `waive` from its verifier exemption (#4459). `exempt`,
the default, keeps today's lane; `required` waives the lane's body checks and still needs a satisfied verdict on the
head, with a high-risk PR still waiting for the owner's go (#4434); `tag-pin` skips the review only for a pin to a
released tag byte for byte (pin_target), never on the commit-author check alone; any other value is refused."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_approvals_hooks_pin_bump as hooks
from approvals_harness import approvals, writers  # noqa: F401
from test_approvals import risk_rows
from test_approvals_bot_waive import NO_ISSUE, _bot_pr, _no_evidence
from test_approvals_hooks_pin_bump import TAMPERED, bump

NO_REVIEW = "PR #12: no verifier review posted (approvals.py verdict)"
HEAD = "abc1234"  # _bot_pr's head
PACK_BUMP = "claude/ready-pack-bump-engineering-v0.99.0"
REAL_PIN_TARGET = approvals.pin_target  # before the autouse stub
# `spec.auto: true`, and a `high` level that asks the spec's approval and merges on the gates
AUTO_HIGH = "spec:\n  auto: true\n" + risk_rows(
    high_when="paths: [pyproject.toml]", high="spec: approval, merge: gates"
)


def lane(
    verifier: str | None, *, waive: str | None = "[issue, evidence]", extra: str = ""
) -> approvals.Policy:
    """A `bot_lanes.renovate` branch lane over the lock and manifest, with `verifier` (absent when None)."""
    lines = [
        "bot_lanes:",
        "  renovate:",
        "    branch: renovate/",
        "    paths:",
        "      - uv.lock",
        "      - pyproject.toml",
    ]
    if waive is not None:
        lines.append(f"    waive: {waive}")
    if verifier is not None:
        lines.append(f"    verifier: {verifier}")
    return approvals.Policy(extra + "\n".join(lines) + "\n")


def pack_lane(verifier: str | None) -> approvals.Policy:
    """This repository's pack-bump lane shape, with `verifier` (absent when None)."""
    lines = ["bot_lanes:", "  pack-bump:", "    branch: claude/ready-pack-bump-", "    paths:"]
    lines += [
        f"      - {glob}" for glob in ("apm.yml", "apm.lock.yaml", '".agents/**"', '".claude/**"')
    ]
    if verifier is not None:
        lines.append(f"    verifier: {verifier}")
    return approvals.Policy("\n".join(lines) + "\n")


def verdict(satisfied: str = "yes", commit: str = HEAD, risk: str = "low") -> dict[str, Any]:
    """A codex verifier pass on `commit`, by the account running the gate."""
    heading = "Verifier (codex), pass 1"
    return {
        "author": {"login": "loop"},
        "state": "COMMENTED",
        "commit": {"oid": commit},
        "body": f"{heading} on {commit[:7]}.\n\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: {satisfied}\nRisk: {risk}\n",
    }


def renovate(
    *files: str, reviews: tuple[dict[str, Any], ...] = (), **kwargs: Any
) -> dict[str, Any]:
    """A Renovate PR under a maintainer's token, no issue and no `## Evidence`, with `reviews` posted."""
    pr = _bot_pr(
        *(files or ("uv.lock",)), login="maintainer", typename="User", commit_author=None, **kwargs
    )
    pr["reviews"] = {"nodes": list(reviews)}
    return pr


@pytest.fixture(autouse=True)
def _no_forge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: [])
    monkeypatch.setattr(approvals, "pin_target", lambda _pull: None)
    monkeypatch.setattr(approvals, "merged_high", lambda _branch, _tags: [])
    monkeypatch.setattr(approvals, "go_on", lambda _pull, _head, _loop: None)
    monkeypatch.setattr(approvals, "viewer", lambda: "loop")


# --- `verifier: required` --------------------------------------------------------------------------------------------


def test_a_required_lane_waives_its_body_checks_and_still_needs_the_verdict() -> None:
    """No verdict: the merge is refused for the review alone, the issue and evidence waived."""
    loop = lane("required")
    pr = renovate()
    assert approvals.bot_waives(pr, loop) == {"issue", "evidence"}
    assert approvals.laning(pr, loop) is not None
    assert approvals.exempting(pr, loop) is None and not approvals.exempt(pr, loop)
    assert approvals.unowed(pr, loop, None, set()) is None
    found, issues = approvals.gated("merge", pr, None, loop)
    assert found == [NO_REVIEW] and issues == []


def test_a_satisfied_low_risk_verdict_on_the_head_lands_it() -> None:
    loop = lane("required")
    pr = renovate(reviews=(verdict(),))
    assert approvals.gated("merge", pr, None, loop) == ([], [])
    assert approvals.go_waits(pr, [], loop) == []


@pytest.mark.parametrize(
    "review",
    [verdict(satisfied="no"), verdict(commit="0ld5678")],
    ids=["unsatisfied", "older-head"],
)
def test_an_unsatisfied_or_stale_verdict_still_refuses(
    monkeypatch: pytest.MonkeyPatch, review: dict[str, Any]
) -> None:
    monkeypatch.setattr(
        approvals, "carried", lambda *_args: None
    )  # the older head's proofs carry nowhere
    found, _ = approvals.gated("merge", renovate(reviews=(review,)), None, lane("required"))
    assert found and NO_ISSUE not in found and _no_evidence() not in found


def test_a_high_risk_required_lane_waits_for_the_owners_go_after_its_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#4434 still holds: under `spec.auto: true` a high-risk PR in a lane that waives `issue` waits for the go on its
    head even with a satisfied verdict, and lands once the go is there."""
    loop = lane("required", extra=AUTO_HIGH)
    pr = renovate("pyproject.toml", reviews=(verdict(),))
    assert approvals.gated("merge", pr, None, loop) == ([], [])
    rated = approvals.rating(pr, [], loop)
    assert (rated.level, rated.merge) == ("high", "go")
    waiting = approvals.go_waits(pr, [], loop)
    assert len(waiting) == 1 and f"approve merge 12 --head {HEAD}" in waiting[0]
    monkeypatch.setattr(
        approvals, "go_on", lambda _pull, head, _loop: "owner" if head == HEAD else None
    )
    assert approvals.go_waits(pr, [], loop) == []


def test_a_required_lane_with_no_verdict_and_high_risk_owes_both() -> None:
    loop = lane("required", extra=AUTO_HIGH)
    pr = renovate("pyproject.toml")
    assert approvals.gated("merge", pr, None, loop)[0] == [NO_REVIEW]
    assert approvals.go_waits(pr, [], loop)


def test_a_required_lane_keeps_every_guardrail_of_the_match() -> None:
    """The lane matches as before: a file outside its paths or the `verify` label drops the waivers too."""
    loop = lane("required")
    for pr in (renovate("uv.lock", "src/app.py"), renovate(labels=["verify"])):
        assert approvals.laning(pr, loop) is None and approvals.bot_waives(pr, loop) == set()
        found, _ = approvals.gated("merge", pr, None, loop)
        assert NO_ISSUE in found and _no_evidence() in found and NO_REVIEW in found


@pytest.mark.parametrize("verifier", [None, "exempt"], ids=["default", "exempt"])
def test_the_default_lane_is_unchanged(verifier: str | None) -> None:
    """Without the key, or with `exempt`, a matching lane needs no verdict, as before."""
    loop = lane(verifier)
    pr = renovate()
    assert approvals.exempting(pr, loop) is not None
    assert approvals.gated("merge", pr, None, loop) == ([], [])


# a required lane's PR still counts as the bot's for the rules that ask who built it, not whether it was reviewed: each
# test fails when its seam reads exempting(), which a required lane never matches


def test_a_required_lane_owes_no_impl_line_claim_or_assignee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Renovate PR has no `Impl:` line, claim or assignee, and nothing asks for one, in the lane or out of it, since
    the gatekeeper reads no agent bookkeeping (#4679, and `workflow.session_required` is .agents/loop.yml's since
    #4755, which it never reads); the lane still waives only what its policy names."""
    loop = lane("required")
    for pr in (
        renovate(reviews=(verdict(),)),
        renovate("uv.lock", "src/app.py", reviews=(verdict(),)),
    ):
        assert all(
            "Impl:" not in line and "claim" not in line
            for line in approvals.proof_gaps(pr, None, loop)[0]
        )


def test_a_required_lane_keeps_its_pr_in_an_opted_out_loop() -> None:
    """outside reads laning(): under `land.require_trail: false` a required lane's PR with no review yet is in the loop,
    so `check merge` holds it for its verdict instead of handing it to its author."""
    loop = lane("required", extra="land:\n  require_trail: false\n")
    assert approvals.outside(renovate(), loop) is None
    assert approvals.outside(renovate("uv.lock", "src/app.py"), loop) is not None


def test_a_required_lanes_pr_needs_no_closing_keyword() -> None:
    """closes_nothing reads laning(): a bot PR that links an issue with `Part of` finishes no issue of its own."""
    loop = lane("required")
    issue = {"number": 99, "state": "OPEN", "repository": {"nameWithOwner": "owner/repo"}}
    assert approvals.closes_nothing(renovate(body="Part of #99"), [issue], loop) == []
    unmatched = renovate("uv.lock", "src/app.py", body="Part of #99")
    assert approvals.closes_nothing(unmatched, [issue], loop) != []


# --- `verifier: tag-pin` ---------------------------------------------------------------------------------------------


def pack_bump(**kwargs: Any) -> dict[str, Any]:
    """A pack-bump PR on its branch whose every commit is its author's, so the commit check alone would pass."""
    shape: dict[str, Any] = {"login": "maintainer", "typename": "User", "branch": PACK_BUMP}
    shape |= {"commit_author": "maintainer"} | kwargs
    return _bot_pr("apm.yml", "apm.lock.yaml", ".claude/skills/engineering-loop/SKILL.md", **shape)


def test_tag_pin_refuses_the_commit_check_alone() -> None:
    """No released tag proves the bytes: the default lane exempts it on who committed, a `tag-pin` lane does not."""
    pr = pack_bump()
    assert approvals.exempting(pr, pack_lane(None)) is not None
    loop = pack_lane("tag-pin")
    assert approvals.laning(pr, loop) is None and approvals.exempting(pr, loop) is None
    assert approvals.unowed(pr, loop, None, set()) is None
    assert NO_REVIEW in approvals.gated("merge", pr, None, loop)[0]


def test_tag_pin_exempts_a_proven_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    """A pin to a released tag byte for byte is exempt, a moved file or a foreign commit included, since the tag
    proves both."""
    monkeypatch.setattr(approvals, "pin_target", lambda _pull: "engineering-v0.99.0")
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: ["apm.yml"])
    loop = pack_lane("tag-pin")
    assert approvals.exempting(pack_bump(), loop) is not None
    assert approvals.exempting(pack_bump(commit_author="stranger"), loop) is not None


def test_tag_pin_still_needs_its_branch_and_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "pin_target", lambda _pull: "engineering-v0.99.0")
    loop = pack_lane("tag-pin")
    assert approvals.exempting(pack_bump(branch="feature"), loop) is None
    elsewhere = _bot_pr(
        "apm.yml", "src/app.py", login="maintainer", typename="User", branch=PACK_BUMP
    )
    assert approvals.exempting(elsewhere, loop) is None
    assert approvals.exempting(pack_bump(labels=["verify"]), loop) is None


@pytest.mark.parametrize(
    "tag", ["engineering-v0.99.0", "engineering-v0.99.0-dev"], ids=["stable", "dev"]
)
def test_tag_pin_reads_the_byte_for_byte_proof(monkeypatch: pytest.MonkeyPatch, tag: str) -> None:
    """Through the real pin_target (stable and `-dev` tags): a bump at the tag is exempt, and one with a hook not the
    tag's byte for byte is not, though every commit is its author's."""
    monkeypatch.setattr(
        hooks, "TAG", tag
    )  # bump()'s manifest, tag tree and tag list read it at call time
    monkeypatch.setattr(approvals, "pin_target", REAL_PIN_TARGET)
    loop = pack_lane("tag-pin")

    def as_bump(node: dict[str, Any]) -> dict[str, Any]:
        branch = pack_bump()
        node.update(
            headRefName=PACK_BUMP,
            author=branch["author"],
            authored=branch["authored"],
            labels={"nodes": []},
        )
        return node

    proven = as_bump(bump(monkeypatch, head_lock=hooks.lock(ref=tag)))
    assert approvals.pin_target(proven) == tag
    assert approvals.exempting(proven, loop) is not None
    tampered = as_bump(bump(monkeypatch, hook_blob=TAMPERED, head_lock=hooks.lock(ref=tag)))
    assert approvals.pin_target(tampered) is None
    assert approvals.exempting(tampered, loop) is None
    assert approvals.exempting(tampered, pack_lane(None)) is not None  # the fallback this closes


# --- policy validation -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["exempt", "required", "tag-pin"])
def test_each_verifier_value_reads(value: str) -> None:
    (bot,) = approvals.settings(lane(value))["bot"]
    assert bot["verifier"] == value


@pytest.mark.parametrize(
    "value",
    ["optional", "true", "[required]", "Required", "''"],
    ids=["word", "bool", "list", "case", "empty"],
)
def test_an_unknown_verifier_value_is_refused(value: str) -> None:
    with pytest.raises(
        approvals.Refused,
        match=r"bot_lanes\.renovate\.verifier` must be one of exempt, required, tag-pin",
    ):
        approvals.settings(lane(value))


def test_tag_pin_without_a_branch_is_refused() -> None:
    policy = approvals.Policy(
        "bot_lanes:\n  renovate[bot]:\n    paths:\n      - uv.lock\n    verifier: tag-pin\n"
    )
    with pytest.raises(
        approvals.Refused,
        match=r"bot_lanes\.renovate\[bot\]\.verifier` is `tag-pin`, which needs `branch`",
    ):
        approvals.settings(policy)


def test_this_repos_pack_bump_lane_is_tag_pin() -> None:
    """The repo's own policy reads, and its pack-bump lane skips the review only on the tag's proof."""
    root = Path(__file__).resolve().parents[2]
    bots = {
        bot["login"]: bot
        for bot in approvals.settings(approvals.Policy((root / ".gatekeeper.yml").read_text()))[
            "bot"
        ]
    }
    assert bots["pack-bump"].get("verifier") == "tag-pin"
    assert bots["release"].get("verifier", "exempt") == "exempt"


def test_the_commit_check_refuses_an_unknown_verifier_value_too() -> None:
    """loop_config.py's pre-commit check of .gatekeeper.yml reads `verifier` with the gatekeeper's values."""
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    path = root / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "loop_config.py"
    spec = importlib.util.spec_from_file_location("bot_verifier_loop_config", path)
    assert spec is not None and spec.loader is not None
    loop_config = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loop_config
    spec.loader.exec_module(loop_config)
    assert loop_config.BOT_VERIFIER == approvals.BOT_VERIFIER
    for value in approvals.BOT_VERIFIER:
        lane = {"paths": ["uv.lock"], "branch": "renovate/", "verifier": value}
        loop_config.validate_gatekeeper({"bot_lanes": {"r": lane}}, "p")
    with pytest.raises(
        loop_config.ConfigError,
        match=r"bot_lanes\.r\.verifier: must be one of exempt, required, tag-pin",
    ):
        loop_config.validate_gatekeeper(
            {"bot_lanes": {"r": {"paths": ["uv.lock"], "verifier": "optional"}}}, "p"
        )
    # a tag pin is proven only on a `branch` lane, as the gatekeeper's own read refuses
    with pytest.raises(
        loop_config.ConfigError, match=r"bot_lanes\.r\.verifier: is `tag-pin`, which needs `branch`"
    ):
        loop_config.validate_gatekeeper(
            {"bot_lanes": {"r": {"paths": ["uv.lock"], "verifier": "tag-pin"}}}, "p"
        )
