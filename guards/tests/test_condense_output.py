"""condense_output.py keeps the failures of a long output and spills the rest to a file (#5183)."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "guards" / "scripts" / "condense_output.py"
)
spec = importlib.util.spec_from_file_location("condense_output_test", SCRIPT)
condense_output = importlib.util.module_from_spec(spec)
spec.loader.exec_module(condense_output)

PYTEST = """\
============================= test session starts ==============================
collected 402 items

{progress}
==================================== ERRORS ====================================
__________________________ ERROR at setup of test_err __________________________

    @pytest.fixture
    def boom():
>       raise RuntimeError("fixture broke")
E       RuntimeError: fixture broke

test_x.py:6: RuntimeError
=================================== FAILURES ===================================
____________________________________ test_a ____________________________________

    def test_a():
        x = {{"k": 1}}
>       assert x["k"] == 2, "mismatch"
E       AssertionError: mismatch
E       assert 1 == 2

test_x.py:11: AssertionError
----------------------------- Captured stdout call -----------------------------
{noise}
=============================== warnings summary ===============================
test_x.py::test_a
  DeprecationWarning: old
    warnings.warn(old)

-- Docs: how-to-capture-warnings.html
=========================== short test summary info ============================
FAILED test_x.py::test_a - AssertionError: mismatch
ERROR test_x.py::test_err - RuntimeError: fixture broke
==================== 1 failed, 400 passed, 1 error in 0.86s ====================
""".format(
    progress="tests/test_ok.py ........................ [ 50%]\n" * 100, noise="noise\n" * 900
)

RUFF_FULL = (
    """\
F401 [*] `os` imported but unused
 --> pkg/a.py:1:8
  |
1 | import os
  |        ^^
  |
help: Remove unused import
"""
    * 60
    + "Found 60 errors.\n[*] 60 fixable with the `--fix` option.\n"
)


def run(text: str, *args: str, tmp_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--spill-dir", str(tmp_path), *args],
        input=text.encode(),
        capture_output=True,
        check=True,
    )


def condensed(text: str, tmp_path: Path, *args: str) -> str:
    out = run(text, *args, tmp_path=tmp_path).stdout.decode()
    spill = re.search(r"full output: (.+)\]$", out.strip())
    assert spill and Path(spill[1]).read_bytes() == text.encode()
    return out


def test_short_output_passes_through_untouched(tmp_path):
    text = "\x1b[31mF401\x1b[0m one line, no newline at the end"
    assert run(text, tmp_path=tmp_path).stdout == text.encode()
    assert list(tmp_path.iterdir()) == []


def test_pytest_keeps_each_failure_and_the_summary(tmp_path):
    out = condensed(PYTEST, tmp_path)
    for kept in (
        "ERROR at setup of test_err",
        "E       RuntimeError: fixture broke",
        "test_x.py:6: RuntimeError",
        '>       assert x["k"] == 2, "mismatch"',
        "E       assert 1 == 2",
        "test_x.py:11: AssertionError",
        "FAILED test_x.py::test_a - AssertionError: mismatch",
        "1 failed, 400 passed, 1 error in 0.86s",
    ):
        assert kept in out
    for dropped in ("noise", "DeprecationWarning", "def boom", "[ 50%]"):
        assert dropped not in out
    assert len(out.encode()) < 2000


def test_pytest_quiet_result_line_without_rules(tmp_path):
    out = condensed("." * 9000 + "\n3 passed in 0.10s\n", tmp_path)
    assert out.splitlines()[0] == "3 passed in 0.10s"


def test_a_block_with_no_error_lines_keeps_its_end():
    block = condense_output.pytest_block("__ t __", [f"frame {n}" for n in range(50)])
    assert block == ["__ t __", *[f"frame {n}" for n in range(42, 50)]]


def test_ruff_full_format_folds_to_one_line_per_finding(tmp_path):
    out = condensed(RUFF_FULL, tmp_path, "--max-bytes", "5000").splitlines()
    assert out[0] == "pkg/a.py:1:8: F401 [*] `os` imported but unused"
    assert out[59] == out[0]
    assert out[60:62] == ["Found 60 errors.", "[*] 60 fixable with the `--fix` option."]
    assert not any(line.startswith(("help:", "  |")) for line in out[:60])


def test_ruff_concise_format_and_format_check_are_kept(tmp_path):
    text = (
        "context\n" * 2000
        + "pkg/a.py:3:1: E501 Line too long\nWould reformat: pkg/b.py\n1 file would be reformatted\n"
    )
    out = condensed(text, tmp_path)
    assert out.splitlines()[:3] == text.splitlines()[-3:]


def test_git_diff_stat_drops_the_graph_and_lists_the_largest_first(tmp_path):
    rows = "".join(f" src/file_{n:03}.py | {n:4} {'+' * 60}\n" for n in range(1, 201))
    text = rows + " logo.png | Bin 0 -> 10 bytes\n 201 files changed, 20100 insertions(+)\n"
    out = condensed(text, tmp_path).splitlines()
    assert out[0] == " 201 files changed, 20100 insertions(+)"
    assert out[1] == " src/file_200.py | 200"
    assert out[40] == " src/file_161.py | 161"
    assert out[41] == " ... 161 more files, each with fewer changed lines"
    assert len(out) == 43  # and the footer


def test_a_later_step_s_failure_survives_the_recognized_lines(tmp_path):
    text = PYTEST + "changelog-check: bad entry name\n[mise] ERROR task failed\n"
    out = condensed(text, tmp_path)
    assert "--- last lines ---" in out
    assert "changelog-check: bad entry name" in out


def test_several_kinds_in_one_output(tmp_path):
    out = condensed(RUFF_FULL + PYTEST, tmp_path)
    assert "F401" in out and "FAILED test_x.py::test_a" in out


@pytest.mark.parametrize(
    "text",
    [
        "".join(f"line {n}\n" for n in range(5000)),
        "x" * 100_000,
        "é\n" * 20_000,
        "".join(f"FAILED {n}\n" for n in range(3000)),
        "=== short test summary info ===\n" + "FAILED t.py::t - boom\n" * 3000,
    ],
    ids=["unknown", "one-long-line", "multibyte", "lookalike", "long-summary"],
)
def test_the_result_stays_within_the_limit(text, tmp_path):
    out = condensed(text, tmp_path)
    assert len(out.encode()) <= condense_output.MAX_BYTES


def test_unrecognized_output_keeps_its_start_and_end(tmp_path):
    out = condensed("".join(f"line {n}\n" for n in range(5000)), tmp_path)
    assert out.startswith("line 0\n") and "line 4999\n" in out and "lines omitted" in out


def test_a_log_file_argument(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(PYTEST)
    out = run("", str(log), tmp_path=tmp_path).stdout.decode()
    assert "FAILED test_x.py::test_a" in out


def test_no_spill_file_means_nothing_is_dropped(tmp_path):
    result = run(PYTEST, tmp_path=tmp_path / "missing")
    assert result.stdout == PYTEST.encode()
    assert b"no spill file" in result.stderr


def test_an_unreadable_log_exits_2(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "none.log")], capture_output=True, check=False
    )
    assert result.returncode == 2
    assert result.stderr.startswith(b"condense_output:")


def test_colour_and_crlf_are_removed_before_reading(tmp_path):
    text = "x\n" * 5000 + "\x1b[1mpkg/a.py:3:1: \x1b[31mE501\x1b[0m Line too long\r\n"
    out = condensed(text, tmp_path)
    assert out.splitlines()[0] == "pkg/a.py:3:1: E501 Line too long"
    assert "\r" not in out


def test_a_long_assertion_diff_is_capped(tmp_path):
    body = ["> assert a == b", *[f"E   {n}" for n in range(20)], "t.py:1: AssertionError"]
    assert condense_output.pytest_block("__ t __", body) == [
        "__ t __",
        "> assert a == b",
        *[f"E   {n}" for n in range(8)],
        "E   ... 12 more lines",
        "t.py:1: AssertionError",
    ]


def test_a_recognized_last_line_is_printed_once_and_long_lines_are_cut(tmp_path):
    text = "x\n" * 5000 + "pkg/a.py:3:1: E501 " + "y" * 1000 + "\nFound 1 error.\n"
    out = condensed(text, tmp_path)
    assert out.count("Found 1 error.") == 1
    assert max(map(len, out.splitlines()[:-1])) == condense_output.LINE_CHARS + 4


def test_a_diff_stat_ends_with_no_last_lines_section(tmp_path):
    rows = "".join(f" f{n}.py | {n} +\n" for n in range(1, 1000))
    assert "last lines" not in condensed(rows + " 999 files changed\n", tmp_path)


def test_every_summary_line_is_kept_not_only_the_last_ones(tmp_path):
    failed = [f"FAILED t.py::test_{n} - boom" for n in range(20)]
    text = (
        "." * 9000
        + "\n=== short test summary info ===\n"
        + "\n".join(failed)
        + "\n20 failed in 1.0s\n"
    )
    assert condensed(text, tmp_path).splitlines()[1:21] == failed
