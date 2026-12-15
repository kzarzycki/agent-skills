# Engineering maintenance routine

Unattended, on a schedule: bring upstream `mattpocock/skills` changes into the
tuned package and land them through the engineering loop without a human. The
routine releases nothing itself: its PR adds a `changelog.d/` entry, and the
Release workflow (`.github/workflows/release.yml`, [RELEASING.md](RELEASING.md))
cuts and tags every package once the merge reaches main. The tuning contract is in
[AGENTS.md](AGENTS.md); read it first.

Setup: `git fetch origin`, then `uv sync --frozen`. The tools in `mise.toml` must be
on `PATH` at their pinned versions; run `mise install` only for those missing (a host
setup script may provide them). The credentials must be able to push a branch, open
and comment on PRs and issues, and add labels in `kzarzycki/agent-skills`; they need
no tag push or merge right, since the merge queue merges and the Release workflow tags.

## 1. Finish earlier work

In order, and start nothing new while either is open:

- **Blocked:** an open `engineering-routine:blocked` issue means a person has to
  act. Stop; closing the issue resumes the routine.
- **Open routine PR:** if a PR from a `claude/engineering-upstream-*` branch (or an
  older `engineering-upstream/*` one) is open, draft or not, check it out and carry it
  on from the step it stopped at.

A release, a tag check or a consumer-sync PR is not this routine's: a red one never
stops intake.

## 2. Intake

From a fresh `origin/main`, run `mise run vendor-engineering` and branch on its
exit code:

- **0 with a clean `git status`:** upstream has nothing new. Stop.
- **0 with changes:** go to step 3.
- **5:** upstream changed tuned skills.
  - For each `artifacts/engineering-deltas/deltas/<skill>.diff`, port the intent into
    `overlays/skills/<skill>/` in the tuned style.
  - Decline instead when the change only restates what the model already does, or
    contradicts a tuning decision.
  - Record each decision in `upstream-intake.yml`: the new commit (the second in the
    stop message's `old..new`), and a one-line note on what you took or why not.
  - Rerun until it exits 0.
- **An added skill in the summary** ships untuned. Tune it:
  - copy it to `overlays/skills/<name>/` and rewrite it;
  - add its `owned_overlays` entry;
  - rerun.
- **2 or 4, when your own edit caused it** (a malformed ledger row, package tests broken
  by a rewrite): fix it and rerun.
- **4 from a package test that fails the same on a clean `origin/main` checkout:** not
  the routine's to fix. Find or open its issue (Triage in engineering-loop), rerun with
  that test left out (`PYTEST_ADDOPTS="-k 'not <test name>'"`), and name the test and
  its issue in the PR body.
- **3** (upstream removed or renamed a skill, changed its licence, or collides with an
  owned skill), **or anything you can't fix:** blocked.

A rerun follows upstream `main`, so it may move the lock further. New deltas go
through this step again.

## 3. Issue, branch and draft PR

Open one issue, `kind:chore`, `area:engineering` and a size, whose body is a spec in
the `to-spec` shape naming the upstream range and the changed skills (`.gatekeeper.yml`
approves it by policy unless its risk rule holds it for the owner). Create the branch
`claude/engineering-upstream-<new upstream short sha>` from `origin/main` (the name stays
if the lock moves later), commit everything, new files included, push it, and open a
draft PR that closes the issue, so step 1 resumes an interrupted or blocked run. From
here on, every change is a commit that is pushed. A change to an overlay is followed by
a rerun of `mise run vendor-engineering`, and the rerun's output is committed too.

The intake still bumps `engineering/apm.yml`, `engineering/.claude-plugin/plugin.json`
and `engineering/tests/consumer/apm.yml` when skills change; restore those three from
`origin/main` before committing, since the lockstep release sets every package's version
and a version moved here would drift from its siblings. Add the PR's entry as
`changelog.d/<issue>.md` ([changelog.d/README.md](changelog.d/README.md)): the upstream
range, and each ported or declined delta in a few words.

## 4. Gates

With a clean `git status`, these all exit 0: `mise run vendor-engineering-check`,
`mise run test-engineering-package`, `git diff --check origin/main...HEAD`, and, on the
final head, the repo's affected tests with their record (`uv run
gatekeeper/skills/gatekeeper/scripts/approvals.py affected-tests --record`). No full suite
runs on the PR: the nightly runs it.

## 5. Independent verification

A verifier with a fresh context that did not write the ports, started as
engineering-loop says, gets:

- the deltas for the whole range: in a clone of upstream, `git diff <old>..<new> --
  <source_path>` for each tuned skill, with `old` and `new` the `source_commit` in
  `engineering/provenance.yml` on main and on the branch, and `source_path` from its
  `source_mappings`;
- `git diff origin/main...HEAD -- engineering/`;
- `engineering/AGENTS.md`.

It checks each delta: its intent is carried, or the decline is sound. No load-bearing
rule is lost from any changed skill, and the ledger rows match. Its verdict is posted
with `approvals.py verdict`. Fixes, passes and the cap follow engineering-loop (The cap);
past the cap with a blocker open, you're blocked.

## 6. Land

Write the PR body with the `pr` skill. It holds:

- the upstream range;
- each delta's commit subjects and the decision taken;
- the verifier's verdict;
- the gate exit codes, and any test left out under step 2 with its issue.

Then run `uv run gatekeeper/skills/gatekeeper/scripts/approvals.py land <pr> --wait`: it
marks the PR ready, and the merge queue tests and squash-merges it. A refusal or an
eviction names what is missing: fix it, commit and go back to step 4; a third failure is
blocked. Never use `gh pr merge` or `--admin`, and never push to main. The Release
workflow releases the merged entry on its own.

## Blocked

Push the branch if there is one, then open or update one issue labelled
`engineering-routine:blocked`, creating the label if it's missing. Include:

- what stopped the run;
- the command output;
- the upstream range and the branch.

Land nothing. Every later run stops at step 1 until a person closes the issue.
