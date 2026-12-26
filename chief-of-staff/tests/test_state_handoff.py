from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
SCRIPT = SCRIPTS / "state_handoff.py"

STATE = (
    "# State\n\n## Active Missions\n- one\n\n## Open Decisions\n- none\n\n## Next Actions\n- two\n"
)


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True, check=False
    )


def state(tmp_path: Path, data: str | bytes) -> subprocess.CompletedProcess:
    path = tmp_path / "STATE.md"
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return run("check-state", str(path))


def rotation(threshold=150_000, overhead=60_000, summary=20_000, last="3600", *extra):
    return run(
        "check-rotation",
        "--threshold",
        str(threshold),
        "--overhead",
        str(overhead),
        "--summary",
        str(summary),
        "--last-compact-sec",
        last,
        *extra,
    )


@pytest.mark.parametrize(("size", "code"), [(8192, 0), (8193, 1)])
def test_state_size_cap(tmp_path, size, code):
    result = state(tmp_path, STATE + "x" * (size - len(STATE)))
    assert result.returncode == code, result.stdout


def test_state_cap_counts_bytes_not_characters(tmp_path):
    assert state(tmp_path, STATE + "é" * 4100).returncode == 1


@pytest.mark.parametrize("section", ["Active Missions", "Open Decisions", "Next Actions"])
def test_state_requires_each_section(tmp_path, section):
    result = state(tmp_path, STATE.replace(f"## {section}", "## Other"))
    assert result.returncode == 1
    assert result.stdout == f"refused: missing section: {section}\n"


@pytest.mark.parametrize(
    "fenced",
    [
        f"```\n{STATE}```\n",
        f"~~~md\n{STATE}~~~\n",
        f"````\n```\n{STATE}````\n",
        f"```\n```python\n{STATE}```\n",
    ],
)
def test_state_ignores_sections_inside_a_code_fence(tmp_path, fenced):
    result = state(tmp_path, fenced)
    assert result.returncode == 1
    assert result.stdout.count("missing section") == 3


def test_state_accepts_sections_after_a_closed_fence_and_a_byte_order_mark(tmp_path):
    assert state(tmp_path, "```\nlog\n```\n" + STATE).returncode == 0
    assert (
        state(tmp_path, b"\xef\xbb\xbf" + STATE.removeprefix("# State\n\n").encode()).returncode
        == 0
    )


def test_state_unreadable_is_bad_input(tmp_path):
    assert run("check-state", str(tmp_path / "absent.md")).returncode == 2
    assert state(tmp_path, b"\xff\xfe").returncode == 2


@pytest.mark.parametrize(("threshold", "code"), [(149_999, 1), (150_000, 0)])
def test_rotation_floor(threshold, code):
    result = rotation(threshold=threshold)
    assert result.returncode == code, result.stdout
    assert ("150000-token floor" in result.stdout) == bool(code)


def test_rotation_floor_holds_with_ample_headroom():
    assert rotation(threshold=100_000, overhead=0, summary=0).returncode == 1


@pytest.mark.parametrize(("summary", "code"), [(50_000, 0), (50_001, 1)])
def test_rotation_blocks_insufficient_headroom(summary, code):
    result = rotation(overhead=60_000, summary=summary)
    assert result.returncode == code, result.stdout
    assert ("headroom 39999" in result.stdout) == bool(code)


def test_rotation_margin_is_configurable():
    assert rotation(150_000, 60_000, 20_000, "3600", "--margin", "70001").returncode == 1
    assert rotation(150_000, 60_000, 60_000, "3600", "--margin", "30000").returncode == 0


@pytest.mark.parametrize(("last", "code"), [("0", 1), ("1799", 1), ("1800", 0), ("never", 0)])
def test_rotation_cooldown(last, code):
    result = rotation(last=last)
    assert result.returncode == code, result.stdout
    assert ("cooldown" in result.stdout) == bool(code)


def test_rotation_cooldown_is_configurable():
    assert rotation(150_000, 60_000, 20_000, "60", "--cooldown-sec", "60").returncode == 0


def test_rotation_reports_every_reason():
    assert rotation(100_000, 60_000, 20_000, "5").stdout.count("refused:") == 3


@pytest.mark.parametrize(
    "args", [{"overhead": -1}, {"summary": -1}, {"last": "-1"}, {"last": "soon"}]
)
def test_rotation_bad_input_is_refused(args):
    assert rotation(**args).returncode == 2


def test_rotation_requires_the_last_compaction():
    assert (
        run(
            "check-rotation", "--threshold", "200000", "--overhead", "1", "--summary", "1"
        ).returncode
        == 2
    )
