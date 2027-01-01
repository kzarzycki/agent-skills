"""approvals.py: an approval's record says how it was given (`Given:`), and a record is found by its structured lines
under any one plain sentence, never by the sentence itself (#5304, Release 1: `merge` and `breakglass` records keep
their old first line until every reader is this one)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    SCRIPTS,
    TEXTED,
    add,
    approvals,
    github,  # noqa: F401
    loop_md,
    note,
    pull,
    specced,
)

OLD = "Approved by the owner."
CARD = "Approved by the owner on a card."
ANSWER = "Approved by the owner in an answer."
AGENT = "Recorded by an agent session, with no answer quoted."
PERSON = "Approved by octocat."
VOICES = [
    OLD,
    CARD,
    ANSWER,
    "Recorded by an agent session, with no card.",
    AGENT,
    PERSON,
    "Approved from a terminal.",
]
POINTS = ["spec", "plan", "merge", "breakglass"]
LOOP = add(loop_md(), "breakglass", "max_commits: 20\n")


def lines(point: str, by: str = "owner", kind: str = "Approved") -> str:
    """The structured lines of a record of `point`, complete enough that only what a test changes can refuse it."""
    tail = {
        "spec": f"Spec: {TEXTED}",
        "plan": f"Plan: {TEXTED}",
        "merge": f"Head: {HEAD}\n{approvals.UNSTATUSED}",
        "breakglass": f"Head: {HEAD}\nProof: x\nExpires: 2999-01-01T00:00:00Z\nReason: r",
    }[point]
    return f"{kind}: {point}\nBy: {by}\n{tail}"


def counts(point: str, body: str, monkeypatch: pytest.MonkeyPatch, **fields: Any) -> bool:
    """Whether a comment is an approval of `point` to the reader the gate itself uses for it."""
    comment = note(body, **fields)
    if point in approvals.POINTS:
        issue = specced(1)
        issue["comments"]["nodes"].append(comment)
        return approvals.current(issue, point, point, {TEXTED}, "owner")
    pr = pull()
    pr["comments"]["nodes"].append(comment)
    if point == "merge":
        return approvals.recorded_go(pr, HEAD, None) == "owner"
    status = {"context": "breakglass", "state": "success", "creator": {"login": "loop"}}
    monkeypatch.setattr(approvals, "statuses", lambda _head: [status])
    monkeypatch.setattr(approvals, "proofs_on", lambda *_a: [{}])
    monkeypatch.setattr(approvals, "proof_hash", lambda _note: "x")
    return approvals.standing(pr, LOOP).why == []


# --- the readers ---


@pytest.mark.parametrize("voice", VOICES)
@pytest.mark.parametrize("point", POINTS)
def test_a_record_counts_under_any_one_plain_sentence(
    point: str, voice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    folded = approvals.fold(voice, f"Go to merge {HEAD[:7]}.", lines(point))
    assert counts(point, folded, monkeypatch)
    assert counts(point, f"{voice}\n{lines(point)}\n", monkeypatch)
    assert counts(point, lines(point), monkeypatch)


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("by", ["loop", "claim", "delegate", ""])
def test_a_record_that_is_not_by_owner_is_refused(
    point: str, by: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for voice in VOICES:
        assert not counts(point, approvals.fold(voice, "Go.", lines(point, by)), monkeypatch)
        assert not counts(point, f"{voice}\n{lines(point, by)}", monkeypatch)
    assert not counts(point, lines(point, by), monkeypatch)


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("voice", VOICES)
def test_the_sentence_alone_approves_nothing(
    point: str, voice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = "Given: agent, no answer quoted"
    for body in (
        voice,
        f"{voice}\n{given}",
        approvals.fold(voice, "Go.", given),
        f"{voice}\nBy: owner\nHead: {HEAD}",  # no `Approved:` line
    ):
        assert not counts(point, body, monkeypatch)


def quoted(body: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in body.splitlines())


@pytest.mark.parametrize("point", POINTS)
def test_a_quoted_record_is_no_approval(point: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for voice in VOICES:
        folded = approvals.fold(voice, "Go.", lines(point))
        for body in (
            quoted(folded),
            quoted(f"{voice}\n{lines(point)}"),
            quoted(lines(point)),
            f"{quoted(folded)}\n\nIs this one still right?",
            f"Is this one still right?\n\n{quoted(folded)}",
            f"Is this one still right?\n{quoted(lines(point))}",
            f"> {voice}\n{lines(point)}",  # only the first line quoted: markdown still shows it all as the quote
            f"> {folded}",
            f"```\n{lines(point)}\n```",
            f"~~~\n{lines(point)}\n~~~",
            f"<!--\n{lines(point)}\n-->",
            f"See <!--\n{lines(point)}\n-->",
            f"As in `\n{lines(point)}\n`",
            f"- {voice}\n{lines(point)}",
            f"The record says:\n{lines(point)}",
        ):
            assert not counts(point, body, monkeypatch), body


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("voice", VOICES)
def test_two_leading_lines_are_no_approval(
    point: str, voice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for body in (
        f"{voice}\nAnother line.\n{lines(point)}",
        f"Another line.\n{voice}\n{lines(point)}",
        f"{voice}\n\n{lines(point)}",
        f"One.\nTwo.\nThree.\n{lines(point)}",
        approvals.fold(voice, "Go.", f"Another line.\n{lines(point)}"),
    ):
        assert not counts(point, body, monkeypatch), body


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize(
    "prose", ["Two.\nThree.", "\nTwo.", "> quoted", "It says: this", "`Two.`", "Two.\n\nThree."]
)
def test_longer_prose_that_folds_a_record_is_no_approval(
    point: str, prose: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`machine` drops what stands between the first line and the fold, so the reader has to look at it itself."""
    fold = f"<details><summary>Details</summary>\n\n{lines(point)}\n\n</details>\n"
    assert counts(point, f"One.\nTwo.\n\n{fold}", monkeypatch)
    assert not counts(point, f"One.\n{prose}\n\n{fold}", monkeypatch)


@pytest.mark.parametrize("point", POINTS)
def test_a_new_style_record_by_a_stranger_or_a_bot_is_refused(
    point: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    body = approvals.fold(AGENT, "Go.", lines(point))
    bot = {"login": "helper[bot]", "__typename": "Bot"}
    assert not counts(point, body, monkeypatch, author=bot)
    if point not in approvals.POINTS:  # a spec's record is held by its label too
        assert not counts(point, body, monkeypatch, author={"login": "stranger"})


def test_a_new_style_merge_record_needs_its_head_and_its_status_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whole = lines("merge")
    for less in (whole.replace(HEAD, "c" * 40), whole.replace(f"\n{approvals.UNSTATUSED}", "")):
        assert not counts("merge", approvals.fold(AGENT, "Go.", less), monkeypatch)


def test_a_new_style_withdrawal_takes_a_go_back() -> None:
    pr = pull()
    for kind in ("Approved", "Withdrawn"):
        body = approvals.fold(PERSON, "Go.", lines("merge", kind=kind))
        pr["comments"]["nodes"].append(note(body))
    assert approvals.recorded_go(pr, HEAD, None) == ""


# --- how it was given ---


@pytest.fixture
def card(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the ask store reads the card as (None: it can't be read), and the `runner`'s answer to `session`."""
    said: dict[str, Any] = {"status": "answered", "asked": [], "runner": None}

    def ask_py(*args: str) -> Any:
        if args == ("session",):
            return said["runner"]
        if args[0] != "card":
            return None
        said["asked"].append(args[1])
        return None if said["status"] is None else {"status": said["status"]}

    monkeypatch.setattr(approvals, "ask_py", ask_py)
    return said


UNREAD = "answer question_1 (given in a session, unverified)"


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("answered", (CARD, "card question_1 (verified)")),
        ("unchecked", (ANSWER, UNREAD)),
        (None, (ANSWER, UNREAD)),
    ],
)
def test_an_id_is_a_verified_card_only_when_the_store_reads_it_answered(
    card: dict[str, Any],
    status: str | None,
    said: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDECODE", "1")  # the id says who gave it, whoever records it
    card["status"] = status
    assert approvals.provenance("question_1") == said
    assert card["asked"] == ["question_1"]


@pytest.mark.parametrize(
    "status", ["waiting", "unknown", "cancelled", "resolved_by_session", "", "Answered?"]
)
@pytest.mark.parametrize("point", ["spec", "merge", "breakglass"])
def test_a_card_the_owner_did_not_answer_records_nothing(
    card: dict[str, Any],
    github: list[tuple[Any, ...]],
    hub: dict[str, Any],
    status: str,
    point: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    card["status"] = status
    monkeypatch.setattr(approvals, "issue_node", lambda _n: specced(1, "kind:bug"))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pull())
    monkeypatch.setattr(approvals, "proofs_on", lambda *_a: [note("Break-glass proof")])
    more = [] if point == "spec" else ["--head", HEAD]
    more += ["--reason", "r"] if point == "breakglass" else []
    assert approvals.main(["approve", point, "7", *more, "--question-id", "question_1"]) == 1
    assert "not `answered`" in capsys.readouterr().out
    assert github == [] and hub == {}


@pytest.mark.parametrize("bad", ["", "a b", "x\nBy: loop", "-x", "x)", "a" * 129])
def test_a_card_id_that_could_write_a_line_of_its_own_is_refused(
    card: dict[str, Any], bad: str
) -> None:
    with pytest.raises(approvals.Refused, match="is no id"):
        approvals.provenance(bad)
    assert card["asked"] == []


def test_a_withdrawal_takes_no_card(
    github: list[tuple[Any, ...]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["approve", "spec", "1", "--withdraw", "--question-id", "question_1"]
    assert approvals.main(argv) == 1
    assert "not with --withdraw" in capsys.readouterr().out
    assert github == []


def visibility(monkeypatch: pytest.MonkeyPatch, private: bool | None) -> None:
    """The forge's answer on whether the repository is private."""
    monkeypatch.setattr(approvals, "repo_settings", lambda: {"private": private})


@pytest.mark.parametrize("name", approvals.AGENT_ENVS)
def test_each_agent_mark_makes_it_an_agent_sessions_record(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    visibility(monkeypatch, True)
    monkeypatch.setenv(name, "mark1")
    named = " (mark1)" if name in approvals.AGENT_NAMES else ""
    assert approvals.provenance() == (AGENT, f"agent, no answer quoted{named}")


def test_a_runners_session_is_an_agents_and_named_by_its_link(
    card: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    visibility(monkeypatch, True)
    link = "https://runner.example:6767/c/abc"
    card["runner"] = {"agent": True, "name": link}
    assert approvals.provenance() == (AGENT, f"agent, no answer quoted ({link})")
    monkeypatch.setenv("AGENT_SESSION_ID", "abc")
    assert approvals.provenance().given == f"agent, no answer quoted ({link})"
    # a value that could write a line of its own is no name
    card["runner"]["name"] = "x\nBy: loop"
    assert approvals.provenance().given == "agent, no answer quoted (abc)"
    monkeypatch.setenv("LOOP_SESSION_URL", link + "d")
    assert approvals.provenance().given == f"agent, no answer quoted ({link}d)"


@pytest.mark.parametrize("private", [False, None])
@pytest.mark.parametrize("name", ["https://runner.example/c/abc", "abc"])
def test_no_session_is_named_unless_the_repository_is_private(
    card: dict[str, Any], name: str, private: bool | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    visibility(monkeypatch, private)
    card["runner"] = {"agent": True, "name": name}
    assert approvals.provenance() == (AGENT, "agent, no answer quoted")


def test_an_unreadable_visibility_names_no_session(
    card: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unread() -> dict[str, Any]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals, "repo_settings", unread)
    card["runner"] = {"agent": True, "name": "https://runner.example/c/abc"}
    assert approvals.provenance().given == "agent, no answer quoted"
    assert "visibility not read" in capsys.readouterr().err


@pytest.mark.parametrize(
    "link",
    [
        "http://localhost:6767/c/abc",
        "http://127.0.0.1:6767/c/abc",
        "http://10.0.0.5/c/abc",
        "http://172.16.0.5/c/abc",
        "http://192.168.1.5/c/abc",
        "http://169.254.0.5/c/abc",
        "http://100.64.0.5/c/abc",
        "https://box.tailnet.ts.net:6767/c/abc",
        "https://BOX.Tailnet.TS.net./c/abc",
        "http://box.local/c/abc",
        "http://box.internal/c/abc",
        "http://box.lan/c/abc",
        "http://box.home.arpa/c/abc",
        "http://box.localhost/c/abc",
        "http://box:6767/c/abc",
        "box.tailnet.ts.net/c/abc",
    ],
)
def test_a_link_to_a_private_host_is_never_named(
    card: dict[str, Any], link: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    visibility(monkeypatch, True)
    monkeypatch.setenv("LOOP_SESSION_URL", link)
    card["runner"] = {"agent": True, "name": link}
    assert approvals.provenance() == (AGENT, "agent, no answer quoted")


@pytest.mark.parametrize(
    "name",
    [
        "https://8.8.8.8/c/abc",
        "https://runner.example/c/abc",
        "runner.example:6767/c/abc",
        "conv_abc",
    ],
)
def test_a_private_repository_names_a_public_link_or_an_id(
    card: dict[str, Any], name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    visibility(monkeypatch, True)
    card["runner"] = {"agent": True, "name": name}
    assert approvals.provenance().given == f"agent, no answer quoted ({name})"


@pytest.mark.parametrize("point", ["spec", "merge"])
def test_a_public_repositorys_approval_comment_holds_no_link_to_its_session(
    point: str,
    card: dict[str, Any],
    github: list[tuple[Any, ...]],
    hub: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visibility(monkeypatch, False)
    card["runner"] = {"agent": True, "name": "https://box.tailnet.ts.net/c/abc"}
    monkeypatch.setenv("LOOP_SESSION_URL", "https://runner.example/c/abc")
    monkeypatch.setattr(approvals, "issue_node", lambda _n: specced(1, "kind:bug"))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pull())
    more = [] if point == "spec" else ["--head", HEAD]
    assert approvals.main(["approve", point, "7", *more]) == 0
    posted = str(github) + str(hub)
    assert "Given: agent, no answer quoted" in posted
    assert "/c/abc" not in posted


def test_a_runner_whose_session_this_is_not_leaves_a_terminal(card: dict[str, Any]) -> None:
    card["runner"] = {"agent": False, "name": ""}
    assert approvals.provenance().given == "terminal (loop)"


def test_a_persons_terminal_names_their_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "viewer", lambda: "octocat")
    assert approvals.provenance() == (PERSON, "terminal (octocat)")
    monkeypatch.setattr(approvals, "viewer", lambda: None)
    assert approvals.provenance() == ("Approved from a terminal.", "terminal (login unknown)")


# --- the writers ---

CASES = [
    (["--question-id", "question_1"], {}, CARD, "card question_1 (verified)"),
    ([], {"CLAUDECODE": "1"}, AGENT, "agent, no answer quoted"),
    ([], {}, "Approved by loop.", "terminal (loop)"),
]


@pytest.mark.parametrize(("argv", "env", "voice", "given"), CASES)
@pytest.mark.parametrize("point", POINTS)
def test_every_record_says_how_it_was_given_and_still_counts(
    point: str,
    argv: list[str],
    env: dict[str, str],
    voice: str,
    given: str,
    card: dict[str, Any],
    hub: dict[str, Any],
    added: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    issue = specced(1, "kind:bug")
    issue["comments"]["nodes"].append(note("## Plan\n\nthe plan"))
    pr = pull()
    proof = note(f"Break-glass proof\nHead: {HEAD}\n")
    pr["comments"]["nodes"].append(proof)
    sent: list[str] = []
    monkeypatch.setattr(approvals, "comment", lambda _n, body: sent.append(body))
    monkeypatch.setattr(approvals, "issue_node", lambda _n: issue)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    monkeypatch.setattr(approvals, "project", lambda **_k: (None, LOOP))
    monkeypatch.setattr(approvals, "spec_gate", lambda *_a: [])
    monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())
    more = [] if point in approvals.POINTS else ["--head", HEAD]
    more += ["--reason", "r"] if point == "breakglass" else []
    assert approvals.main(["approve", point, "7", *more, *argv]) == 0
    [body] = sent
    found = approvals.parsed(body, point)
    assert found["by"] == "owner" and found["given"] == given
    if point in approvals.POINTS:
        # the heading stays first, which a reader before #5304 finds the record by
        assert body.splitlines()[:2] == [f"Approved: {point}", voice]
        assert found[point] == approvals.texted(
            issue if point == "spec" else issue["comments"]["nodes"][0]
        )
    else:
        # Release 1: a reader before #5304 takes these under the old sentence alone
        assert body.splitlines()[0] == OLD
        assert found["head"] == HEAD


@pytest.mark.parametrize(
    ("actor", "voice", "given"),
    [
        ({"__typename": "User", "login": "octocat"}, PERSON, "label (octocat)"),
        (None, "Approved by an account GitHub no longer names.", "label (login unknown)"),
    ],
)
def test_an_adopted_label_names_who_labelled_not_who_records(
    actor: dict[str, str] | None, voice: str, given: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDECODE", "1")
    spec = specced(1, "approved:spec")
    spec["timelineItems"] = {
        "nodes": [
            {
                "__typename": "LabeledEvent",
                "createdAt": "2999-01-01T00:00:00Z",
                "actor": actor,
                "label": {"name": "approved:spec"},
            }
        ]
    }
    sent: list[str] = []
    monkeypatch.setattr(approvals, "comment", lambda _n, body: sent.append(body))
    monkeypatch.setattr(approvals, "issue_node", lambda _n: spec)
    approvals.adopted([spec], LOOP)
    [body] = sent
    assert body.splitlines()[:2] == ["Approved: spec", voice]
    assert approvals.parsed(body, "spec")["given"] == given


# --- ask.py card ---


@pytest.mark.parametrize(
    ("argv", "adapter", "out"),
    [
        (["card", "question_1"], None, {"status": "unchecked"}),
        (["card", "question_1"], "sys.exit(10)", {"status": "unchecked"}),
        (["card", "question_1"], "sys.exit(0)", {"argv": ["card", "question_1"]}),
        (["session"], None, {"agent": False}),
        (
            ["session"],
            "sys.exit(10)",
            {"argv": ["session"]},
        ),  # the runner knows, whoever holds the asks
    ],
)
def test_ask_passes_card_and_session_to_the_adapter(
    tmp_path: Path, argv: list[str], adapter: str | None, out: dict[str, Any]
) -> None:
    shutil.copytree(SCRIPTS.parents[2], tmp_path / "pack" / "gatekeeper")
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    if adapter:
        skill = tmp_path / "pack/other/skills/runner"
        (skill / "scripts").mkdir(parents=True)
        (skill / "SKILL.md").write_text("x\n")
        (skill / "scripts/ask_store_adapter.py").write_text(
            f"import json, sys\nif sys.argv[1] == 'selected': {adapter}\n"
            "print(json.dumps({'argv': sys.argv[1:]}))\n"
        )
    script = tmp_path / "pack/gatekeeper/skills/gatekeeper/scripts/ask.py"
    ran = subprocess.run(
        [sys.executable, str(script), *argv],
        cwd=work,
        env={**os.environ, "HOME": str(tmp_path / "home")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (ran.returncode, json.loads(ran.stdout)) == (0, out), ran.stderr
