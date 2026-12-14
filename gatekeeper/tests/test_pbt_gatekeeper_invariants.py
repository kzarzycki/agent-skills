"""Property-based invariants for gatekeeper duration parsing, policy validation, and verifier reports (#4228)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from hypothesis import example, given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "gatekeeper/skills/gatekeeper/scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import gatekeeper as gk
from tools import pbt_plugin

# ---------------------------------------------------------------------------
# Hypothesis profile registration contract
# ---------------------------------------------------------------------------


def _run_nested_pytest(test_file: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(ROOT / "pyproject.toml"),
            "-n",
            "0",
            "-s",
            "-p",
            "no:cacheprovider",
            *extra_args,
            str(test_file),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_hypothesis_profiles_are_registered_with_pr_default(tmp_path: Path) -> None:
    """tools/pbt_plugin.py registers pr (active default), verify, and nightly profiles."""
    assert callable(pbt_plugin.register_profiles)
    pr = settings.get_profile("pr")
    verify = settings.get_profile("verify")
    nightly = settings.get_profile("nightly")

    assert pr.derandomize is True
    assert 50 <= pr.max_examples <= 100
    assert verify.derandomize is False
    assert 200 <= verify.max_examples <= 300
    assert nightly.derandomize is False
    assert nightly.max_examples >= 500

    # Verify `pr` is actually the active default in a fresh pytest process with no profile flag.
    probe = tmp_path / "test_default_profile_probe.py"
    probe.write_text(
        "from hypothesis import settings\n"
        "def test_active_default() -> None:\n"
        "    cur = settings()\n"
        "    assert cur.derandomize is True\n"
        "    assert 50 <= cur.max_examples <= 100\n",
        encoding="utf-8",
    )
    run = _run_nested_pytest(probe)
    assert run.returncode == 0, run.stdout + run.stderr


def test_verify_profile_logs_seed_at_start_and_summary_and_replays_identically(
    tmp_path: Path,
) -> None:
    """verify profile assigns a fresh seed, prints replay line at start and summary, and replays identically."""
    probe = tmp_path / "test_seed_replay_probe.py"
    probe.write_text(
        "from hypothesis import given, settings, strategies as st\n"
        "@settings(max_examples=12)\n"
        "@given(x=st.integers(min_value=-100000, max_value=100000))\n"
        "def test_emit(x: int) -> None:\n"
        "    print(f'VAL:{x}')\n",
        encoding="utf-8",
    )
    first = _run_nested_pytest(probe, "--hypothesis-profile=verify")
    assert first.returncode == 0, first.stdout + first.stderr
    replay_re = re.compile(
        r"PBT profile=verify seed=(\d+) — replay: "
        r"pytest --hypothesis-profile=verify --hypothesis-seed=(\d+)"
    )
    matches = replay_re.findall(first.stdout)
    # Printed both in pytest_report_header (run start) and pytest_terminal_summary (end).
    assert len(matches) >= 2, first.stdout
    seed = matches[0][0]
    assert all(m == (seed, seed) for m in matches), matches

    vals_first = re.findall(r"VAL:(-?\d+)", first.stdout)
    assert len(vals_first) == 12, vals_first

    replay = _run_nested_pytest(probe, "--hypothesis-profile=verify", f"--hypothesis-seed={seed}")
    assert replay.returncode == 0, replay.stdout + replay.stderr
    vals_replay = re.findall(r"VAL:(-?\d+)", replay.stdout)
    assert vals_replay == vals_first


# ---------------------------------------------------------------------------
# Duration parsing invariants (gatekeeper.span)
# ---------------------------------------------------------------------------


@example(days=0, hours=0, minutes=0, seconds=1, pad="")
@example(days=7, hours=0, minutes=0, seconds=0, pad="  ")
@given(
    days=st.integers(min_value=0, max_value=365),
    hours=st.integers(min_value=0, max_value=23),
    minutes=st.integers(min_value=0, max_value=59),
    seconds=st.integers(min_value=0, max_value=59),
    pad=st.sampled_from(["", " ", "\t", "  "]),
)
def test_span_roundtrips_positive_durations(
    days: int, hours: int, minutes: int, seconds: int, pad: str
) -> None:
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds:
        parts.append(f"{seconds}s")
    text = pad + "".join(parts) + pad
    expected = timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
    if expected:
        assert gk.span(text) == expected
    else:
        assert gk.span(text) is None


@given(
    zeros=st.lists(st.sampled_from(["0d", "0h", "0m", "0s"]), min_size=0, max_size=4, unique=True),
)
def test_span_refuses_zero_durations(zeros: list[str]) -> None:
    order = {"d": 0, "h": 1, "m": 2, "s": 3}
    text = "".join(sorted(zeros, key=lambda part: order[part[-1]]))
    assert gk.span(text) is None


@given(
    bad=st.one_of(
        # Out-of-order units (e.g. seconds before minutes, hours before days)
        st.tuples(
            st.integers(min_value=1, max_value=99),
            st.integers(min_value=1, max_value=99),
            st.sampled_from([("s", "m"), ("m", "h"), ("h", "d"), ("s", "d"), ("m", "d")]),
        ).map(lambda t: f"{t[0]}{t[2][0]}{t[1]}{t[2][1]}"),
        # Negative numbers or unknown unit letters
        st.integers(min_value=1, max_value=99).map(lambda n: f"-{n}s"),
        st.tuples(
            st.integers(min_value=1, max_value=99),
            st.sampled_from(["w", "y", "ms", "x", "D", "H", "M", "S"]),
        ).map(lambda t: f"{t[0]}{t[1]}"),
        # Duplicate units
        st.tuples(
            st.integers(min_value=1, max_value=9),
            st.integers(min_value=1, max_value=9),
            st.sampled_from(["d", "h", "m", "s"]),
        ).map(lambda t: f"{t[0]}{t[2]}{t[1]}{t[2]}"),
    )
)
def test_span_refuses_malformed_or_out_of_order_durations(bad: str) -> None:
    assert gk.span(bad) is None


# ---------------------------------------------------------------------------
# Policy parsing & practice.test schema invariants
# ---------------------------------------------------------------------------

_SKILL_NAME = st.from_regex(r"[a-z][a-z0-9-]{0,20}", fullmatch=True)


@given(value=st.one_of(_SKILL_NAME, st.lists(_SKILL_NAME, min_size=1, max_size=4)))
def test_policy_accepts_valid_practice_test_values(value: str | list[str]) -> None:
    raw = yaml.safe_dump({"practice": {"test": value}}, sort_keys=False)
    parsed = gk.settings(raw)
    assert parsed["practice"]["test"] == value


@given(
    bad=st.one_of(
        st.none(),
        st.booleans(),
        st.integers(),
        st.dictionaries(st.text(min_size=1, max_size=5), st.text(max_size=5), max_size=2),
        st.sampled_from(["", "   ", "\t"]),
        st.just([]),
        st.lists(st.sampled_from(["", "  ", 42, True, None]), min_size=1, max_size=3),
    )
)
def test_policy_refuses_invalid_practice_test_values(bad: object) -> None:
    raw = yaml.safe_dump({"practice": {"test": bad}}, sort_keys=False)
    with pytest.raises(gk.Refused, match=r"practice\.test"):
        gk.settings(raw)


@given(
    unknown=st.from_regex(r"[a-z][a-z0-9_]{1,12}", fullmatch=True).filter(
        lambda k: k not in gk.STAGES
    )
)
def test_policy_drops_unknown_practice_keys_and_loop_config_refuses_them(unknown: str) -> None:
    raw = yaml.safe_dump({"practice": {unknown: "custom-skill"}}, sort_keys=False)
    parsed = gk.settings(raw)
    assert unknown not in parsed.get("practice", {})
    om_scripts = ROOT / "omnigent/skills/omnigent-agents/scripts"
    if str(om_scripts) not in sys.path:
        sys.path.insert(0, str(om_scripts))
    import loop_config

    with pytest.raises(loop_config.ConfigError, match=unknown):
        loop_config.validate_gatekeeper(yaml.safe_load(raw), ".gatekeeper.yml", strict=True)


@given(
    seconds=st.integers(min_value=1, max_value=3600),
    minutes=st.integers(min_value=1, max_value=120),
)
def test_policy_accepts_valid_timeout_durations(seconds: int, minutes: int) -> None:
    raw = yaml.safe_dump({"timeouts": {"test": f"{seconds}s", "run": f"{minutes}m"}})
    parsed = gk.settings(raw)
    assert parsed["timeouts"]["test"] == f"{seconds}s"
    assert parsed["timeouts"]["run"] == f"{minutes}m"


# ---------------------------------------------------------------------------
# Verifier report parsing & VERDICT / SATISFIED consistency invariants
# ---------------------------------------------------------------------------


def _build_report(
    blockers: int,
    majors: int,
    minors: int,
    *,
    claimed_satisfied: str,
    verdict_counts: tuple[int, int, int] | None = None,
) -> str:
    vb, vm, vn = verdict_counts if verdict_counts is not None else (blockers, majors, minors)
    lines = [
        "Verifier: cc/sonnet-5.5/high, pass 1",
        "",
        "## Criteria",
        "- C1: Before merge 1 — met",
        "",
        "## Correctness",
    ]
    idx = 1
    for sev, count in (("blocker", blockers), ("major", majors), ("minor", minors)):
        for _ in range(count):
            lines.append(f"### F{idx} ({sev}) src/app.py:{idx}: finding {idx}")
            lines.append("")
            if sev in ("blocker", "major"):
                lines.append("Breaks: Acceptance Before merge 1")
            lines.append("Caught by: test")
            lines.append("")
            idx += 1
    lines.extend(
        [
            "Head: " + "a" * 40,
            f"VERDICT: {vb} blocker, {vm} major, {vn} minor",
            f"SATISFIED: {claimed_satisfied}",
            "Risk: low — additive test",
        ]
    )
    return "\n".join(lines) + "\n"


@given(
    blockers=st.integers(min_value=0, max_value=3),
    majors=st.integers(min_value=0, max_value=3),
    minors=st.integers(min_value=0, max_value=4),
    claimed=st.sampled_from(["yes", "no"]),
)
def test_parse_report_enforces_satisfied_from_severity_counts(
    blockers: int, majors: int, minors: int, claimed: str
) -> None:
    text = _build_report(blockers, majors, minors, claimed_satisfied=claimed)
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.md"
        report.write_text(text)
        _, head, found, closing, _ = gk.parse_report(report)
    assert head == "a" * 40
    assert len(found) == blockers + majors + minors
    expected_satisfied = "SATISFIED: no" if (blockers or majors) else "SATISFIED: yes"
    assert expected_satisfied in closing


@given(
    blockers=st.integers(min_value=0, max_value=2),
    majors=st.integers(min_value=0, max_value=2),
    minors=st.integers(min_value=0, max_value=2),
    delta=st.sampled_from([(1, 0, 0), (0, 1, 0), (0, 0, 1)]),
)
def test_parse_report_refuses_verdict_count_mismatch(
    blockers: int, majors: int, minors: int, delta: tuple[int, int, int]
) -> None:
    wrong = (blockers + delta[0], majors + delta[1], minors + delta[2])
    text = _build_report(blockers, majors, minors, claimed_satisfied="no", verdict_counts=wrong)
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.md"
        report.write_text(text)
        with pytest.raises(gk.Refused, match=r"counts \d+ findings"):
            gk.parse_report(report)
