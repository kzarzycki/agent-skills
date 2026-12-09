"""#3180: `supervise` watches a repo repo-wide only where the setup has queue duty (`queue_duty`)."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import GitHub, acts, comment, events_of, fleet, omnigent_agent
from test_omnigent_supervise_3195 import RepoGitHub, _issue, loop_account


def watch(og, registry, monkeypatch, queue_duty, polls=3, stall_repos=()):
    """Supervise lead ``a``, whose checkout is o/r, with the given ``queue_duty``."""
    monkeypatch.setattr(omnigent_agent, "PR_STALL_POLL", 0.0)
    monkeypatch.setattr(omnigent_agent, "HEAD_SECONDS", 1e9)
    base.in_checkout(og)
    base.supervised(
        og,
        registry,
        monkeypatch,
        polls,
        notify="cos",
        console=True,
        queue_duty=queue_duty,
        stall_repos=stall_repos,
    )


def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Lead ``a`` owns o/r#12; o/r also has a red nightly, an approved spec and dequeues of #12 (its own),
    #13 and #14 (no lead's, on the same flaky test, so a queue-flake)."""
    registry, og = fleet(tmp_path)
    og.snaps["a"] = {"labels": {"omni.pr": "o/r#12", "omni.role": "lead"}}
    gh = RepoGitHub(monkeypatch)
    gh.issues = [
        _issue(7, "Nightly red since 2026-11-30", labels=()),
        _issue(8, "Spec", labels=("approved:spec",)),
    ]
    gh.comments += [comment(100 + n, n, jobs=(n,)) for n in (12, 13, 14)]
    gh.logs.update({n: base_log("t::flaky") for n in (12, 13, 14)})
    return registry, og, gh


def base_log(*tests: str) -> str:
    from test_omnigent_queue_rejects import log_of

    return log_of(*tests)


def raised(og, registry) -> dict[str, list[str]]:
    kinds = {}
    for e in events_of(registry):
        kinds.setdefault(e["kind"], []).append(e["line"])
    return kinds


@pytest.mark.parametrize("duty", [None, ("o/r",), ("O/R", "x/y")], ids=["unset", "listed", "cased"])
def test_a_repo_with_duty_keeps_every_repo_wide_watch(tmp_path, monkeypatch, duty) -> None:
    registry, og, _ = board(tmp_path, monkeypatch)
    watch(og, registry, monkeypatch, duty)
    kinds = raised(og, registry)
    assert any("#7" in line for line in kinds["nightly-red"])
    assert any("#8" in line for line in kinds["approved-spec"])
    assert len(kinds["queue-flake"]) == 1
    assert sorted(line.split(" left")[0].split("#")[1] for line in kinds["dequeued"]) == [
        "12",
        "13",
        "14",
    ]


@pytest.mark.parametrize("duty", [("x/y",), ()], ids=["other repo", "empty list"])
def test_a_repo_without_duty_raises_only_its_own_leads_prs(tmp_path, monkeypatch, duty) -> None:
    registry, og, _ = board(tmp_path, monkeypatch)
    watch(og, registry, monkeypatch, duty)
    kinds = raised(og, registry)
    for repo_wide in ("nightly-red", "approved-spec", "queue-flake", "queue-rejects"):
        assert repo_wide not in kinds, repo_wide
    assert [line.split(" left")[0] for line in kinds["dequeued"]] == ["o/r#12"]
    assert acts(og, "o/r#13") == [] and acts(og, "o/r#14") == []


def test_stall_repo_names_a_repo_with_duty(tmp_path, monkeypatch) -> None:
    registry, og, _ = board(tmp_path, monkeypatch)
    watch(og, registry, monkeypatch, ("x/y",), stall_repos=("o/r",))
    assert "nightly-red" in raised(og, registry)


def test_pr_stalls_only_reads_the_prs_it_accepts(monkeypatch) -> None:
    from test_omnigent_pr_stall import HOUR, github, pr

    github(monkeypatch, [pr(12), pr(13)])
    asked: list[int] = []

    def only(row: dict) -> bool:
        asked.append(row["number"])
        return row["number"] == 12

    memo: dict = {}
    found = omnigent_agent.pr_stalls("o/r", HOUR, memo, only=only)
    assert [eid.split("#")[1].split(":")[0] for eid, _ in found] == ["12"]
    assert asked == [12, 13] and memo["others"] == [13]
    assert memo["prs"]["12"].get("said") and set(memo["prs"]["13"]) == {
        "head",
        "updated",
        "seen_at",
        "other",
    }
    # 12 is no longer the loop's: it is not read, and its stall memo is dropped for the head the queue watch reads
    monkeypatch.setattr(
        omnigent_agent, "pr_facts", lambda *a, **k: pytest.fail("read a PR not the loop's")
    )
    assert omnigent_agent.pr_stalls("o/r", HOUR, memo, only=lambda row: False) == []
    assert memo["others"] == [12, 13] and all(memo["prs"][k].get("other") for k in ("12", "13"))
    assert "said" not in memo["prs"]["12"] and "clean" not in memo["prs"]["12"]


def test_queue_duty_setting(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("COS_VALUES", raising=False)
    assert omnigent_agent.queue_duty_setting() is None
    values = tmp_path / "cos.yml"
    assert omnigent_agent.VALUES_FILE == values.name
    cases = {
        "direct_idle_minutes: 5\n": None,
        "queue_duty: [o/a, 'o/b']  # mine\n": ("o/a", "o/b"),
        "queue_duty:\n  - o/a\n  - o/b\nregistry: x\n": ("o/a", "o/b"),
        "queue_duty:\n- o/a\nreports_dir: r\n": ("o/a",),
        "queue_duty: []\n": (),
        "queue_duty: [\n  o/a,\n  o/b,  # two\n]\nregistry: x\n": ("o/a", "o/b"),
    }
    for text, want in cases.items():
        values.write_text(text)
        assert omnigent_agent.queue_duty_setting() == want, text
    # what the values file's own loader refuses is refused here too, not read as "no repo has duty"
    for text in (
        "queue_duty:\n",
        "queue_duty: null\n",
        "queue_duty: o/a\n",
        "queue_duty: [o/a, 3]\n",
    ):
        values.write_text(text)
        with pytest.raises(omnigent_agent.Fail, match="queue_duty"):
            omnigent_agent.queue_duty_setting()
    values.write_text("queue_duty: [o/a\n")  # no YAML: refused naming the file
    with pytest.raises(omnigent_agent.Fail, match="cos.yml: not YAML"):
        omnigent_agent.queue_duty_setting()
    monkeypatch.setenv("COS_VALUES", str(tmp_path / "missing.yml"))
    with pytest.raises(omnigent_agent.Fail, match="COS_VALUES"):
        omnigent_agent.queue_duty_setting()


def test_the_supervisor_limits_pr_stalls_to_its_own_prs_without_duty(tmp_path, monkeypatch) -> None:
    registry, og = fleet(tmp_path)
    og.snaps["a"] = {"labels": {"omni.pr": "o/r#12", "omni.role": "lead"}}
    asked: list = []

    def pr_stalls(repo, threshold, memo, now=None, carded=None, only=None):
        asked.append(only)
        return []

    monkeypatch.setattr(omnigent_agent, "pr_stalls", pr_stalls)
    GitHub(monkeypatch)
    loop_account(monkeypatch)
    watch(og, registry, monkeypatch, ("x/y",), polls=2)
    assert (
        asked[0] is not None
        and asked[0]({"number": 12}) is True
        and asked[0]({"number": 13}) is False
    )
    asked.clear()
    watch(og, registry, monkeypatch, None, polls=2)
    assert (
        asked and asked[0] is not None
    )  # unset: every repo has duty, so the loop's own PRs (#3868)


@pytest.mark.parametrize("duty, said", [(None, [5, 7]), (("x/y",), [5])])
def test_check_stalled_lines_of_a_repo_without_duty_are_its_own_leads(
    tmp_path, monkeypatch, duty, said
) -> None:
    from test_omnigent_stalled_sweep import A, Sweeps, line

    registry, og = fleet(tmp_path)
    og.snaps["a"] = {
        "status": "idle",
        "workspace": str(tmp_path),
        "labels": {"omni.pr": "o/r#5", "omni.role": "lead"},
    }
    base.github(monkeypatch, [A])
    monkeypatch.setattr(omnigent_agent, "pr_settled", lambda pr, repo="": None)
    monkeypatch.setattr(omnigent_agent, "STALLED_SECONDS", 0)
    Sweeps(monkeypatch, (1, f"{line(5, A)}\n{line(7, A)}\n"))
    watch(og, registry, monkeypatch, duty, polls=3)
    told = [
        line_
        for line_ in (e["line"] for e in events_of(registry))
        if "check stalled" in line_ or "land" in line_
    ]
    assert sorted(int(t.split("PR #")[1].split()[0]) for t in told if "PR #" in t) == said


@pytest.mark.parametrize("duty, said", [(None, 1), (("x/y",), 0)])
def test_a_blind_check_stalled_is_said_only_for_a_repo_with_duty(
    tmp_path, monkeypatch, duty, said
) -> None:
    from test_omnigent_stalled_sweep import A, Sweeps

    registry, og = fleet(tmp_path)
    og.snaps["a"] = {
        "status": "idle",
        "workspace": str(tmp_path),
        "labels": {"omni.pr": "o/r#5", "omni.role": "lead"},
    }
    base.github(monkeypatch, [A])
    monkeypatch.setattr(omnigent_agent, "pr_settled", lambda pr, repo="": None)
    monkeypatch.setattr(omnigent_agent, "STALLED_SECONDS", 0)
    drift = "gatekeeper.py differs from origin/main's: a PR's own copy would judge it"
    Sweeps(
        monkeypatch,
        (0, f"PR #5 into main is not judged here: {drift}\n1 of 1 open PRs not judged here\n"),
    )
    watch(og, registry, monkeypatch, duty, polls=3)
    blind = [e["line"] for e in events_of(registry) if "judged none" in e["line"]]
    assert len(blind) == said


def test_an_unowned_dequeue_of_a_repo_without_duty_is_logged_once(
    tmp_path, monkeypatch, capsys
) -> None:
    registry, og, _ = board(tmp_path, monkeypatch)
    watch(og, registry, monkeypatch, ("x/y",), polls=4)
    out = capsys.readouterr().out
    assert out.count("no lead of this setup owns it") == 2  # #13 and #14, once each


@pytest.mark.parametrize(
    "flags, file, want",
    [
        ([], None, None),
        ([], "queue_duty: [o/f]\n", ("o/f",)),
        (["--queue-duty", "o/a", "--queue-duty", "o/b"], "queue_duty: [o/f]\n", ("o/a", "o/b")),
        (["--queue-duty", "o/a"], None, ("o/a",)),
    ],
    ids=["unset", "file", "flag-beats-file", "flag"],
)
def test_supervise_takes_queue_duty_from_the_flag_else_the_values_file(
    tmp_path, monkeypatch, flags, file, want
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("COS_VALUES", raising=False)
    if file:
        (tmp_path / "cos.yml").write_text(file)
    seen: dict = {}

    def supervise_registry(*_, **kw):
        seen.update(kw)
        raise SystemExit(0)

    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: base.Leads())  # no host config
    monkeypatch.setattr(omnigent_agent, "supervise_registry", supervise_registry)
    with pytest.raises(SystemExit):
        omnigent_agent.main(["supervise", "--registry", str(tmp_path / "reg"), *flags])
    assert seen["queue_duty"] == want
