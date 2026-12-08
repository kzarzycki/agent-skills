"""approvals.py: `land` judges every open PR into the base, so each line it says about one names that PR: another
PR's gap must not read as one on the PR being landed (#3834)."""

from __future__ import annotations

from typing import Any

from approvals_harness import lands  # noqa: F401


def test_a_gap_on_another_open_pr_names_that_pr(lands: dict[str, Any]) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    lands["open"](8, {"8.txt": "8\n"})
    lands["pulls"][8]["closingIssuesReferences"]["nodes"] = []  # #8 closes no issue
    _code, lines = lands["land"]("7")
    gaps = [line for line in lines if "names no issue" in line]
    assert gaps == [
        "PR #8: the PR names no issue: it needs a `Closes #<issue>` line for an approved spec"
    ], lines
