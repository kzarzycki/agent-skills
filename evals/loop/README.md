# Loop eval

A paired, end-to-end eval of the engineering loop: the same real issue, run by two versions of the pack (OLD and
NEW), each in its own private scratch mirror of the issue's repo, from the filed issue to a merged PR. The plan it
implements, with the owner's decisions behind it, is the eval plan the harness was built from; this file is how to
run it.

## Commands

- `mise run eval-loop --old <ref> --new <ref> --cases <set> [--seeds N] [--run-id ID] [--parallel N]`: provision,
  run, collect, score and write the scorecard. `--parallel` caps the cases run at once (both arms of a case always
  run side by side), since every arm runs a lead and its verifiers on this host. A `<ref>` is any git ref of this repo (a tag such as
  `engineering-v0.37.0-alpha.1`). A `<set>` is a name under `sets/`, a set file's path, a case file's path or a
  folder of case files.
- `mise run eval-loop-teardown --run-id ID`: deletes the run's mirrors. Without the `delete_repo` scope on the gh
  token it deletes nothing, lists them and exits 2 (`gh auth refresh -s delete_repo` adds the scope).
- `uv run python evals/loop/eval_loop.py sweep`: lists every mirror of every run, oldest first.
- `uv run python evals/loop/eval_loop.py collect|score --run-id ID`: collect again or score again, after a fix to a
  collector or scorer.
- `uv run python evals/loop/eval_loop.py case-add --repo <owner/name> --issue <n> --pr <n> --size XS|S|M|cap
  --hidden-command '<cmd>' [--regression-command '<cmd>'] [--out <dir>]`: writes a case file from a merged fix and
  checks that its hidden checks pass on the real fix and fail on the base.

Each run keeps its files under `runs_dir` (`config.yml`, default `~/.cache/loop-evals/<run id>/`): `run.json`, one
folder per case and arm with the mirror's clone (the lead's workspace), the brief, the lead's report, the
supervisor's log, `collected.json` and the hidden-check logs, then `scorecard.md` and `scorecard.json`.

## What one arm does

1. **Mirror.** A private repo under the owner's account, `loop-eval-<case>-<arm>-<run>-s<seed>`, with the case
   repo's history up to the base commit (the fix's parent) as `main`, and its labels.
2. **Pack.** Every package of the pack pinned at the arm's ref in the mirror's `apm.yml` and installed with the
   project's own `agent-sync` task (else `apm install`), committed and pushed. Engineering's own pins on its sibling
   packages are semver ranges, which resolve to the newest released tag rather than the arm's commit, so each
   package is pinned at the root and the lock is checked: an entry resolved to another commit fails the arm.
3. **Issue.** The case's issue text, filed as issue #1 with no label: the loop takes it from intent.
4. **Lead.** Started through the arm's own `omnigent_agent.py start --top-level --role lead` in the mirror's clone,
   with the arm's own `supervise` following it. Both arms get the same brief (`BRIEF` in `eval_loop.py`).
5. **Owner stand-in.** Every `poll_seconds` the harness looks at the lead as its owner would: it answers an open
   card with its first option (the loop puts its recommendation first), accepts a held tool call, and answers a
   `USER NEEDED` turn with an approval comment on the issue. It approves nothing the lead did not ask for. Each
   answer counts in the scorecard's `owner_answers`.
6. **End.** The lead's report or a `DONE` ending, a `PARKED` one, the wall cap, the owner-answer cap, or 80% of the
   burn limit over its window (`limits` in `config.yml`).
7. **Collect.** The mirror's issues and PRs (comments, timeline, commits, reviews), the loop's event refs, and every
   session of the arm (the lead's tree, plus any session made since the arm started that names the mirror) with
   its transcript and usage. Then the arm's sessions are reaped.

## Scores

- **Process adherence** (`score.py`, deterministic): a spec on the issue; approved before the first PR where the
  project needs the owner's approval; gate runs at most once per pushed head (read from the mirror's
  `refs/loop/gate/` records and gate events, which the harness snapshots every poll since `land` deletes them, and
  from the transcripts only when it saw none); no whole-suite command outside the
  gate; a verifier of another family than the author; the pass cap; every merge through `land`; every lead turn
  ending valid, with a parseable `Waits:` line; no home path, email or private term on the forge.
- **Outcome:** the hidden checks (the fix PR's own test files laid over the landed head, then the case's command);
  the case's regression command on the same head; a blind judge of the other family (`judge.agent`) scoring each
  arm's diff against the real fix, with the arms shuffled as A and B by the seed.
- **Cost:** dollars and tokens over the arm's session trees, sessions, wall time, verifier passes, owner answers.
- **Verdict** (the plan's rule): NEW is accepted when it is no worse on adherence and within noise or better on the
  hidden checks. Noise is the spread between seeds, so a one-seed run reads a lower hidden-check rate as
  `undecided`.

`scorecard.json` carries `schema`; a later run compares by check name, and the number moves when a check's meaning
changes.

## Cases

A case file (`cases/<id>.yml`) holds the repo, the issue's text, the fix PR, the base and fix commits, the hidden
checks with the result of their validation, known review findings, private terms the forge must not show, and
per-case scoring (`full_suite`: the commands that run the project's whole suite). Cases of public repos live in
`cases/`. Cases of private repos (issue text, code, findings) live in a private case repo and are named by path
(`--cases <path to its set file>`); nothing from them is committed here.

## Guards

- Real project repos are read-only: the harness only clones them, and the brief tells the lead to write to no repo
  but its mirror.
- Mirrors are private and deleted after scoring (`teardown`); `sweep` finds any a crashed run left behind.
- The harness merges nothing; merges happen only inside the mirrors, by the loop under test.
