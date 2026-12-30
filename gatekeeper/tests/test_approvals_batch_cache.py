"""`land` judges each `(commit, words)` once, reads a head's combined runs newest first, and `batch-run` deletes the
refs of the combined commits it replaces (#5734)."""

from typing import Any

import pytest
from approvals_harness import approvals, lands  # noqa: F401
from approvals_repos import git_in
from test_approvals_batch_run import batch  # noqa: F401


def test_one_land_asks_gate_record_once_for_a_commit_and_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, list[str]]] = []

    def gate_record(head: str, words: list[str]) -> int:
        asked.append((head, words))
        print(f"judged {head}")
        return 1

    def land_run(*_args: Any) -> int:
        answers = [approvals.gate_record_once("a", ["x"]) for _ in range(3)]
        assert answers == [(1, "judged a\n")] * 3
        approvals.gate_record_once("a", ["y"])
        approvals.gate_record_once("b", ["x"])
        return 0

    monkeypatch.setattr(approvals, "gate_record", gate_record)
    monkeypatch.setattr(approvals, "land_run", land_run)
    assert approvals.land(None) == 0
    assert asked == [("a", ["x"]), ("a", ["y"]), ("b", ["x"])]
    # the next invocation asks again
    assert approvals.land(None) == 0
    assert len(asked) == 6


def test_an_unreadable_record_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def gate_record(head: str, _words: list[str]) -> int:
        asked.append(head)
        print(f"the record {approvals.UNREADABLE}")
        return 1

    monkeypatch.setattr(approvals, "gate_record", gate_record)
    with approvals.gate_record_scope():
        approvals.gate_record_once("a", [])
        approvals.gate_record_once("a", [])
    assert asked == ["a", "a"]


def member_refs(batch: dict[str, Any], head: str) -> dict[str, str]:
    listed = git_in(
        batch["origin"], "for-each-ref", "--format=%(refname) %(objectname)", "refs/loop/batch"
    )
    return {
        ref: sha
        for ref, sha in (line.split() for line in listed.splitlines())
        if ref.startswith(f"refs/loop/batch/{head}-")
    }


def move_main(batch: dict[str, Any]) -> None:
    """A commit on origin's main dated after every earlier one."""
    work = batch["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    (work / "moved.txt").write_text("moved\n")
    git_in(work, "add", "moved.txt")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("GIT_COMMITTER_DATE", "2090-01-01T00:00:00Z")
        git_in(work, "commit", "-qm", "moved")
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    git_in(work, "fetch", "-q", "origin")


def test_a_rebuilt_batch_deletes_the_refs_it_replaces(batch: dict[str, Any]) -> None:
    heads = batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    first = [member_refs(batch, head) for head in heads]
    (batch["origin"] / "hooks" / "pre-receive").unlink()  # GitHub lets the names be deleted
    move_main(batch)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    for head, old in zip(heads, first):
        now = member_refs(batch, head)
        assert len(now) == 1 and not set(now) & set(old)


def test_the_newest_combined_run_is_judged_first_and_ends_the_search(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    heads = batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    [old] = member_refs(batch, heads[0]).values()
    move_main(batch)
    # origin refuses the delete (the fixture's hook), so both runs stay named
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    both = set(member_refs(batch, heads[0]).values())
    [new] = both - {old}
    judged: list[str] = []
    real = approvals.gate_record

    def gate_record(commit: str, words: list[str]) -> int:
        judged.append(commit)
        return real(commit, words)

    monkeypatch.setattr(approvals, "gate_record", gate_record)
    with approvals.policy_from("main"):
        assert [run["commit"] for run in approvals.combinations(heads[0], "main")] == [new]
        assert judged == [new]
        # a newest run with no pass record falls back to the one before it
        judged.clear()
        monkeypatch.setattr(
            approvals,
            "gate_record",
            lambda commit, words: judged.append(commit) or int(commit == new),
        )
        assert [run["commit"] for run in approvals.combinations(heads[0], "main")] == [old]
        assert judged == [new, old]


@pytest.mark.parametrize("flags", [(), ("--json",)])
def test_landing_a_batch_judges_the_combined_commit_once_for_all_its_members(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]
) -> None:
    batch["open_prs"](7, 8)
    assert batch["command"]("batch-run", "7", "8")[0] == 0
    (batch["origin"] / "hooks" / "pre-receive").unlink()
    judged: list[tuple[str, tuple[str, ...]]] = []
    real = approvals.gate_record

    def gate_record(commit: str, words: list[str]) -> int:
        judged.append((commit, tuple(words)))
        return real(commit, words)

    monkeypatch.setattr(approvals, "gate_record", gate_record)
    code, out = batch["command"]("land", "7", "8", *flags)
    assert (code, batch["merged"]()) == (0, ["7", "8"]), out
    # both heads' own records, and the one combined commit they share
    assert len(judged) == len(set(judged)) == 3


def test_a_later_round_of_one_land_does_not_judge_a_head_again(
    batch: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `--wait` reads each PR's head again every round."""
    batch["open_prs"](7)
    asked: list[str] = []
    monkeypatch.setattr(approvals, "gate_record", lambda head, _words: asked.append(head) or 0)
    with approvals.policy_from("main"), approvals.gate_record_scope():
        assert approvals.head_recorded(batch["pulls"][7])
        assert approvals.head_recorded(batch["pulls"][7])
    assert asked == [batch["pulls"][7]["headRefOid"]]
