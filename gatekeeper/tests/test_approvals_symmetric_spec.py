"""#5711: one `spec` grammar (`auto`, `approval`, a list) at the top level, under `branches:` and on `risk.levels[]`,
read as the legacy `spec.auto` and `spec: policy` are."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from approvals_harness import approvals, loop_md, pull, specced, writers  # noqa: F401
from hypothesis import given
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "gatekeeper/skills/gatekeeper/scripts/init.py"


CLASSES = st.lists(
    st.one_of(
        st.sampled_from(["bug", "follow-up", "sub-issue"]),
        st.just({"paths": ["docs/**"]}),
    ),
    max_size=4,
)
# (the legacy `spec.auto`, the same value in the one grammar)
VALUES = st.one_of(
    st.just((True, "auto")),
    st.just((False, "approval")),
    CLASSES.map(lambda classes: (classes, classes)),
)


def dumped(data: dict[str, Any]) -> str:
    return loop_md(yaml.safe_dump(data, sort_keys=False)) if data else loop_md()


def judged(data: dict[str, Any], branch: str = "main") -> dict[str, Any]:
    return approvals.settings(approvals.targeted(dumped(data), branch))


@given(value=VALUES, required=st.sampled_from([None, False, True]))
def test_each_way_of_writing_the_top_level_spec_reads_as_the_legacy_one(
    value: tuple[Any, Any], required: bool | None
) -> None:
    legacy, new = value
    extra = {} if required is None else {"required": required}
    expected = judged({"spec": {"auto": legacy, **extra}})
    assert judged({"spec": {"default": new, **extra}}) == expected
    if required is None:
        assert judged({"spec": new}) == expected


@given(base=VALUES, over=VALUES, long=st.tuples(st.booleans(), st.booleans()))
def test_a_branch_entry_overrides_the_top_level_whichever_way_each_is_written(
    base: tuple[Any, Any], over: tuple[Any, Any], long: tuple[bool, bool]
) -> None:
    def written(value: tuple[Any, Any], mapping: bool) -> Any:
        return {"default": value[1]} if mapping else value[1]

    data = {
        "spec": written(base, long[0]),
        "branches": {
            "dev": {"spec": written(over, long[1])},
            "kept": {"spec": {"required": False}},
        },
    }
    assert judged(data, "dev")["spec"]["auto"] == over[0]
    kept = judged(data, "kept")
    assert (kept["spec"]["auto"], kept["spec_required"]) == (base[0], False)


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"spec": {"auto": True, "default": "auto"}}, "both .?spec.auto.? and .?spec.default"),
        ({"spec": "policy"}, "spec.* must be"),
        ({"spec": {"default": True}}, "spec.default.* must be"),
        ({"spec": {"default": None}}, "spec.default.* must be"),
        ({"spec": ["bugs"]}, "spec.auto"),
        ({"branches": {"dev": {"spec": "never"}}}, "branches.dev.*spec.* must be"),
        (
            {"branches": {"dev": {"spec": {"auto": [], "default": []}}}},
            "branches.dev.*both",
        ),
    ],
)
def test_a_conflicting_or_unknown_spec_is_refused_by_the_gate_and_the_pre_commit_check(
    data: dict[str, Any], said: str
) -> None:
    with pytest.raises(approvals.Refused, match=said):
        approvals.settings(dumped(data))


@pytest.mark.parametrize("bad", [True, False, "never", ["bugs"]])
def test_a_level_spec_off_the_grammar_is_refused(bad: Any) -> None:
    data = {"risk": {"levels": [{"name": "low"}, {"name": "high", "spec": bad}]}}
    with pytest.raises(approvals.Refused, match="spec"):
        approvals.settings(dumped(data))


def table(top: Any, low: Any = None, high: Any = None) -> str:
    def row(name: str, spec: Any, **keys: Any) -> dict[str, Any]:
        return {"name": name, **keys, **({} if spec is None else {"spec": spec})}

    raises = {"label": "risk:high", "when": {"labels": ["risk:high"]}, "merge": "gates"}
    levels = [row("low", low), row("high", high, **raises)]
    data: dict[str, Any] = {"risk": {"levels": levels}}
    if top is not None:
        data["spec"] = top
    return dumped(data)


def covered(policy: str, *labels: str) -> bool:
    issue = {**specced(1, *labels), "author": {"login": "worker"}}
    return approvals.policy_covers(pull(files=("app.py",)), issue, policy)


@pytest.mark.parametrize(
    ("policy", "labels", "expected"),
    [
        # omitted and the legacy `policy` inherit the top level
        (table("auto"), (), True),
        (table("auto", high="policy"), ("risk:high",), True),
        (table("approval"), (), False),
        # a level's own value wins over the top level's
        (table("approval", low="auto"), (), True),
        (table("auto", low="approval"), (), False),
        (table("auto", high="approval"), ("risk:high",), False),
        (table("approval", high="auto"), ("risk:high",), True),
        (table("approval", low="auto"), ("risk:high",), False),
        (table("approval", low=["bug"]), ("kind:bug",), True),
        (table("approval", low=["bug"]), (), False),
        (table("auto", high=["bug"]), ("risk:high", "kind:bug"), True),
        (table("auto", high=["bug"]), ("risk:high",), False),
        (table(["bug"], high="auto"), ("risk:high",), True),
    ],
)
def test_the_levels_a_change_rates_decide_who_approves_its_spec(
    policy: str,
    labels: tuple[str, ...],
    expected: bool,
    writers: list[str],
) -> None:
    assert covered(policy, *labels) is expected


@pytest.mark.parametrize(
    ("high", "critical", "labels", "expected"),
    [
        (["bug"], "auto", (), False),
        (["bug"], "auto", ("kind:bug",), True),
        ("auto", ["bug"], (), False),
        (["bug"], ["follow-up"], ("kind:bug",), False),
    ],
)
def test_a_change_two_levels_rate_needs_both_to_approve_its_spec(
    high: Any,
    critical: Any,
    labels: tuple[str, ...],
    expected: bool,
    writers: list[str],
) -> None:
    levels = [{"name": "low"}] + [
        {"name": name, "when": {"always": True}, "spec": spec}
        for name, spec in (("high", high), ("critical", critical))
    ]
    assert covered(dumped({"spec": "approval", "risk": {"levels": levels}}), *labels) is expected


def test_a_mixed_auto_and_list_spec_from_a_non_writer_says_why_it_is_held(
    writers: list[str],
) -> None:
    levels = [{"name": "low"}] + [
        {"name": name, "when": {"always": True}, "spec": spec}
        for name, spec in (("high", ["bug"]), ("critical", "auto"))
    ]
    policy = dumped({"risk": {"levels": levels}})
    issue = {**specced(1, "kind:bug"), "author": {"login": "stranger"}}
    (line,) = approvals.holds(pull(files=("app.py",)), [issue], policy)
    assert "can't write to the repo" in line


@pytest.mark.parametrize("friction", ["bugs-only", "manual"])
def test_init_at_rung_3_does_not_say_specs_are_auto_under_another_preset(
    repo: Path, friction: str
) -> None:
    done = init(repo, "--rung", "3", "--approval-friction", friction)
    assert done.returncode == 0 and "spec: auto" not in done.stdout, done.stdout


@pytest.mark.parametrize(
    ("spec", "asked"),
    [("auto", "gates"), ("policy", "gates"), ("approval", "go"), (["bug"], "go")],
)
def test_a_rating_read_after_the_spec_asks_a_go_where_the_level_could_have_held_it(
    spec: Any, asked: str
) -> None:
    levels = approvals.levels(table("auto", high=spec))
    assert approvals.merge_for("high", True, levels) == asked


@pytest.mark.parametrize(
    ("low", "expected"), [(None, ["docs/**"]), (["bug"], []), ([{"paths": ["a/*"]}], ["a/*"])]
)
def test_the_paths_a_spec_is_approved_inside_are_the_lowest_levels(
    low: Any, expected: list[str]
) -> None:
    assert approvals.spec_paths(table([{"paths": ["docs/**"]}], low=low)) == expected


def init(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", str(INIT), *args, "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    return tmp_path


def written(repo: Path) -> dict[str, Any]:
    return yaml.safe_load((repo / ".gatekeeper.yml").read_text())


@pytest.mark.parametrize("rung", ["1", "2", "3"])
@pytest.mark.parametrize(
    ("args", "spec"),
    [
        ((), "auto"),
        (("--approval-friction", "low-friction"), "auto"),
        (("--approval-friction", "bugs-only"), ["bug", "follow-up", "sub-issue"]),
        (("--approval-friction", "manual"), "approval"),
    ],
    ids=["default", "low-friction", "bugs-only", "manual"],
)
def test_init_writes_each_friction_preset_and_it_validates(
    repo: Path, rung: str, args: tuple[str, ...], spec: Any
) -> None:
    done = init(repo, "--rung", rung, *args)
    assert done.returncode == 0, done.stderr
    policy = written(repo)
    assert policy["spec"] == spec
    high = {row["name"]: row for row in policy["risk"]["levels"]}.get("high", {})
    if spec == "auto":
        assert (high["label"], high["spec"], high["merge"]) == ("risk:high", "approval", "gates")
    elif rung != "3":
        assert not high
    checked = init(repo, "--rung", rung, "--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_init_below_rung_3_never_loosens_an_existing_policy_unasked(repo: Path) -> None:
    before = "checks:\n  full: make test\n"
    (repo / ".gatekeeper.yml").write_text(before)
    assert init(repo, "--rung", "2").returncode == 0
    assert "spec" not in written(repo)
    assert init(repo, "--rung", "2", "--approval-friction", "low-friction").returncode == 0
    assert written(repo)["spec"] == "auto"


def test_init_at_rung_3_turns_auto_approval_on_where_the_file_sets_no_spec(repo: Path) -> None:
    (repo / ".gatekeeper.yml").write_text("checks:\n  full: make test\n")
    assert init(repo, "--rung", "3").returncode == 0
    assert written(repo)["spec"] == "auto"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("spec: approval\n", "approval"),
        ("spec:\n  auto: [bug]\n", {"auto": ["bug"]}),
        ("spec:\n  required: false\n", {"required": False, "default": "auto"}),
    ],
)
def test_init_keeps_the_spec_a_repo_set(repo: Path, before: str, after: Any) -> None:
    (repo / ".gatekeeper.yml").write_text(before)
    done = init(repo, "--rung", "2", "--approval-friction", "low-friction")
    assert done.returncode == 0, done.stderr
    assert written(repo)["spec"] == after


def test_check_setup_refuses_a_conflicting_spec(repo: Path) -> None:
    (repo / ".gatekeeper.yml").write_text("spec:\n  auto: true\n  default: auto\n")
    checked = init(repo, "--rung", "2", "--check")
    assert checked.returncode == 1 and "spec.default" in checked.stdout
