---
name: engineering-loop
description: The engineering loop, run for every change that will land as a PR, however small - intent, a spec the owner reads, build, gates, proof, an independent verifier, triage, the pass cap and autonomous landing. Use from the owner's request onward, when working or verifying part of one, or when deciding whether a finding is worth fixing.
metadata:
  requires: "gh>=2.99.0 uv"
---

# Engineering loop

A project turns the loop on with one line in its `AGENTS.md`. From then on every change
that lands as a PR runs it, from the owner's request to the merge: tooling, agent
configuration and files under `~/` too, through the repo that owns them. Each step
prevents a failure, and leaves proof on GitHub that `approvals.py` checks. Size changes who
builds and how long the spec is, never which steps run: a step is skipped only when the
owner asks for that change, and the PR body says so. Where gatekeeper.md sets `loop.required: false`, a
developer whose personal instructions hold the line `Engineering loop: off` works outside
it (the `gatekeeper` skill's policy.md, `required`); no step runs for their changes.

| Step | Prevents |
|---|---|
| **Intent.** File the request as an issue; read it and the code it touches; ask the owner only at a fork, or park the issue for them. | building the wrong thing |
| **Spec.** Written into the intent's issue for the owner, then approved (`approved:spec`, the ready state); the PR closes it, or implements it where the owner signs it off. | a decision the owner never saw |
| **Build.** Workers, or the lead when delegating costs more than it saves, always under the worker's rules. | nothing: the one step that scales |
| **Gates.** On each head, the worker runs only the tests the PR affects: loop.md's `Affected tests:` selection (`approvals.py affected-tests`; lint is the CI `lint` job's, on every push, since a cloud session ran no commit hook), else `mise run test:changed` (worker.md, Gates and push), behind a host gate slot that exports `GATE_JOBS` (Rules, One heavy gate per host slot). No full suite runs on the PR, and no gate of record but the worker's one `local-ci --record` on its final head, which the PR's CI and the verifier read instead of running that command again (A check runs only if it can fail because of the change, R1): without a merge queue the verifier's e2e proof is the last run before the merge; with one, the queue's batch check runs after it, on the merged tree, and only what R6 selects, the unkeyed checks and the cross-change tests with the floor (A check runs only if it can fail because of the change). The nightly runs the full suite (references/check-rules.md, Merge model). | a broken change |
| **Proof.** The spec's Before merge list on the PR branch before review, then its After merge list (checks that need the merged default branch or a deployed environment) after landing: each new result against a reference the code did not produce. | works in tests, not in use |
| **Verify.** A fresh verifier, of the other model family where one is available, up to the cap (The cap). | the author's blind spots |
| **Land**, clean up everything the run created, then report. | a disk full of finished runs |

## What the project states

The loop never names a project's tools. Each step reads a section of one of these
(below, "loop.md § Worktree" means that file's `## Worktree`), and a missing fact is a
question for the owner, not a guess:

| Where | Sections | Read at |
|---|---|---|
| mise tasks (what each does is its `description`: `mise tasks ls`) | when the loop runs them: `test:changed` while iterating, and on each pushed head `approvals.py affected-tests` where loop.md has an `Affected tests:` line (references/adopting.md, Adopting the loop), else `test:changed`; `check`, the full suite, only in the nightly (references/check-rules.md, Merge model); `loop:approvals <build\|merge> [pr]` before building and before merging, `loop:land <pr>` to merge, `setup:dev` on a fresh checkout | Build, Gates, Land |
| `docs/agents/gatekeeper.md` | Policy (the block `approvals.py` reads, below), which nothing else reads | Spec, Gates, Land |
| `docs/agents/loop.md` | Owner; Proof on a branch (bring an instance up, tell it is up, read its log, a step to rerun after a schema or build change); Acceptance references, in order; Approvals (the owner's reasons for the settings, short); Risk criteria (optional, the project's own, in words, which the verifier reads); In use (how to judge a finding); Worktree (create and tear down); Ledger (its path); Verifier checklist. Every value a script reads sits in one fenced `yaml` block under `## Loop settings`: policy.md, Loop settings, has each key, its type, its default and its old line (`Verifier session: reuse or fresh` is read by an agent: Independent verification). Lines no script reads stay prose: `OMP worker profile: <name>`, `Cloud verifier: worker session` and `Standing decisions: <path>` (below). | every step but Gates |
| `docs/agents/issue-tracker.md` | the line `Tracker: GitHub (engineering-loop's github.md)`; Settings (the block `approvals.py`, `labels.py` and `board.py` read, below); Never on GitHub | Intent, Spec, Land |
| `docs/agents/coding-standards.md` | Domain facts | Build, Verify |

loop.md's optional line `Standing decisions: <path>` names a file in the project where the chief of staff writes its rule changes (under `## Chief of staff decisions`); lead.md reads it at the start of each real turn, so a rule change needs no live broadcast.

Every agent reads loop.md on every step, like a system prompt, so it holds only what agents act
on, each with a short reason only where the reason changes a decision. History, undo steps,
evidence and anything this skill already states go in the PR or issue that set the line.

### Settings

The gatekeeper's policy is a fenced `yaml` block under `## Policy` in the project's
`docs/agents/gatekeeper.md`, which only the `gatekeeper` skill's `scripts/gatekeeper.py` reads, so a
team that takes only the gatekeeper writes no loop file; loop.md keeps the prose for people and
agents: why a path is critical, how to judge a finding, the risk criteria in words. Every key, its
type and what it does, the base's copy the gatekeeper reads, the migration from loop.md's
`## Settings` block (still read, with a deprecation line) and issue-tracker.md's own settings
block are in the `gatekeeper` skill's policy.md. The gatekeeper is that skill's
`scripts/gatekeeper.py` (`check build|merge`, `record approval|verdict|checks`,
`land [--wait]`, `report [--json]`): exit 0 allowed, 1 refused, 3 waiting.
`scripts/approvals.py` in the `gatekeeper` skill is its former name, which runs it with today's verbs
(`approve`, `verdict`, `local-ci`) for one release line, so every `approvals.py` command below works
either way. This skill's own `scripts/loop.py` runs the loop's two operations that decide nothing,
`brief` (a verifier pass's brief) and `release` (removes the assignee the loop added).

Before you turn the loop on in a repo or change how it is set up there (the `Affected tests:` line, the token agents use, hooks and drafts, moving a repo onto the rule set), read [references/adopting.md](references/adopting.md).

#### A check runs only if it can fail because of the change

**A check runs only if it can fail because of this change.** A check's result is known, so the check doesn't run, when both hold:

- **Its inputs are identical to a run that passed.** The inputs are the files the check reads (at least the commit's tree; narrower where the project can tell which files a test executes); the check itself, its command and its test set; the base, where the check reads it (an affected-test selection diffs against the base; a merge-queue run tests a merge); and the dependencies and environment: lock files, toolchain pins, the variables gatekeeper.md's `local_ci_env` names, the runner's platform.
- **It is deterministic:** the same inputs give the same result.

A check can fail again on inputs that look identical when it reads something outside them. Each of these breaks the "known" claim, and the rule says what happens instead:

- **The base moved and the check reads it.** The inputs changed, so the check is not known; it runs on what the base's new commits can reach (R6), not in full.
- **Flaky or time-dependent tests** (timeouts under load, the clock, test order). A pass on identical inputs is still reused, since running it again only adds a chance of a red that says nothing about the change. A red is retried once, by R5 (Rules for every role, Flaky tests).
- **Environment-dependent checks** (a host's load, an installed tool that no pin covers). The project either adds the input to the key (`local_ci_env`, a pin) or lists the check as unkeyed.
- **Secrets and network** (a live service, a credential that expires or rotates). Their result depends on the outside world, so a check that reads them is unkeyed: it runs every time its step requires it, and its pass is never reused.

The rule is stated in inputs and results only, so it needs no language or tool. What a project knows about its own checks goes in gatekeeper.md: which files are build inputs (`select.build_inputs` and `checks`), which environment names a check reads (`local_ci_env`), and which checks are unkeyed (`select.unkeyed`).

When the loop can't tell whether a check's inputs changed, it treats them as changed. An affected-test selector that can't tell exactly which tests a change touches runs the narrowest set it can still name, never nothing: a precise selector that can't run (no per-test map, no testmon data, a base git can't resolve) falls back to the next coarser selection, a base to the merge base with the default branch; a test-setup file (a `conftest.py`) runs the tests under its directory; a file a test reads by path runs that test; a file no test names runs its package's or directory's tests; a build input (`select.build_inputs`) runs the whole suite. It selects zero only when `select` puts every changed path in a layer whose checks reach no product test, and says so in one line: `0 selected: <layer>`; the run's record says the same, the narrowed record still keyed `select.checks: none`. A selection over half the suite runs as picked (#1872).

Each derived rule follows from the one above.

- **R1. Once per tree.** Lint is no test set: a PR head always runs lint and format checks on its changed files, with no tests and no build (a lint-only task, a required check that reports on every push, drafts included), and a gate record skips it only when the record shows lint ran on that tree: a record of the tests alone proves no lint, since a cloud session ran no commit hook. About 1 minute of Actions time a push. No test set runs again on a tree it passed on, or on a tree whose difference from it the test set can't read. A pass is a gatekeeper record keyed by tree and command, run in the environment `local_ci_env` fixes (`local-ci --record`, `gate-record`), never a log or status someone wrote. Where: worker (push hook and affected-test run are one run), PR CI on ready, a merge of the base or a reword that changes nothing the tests read, the queue, the verifier, the push run on main after the queue tested that tree.
- **R2. Scope by what the change touches.** A diff that cannot reach the product (agentic layer, skills, docs, CI config outside the gating job) runs no product suite; it runs the checks of the layer it touches (the `checks` entries of `select`). A file `select` doesn't classify counts as a build input, so the product's affected tests run for it. Where: worker, PR CI, queue, the verifier's pass on an instructions change.
- **R3. Affected tests only, selected by what a test executes.** The selector picks tests whose executed files or functions changed, from a per-test map the nightly builds; name matching is the fallback where there is no map. It diffs against the right base (the merge commit's first parent on a PR run). Where: worker, queue, nightly-built map.
- **R4. A fix round runs only what the round's diff reaches.** A test or proof that passed on the previous head and whose inputs the round didn't change is known. The selection for a fix round diffs against the last head its run passed on, not the PR's base. Where: worker fix rounds, the lead's stale-proof check before a pass, the verifier's later passes (acceptance checks and repros the delta reaches, plus every repro still `NOT FIXED`).
- **R5. A red run reruns once, and only after it is read.** A fix since the red: the failed tests plus what the fix reaches (R4), where the changes since the red reselect every failed test. No change since the red (a flake candidate, an infrastructure fault), or a change that misses a failed test: the red run's own selection once, in the same order and environment, since a test that fails only after others passes alone and would look like a flake. Only a failed test the change did not select again, a flake candidate, is a flake, and only when the whole selection runs green (a red run that listed no failed test id has none; a red whole selection is red again, whichever candidates passed): open or update its `Flaky:` issue and count the run green. Red again: the change caused it, and the PR leaves the queue. Never the whole suite again on the same head, never the failed tests alone on an unchanged tree, and never a rerun before the red is read. `approvals.py rerun-tests <failed-tests.json> --red <head> [--base <rev>]` takes the red run's failed test ids, its head and its base, recomputes the selection from them and runs it, saying in one line which case and why. The command is the red head's own `Affected tests:` line, never the base's, since a head behind its base may lack what the base's line names. A rerun that ran no test (the command can't start, the red head has no `Affected tests:` line, the line names a task the head lacks, or loop.md's `Test report:` shows zero tests where the red run had some, after a green exit or in a report the rerun wrote) prints `rerun did not run` and exits 75, never "red again", since it says nothing about the change. A red exit that wrote no report failed before its tests ran, and that is red again. Neither the rerun nor a fix adds a sleep, a wait loop or a retry to the test itself, since a retry hidden in the test turns the one-rerun exception into a permanent mask: a flaky test is fixed under [#1482](https://github.com/kzarzycki/agent-skills/issues/1482), or skipped at its third occurrence (Flaky tests). Where: CI job reruns, the merge queue's red entry, `land`, the nightly's red, the verifier, the flaky retry.
- **R6. The merge queue runs only the cross-change check.** A test that only the PR's diff reaches passed on the PR's head with the same inputs; a test only the base's new commits reach is the base's, not this PR's. The queue runs the `select.unkeyed` checks and the tests that the PR's diff and the rest of the merge (the base's commits since the PR's tested base, the other PRs in the entry) both reach. The floor: a PR in the entry with no record for its tree (R1) of loop.md's `Affected tests:` command, a run of its selected tests (the worker's `affected-tests --record` on its final head), adds its own affected tests (a record of the gate alone proves no test, and without that line every PR's own tests run), so an empty set passes only when every PR has a record. The refusal: a queue run that would run nothing on a PR with no record is refused, the queue merges only on a check its test step sets once it ran its selection, so a path that skips that step merges nothing and says why, and the local queue's `land`, which no queue run tests, refuses a head with no record of that same `Affected tests:` run (`gate-record <head> -- <the narrowed command>`), naming the `affected-tests --record` that makes one; a project with no narrowed run (no `Affected tests:` line, `Gate: full`, `gate_steps`) reads its gate's record (`local-ci --record`) there, since its gate is the run that tests the PR. Without a per-test map it falls back to the entry's affected tests, saying so and why. Batch size, wait time or one PR per entry are the project's, in gatekeeper.md's `land` block (`batch_size`, `batch_wait_seconds`), from which the pack renders the queue's config (`approvals.py queue-config`). Where: GitHub's and Mergify's queue batch check, which runs the commands `approvals.py queue-select [<base>]` prints for the batch checked out at HEAD, one per line, each to pass: the unkeyed checks, then the floor, so a project whose selection is a command rather than a per-test map runs R6 as shipped; it exits 1 with the reason under the refusal above. The local queue runs no test today and stays so.
- **R7. After the merge, only a tree nobody tested runs.** The push run on main skips a commit whose tree the queue already tested; the nightly runs only when main moved since its last green, and then runs the full suite, which stays the guard against what the selector misses. Where: step 9's read of main's push run, the nightly.

A head rated at a level whose gatekeeper.md `levels.<level>.rerun` is on (off by default at every level) merges only on a rerun of its selection where the worker has no control, not on the worker's record (the gatekeeper skill's policy.md, Independent rerun).

How each role applies this rule (the merge model, narrowed mode, `local-ci` records), acceptance checks, the nightly and fixing the gate itself are in [references/check-rules.md](references/check-rules.md): read it before you write or run a spec's acceptance checks, read a nightly red, or change the gate.

### Supporting files and scripts

[coding-standards.md](coding-standards.md) is the generic half of the standards, read
with the project's. Issue states, categories, sizes and board columns are the method's,
in [issues.md](issues.md), so every project's board looks the same; the `github-tracker` skill's github.md
does them on GitHub, and github.md below means that file (a project whose tracker line still
says `engineering-loop's github.md` means the same file). A
`scripts/` path is relative to this skill's folder, not the repo root: in a project that
installs the skill it is under the install, such as
`.agents/skills/engineering-loop/scripts/loop.py`. `<gatekeeper>`, `<github-tracker>` and
`<browsing>` stand for those skills' folders: the first two come in packages the loop's package
pulls in, `browsing` in `engineering`, and each sits wherever the host installed it (`.agents/skills/<skill>/` or, when APM deploys a plugin whole, `.agents/plugins/<plugin>/skills/<skill>/`; `skills/<skill>/` in its plugin under Claude Code). `scripts/_installed.py` is the one lookup every script here uses to find them: read it to add a layout, since a script's own copy would drift. A Claude cloud VM holds only the checkout, whose vendored copy
its pin may keep releases old: there, run the pack's scripts from a clone of its latest release tag, resolved in the
VM at run time (`git ls-remote --tags --refs https://github.com/kzarzycki/agent-skills 'engineering-v*'`, sorted
as versions, which costs no API quota), or of the tag the brief pins on purpose with a `Pack: engineering-vX.Y.Z` line, never a
tag of your own; a cloud brief the host writes says the same. In a checkout of the pack's own repo, run its plugin
folders at the checkout. Run a script from the worktree with `uv run`,
which installs what its inline header declares. `<browsing>/scripts/browse.py` renders a web UI headless, signed in to an Omnigent server when
asked, and screenshots it (worker.md, Report; its docstring has the flags). `scripts/mutate.py` applies
each mutation patch alone, runs the tests and restores the tree, writing a log stamped with the head: the worker
runs it before its report and the verifier in review (verifier.md, Mutation-check the new tests; its
docstring has the log format and exit codes). `scripts/job.py` starts (`start`), inspects (`status`), and stops (`stop`) an agent's long-lived jobs in their own session and process group, recording what it owns (`--record <file>`), holding any `--lock <path>` in a detached guardian until the group and any detached descendants are gone, surviving broken stdout/stderr pipes, and refusing any target listed as `Protected: <target>` (one per line, optional `- ` bullet) in `~/.agents/host.md` (verifier.md, A long or locked run is detached). `<gatekeeper>/scripts/events.py` writes and reads a step's state as a git ref (`emit`, `read`, `wait`, `clear`); the kinds, states, beat intervals and `event.json` fields are in the `gatekeeper` skill's events.md, which a producer or a reader of an event reads first.

### Practice

gatekeeper.md's `practice` names the skill that fills a stage, one key each, such as
`spec: brainstorming`; a stage it does not name runs its default. Either way the stage
produces what this table says:

| Stage | Must produce | Default skill |
|---|---|---|
| Intent | open questions settled, or asked in the issue | `grilling` |
| Spec | the spec in the issue, or linked from it, with acceptance examples as a Before merge and an After merge list and the reference each checks against | `to-spec` |
| Plan, only when gatekeeper.md's `practice` names a `plan` skill | ordered slices, each with its check, as a `## Plan` comment on the issue | none |
| Build | commits on the branch, with `check` green | the worker role |
| Review | findings with path, cost and repro, then the verdict lines | `code-review`, run by the verifier |
| Land | the PR body | `pr` |

Whatever the practice, the issue and the board hold the state, the gates run, the
verifier is a fresh session (Independent verification), and the loop merges. A practice skill's own
merging or state-keeping is overridden, because two writers of one state drift apart.

Before you work on an issue, PR or epic labelled `incubating`, read [references/incubating.md](references/incubating.md).

### Approvals and proof

Only people approve: whoever GitHub lets add the label, or give the go, never a bot, and no setting names who. No agent writes
an approval record, since an agent approving its own work is no approval; where nobody
was asked, the authority is the owner's standing policy in gatekeeper.md, which
`approvals.py` evaluates from the evidence on GitHub. A spec or plan approval is a comment
`uv run <gatekeeper>/scripts/approvals.py approve <spec|plan> <issue>` writes on the
approver's word, tied to the spec's or plan's text by its sha256, so any change to the text
needs approving again, plus the `approved:<point>` label. A person's own label, added
after the text's last edit, is recorded as their approval; a bot's is not. A re-approval says
what changed and minimizes the records it supersedes as outdated. The verifier only gives
the verdict, which `uv run <gatekeeper>/scripts/approvals.py verdict <pr> <report>` posts as a PR
review on the commit it reviewed.

Policy keys, levels and ratings, the go, feature branches, needs-owner, spec changes, the merge queues (local, GitHub, Mergify), `land`, carried verdicts and `required: false`: [references/approvals-and-merge.md](references/approvals-and-merge.md). Read it before you approve, rate, hold or land a change.

## References

| Read | When |
|---|---|
| [references/adopting.md](references/adopting.md) | adopting the loop in a repo, or moving it onto the rule set |
| [references/check-rules.md](references/check-rules.md) | the merge model, narrowed mode, local-ci records, acceptance checks, the nightly, a broken gate |
| [references/approvals-and-merge.md](references/approvals-and-merge.md) | approving, rating, holding or landing a change |
| [references/incubating.md](references/incubating.md) | a project or area marked incubating |
| [references/cloud-worker.md](references/cloud-worker.md) | workers or the verifier run in the cloud |
| [references/long-runs.md](references/long-runs.md) | before a test suite, gate, build or mutation run on a host |
| [references/verifier-routes.md](references/verifier-routes.md) | starting a verifier, or a verifier route is refused |

## Roles

- **Lead** ([lead.md](lead.md)): takes a request to merged PRs, one per story, and
  runs every step above. A session whose brief names no role is the lead, since workers
  and verifiers are given theirs by the brief that starts them.
- **Worker** ([worker.md](worker.md)): implements a piece of the spec, or a list of
  findings, on its own branch. The lead follows it too when it builds itself.
- **One-shot verifier** ([one-shot-verifier.md](one-shot-verifier.md)): a cheap Codex pass over one bundle, built by `scripts/one_shot.py`; read it when starting that pass.
- **Verifier** ([verifier.md](verifier.md)): reviews the PR, drives its instance, and
  leaves the tree as it found it.
- **Proof run** ([proof-run.md](proof-run.md)): the brief the lead sends a child to make a verifier's runs when the host's heavy slot was not free or the verifier's sandbox refused a run; read it when a verifier asks for its runs.

Agents are started, messaged, watched and closed with the `orchestrating-agents` skill,
which picks the backend and holds its rules, reports
and questions as files among them. Inside a worker or
verifier, review angles run as native subagents, never as full harness sessions.

## Where work runs

One rule, for every project, every machine and every role, and the only place placement is stated: role files and briefs point here instead of restating it. All loop work runs in the cloud: the lead, the worker and the verifier, whatever the step. A physical host is used only when the step needs that machine: a device, an Apple build, production or a deploy, host-held secrets or a login, or a repo not allowed in the cloud. Work goes, in this order:

1. To a Claude cloud session: the agent the project's `docs/agents/loop.md` names on its `Cloud worker:` line, else `claude-cloud` (references/cloud-worker.md, Cloud worker), since a cloud session adds only a bridge process to the host. The gate and the verifier run on the same machine as the worker, which shares its checkout and build. The loop.md line `Placement:` sets where the verifier runs: `same machine` (the default when the line is absent), `hosts: <name>, <name>` or `CI`. It replaces the older `Cloud verifier:` and `Verifier hosts:` lines, which keep their meaning where a project still has one; the new line wins. For a host worker the same default means that worker's own host. A worker's machine that can't take the verifier (no Codex login, a PR that needs a Claude verifier) goes to a Codex Cloud thread, then a host.
2. Else to a host that offers the harness the step needs, under the start's capacity check; with `Cloud worker: none` every run starts here. An `agy` (`antigravity-native`) session may run on any agy-capable worker host; on the orchestration host (named in the setup's values file as `hosts.orchestration`) only manager roles may start an `agy` session, and verifiers never start there. Apple-tool host limits and load/`min_mb` capacity guards stay as configured. A `start` in a cloud session without `--host` follows `Placement:`: the first online host it names, and a refusal naming `--host` where it names none, never the host the bridge runs on.
3. A step that needs a particular machine (a production service, a device, an Apple build, a browser login) stays on that machine, and a run the VM is known not to make goes straight to a host.

On a host, the verifier reviews in the worker's own worktree when lead.md step 7's shared-worktree conditions hold, else in a detached worktree of its own; in the cloud and with `Placement: same machine` it already shares the worker's VM.

When a launch fails, for any reason, take the next option on this list: a cloud launch that is refused, whose setup fails twice, or that is out of quota goes to a host (option 2), and a host that refuses, has no capacity or is unreachable passes the run on to the next host. The lead's report says which run went where and why, since a run moved off the cloud loads a host the owner expects to stay free. Never fall back to running the step locally on the host that refused: what a machine accepts is its own configuration, so a refusal is the answer and not an obstacle. If no option is left, stop and report the refusal's text. Which machines may run a project's work is the host's own note (`~/.agents/host.md`), never this rule, which names no machine.

A brief that names a host worktree for a test run says where the code is, not where the run goes: the run still takes the first option above that can make it. A lead's own run takes the cloud route in one call, with no worker or PR needed: commit and push the branch, then orchestrating-agents' `omnigent_agent.py claude-cloud-run [--checkout DIR] -- <command>` (its Omnigent backend has the details), which runs the command in a cloud session on that HEAD, prints the report path and exits with the command's own code; when the cloud route fails it exits 125 and prints why. The engineering pack's PreToolUse hook makes this the default in a Claude Code session on a host with an Omnigent server configured (`RUNNER_SERVER_URL`): in a repo whose loop.md has no `Cloud worker: none` line, it refuses a test or check command (a pytest suite, `mise run check*`/`test*`, `make test`, `npm test`, `cargo test`, `go test`, `local-ci --run`, and the like), naming the `claude-cloud-run` call for it; without a server, which the cloud route needs, it lets the run go ahead and says on one line that it stayed on this machine. The host fallback is the prefix `LOOP_HOST_RUN=<reason>`, which the hook lets through: use it only when `claude-cloud-run` failed, or when the run needs this host (a device, a `host` gate step), and say in the report which run went to the host and why. A child the launcher placed on a host is told to use it, since its placement already chose the host.

Where the orchestration backend is native (no Omnigent), a run's cloud route is orchestrating-agents' `scripts/claude_cloud.py start <task file>`, which pushes the branch and starts the cloud session from any agent's Bash, since a bare `claude --cloud` needs a terminal a subagent lacks. The lead or subagent then waits on the session's results through the branch's PR (`gh pr view`, `gh pr checks`). Where the project's cloud environment is missing, `start` prints one line naming `claude-cloud:setup` and exits 2: the step then runs locally, and the report says so in one line that names `claude-cloud:setup`, since the colleague who has not run it is the one who can fix it.

With a cloud worker, a host makes no gate pass, since the worker's VM already holds the checkout and build and the host's cores run the sessions. No head gets a gate or a CI check before it merges (references/check-rules.md, Merge model), so start no cloud session per head just to make a record. The worker's own session makes one on its final head, the run CI then reads instead of running its checks (worker.md, Report). Beyond that run, a head gets a record only in two cases: a configured `head_proof`, by `local-ci --record --head-proof`, since plain `--record` publishes no proof status and `land` stops at the missing proof before it reads CI; and a `host` step of `gate_steps`, which a cloud worker never runs. For the first, when `local-ci <pr>` on a host finds no pass for the head, have the worker run the command above on that head and push its record, then run `local-ci <pr>` again; never `--run` it, or `--record` it, on the host. A `host` step has its own follow-up, since the worker's retry can't make its pass: `local-ci --record` in the VM leaves it unrun and exits 0 with no pass on the whole gate, so pass the step on a host on that head. A `head_proof` in a project with a host step needs both: `local-ci --record --head-proof` returns with the host step left, before it publishes the proof, and `land` stops at the missing proof before it builds a batch, so neither recovers it. Get the host pass on the PR head first, then publish the proof by running `local-ci --record --head-proof` on that head from a host that can run the steps, since only then does it see no step left. One step stays on the host because no cloud pass can cover it: a `host` step of `gate_steps`. A lead that reaches a host step over SSH runs it through orchestrating-agents' `omnigent_agent.py ssh <host> --why <purpose> -- <command>` and posts the card it prints when the host's SSH check asks the owner to approve (its Omnigent backend, Host steps over SSH).

Unless loop.md's `Cloud worker:` line says `none`, read [references/cloud-worker.md](references/cloud-worker.md) before starting a worker or verifier (who does what, the PR, waiting, proof, the verifier in the worker's VM).

## Rules for every role

- **Choices that change often (models, effort, routes, hosts, budgets) live in YAML config, never in skill code, `.md` prose or environment variables;** AGENTS.md's design rules have the rest.
- **The owner is on the loop, not in it.** They read specs, never code: gates, tests and
  the verifier are the review. Ask them only at a fork that changes what gets built,
  before something hard to undo (deploy, publish, send, spend), for a credential only
  they hold, or at an approval gatekeeper.md's policy requires. A technical fork they can't judge is your call. Run commands yourself; when
  a guard blocks one, ask once for a scoped approval, then propose a narrow allow rule,
  never an interpreter-wide one. While they are away, make the reversible decisions, log
  each in one decision-log issue, wait out a usage limit and resume, and leave a handoff
  (`handoff` skill) when finished or stuck. Never idle: schedule a time-gated check and
  keep working.
- **Owner steps park, they don't block.** A step only the owner can unblock (a GUI
  dialog, a locked screen, a device, a permission prompt or classifier denial, a
  credential, an approval link that expires) is stopped at its first sign, so a hang
  becomes a failure, and whatever it holds (a gate slot, a lock, an instance) is released.
  A tool call held for approval is waiting for the owner, not hung: never make its change by
  another route (REST, another tool, a script), since the approval is the owner's control
  over what agents change and any agent holding a token could step around it. Carry on with
  other work, or, in a session the owner reads, end your turn `USER NEEDED` naming the prompt.
  Comment `Owner step: <the exact action>, unblocks <what>` on its issue or PR, unless an
  `Owner step:` for the same action is already there, since a second copy reads as a second
  ask; add
  `needs-owner`, add a checklist line to the decision-log issue so the owner clears every
  step in one sitting, and move to the next item; ask once, since a retry while they are
  away fails the same way. Before a long or unattended run, try once each owner-only
  prerequisite the queued items need (loop.md § Proof on a branch, the specs' acceptance)
  while the owner can still answer, and check such a precondition before a heavy step
  takes a slot.
- **One heavy gate per host slot.** A test suite, gate, build or mutation run takes the host's slot, so concurrent runs don't starve each other: read [references/long-runs.md](references/long-runs.md) before you start one on a host.

- **Long-lived processes go through `scripts/job.py`.** Every long-lived process any role
  starts (a gate, repro, e2e or proof run, a log stream, a fake service, a build under a
  host lock) starts through `scripts/job.py start` and stops through `scripts/job.py stop
  --record`, never a hand-written `setsid`, `nohup`, or backgrounded shell: it records
  what it owns beside the log, holds any lock in a detached guardian until the whole
  process group and its detached descendants are gone, and refuses protected targets named
  in `~/.agents/host.md` or unrecorded PIDs. See verifier.md, A long or locked run is
  detached, for the full command line.
- **Independent verification.** The verifier is a fresh session, never the author's. It
  is of the other model family when that family is installed, within quota and the
  backend can start it (native starts only its own harness's subagents; Omnigent starts
  either), since it misses different things; otherwise, as for a user with one family installed, a fresh
  session of the same family is the normal path. Verifier route order and switches live in the setup's host config
  (`${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host`: `verifier_routes`, `verifier_routes_off`), and start refusals
  from usage limits or login problems are recorded automatically until the provider's reset time (lead.md's Verifier
  route); a satisfied Gemini verdict lands a change of any risk like a Codex verdict, and a same-family one lands under
  `verifier.same_family` (default `never`, `low`, `high`, or `when_unavailable`, where the verdict's `Routes:` record
  must show every other-family route off or unavailable at verifier start). The PR body names which ran
  (`verifier: same family` for the latter). A PR with code from both families gets a
  verifier for each family's changes where both are available, integration edits
  included; each writes its own report, and the cap counts rounds they share. The family
  is also a hard gate: a same-family verdict lands only as gatekeeper.md's `verifier.same_family`
  allows (default `never`), which the merge gate reads from the review's heading and the PR body's
  `Impl:` signature. loop.md's `Verifier session: reuse` keeps one
  verifier session across a PR's passes (lead.md step 7): it stays independent of the author but
  not fresh, so a project chooses it knowing its costs: the verifier anchors on its own earlier
  findings, the lead's triage replies can persuade it, and its context grows until it compacts. A brief never says who wrote the code or
  why the verifier shares its family: that biases the review. A verifier reviews a pushed
  PR head only, never an untracked helper script, a scratch wrapper or a mid-edit
  snapshot, since a review of what will not land proves nothing about what will: a helper
  worth reviewing is committed on a PR, and the cap counts PR passes only.
- **Reports are files**, sent as a path to whoever started the agent
  (orchestrating-agents, Reports are files).
- **Evidence, not claims.** Report each step's real exit code: a chain's status is its
  last command's. Prove a tooling or config change with a live round trip where it runs,
  and "can't" with a real call. Before saying done, check each item of the owner's
  feedback against what shipped, taking their example as one case of a class.
- **Stop on repeated failure.** Three tool calls in a row failing with the same error,
  even different calls, mean stop and report yourself blocked with the error line. That
  includes a permission classifier that fails closed because its provider is down: every
  retry is a full-context turn.
- **Flaky tests.** The rule's exception for flaky tests (A check runs only if it can fail because of the change). A project's test task retries a failed test once, with its runner's own
  retry option, and prints each test that passed only on the retry; the run is then green.
  Without one, rerun once by R5 (A check runs only if it can fail because of the change): `approvals.py rerun-tests`
  gives the selection, never the whole run again nor the failed tests alone; all green, the run is green, and the report gives each
  command with its exit code. A runner's own retry of a failed test right after it fails, in the same process, stays. Each test that passed on the retry has one open
  `kind:bug` issue titled `Flaky: <test id>`: search the open issues for the id before
  filing, and comment each occurrence on it (head SHA, PR, run, failure line), so two leads find
  the same issue and its comments count the occurrences. An occurrence is its head SHA plus
  the failing run (a CI run's id, else the time the local gate started): a report whose pair
  the issue already has is that occurrence again, not a new one, since two leads reading one
  run would otherwise count it twice toward the third. The third occurrence gets a PR
  from main that skips the test, citing the issue, which stays open
  for the fix ([#1482](https://github.com/kzarzycki/agent-skills/issues/1482)). Neither the rerun nor that fix adds a
  sleep, a wait loop or a retry to the test itself (R5). A test red on both tries is a real failure: run it on main before blaming
  the PR.
  A test that fails only under load usually asserts on wall-clock time: the fix is an injected clock (`now`/`sleep` parameter or fake clock) asserted on its own time, and a real-time wait is bounded only by `timeouts.test` (the `tdd` skill, Tests worth keeping).
- **Known-red tests.** A test red for a reason the PR's diff doesn't explain (it fails the same
  on main, or in a file the change doesn't touch) is skipped, not waived and not listed as an
  expected failure: a list keeps the test running and its cost on every PR, and a waived
  verdict lets the next lead meet the same red. Mark it with its runner's skip that links a new
  issue (pytest: `skip`, or `xfail(run=False)`, with `reason="<why>, #<issue>"`; another runner
  uses its own equivalent), and file that issue, the fix's home, in the same change. The
  nightly's new red (references/check-rules.md, Nightly) gets the same: one PR from main that adds the marker and
  opens the issue. The project's repo check refuses a skip without an issue link, since an
  unlinked skip is a test nobody tracks. A project that keeps an expected-failures list turns
  each entry into a marked skip and drops the list. A skip for an environment (a missing tool,
  an opt-in flag) names it and needs no issue.
- **Land small and soon.** Every PR branches off a freshly fetched `origin/main` and merges
  as soon as its gates pass, because a branch that lives as long as the work behind it goes
  stale against main, and a pile of them cascades on every merge of the base and breaks main when they
  land. An epic lands as one PR per sub-issue, each off main, with no epic or integration
  branch. A sub-issue whose work isn't usable yet lands unexposed, so main stays
  releasable while the epic is half done: wired into no entry point, or behind a flag the
  user docs don't name yet. The sub-issue that exposes it comes last, and documents the
  flag or removes it.
- **One concern per PR.** A change the spec's diff doesn't need (agent config, a skill,
  CI, tooling, an unrelated fix) gets its own PR from main, so it can be reviewed and
  reverted alone. A finding goes on the open PR's branch only when it makes that PR wrong
  or unmergeable: a review blocker or major, a bug the PR introduced, its CI failing, or a
  break on main the PR would cause. Anything else (a minor, an improvement, an adjacent bug
  found on the way) waits for that PR to land and starts from main, because on its branch
  it restarts the PR's review and CI and couples two concerns; chains of follow-up PRs come
  from PRs landing slower than they are produced, and fast landing makes the wait cheap.
  `approvals.py overlap <pr>` (or `overlap --files <path>...` for a story with no PR yet) lists the other open
  PRs into the same base that change a file this one does, with each side's hunk lines and whether the two heads
  merge cleanly (`brief` prints it on stderr), so the lead lands or orders the overlapping ones first.
  Never push to a PR someone else owns, since that rewrites work under its owner: comment
  on it, or wait for it to land and start from main. Before filing an issue or starting a
  fix, search the open issues and PRs of this repo, and of the repo that owns the cause,
  for the symptom (the test id, the error line, the file), since the board's `Build`
  column misses an issue filed an hour ago and agents sharing one account share an
  assignee: comment your evidence on what you find, use it, and don't pause other work
  waiting for it; whoever filed first owns it. An issue an open PR links is taken, so
  the lead opens its draft PR when it cuts the branch (lead.md step 3). A PR another lead
  opened is taken over only on the word of that lead or of whoever started the leads,
  recorded in the PR thread so other leads see the new owner, never because it looks
  idle, since an idle PR may be waiting on CI or on an answer its lead still owns.
- **Stacks are one deep.** Stacking on an unmerged branch is the exception for when
  waiting isn't possible, and only on a PR already in Land (verdict triaged, waiting for
  CI), because a base still in review changes under its stack and every change cascades.
  Its owner moves the stacked PR onto main the moment its base lands, and it lands itself
  with its own `Closes` or `Implements`. Anything else waits, or builds
  on main behind a seam.
- **Revert first.** When main goes red after a merge, or a merged change proves wrong in
  use, the first fix is a revert PR off main, because a revert returns main to a state
  that passed, while a fix forward holds every other merge back and ages every branch. The
  reverted PR's issues reopen with a comment naming the revert, and the fix forward is a
  new change through the loop.
- **Review trail on the PR.** The PR opens as a draft with the branch's first push, and
  every commit after it is pushed. Each verifier pass is posted as a PR review with
  `approvals.py verdict`: one inline comment per finding, labelled `Verifier (<family>),
  pass <n>`, and a summary carrying the verdict. The gate reads these reviews, so the
  review is the verdict. Resolution follows triage, and the verifier never triages: the
  worker resolves only a thread it fixed, reason `ADDRESSED`, replying with the fixing SHA;
  the lead resolves a deferred finding `WONT_FIX`, replying with its triage and the
  issue it waits in, and a rejected one `INVALID`, with the one-line why. The owner may
  override any resolution, and alone dismisses a teammate's `CHANGES_REQUESTED`; an agent
  dismisses one only when the owner asks for that review in the session, quoting the ask
  in the dismissal. A human review follows the same pattern. The PR is marked ready once no core finding (blocker or major)
  is open and the verdict is satisfied, or at the cap under the exception The cap's `Cap:` rule gives, and squashed on merge. The PR keeps a public trail of what was found, fixed and
  iterated, and the project's CI skips draft PRs, so it doesn't run on half-done work:
  the worker's `Affected tests:` selection (`approvals.py affected-tests`, else `mise run test:changed`) on each pushed head is the check while a PR is a draft, and no gate of record runs on a head but the worker's one on its final head (references/check-rules.md, Merge model).
- **Remove, don't append.** Remove a thing as if it never existed. Edit and compress
  rather than append. A process failure or a costly manual step becomes a deterministic
  tool (a script, one call, no judgement). A routine that finds nothing to do succeeds
  silently.
- **Models.** Every agent's model and effort come from configuration, never from code or this file: the flags, then the
  project's `.agents/agents.yml` laid over the setup's `~/.agents/agents.yml`, then the harness's own config (the backend's
  Model and effort section: the format, the `by_size` and `by_risk` entries, and the sources a start prints). The owner edits
  those files when prices, quotas or releases change which model fits a job; a PR `check merge` rates high never gets a
  `by_risk.low` entry. A second Codex pass on a head that already has one is refused at start, naming it (#2870). A launch that fails on
  capacity takes the next placement option (Where work runs); with none left it is retried
  later on the same model (the backend's Model section). When one
  family is out of quota, continue on the other in a fresh session briefed from the run's
  notes, the spec and the PR, never a fork of the old session, since every turn of a fork
  re-reads the whole transcript it copied; revive a stuck or interrupted agent rather than
  restart it.
- **Turns.** A turn the owner reads (not a child's path-only reply) ends with `DONE`,
  `STILL WORKING` or `USER NEEDED`; a `USER NEEDED` line wins over an earlier `DONE`, since an ask
  after it still needs its answer. A status reply opens with a tl;dr: the loop step with
  links to the spec, the PR and the instance, what is blocked, what the owner must do (or
  "nothing"), and each open question restated. A report naming an automation change (skills, hooks,
  settings, task prompts, gatekeeper or board rules) carries its diff: the PR's `/files` link, or,
  outside git, an inline diff logged with `decisions.py log --diff`. Past about 150K tokens of
  context, at a natural break, offer the owner a ready compact command with the summary it should keep.
- **Landing.** Land starts once the last verdict is satisfied and triaged with no core finding open (or, at
  the cap, the exception The cap's `Cap:` rule gives) and
  the ledger is updated; it writes the PR's evidence and runs `approvals.py land <pr> --wait`,
  which marks it ready and lands it with every other landable PR in one batch, with no gate step (references/check-rules.md, Merge model). The PR merges only when the newest
  verdict covers the head that lands, a merge queue's batch check is green where the base has a queue, and, where the
  change's risk level asks a go (Approvals and proof), the owner's go is on that head.
  The verdict's commit is the head itself: any commit after it, a merge of main included,
  needs a verifier pass first, unless the head has the verdict's tree or only takes the base in with no
  hand edit (a clean catch-up, which carries the verdict and the go: references/approvals-and-merge.md, Carried verdicts),
  and a triage or comment is no verdict.

## Triage

Two axes per finding, judged by how the system is used (loop.md § In use), not by what a
hostile input could do. **Path**: core (the happy path a user or the pipeline hits every
run), edge (a real but rare input), theoretical (an input the system never produces, or
an interleaving nobody can trigger). **Cost**: silent (a wrong result, lost data or a leak
that nobody sees) or visible (crash, stale result, usability).

| Path | Silent | Visible |
|---|---|---|
| core | fix now | fix now |
| edge | fix if a one-liner, else fail-fast guard + ledger | ledger |
| theoretical | reject, one line why | reject |

A fail-fast guard is the cheapest thing that turns a silent wrong answer into a loud
refusal at the boundary (an assert on the assumption, a raise naming the ceiling) plus a
`ponytail:` comment. A rejection costs one line in the PR body. A fix that needs a new
mechanism (a lock, a trap, a baseline format), or a finding the brief's repeat count shows reported twice, is a
design change: one design note or ADR naming the class and the one mechanism that replaces the patches, implemented
once, not iterated against the verifier (or the `Cap:` exit). A finding that contradicts the spec may be resolved by correcting the spec.

The ledger (loop.md § Ledger) has one line per entry: what, where, the guard if
any, what would make it matter, and its issue. The lead writes it during triage,
in the fix commit; the verifier reads it first and does not re-report entries.

Everything real the PR leaves unfixed is placed before the report. The test: would
closing the spec's issue without it be dishonest?

- **Yes, it is within the issue's own acceptance:** the issue stays open, the PR says
  `Part of #n` and closes a new sub-issue of #n that holds the part done (`check build`
  refuses a PR with no `Closes`), and a comment on the issue names what remains (a
  comment, since an edit to the spec needs approving again).
- **No, it is outside it** (a ledger entry, or a bug, a flaky test or a problem only the
  owner can fix, `needs-owner`, found outside the spec's diff): a new issue stating
  problem, cause, fix, acceptance and a `Found while #n …` line. It is a native sub-issue
  of the originating issue's epic, or of the originating issue itself when that issue's
  own goal contains it and it has no parent, which makes it an epic
  ([issues.md](issues.md), Epics): the PR then says `Closes #<that issue>`, since an epic stays open
  until its sub-issues are done. Otherwise it stands alone. Attached, it counts toward
  the epic's progress instead of starting a chain of follow-ups the board shows as a flat
  list.
- **Its cause is in another repo** (a shared skill, a tool, a project template): two
  issues. In the repo that owns the cause, a generic one: problem, cause, fix and
  acceptance, the case described so it holds anywhere; when that repo is more public than
  this one, it names none of this project's names, products, customers, tickets or links.
  Here, one for this project's side: what happened, the plan (adopting the fix, a
  workaround meanwhile), and a link to the generic issue. Links point from the less
  public repo to the more public one, never back.

A rejected finding is not real, so it gets no issue.

## The cap

The cap is the gatekeeper's: 3 passes by default (the `gatekeeper` skill, The cap, the one place to
change it), unless the project's gatekeeper.md sets its own with `cap` under `loop` in its policy.
Every other file says "the cap". Pass 1 reviews the PR's full diff; each later pass
up to the cap reviews the diff since the previous report and reruns the acceptance checks and repros the round's diff reaches, plus every repro still `NOT FIXED`. No fix
lands without review: every head that lands has a satisfied verdict on that exact head,
so any commit after the last verdict, a merge of main included, gets a verifier pass of
its own, unless the head has the verdict's tree or only takes the base in with no hand edit
(Approvals and proof). The one exception to the cap rule is the lead's cap
decision below: a head at the cap with majors or minors open, none a blocker, lands under a `Cap:` line, provided
the verdict names no run never made (a `Not run:` line, such as an acceptance line not run): `check merge` refuses that
verdict with a `Cap:` line too, for majors as for minors.

- **The last pass under the cap leaves a blocker or major open:** the lead decides, since
  more passes alone would keep the fix regressing. It picks one of three:
  - Fix the open items and run one pass past the cap, scoped to them. The PR lands on that
    pass's satisfied verdict.
  - Leave the code untouched, file the majors as a follow-up issue (Triage), and put a line
    `Cap: #<follow-up>` in the PR body. That line is the lead's recorded decision: with it
    `check merge` accepts majors open on a pass at the cap or later, and the PR lands on that
    verdict. A blocker still refuses, since it means the change is wrong as it stands, so a
    blocker leaves only the fix or the next option.
  - Park or close the PR.

  The cap adds no risk: the PR's own rating decides whether its merge waits for a go.
- **The last pass under the cap leaves only minor or edge findings open:** ledger them and
  file their issue (Triage), leave the code untouched, and land on the verdict. A verifier may
  write `SATISFIED: no` with minors open (verifier.md says it should not), so record the
  `Cap: #<follow-up>` line in the PR body, naming the issue the minors were filed in: with it
  `check merge` accepts minors open on a pass at the cap or later, as it does majors, and a
  blocker still refuses, as does a verdict with a `Not run:` line (a run never made). Below the cap an
  unsatisfied verdict still sends the PR back for another pass; a satisfied one with minors lands at any pass.
  There is no owner stop.
