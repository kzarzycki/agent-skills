"""FRM-001 (#5218): the spec of a `kind:enhancement` of size M or up frames the ask (prior art, boundary, YAGNI) before
it proposes a build; a bug of any size and every small change owe nothing."""

from __future__ import annotations

import pytest
from test_issue_lint import KNOWN, lint_mod, run, spec

POINTS = {
    "Prior Art / Adopt-vs-Build": "Two OSS linters exist; neither reads our headings, so build.",
    "Generalization & Boundary": "A rule of the linter, not of the merge gate.",
    "YAGNI": "No per-repo list of points.",
}
BULLETS = "\n".join(f"- **{name}:** {text}" for name, text in POINTS.items())
SIZES = ("size:M", "size:L")


def framed(framing: str | None) -> str:
    """A complete spec, with `framing` as its `## Framing` section, or with none."""
    return spec(head="" if framing is None else f"## Framing\n\n{framing}")


def lint(framing: str | None, kind: str = "kind:enhancement", size: str = "size:M", **options):
    return run(framed(framing), labels=(kind, "area:web", size), tracker_labels=KNOWN, **options)


def found(result) -> list[str]:
    return [v.message for v in result.violations if v.rule == "FRM-001"]


@pytest.mark.parametrize("size", SIZES)
def test_framing_missing_on_a_larger_enhancement_is_one_error_naming_the_three_points(size) -> None:
    result = lint(None, size=size, stage="spec")
    (said,) = found(result)
    assert not result.ok and "lacks `## Framing`" in said
    assert all(name in said for name in POINTS)


@pytest.mark.parametrize("size", SIZES)
def test_framing_with_its_three_points_passes_clean(size: str) -> None:
    result = lint(BULLETS, size=size, stage="spec")
    assert result.violations == [] and result.sections["Framing"] == BULLETS


@pytest.mark.parametrize("missing", POINTS)
def test_framing_names_only_the_point_it_lacks(missing: str) -> None:
    kept = "\n".join(line for line in BULLETS.split("\n") if missing not in line)
    (said,) = found(lint(kept))
    assert said.startswith(f"`## Framing` lacks {missing} (")


@pytest.mark.parametrize("empty", POINTS)
def test_framing_point_that_only_names_itself_is_missing(empty: str) -> None:
    (said,) = found(lint(BULLETS.replace(POINTS[empty], "")))
    assert said.startswith(f"`## Framing` lacks {empty} (")


@pytest.mark.parametrize(
    "framing",
    [
        "\n\n".join(f"### {name}\n\n{text}" for name, text in POINTS.items()),
        "\n\n".join(f"**{name}**\n{text}" for name, text in POINTS.items()),
        "\n\n".join(f"{name}: {text}" for name, text in POINTS.items()),
        "1. Prior art: none found.\n2. Boundary check: the linter.\n3. YAGNI check: nothing cut.",
        "- Adopt-vs-Build: Build.\n- Generalisation - one more rule.\n- YAGNI\n  - no config key.",
        BULLETS.lower(),
    ],
    ids=["subsections", "bold lines", "plain lines", "numbered", "short names", "lower case"],
)
def test_framing_reads_each_way_of_writing_the_points(framing: str) -> None:
    assert found(lint(framing)) == []


@pytest.mark.parametrize(
    "framing",
    [
        "We looked at prior art, the boundary and YAGNI.",
        "The rule sits in the linter, whose\nboundary is clear, and\nyagni applies to the rest of it.",
        f"<!-- {BULLETS} -->",
        f"```\n{BULLETS}\n```",
    ],
    ids=["one sentence", "wrapped sentence", "comment", "fenced"],
)
def test_framing_that_only_mentions_the_points_does_not_pass(framing: str) -> None:
    (said,) = found(lint(framing))
    assert all(name in said for name in POINTS)


@pytest.mark.parametrize("size", lint_mod.SIZES)
def test_framing_is_never_asked_of_a_bug(size: str) -> None:
    assert found(lint(None, kind="kind:bug", size=size, stage="spec")) == []
    both = run(framed(None), labels=("kind:bug", "kind:enhancement", size), stage="spec")
    assert found(both) == []


@pytest.mark.parametrize("size", ["size:XS", "size:S"])
def test_framing_is_never_asked_of_a_small_enhancement(size: str) -> None:
    assert lint(None, size=size, stage="spec").violations == []


def test_framing_is_never_asked_of_another_kind_an_unsized_spec_or_an_intent() -> None:
    assert found(lint(None, kind="kind:chore")) == []
    assert found(run(framed(None), labels=("kind:enhancement",), stage="spec")) == []
    assert found(lint(None, stage="intent")) == []


def test_framing_holds_an_enhancement_epic_of_size_xl() -> None:
    labels = ("epic", "kind:enhancement", "area:web", "size:XL")
    epic = "## Problem\n\nRows drop.\n\n## Outcome\n\nThey stay.\n"
    assert len(found(run(epic, labels=labels))) == 1
    assert run(f"{epic}\n## Framing\n\n{BULLETS}\n", labels=labels).ok
