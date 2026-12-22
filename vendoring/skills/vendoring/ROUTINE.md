# Pack maintenance routine

Unattended, on a schedule: bring upstream changes into a pack's tuned skills and land
them without a human. Paths are from the repository root, with `<pack>` the pack's
folder. Read the pack's tuning contract (how its overlays are written) first.

The steps are the method. The project's own instructions give its values, one per slot
below, since branch names, gates and landing differ by project. A slot the project leaves
empty is skipped. `<base>` is the remote-tracking ref of the project's default branch as
Setup fetched it (such as `origin/main`), never a local branch: a fetch doesn't move a
local branch, and a stale one reads landed changes as new.

- **Setup**: what a fresh host runs before step 1 (fetch, sync the environment, the tools
  that must be on `PATH`) and the credentials it needs.
- **Blocked marker**: where a stop is recorded, so every later run sees it (an issue
  label, a file).
- **Intake**: the command that runs the tool's `update <pack>`.
- **Branch**: the name of a run's branch.
- **Change record**: what the project wants beside the change before review (an issue, a
  changelog entry, files to restore).
- **Gates**: the commands that all exit 0 before a PR lands.
- **Review**: who checks the ports and how the verdict is recorded.
- **Landing**: what must pass before a merge, the merge command, and how the change is
  released.

## 1. Finish earlier work

In order, and start nothing new while either is open:

- **Blocked:** an open blocked marker means a person has to act. Stop; clearing the
  marker resumes the routine.
- **Open routine PR:** if a PR from a run's branch is open, draft or not, check it out and
  carry it on from the step it stopped at.

A release or a downstream sync PR is not this routine's: a red one never stops intake.

## 2. Intake

From a checkout of `<base>`, run the intake command and branch on its exit code:

- **0 with a clean `git status`:** upstream has nothing new. Stop.
- **0 with changes:** go to step 3.
- **5:** upstream changed tuned skills.
  - For each `artifacts/<pack>-deltas/deltas/<skill>.diff`, port the intent into
    `<pack>/overlays/skills/<skill>/` in the tuned style.
  - Decline instead when the change only restates what the model already does, or
    contradicts a tuning decision.
  - Record each decision in `<pack>/upstream-intake.yml`: the new commit (the second in
    the stop message's `old..new`), and a one-line note on what you took or why not.
  - Rerun until it exits 0.
- **An added skill in the summary** ships untuned. Tune it:
  - copy it to `<pack>/overlays/skills/<name>/` and rewrite it;
  - add its `owned_overlays` entry in `<pack>/upstream.yml`;
  - rerun.
- **2 or 4, when your own edit caused it** (a malformed ledger row, pack tests broken by a
  rewrite): fix it and rerun.
- **4 from a pack test that fails the same on a clean `<base>` checkout:** not the
  routine's to fix. Find or open its issue, rerun with that test left out
  (`PYTEST_ADDOPTS="-k 'not <test name>'"`), and name the test and its issue in the PR
  body.
- **3** (upstream removed or renamed a skill, changed its licence, or collides with an
  owned skill), **or anything you can't fix:** blocked.

A rerun follows the tracked ref, so it may move the lock further. New deltas go through
this step again.

## 3. Branch and draft PR

Create the run's branch from `<base>` (its name stays if the lock moves later), add the
change record, commit everything, new files included, push it, and open a draft PR, so
step 1 resumes an interrupted or blocked run. From here on, every change is a commit that
is pushed. A change to an overlay is followed by a rerun of the intake, and the rerun's
output is committed too.

## 4. Gates

With a clean `git status`, every gate exits 0.

## 5. Independent check

A reviewer with a fresh context that did not write the ports (a subagent or a separate
session) gets:

- the deltas for the whole range: in a clone of upstream, `git diff <old>..<new> --
  <source_path>` for each tuned skill, with `old` and `new` the `source_commit` in
  `<pack>/provenance.yml` at `<base>` and on the run's branch, and `source_path` from its
  `source_mappings`;
- `git diff <base>...HEAD -- <pack>/`;
- the pack's tuning contract.

It checks each delta: its intent is carried, or the decline is sound. No load-bearing
rule is lost from any changed skill, and the ledger rows match. With a blocker the run
can't fix, you're blocked.

## 6. Land

The PR body holds:

- the upstream range;
- each delta's commit subjects and the decision taken;
- the reviewer's verdict;
- the gate exit codes, and any test left out under step 2 with its issue.

When the landing slot's checks pass, merge as it says. If they fail, fix, commit and go
back to step 4; a third failure is blocked. Never bypass the landing rule (an admin merge,
a push to the default branch), since no person reviews what an unattended run lands.

## Blocked

Push the branch if there is one, then set the blocked marker, or update it if it is
already set, with:

- what stopped the run;
- the command output;
- the upstream range and the branch.

Land nothing. Every later run stops at step 1 until a person clears it.
