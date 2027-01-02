# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.254 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.253 - 2027-01-02

- gatekeeper: preserve `passed` environment variables (such as `LOOP_RERUN`) in `sets` and `command` on the `select.checks` branch of `narrowed_gate`, keeping `{variable}={base}` first so `narrowed_base()` stays intact and rerun records do not collide with non-rerun records (#5859).

## 0.37.252 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.251 - 2027-01-02

- `ensure_worktree_packs()` bootstraps missing deployed pack files pinned by `apm.lock.yaml` in fresh worktrees or cloud checkouts before `local-ci` runs and records step proofs, copying matching files from a sibling linked worktree when available or falling back to the repo's install script / `apm install --frozen`, and `loop-refs.yml` drops `--depth=1` from parentless commit fetches so shared repositories stay non-shallow (#5834).

## 0.37.250 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.249 - 2027-01-01

- Extended `hygiene_report.py` and `hygiene-report.yml` with Goal/Standing Promise charter parsing, explicit 4-state measurement classification (`green`, `near-limit`, `red`, and `unknown` — missing, unproven, fake-only, future-dated, stale, or errored checks are never `green`), non-blocking `unowned` reporting, `.agents/hygiene-measurements.json` / `hygiene.measurements_file` discovery, and `--wake-plan` / `--wake` one-message team wake planning and hook-driven dispatch with restart handoff when a team session is gone (#5781).

## 0.37.248 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.247 - 2027-01-01

- Wired closing-issue parent checks (`PAR-001` warning via `hygiene_report.check_closing_issue_parent`) into `pr_lint.py`, `gatekeeper.py lint-pr`, and `check merge`, and fixed `hygiene_report.py` multi-word bold/underscore label stops, heading field stops, and `+` bullet coverage (#5796).

## 0.37.246 - 2027-01-01

- Added `hygiene` policy section (`triage_inbox`, `goals`, `teams`, stale/sub-issue thresholds) and deterministic nightly backlog & PR hygiene report (`hygiene_report.py`, including `--check-pr` closing-issue parent verification and GitHub issue body size capping) (#5777, #5778).

## 0.37.245 - 2027-01-01

- `checks.steps[].paths` now supports negated exclusion globs (`!<glob>`), allowing exclusion-only and combined include + exclude step input matching validated by `check policy` and reflected in `inputs_key` pass reuse; `risk`, `bot_lanes`, and `issue_lint` now provide built-in defaults when omitted from `.gatekeeper.yml` while preserving explicit overrides (#5776).

## 0.37.244 - 2027-01-01

- **A one-way change waits for an approver's explicit yes, and no approval needs a card** (#5774). A PR whose body says
  `**Door:** one-way`, or whose newest verifier report says `Door: one-way` (a new line beside `Risk:`), rates `critical`
  with no label, and `check merge` and `land` wait for a yes to this PR on exactly its head, quoting the question, the
  person's own answer and who gave it. A delegation (`under a delegation`, `covered by`), a link alone, a no, a go
  carried from another head, and an id that already approved another PR or issue are refused. **This is on for every PR a
  person opens**: a PR that says `one-way` today needs the yes before it lands.
- `approve` takes `--question`, `--answer` and `--answered-by` on every point, so a person's answer in any tool, a clicked
  option included, is an approval with no id. `--question-id` stays, for a tool that has an id.
- Records name what an approval was given on: a card only when an adapter verified it, else an answer or a message
  (`answer <id> (given in a session, unverified)`), and `agent, no answer quoted` in place of `agent, no card`.
- An adapter of the forge port gains `comments_holding`. A verifier's pending review is no longer read as a verdict.

## 0.37.243 - 2027-01-01

- **Every PR says its `Door`, and one linter reads a PR's text** (#5775): `gatekeeper.py lint-pr` (`pr_lint.py`) checks a
  PR body beside `lint-issue`, and `check merge`, `land` and `check ready` ask the same function. A PR whose `**Door:**`
  is missing, empty, the template's placeholder, contradictory or neither `two-way` nor `one-way` is refused, with the
  line to write. **This is on by default on upgrade**: add `**Door:** two-way` or `**Door:** one-way` to open PRs, or set
  `pr_lint: {mode: warn}` (or `off`) in `.gatekeeper.yml` once every pack that reads it is this release or newer, since
  an older one refuses a section it doesn't know. Bots' PRs and PRs of a `bot_lanes` entry with `branch` are exempt;
  `pr_lint.exempt_bots` narrows the bots. The `## Evidence` check moved there and now reads a body
  GitHub's web editor saved with CRLF line ends, and a bad `Spec deviations:` line is now also a warning at merge.
  `issue_lint`'s keys are unchanged.

## 0.37.242 - 2026-12-31

- Reading an Actions job log no longer fails on a log holding terminal escape sequences under `gh` 2.108 and later: it passes `--allow-escape-sequences`, and drops it for an older `gh` that does not know it (#5768).

## 0.37.241 - 2026-12-31

- The `approvals.py` tests no longer fail when `main` moves on `gatekeeper.py` while they run: the test harness reads the scripts under test as current, and the script's own staleness warning is unchanged (#5763).

## 0.37.240 - 2026-12-31

- A check whose command has exited no longer waits for a process it left running until `timeouts.run`, or for ever with
  none set: `local-ci`, `affected-tests` and `shards --record` give it 5 seconds, name it on stderr, kill it and
  report the command's own exit code, never a timeout. A service a step starts for later
  steps is ended too: start it outside the gate (#5723).

## 0.37.239 - 2026-12-31

- `gate-record`, `check merge`, `record verdict` and `land` list origin's gate records once per evaluation and read them
  through one `git cat-file --batch`, in place of a listing per step and a git process per record; `record verdict` and
  `approve merge` judge the PR once, the hand-over to Mergify reusing that answer (#5747).

## 0.37.238 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.237 - 2026-12-30

- `land` judges each commit's pass record once per invocation and reads a head's combined runs newest first, stopping
  at the first that holds; a green `batch-run` deletes the member refs of the combined commits it replaces (#5734).

## 0.37.236 - 2026-12-30

- `.gatekeeper.yml` takes one `spec` grammar (`auto`, `approval` or a list of spec classes) at the top level, under `branches:` and on each `risk.levels[]` row, where omitting it takes the top level's; a level's list also asks `go` for a rating read after the spec, as `approval` does. `spec.auto` and a level's `spec: policy` are still read; `spec.auto` with `spec.default` is refused. Releases before this one refuse the new spellings (#5711).
- `init.py --approval-friction low-friction|bugs-only|manual` picks who approves a spec; a new file gets `low-friction` (`spec: auto`, a `high` level asking an approval) (#5711).

## 0.37.235 - 2026-12-30

- `lint-issue` warns (`INT-003`) on an issue title that opens with no imperative verb; `Flaky:` and `Nightly red` titles are exempt (#5709).

## 0.37.234 - 2026-12-30

- `init.py --rung 3` now scaffolds `spec.auto: true`, and a `high` level that asks the spec an approval and the merge its gates (`spec: approval`, `merge: gates`, was `merge: go`), with `low` at `spec: policy`. Keys a repo already sets are unchanged; rerunning it on a repo that sets no `spec.auto` turns it on (#5708).

## 0.37.233 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.232 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.231 - 2026-12-29

- `approve` no longer names the agent session in an approval comment's `Given:` line on a repository the forge does not say is private, nor by a link to a private or tailnet host on any repository (#5680): the line is `agent, no card`.

## 0.37.230 - 2026-12-29

- `land` posts one timing entry on each PR it lands, before it deletes the PR's records (#5659): when the PR was opened and merged, each verdict, each gate step run (runner, anonymous host id, seconds, queue wait and result, failed runs and reruns included) and when the last proof arrived. Each run is pushed as its own `refs/loop/run/` ref (a `loop-run/` branch where only branches can be pushed), which needs no collector; a landed PR's run refs are deleted, and others after 30 days.

## 0.37.229 - 2026-12-29

- `batch-run` in a shallow clone deepens until the base's tip and every member head share history, so a PR forked further back than the clone's depth no longer fails with `refusing to merge unrelated histories` (#5665).

## 0.37.228 - 2026-12-29

- `batch-run <pr>...` proves several waiting PRs with one gate run on their combination: the heads are merged onto
  the base's tip (a conflicting one left out by name), steps and affected tests run once, and `land` takes that record
  only when every PR in it lands together or is already on the base. A red run records nothing and runs the two halves
  separately (#5658).

## 0.37.227 - 2026-12-28

- A PR on a `verifier: tag-pin` lane that fails the proof now says on stderr which condition failed: the file, lock key, pin, tag commit, file hash or subset selection. Which PRs pass is unchanged (#5650).

## 0.37.226 - 2026-12-28

- **Approvals: `--reason` is recorded, and a standing instruction covers merges (#5619).** `record approval
  spec|plan|merge --reason <line>` is written after the record's `Given:` value; it was accepted and dropped. The loop,
  gatekeeper and chief of staff now state one rule: an approval is the owner's word, for one change or in advance for
  many, and a standing instruction covers what its words cover, critical-risk merges included.

## 0.37.225 - 2026-12-28

- An explicit `bot_lanes.<login>.waive`, `[]` included, now replaces the default waivers of a `verifier: tag-pin`
  lane, so a project can require a linked issue or `## Evidence` there; a lane that omits `waive` still waives both (#5639).

## 0.37.224 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.223 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.222 - 2026-12-28

- gatekeeper: a pack bump whose `apm.lock.yaml` has indirect pack packages (apm's `depth` and `resolved_by`) can now be proven a tag pin, and a failed or empty read of the pack's repository is said on stderr instead of showing only as a missing verifier review (#5626).

## 0.37.221 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.220 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.219 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.218 - 2026-12-27

- perf(gatekeeper): disable hooks (-c core.hooksPath=/dev/null) and reuse one detached worktree per base commit in select_picks() (#5600).

## 0.37.217 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.216 - 2026-12-27

- Perf: skip redundant `git fetch` in `read_record()`, `reruns()`, `input_candidates()`, and `record_held()` when the record commit is already local (`git cat-file -e`), batch-fetch missing commits in `reruns()`, and reuse `record_listing()` within a single `check` or `land` round while invalidating on writes/deletes and refreshing across `land --wait` poll rounds (#5583).

## 0.37.215 - 2026-12-27

- Fix `gate_plan()` so a non-stepped policy's narrowed `checks.changed` run only matches `select.unkeyed` against the narrowed command (not `checks.full`), and update `test_run_prefix_unset_local_ci_records_with_no_wait` for the recorded `runner` field (#5579).

## 0.37.214 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.213 - 2026-12-27

- `gatekeeper.py` now line-buffers stdout/stderr, flushes stdout before post-land sweeps, skips `sweep_records()` and `sweep_upgrade()` on refused `land`, and bounds sweep CPU/subprocess cost by hoisting `forge()`, listing each tree once in `live_input_keys()`, reading record commit bodies in one `git for-each-ref`, short-circuiting `upgrade_sweep()` on `SWEPT`, and batching ref deletes (#5556).

## 0.37.212 - 2026-12-27

- gatekeeper: cache parsed policy YAML blocks in `block()` (bounded `lru_cache(maxsize=64)` with deep-copy isolation) and build `yaml12()` on `yaml.CSafeLoader` when libyaml is available (#5555).

## 0.37.211 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.210 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.209 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.208 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.207 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.206 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.205 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.204 - 2026-12-27

- gatekeeper: `ask.py` now delegates plugin-cache and sibling-skill discovery to `_installed.py` (`in_tree_folders`/`cached_folders`) instead of duplicating the `~/.claude/plugins/cache` lookup inline (#4770).

## 0.37.203 - 2026-12-27

- gatekeeper: `pre_land_run()` now ensures pinned deployed pack files listed in `apm.lock.yaml` are present in the throwaway `batch_tree` worktree before running `land.pre_land` (copying matching pinned files and `apm_modules` from the caller checkout when locks match, else installing via the repo's install script or `apm install --frozen`), so `skills: installed` repos whose `post-checkout` hook skips under `CI=true` no longer fail `pre_land` while repos without `apm.lock.yaml` or with committed skills remain unaffected (#5474).

## 0.37.202 - 2026-12-26

- gatekeeper: `precommit_hook_line()` now honors `default_install_hook_types` in `.pre-commit-config.yaml`, checking every configured hook under `git rev-parse --git-path hooks/<type>` and running plain `pre-commit install` when any is missing while preserving the `PRECOMMIT_INSTALL` fallback when the key is absent or invalid (#5471).
- gatekeeper: `gate-record`, `origin_pass` (`write-pending`), and `ran_pass`/`step_pass` (`reusable`) now fall back to an exact-tree pass record on `held` for steps with `paths` when no record matches the current `inputs_key()`, so upgrading the `inputs_key()` formula no longer invalidates sound exact-tree records on open PRs while `inputs_key()` continues to govern cross-tree reuse; `drop_records` also preserves any open PR's exact-tree record even if its `Inputs:` key is legacy or another PR with the same tree lands (#5473).

## 0.37.201 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.200 - 2026-12-26

- gatekeeper: `local-ci` lists the largest stale ignored build directories (and free disk space) before refusing on `checks.not_ready_exit`, keeping local paths out of GitHub commit statuses (#952).
- Shorten `land_wait` in `test_land_wait_ceiling_asks_the_owner` to `6 * POLL` (matching `batch_wait`) instead of simulating two hours of real git polling, eliminating the 60 s timeout flake under load (#4728).
- gatekeeper: `boarded()` fallback message names the highest level label present on the PR instead of printing `None` when the flagged level has no label; strengthened the `flagged_as()` guard test and replaced stale `risk.paths` / `risk:high` prose in `policy-keys.md` with `risk.levels` (#4815).
- gatekeeper: `pin_target()` and `deployed_is_tag()` now accept a `LICENSE` file apm copies directly into a vendored skill folder (`.claude/skills/<skill>/LICENSE`, `.agents/skills/<skill>/LICENSE`) when the tag lacks `<package>/skills/<skill>/LICENSE` and the file matches the tag's root `LICENSE` byte for byte (#5023).
- gatekeeper: `pin_target()` passes the base tree to `deployed_is_tag()`, which skips tree presence checks when none of the lock's mapped deployed files exist in either the base or head tree while still checking that every entry exists in the tag and every skill the tag ships is covered (#5024).
- gatekeeper: `check merge --no-write` judges read-only without recording `approved:*` labels or running `flag()` writes, so read-only callers such as CI rehearsals return empty `errors` instead of HTTP 403 (#5114).
- gatekeeper: `MIGRATING.md` now notes that `risk.levels` defaults `reviewed_by` to `either` (a writer's approval counts as review and merge go) and shows `reviewed_by: verifier` on every level to keep verifier-only review; `check setup` messages for old risk keys now name `reviewed_by` (#5126).
- gatekeeper: parameterize `test_the_hand_over_after_a_go_or_verdict_prints_no_pass_line` with a silent success case asserting empty stdout, covering quiet internal `checked("merge")` calls (#5240).
- gatekeeper: `risk_rows` now sets `reviewed_by: verifier` on every level when converting legacy `risk` keys into `risk.levels`, so a person's approving review cannot stand in for the verifier or a recorded go on converted policies including critical paths (#5280).
- gatekeeper: replace the sample hex commit id in `select-affected.md` with `"<commit sha>"`, clean the other shipped files flagged by `detect-secrets-hook` 1.5.0, and run `lint:detect-secrets` on changed shipped files in both `lint-changed` and `check-fast` so no unexempted finding can merge (#5424).
- gatekeeper: verify GitHub blob demo links (`blob/<sha>/<file>?raw=true`) exist as files at the referenced commit via a single contents API call during demo checks, failing with a clear message when missing or invalid (#5428).

## 0.37.199 - 2026-12-26

- gatekeeper: `land` says the landing lock `was already taken by another land` when its release finds another land's commit there, in place of `was not released`, which now names only a real failure (#1080).
- gatekeeper: a landing-lock push reported as refused that origin holds counts as done, so a land no longer waits on its own lock after a cloud session's `Cannot update this protected ref` (#950).
- gatekeeper: the line for a board `Risk` field that could not be set to `Low` names the value it still shows (#1079).
- gatekeeper: a commit landing after a verifier `Risk: high` verdict no longer drops the gate's `risk:high` (#2977). `judged()` now reads the passes on every head, so a head no pass covers yet keeps the risk the earlier heads' passes give, and `unflag()` takes the label off only once a pass on the head (a first pass, or `Scope: full`) says `Risk: low`.
- gatekeeper: refuse any approval record (`spec`, `plan`, `merge`, `breakglass`) whose `Status:` field is present and not `approved` (including `Status: refused` and `Status: dismissed`), or that has arbitrary prose above the record heading (#5420). Cloud-session commit-status refusals (#1816) now write and read `Commit-status: refused` instead of `Status: refused`.

## 0.37.197 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.196 - 2026-12-26

- The gatekeeper fails closed on a policy newer than itself (#5246). An unknown top-level section, or an unknown key
  under `risk`, `land` or `checks`, used to be dropped with a warning, so an older pack could judge a high-risk change
  as low; now `check build`, `check merge`, `land` and `record`, and every other verb that reads the policy but `hold`,
  exit 1 and judge and record nothing. An unknown key in any other section still warns.
- `.gatekeeper.yml` takes an optional top-level `min_pack: <version>`, the oldest gatekeeper that may judge by it. A copy
  that names no version (one installed without `.claude-plugin/plugin.json`, as under `.agents/skills`) is refused too.
- The line for an unknown key says "update the pack" where it said "merge main", which a repo that rebases never does
  (#3737).
- `check build`, `check merge`, `land`, `auto-land`, `record` and `affected-tests --record` refuse (exit 1), judging and
  recording nothing, when the pack's installed skill files are not the ones the checked-out `apm.lock.yaml` names
  (#5281). Installed skills are usually git-ignored, so a checkout that switched branches kept gating with the other
  branch's gatekeeper. The refusal names the files; `apm install`, or the repo's agent sync, clears it. A repo with no
  `apm.lock.yaml`, a checkout with no pack installed and this repo itself are unchanged.

## 0.37.195 - 2026-12-26

- A cancelled or skipped check on the default branch's tip no longer reads as a red base in `check merge` and
  `land`: only `FAILURE`, `TIMED_OUT`, `STARTUP_FAILURE` or `ERROR` does, so `ACTION_REQUIRED` and `STALE` no longer
  count either (#5153).
- `job.py` lists a process's threads again, a limited number of times, when one ended during the scan, or the list
  came back short, and no other answered, so a detached process that has just replaced its last thread is still
  matched to its job (#5336).
- `select_affected.py` takes an optional file-to-tests map (`file_tests_command`, `file_tests_max_age`): a changed
  file the map lists runs only its listed tests, and a missing, invalid or stale map, or a file it can't answer for,
  selects as before (#5401).

## 0.37.194 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.193 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.192 - 2026-12-25

- `incubating.stale_days` (whole number, 1 or more; default `30`) is now in `SCHEMA` and documented in the policy settings tables, and `.github/workflows/incubating-nightly.yml` reads it from `.gatekeeper.yml` instead of the hardcoded `STALE_DAYS` constant (#1331).
- `job.py` writes `loop-exit <pid> <n>` (matching its `run <pid>` marker) instead of a bare `exit <n>` line at the end of a detached job's log, so a command printing `exit 0` cannot end `wait-for --log --pid` early (#1607).
- `select_affected.py` in the gatekeeper skill selects the tests a change affects in a repo of any language, from targets, dependencies and naming rules declared in `.agents/affected-tests.yml`, and answers `full` whenever it can't tell (#5374).
- `select_affected.py` also takes per-target `template`s, a `max_suites` cap, `--platform` splits, a `graph_command` for generated targets, skip lists, a known-suites check and `--extra-suite` (#5377).

## 0.37.191 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.190 - 2026-12-25

- `check build` and `check merge` accept the demo `demo.sh` posts from a cloud session: a `blob/<commit sha>/<file>?raw=true` GIF, PNG or JPG link to the PR's own repo. The Claude Code footer a cloud session's proxy appends is no longer read as a linked demo, nor as `## Evidence` content (#1620).
- `job.py status` and `stop` exit 2 and keep the record where the processes can't be listed (`ps` can't run), instead of reading the failure as "no process left" (#5010).
- `job.py`: a job started inside a job, a gatekeeper check included, carries the outer ids in `AGENT_JOB_ANCESTORS`, so stopping the outer job stops it on macOS too; the record holds the command's exit code as soon as it ends (#5010).
- `job.py`: stopping a job never signals a group it couldn't establish as the job's, nor says nothing is left after a failed listing; on macOS a job's id counts only as a whole environment entry, read by sysctl, so a process that only mentions it in an argument or another variable is no longer taken for the job's (#5010).
- `job.py` no longer takes a job's group number for the job's after it has observed the group empty (neither a listing nor the kernel shows a member), and lists again where only the listing shows none; a gate step refuses, instead of waiting without end, where what it killed does not end (#5010).
- On Linux, a process whose main thread ended while others run is no longer taken for a zombie: `job.py` lists, waits for and stops it, and a detached `local-ci` run of that shape reads as living (#5010).

## 0.37.189 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.188 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.187 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.186 - 2026-12-25

- An approval's record says how it was given: a `Given:` line on `spec`, `plan`, `merge` and `breakglass` (a question card, `verified` or `unverified`; an agent session with no card; a person's terminal or label), and on `spec` and `plan` a sentence that says the same. `approve --question-id <id>` names the card and refuses one the ask store reads as anything but `answered`. The gate now finds a `merge` or `breakglass` record under any one plain sentence, not only `Approved by the owner.`, which those two keep until every repo's gatekeeper is this one (#5304).
- **A product change can be made to need an end-to-end test.** With `land.head_proof.test_paths` set, `check merge` and `land`
  refuse a PR that changes files outside `test_paths` and `exempt_paths` unless it adds or edits an end-to-end test and the
  head's `head_proof.status` names it; a `default` status no longer counts. A refactor lands on the verifier's
  `Behaviour change: no (<test>)` naming the covering test that ran. Without `test_paths` nothing changes (#5306, #3410).

## 0.37.185 - 2026-12-25

- **A proof recorded after a push no longer leaves `loop:approvals` stale.** `record approval merge`, `record verdict`,
  `record checks` and `affected-tests --record` post `check merge`'s new answer on the head as `loop:approvals` and `gatekeeper`,
  and `land` makes the ones the base requires green before GitHub's and Mergify's queues too, not only its own (#2163).
- **`land` waits for a stale `loop:approvals` it may not write**, up to 2 minutes, then refuses naming the status (#2238).
- **`check merge`'s first stdout line is always its reason**: the note that a plan enforces no rules goes to stderr, and
  a red base comes before any advice (#2238).
- `check build`, `check merge` and `land` refuse an item an open ask names, `approve` closes the asks it answers, and `ask.py` gains `close --approval`, `list --adapter` and `open --repo` (#5286).

## 0.37.184 - 2026-12-25

- `ask.py list|check --repo <owner/name>` reads one repo's GitHub store with no checkout of it (#5285).

## 0.37.183 - 2026-12-25

- **`ask.py`: one record of work blocked on the owner.** `open`, `close`, `list` and `check`, stored as a comment with
  `needs-owner` on the GitHub issue or PR, as an `asks:` block in a local ticket file (`tracker: local`, now accepted in
  `.gatekeeper.yml`), or by a runner's own
  adapter when an installed one claims the checkout (#5284).
- **The known-flake check reads every open `Flaky:` issue** (#5288). It stopped at 200 without a word, so a repeat flake past them counted against the PR as a new red.
- **A source-only fix is no longer reported as a flake** (#5290). `rerun-tests` asked only whether the failed test's own file changed. It now also asks the new `checks.changed_map` command which tests each changed source file reaches, and with no map, or a file it names no test for, a changed source file means it can't tell: no `flake candidate:` line.

## 0.37.182 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.181 - 2026-12-24

- A verdict's `Harnesses:` record may name `agy-cloud` (#5219).

## 0.37.180 - 2026-12-24

- Docs: a `bot_lanes.<name>.verifier: required` lane follows its risk level's `reviewed_by`; it does not by itself ask for a
  verifier verdict (#5252).

## 0.37.179 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.178 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.177 - 2026-12-24

- A gate step's inputs key now holds only how that step runs (its command, the variables it sets, its `where`) and the files its `paths` match, not the whole `checks.steps` list or the glob text, so editing one step, or adding a glob that matches the same files, no longer voids the other recorded passes. Records keyed the old way are not reused: each keyed step runs once more (#5244).

## 0.37.176 - 2026-12-24

- `check merge`'s first stdout line is its result: the first refusal, what it waits for, or the pass line
  (`PR #<n>: every proof holds`, or the go's line). What the gate does on the way, such as recording an approver's
  `approved:spec` label or failing to set the board's `Risk` field, goes to stderr, so a CI status description names
  the failure (#4962).

## 0.37.175 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.174 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.173 - 2026-12-23

- `lint-issue`, `issue.py` and the `issue_lint` gate hold the spec of a `kind:enhancement` of `size:M` or up to a `## Framing` section naming its Prior Art / Adopt-vs-Build, Generalization & Boundary and YAGNI (FRM-001, #5218); a `kind:bug`, `size:XS`, `size:S` and every other kind are exempt. Under `issue_lint.mode: enforce` it also holds a spec approved earlier: set `issue_lint.since` to let older issues through.

## 0.37.172 - 2026-12-23

- `gatekeeper`: `record verdict` and `report` take `--angle <name>`, or read the report's `Angle:` line, and keep each verifier angle's verdict apart from the functional one. A `risk.levels` row may list `angles`, whose satisfied verdict on the head `check merge` then needs; `approve merge --waive-angle <name>` waives one on that head. A policy that lists none behaves as before (#5217).

## 0.37.171 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.170 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.169 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.168 - 2026-12-23

- The `gatekeeper` and `engineering-loop` references document `record verdict --force` and the `patch-id` verdict carry-over (`same_patch`) (#5198).

## 0.37.167 - 2026-12-23

- `verbs.md` and `policy.md` are short indexes; their text moved verbatim to `references/`, loaded on demand (#5182).

## 0.37.166 - 2026-12-23

- gatekeeper: `record verdict` refuses another pass of one verifier family on a head that family already reviewed (`--force` posts it anyway); a verdict with no blocker or major carries to a head whose diff against the base has the same `git patch-id` while the required checks are green; this repo's Mergify batch waits 30 seconds (#5181).

## 0.37.165 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.164 - 2026-12-23

- `verifier.cross_family: preferred` in `.gatekeeper.yml` holds a same-family verdict at merge again, unless its `Harnesses:` record shows every other family unavailable at verifier start or an approver's go is on the head; `off` is accepted and asks nothing, and the legacy `same_family: when_unavailable` reads as `preferred` (#5171).

## 0.37.163 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.162 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.161 - 2026-12-23

- When `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the gatekeeper sends OTLP/HTTP trace spans (`gatekeeper_otel.py`, stdlib
  only): `gatekeeper.command` for `check`, `land` and `record`, and `gatekeeper.step` for each check it runs, with the
  command, step, exit code and outcome, never a command line or its output. `OTEL_EXPORTER_OTLP_HEADERS` is sent with
  them. A collector that is down changes no result and prints nothing. (#5154)

## 0.37.160 - 2026-12-23

- `land` moves each issue a merged PR links with `Implements #n` to the board's `Sign-off` column; where no board can take it, `land` says so and still succeeds (#5139).

## 0.37.159 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.158 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.157 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.156 - 2026-12-23

- `check build` is unchanged by #5118: it has read no claim since #4679. The refusal of the claiming session was fixed in engineering-loop's `loop.py claim`.

## 0.37.155 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.154 - 2026-12-22

- A base `.gatekeeper.yml` that still holds the risk keys `risk.levels` replaced (`levels`, `risk.paths`,
  `risk.critical_paths`, `risk.verifier`, ...) is read as those rows, so the PR that bumps the pack and converts them
  passes its own gate; the working tree's copy stays refused. A project's CI that asks the pack whether
  the base narrows reads it the same way, old `bot` included (#5005).

## 0.37.153 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.152 - 2026-12-22

- `land` reads the run of a check that started last on a head, not the oldest: an older red run no longer refuses a green head, and an older green one no longer hides a newer red one (#4994).

## 0.37.151 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.150 - 2026-12-22

- `report` and `record verdict` warn on stderr when a verifier report has `SATISFIED: no` with 0 blocker and 0 major, naming its `Not run:` lines; exit codes and `Not run:` blocking are unchanged (#5076).

## 0.37.149 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.148 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.147 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.146 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.145 - 2026-12-22

- `check merge` and `land` list the base tip's Actions runs once, and only when one of its checks is red, instead of
  reading each red check's run. A cancelled push run is now reported unless a newer run of its workflow is still going or
  ended not red; before, every cancelled run was ignored (#5050).

## 0.37.144 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.143 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.142 - 2026-12-22

- `hook_sync.py` drops a stale guard entry when the installed package's `dispatch.py` already runs that guard, rather than rewriting it into a second run of the same guard (#4288).

## 0.37.141 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.140 - 2026-12-22

- A pack bump that changes `.claude/settings.json` and `.claude/apm-hooks.json` counts as a pin bump, needing no issue, when the pack's hooks there are exactly the release's and everything else is the base's (#5015).

## 0.37.139 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.138 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.137 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.136 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.135 - 2026-12-22

- A pack bump across the #4755 key rename passes its own gate: a base branch's `.gatekeeper.yml` that still holds the old keys is read under the new names, with one `ignored:` line per key. The working tree's copy still refuses them (#4948).

## 0.37.134 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.133 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.132 - 2026-12-22

- `SKILL.md` points at the loop's pass budget without naming the loop's skill, so land's env-sync call is again the gatekeeper's one mention of it (acceptance 4239/03, #4957).

## 0.37.131 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.130 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.129 - 2026-12-22

- `local-ci --record` no longer runs `gh repo view` for every gate step and tracked path: the gatekeeper reads the
  default branch from git (what the forge's remote says, else the clone's recorded HEAD) and asks GitHub only where git
  names none, at most once per checkout in a run (#4949).

## 0.37.128 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.127 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.126 - 2026-12-21

- `record verdict` sends a verifier-verdict OTLP/HTTP span (`verdict_otel.py`, stdlib only) when `OTEL_EXPORTER_OTLP_ENDPOINT` or `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is set, with `pass_num`, `post_satisfied`, `blocker`, `major`, `minor`, `reverted`, `family`, `repo` and `pr`, so verifier ROI can be counted. Unset it sends nothing; an unreachable collector is one stderr warning and never fails the verdict. The span is named `verifier.verdict`, or by `GATEKEEPER_VERDICT_SPAN_NAME`, since the gatekeeper names no agent runner, and `GATEKEEPER_VERDICT_ATTRIBUTES` (a JSON object, attribute key to name) renames its attributes for a collector's schema (#4932).

## 0.37.125 - 2026-12-21

- Install as a plain skill on apm 0.39 too: the package gains a `.apm/` directory, without which apm 0.39 deployed it as a native plugin (#4922).
- `hook_sync.py` keeps a hook and exits 1 naming the plugin copy when the guard script it names exists only in a native plugin install (`.agents/plugins/`), instead of dropping it as "no package ships it" (#4922).

## 0.37.124 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.123 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.122 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.121 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.120 - 2026-12-21

- `scripts/init.py` scaffolds a repo's `.gatekeeper.yml` for one rung of the adoption ladder (`--rung 1|2|3`, `gatekeeper`, `solo`, `team`), adding only keys the repo has not set, keeping its comments, writing nothing on a rerun and refusing a downgrade or a malformed file; `--dry-run` and `--check` (#4598).

## 0.37.119 - 2026-12-21

- `tests/test_migrating_rows.py` derives the rows `MIGRATING.md` must have from the refusal tables of `gatekeeper.py` and `loop_config.py`, so a refusal added with no row fails; a pre-Part-D fixture repo proves `check setup` lists each old setting and passes once converted (#4761).

## 0.37.118 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.117 - 2026-12-20

- `check merge` and `land` no longer warn that the base is red because of a non-`push` run (such as an `issues`-event workflow) or a cancelled, superseded run: `red_base()` reads only failed `push` runs (#4861).

## 0.37.116 - 2026-12-20

- gatekeeper: `land.needs` checks only the environment `land` runs in: a cloud session's route defaults, else the platform's `os:` tag and `~/.agents/loop.local.yml`'s `host.capabilities`. It reads no host list and runs no other skill's script, and its refusal no longer lists other matching environments, since picking a host is the agent runner's job. The host-row lookup, its matcher and the `LOOP_HOSTS_JSON` host list are gone; the deny list's link allowance is `CHAT_LINK`. A layer test fails when a file under `gatekeeper/` (its CHANGELOG aside) names the runner, its script lookup, its env vars or its role (#4683).
- `.gatekeeper.yml` holds merge rules only, in sections named by concern: `checks.full`, `checks.changed`, `checks.not_ready_exit`, `checks.env`, `land.require_trail`, `land.remote`, `land.pre_land`, `land.head_proof`, `spec.required`, `risk.rerun_pusher`, `verifier.max_passes`, `bot_lanes` and `branches` replace their old names, and each old key is refused with one line naming its replacement (MIGRATING.md). `check stalled` takes the idle limit as `--stalled-after-hours`, and the landing's setup-script check hands its files to the loop's `env-sync --landed`, so the gatekeeper reads no `.agents/loop.yml` (#4755).
- The gatekeeper counts no verifier passes: `cap()`, `over_cap()`, `contained_passes()`, `unlandable_passes()` and the `Cap: #<issue>` merge bypass are gone, `record verdict` takes any pass number, and a `SATISFIED: no` fails `check merge` at any pass. `verifier.max_passes` and `loop.cap` in `.gatekeeper.yml` are refused, naming `.agents/loop.yml`'s `workflow.max_passes` (MIGRATING.md; #4832).

## 0.37.115 - 2026-12-20

- gatekeeper: `land` no longer starts `omnigent_agent.py own-pr` or `reap --merged`; the omnigent-agents supervisor runs both from the `land` event it already writes (#4682).

## 0.37.114 - 2026-12-20

- The gatekeeper no longer holds loop tooling or reads the loop's stage skills (#4681): `verifier_pass.py`, `verifier_metrics.py` and `loop_metrics.py` moved to engineering-loop's `scripts/`. `practice:` is gone from `.gatekeeper.yml`: it is `.agents/loop.yml`'s `workflow.stage_skills`, with the same stages and values. `check setup` refuses a `.gatekeeper.yml` that still sets it, in one line naming the new place, and every other read drops it with one `ignored:` line, so a base that still has it keeps working until the PR that moves it lands. `check build` and `check merge` no longer say a `## Plan` comment is due (`loop.py claim --pr` does); an existing `## Plan` still needs its approval where the `plan` rule matches. `check setup`'s PBT PR CI check moved to omnigent-agents' `loop_config.py check`.

## 0.37.113 - 2026-12-20

- A risk level's `reviewed_by` (`verifier`, `person`, `either` or `none`; default `either`) says what reviews its merge: a person's GitHub approval of the head commit, by a writer who is not the PR's author, can stand in for the verifier's pass, and is also that level's merge go. The Rung 1 example in `docs/progressive-adoption.md` uses `reviewed_by: person` instead of `loop.required: false` (#4754).
- The gatekeeper holds no host slot, memory or host-settings code any more (#4757): every check it runs (each `local-ci` and `land` step, `pre_land`, `affected-tests`, `shards --record`, mutate.py's runs) goes behind the caller's `GATEKEEPER_RUN_PREFIX` when it is set, a command prefix it never reads into, and runs bare otherwise. The `heavy` verb, `host.heavy_wrapper`, the memory and load admission keys of `~/.agents/loop.local.yml`'s `host:`, `checks.cost`, `loop.short_seconds`, `GATE_SLOTS` and the records' `slot_wait_seconds` are gone; the host queue is the resources package's `heavy` (MIGRATING.md).

## 0.37.112 - 2026-12-20

- The gatekeeper ships no guard script: `push_merge_guard.py`, `hold_guard.py` and `_guard_common.py` moved to the `guards` skill (#4756). `hook_sync.py` moves a pre-push hook naming a moved script to the guards skill's copy instead of dropping it, and rewrites `gatekeeper-hooks` entries to `guards-hooks`. The Push guards section moved to the guards skill. See [MIGRATING.md](../../MIGRATING.md).

## 0.37.111 - 2026-12-20

- Risk levels are one `risk.levels` table in `.gatekeeper.yml`: the levels lowest first, each with its `when`, `label` and requirements (`spec`, `merge`, `rerun`), and level names are data (no level name in `gatekeeper.py` outside the default table). The settings before it (`levels`, `risk.paths`, `risk.labels`, `risk.always`, `risk.verifier`, `risk.critical_paths`, `risk.merge_paths`) are refused, each with a line naming its replacement; `spec.auto` no longer changes a level. MIGRATING.md has the conversion (#4753).

## 0.37.110 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.109 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.108 - 2026-12-20

- The gatekeeper no longer reads or checks host rows, matches hosts or places a gate (#4680): its `host_rows` asks omnigent-agents' `omnigent_agent.py host-rows` (None without that skill), which reads `LOOP_HOSTS_JSON`, `OMNIGENT_SERVER` and `~/.omnigent/config.yaml` itself; `land.needs` and host admission read the same rows as before. `match-hosts` and `local-ci --place` exit 1 naming their new owner, omnigent-agents' `match-hosts` and `place-gate`. The host gate slots and `heavy` are unchanged.

## 0.37.107 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.106 - 2026-12-20

- The cap counts only verifier passes on commits the PR's head contains, so a force-pushed (reused Renovate) PR restarts the count (#4629).

## 0.37.105 - 2026-12-20

- The gatekeeper reads no agent bookkeeping (#4679): `check merge` and `land` no longer ask for an `Impl:` line, a claim, an `Owner:` record, an issue `Session` field or an assignee, whatever `loop.session_required` says, and every proof refuses as before; `check session` is gone, with `claim` and `record waiting`, which moved to engineering-loop's `loop.py`; `check build` writes no claim, assignee or `Owner:` record; `check setup` names the `Session` field no more (`loop.py session-field` does); an `approve` record names no session; and `approve` reads no `AGENT_ROLE` (gatekeeper-hooks' `approve_guard.py` refuses an agent session's). Under `required: false` a PR's `Impl:` line, not a claim, is its loop trail.

## 0.37.104 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.103 - 2026-12-19

- `land`'s CI `affected` record no longer counts when the PR changes the workflow file, the gatekeeper scripts, a `select.build_inputs` file or a file `checks.affected` names (the selector), since on `pull_request` GitHub runs the PR's own copy of each and its own job would judge it; the refusal names the files and the local `affected-tests --record`. A forge error on the CI read refuses that PR, not the batch (#4720).

## 0.37.102 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.101 - 2026-12-19

- A `merge: approval` level (by default a `risk.critical_paths` change) takes an approver's `approve merge <pr> --head <sha>` go on the head again, into any branch, and no `approved:merge` label (#4678): the question-card verification of #4454 is gone, so the gate no longer needs Omnigent. `approve merge` drops its card flag and its records carry no `Question:` or `Card:` lines.

## 0.37.100 - 2026-12-19

- `land` and `check merge` accept a passing run of the project's CI `affected` job on the PR's exact head (a check run of the GitHub Actions app, from `.github/workflows/loop-ci.yml` and job `affected` unless `land.ci_affected` names its own) as the head's affected-tests record when origin holds no `affected-tests --record` pass, so a PR's affected tests run once; the refusal names both ways to satisfy it (#4702).

## 0.37.99 - 2026-12-19

- A `risk:critical` label on a PR, or an issue it names, rates the PR critical, so its merge needs an approval and `flag()` never removes it; `labels.py` syncs it, and `pin_update.py` marks a pack pin moving by a major or a 0.x minor for it, so dependency bumps get tiers (#4674).

## 0.37.98 - 2026-12-19

- `issue_lint` ends a section at a thematic break (`---`, `***`, `___`) outside fenced code, so a trailing horizontal-rule footer no longer makes `SPEC-003` reject `After merge: none`.

## 0.37.97 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.96 - 2026-12-19

- `approvals.py check merge` and `land` no longer refuse in a project that git-ignores its APM skill install: `base_drift` skips that install and compares `apm.lock.yaml` and `apm.yml` with the base's instead (#1512).

## 0.37.95 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.94 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.93 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.92 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.91 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.90 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.89 - 2026-12-18

- `verifier.cross_family: preferred` in `.gatekeeper.yml` is deprecated (#4632): it asks nothing (no `Harnesses:` proof; the legacy `same_family: when_unavailable` likewise) and prints a notice pointing to the developer's own loop.yml; `required` still gates. The pack's own policy drops it.

## 0.37.88 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.87 - 2026-12-17

- `gatekeeper` no longer names the `demo` and `pr` skills (text-only change, no runtime behavior change), and `docs/layers.md`'s remaining layer exceptions point at live tracking issues instead of #4235 (#4596).

## 0.37.86 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.85 - 2026-12-17

- `over_cap` no longer counts verifier passes the repo's `verifier.cross_family` policy cannot land (same-family under `required`, or under `preferred` without valid `Harnesses:` proof), so `brief` starts the next other-family pass without a `Cap:` line; pass numbering is unchanged (#4589).

## 0.37.84 - 2026-12-16

- `loop-refs.yml`: the sweep passes `actionlint` (no piped `grep -q`, SC2337), moves an event with a lease on the destination tip it read, ranks a same-second tie by the higher `seq` as the event reader does, and fails the run when the remote refuses a delete for good. The header states the `claude/loop-event/*` scope and the schedule's cost (~2,900 runs a month on a private repository) (#4270).

## 0.37.83 - 2026-12-16

- A card-verified go accepts an owner answer that opens with an affirmative lead-in before `Approve` (`ok Approve & land …`), still refusing `Hold`, `Don't approve` and unclear replies; the card is read from the session-scoped question route (#4529).

## 0.37.82 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.81 - 2026-12-16

- `job.py start` tells `$LOOP_NOTIFY` (`exit <code>: <log>`) when a detached job ends, success or failure, unless `--on-exit` is given, and prints one line when neither is set, so a lead that ends its turn on a detached job is woken (#3718).

## 0.37.80 - 2026-12-16

- `verifier.cross_family: preferred | required` (#4550): cross-family verification is now opt-in. Omitted, a same-family verdict lands at any risk and nothing asks for a `Harnesses:` record (the default was `verifier.same_family: never`). The legacy `verifier.same_family` reads as it (`never` is `required`, `when_unavailable` is `preferred`, `allow` is off) and is said once per run as deprecated; setting both is refused. A repo that relied on the old default sets `cross_family: required`.

## 0.37.79 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.78 - 2026-12-16

- A rerun record is also published as the `loop-gate/` branch, so a pack-upgrade PR whose base still runs a gatekeeper from before `refs/loop/` finds it; a branch origin refuses is said with the `git push` command that bridges it (#4540).

## 0.37.77 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.76 - 2026-12-16

- A stale gate run no longer locks `risk:high` for the owner after a newer `Scope: full`, `Risk: low` verifier pass: before it raises for the verifier's `Risk:` line, `flag` reads the PR again and adds nothing when the newer read rates it low, already carries the label, or already has the gate's FLAGGED comment for that pass; and `unflaggable` counts a label add as the gate's when a FLAGGED comment by the same account is dated within 60 seconds of it, either side, so a re-flag GitHub dated after its comment comes off with the next low pass while any other later add stays the owner's to lower (#4506).

## 0.37.75 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.74 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.73 - 2026-12-15

- `verbs.md` and `policy.md`'s example `.gatekeeper.yml` show `bot.<login>.verifier`: `exempt` (the default) for the no-review sentence, `verifier: required` with `waive: [issue, evidence]` on the `renovate` lane and `verifier: tag-pin` on the `pack-bump` lane (#4505).

## 0.37.72 - 2026-12-15

- `check session` (and the tracking rules `check merge` runs) leaves Mergify's merge-queue batch PR alone: one the `mergify[bot]` Bot account opened from this repository's `mergify/merge-queue/` branch needs no `Impl:` line, claim or assignee; any other author, a fork's branch or another branch is still held to them (#4390).
- `land` through a merge queue (GitHub's, or Mergify's under `land.queue: mergify`) with no `pre_land` no longer needs `env:loop-work` of its host, since it runs only forge calls there; a local merge or a `pre_land` still needs it, and every other `land.needs` tag still holds (#4493).

## 0.37.71 - 2026-12-15

- `scripts/hook_sync.py` rewrites or drops, in one pass, each entry in `.claude/settings.json`, `.claude/apm-hooks.json` and `.pre-commit-config.yaml` that names a pack hook or skill script an install moved or pruned, such as the `engineering-hooks` -> `gatekeeper-hooks` rename, and this repo's `agent-sync` runs it after `apm install`, so a missing PreToolUse script no longer refuses every Bash call and no one edits a hook entry by hand (#4113).
- `approve merge <pr> --head <sha> --question-id <id>` records a card-verified go: it reads the owner's Omnigent question card first and refuses, writing nothing, unless the card is `answered`, names the PR and its head, and every answer opens with `Approve` (an unreadable card refuses too); the record then carries `Question:` and `Card: answered`. A level whose merge asks `approval` (by default a `risk.critical_paths` change) now takes only such a go, so a go recorded without a card, which may be a delegate's word, holds the merge in `check merge` and `land`; a `go` level still takes either (#4454).
- `bot.<login>.verifier` (`exempt`, the default, `required` or `tag-pin`) decouples a bot lane's `waive` from its verifier exemption: a `required` lane (a dependency updater such as Renovate) waives `[issue, evidence]` and still needs a satisfied verdict on the head, with a high-risk PR still waiting for the owner's go; a `tag-pin` lane (it needs `branch`) skips the review only for a pin to a released tag byte for byte, never on the commit-author check alone. `check setup` and `check policy` refuse any other value. This repo's `bot.pack-bump` lane is now `tag-pin` (#4459).

## 0.37.70 - 2026-12-15

- A cloud session's 403 is one clear line naming the host fallback: a refused `loop-gate/*` record delete says so once and names `approvals.py prune-records` (or the next `land`) on the landing host instead of a raw line per branch; a refused `land` or `owner` status names what carries the step, and the break-glass `land` status no longer fails `land` on a 403 (#4204).
- `.gatekeeper.yml` takes an optional `targets:` map (#4240): each key a base branch name or an `fnmatch` glob (`dev`, `main`, `project/*`, `release/*`), each entry the sections (`spec`, `loop`, `levels`, `checks`, `risk`, `verifier`, `plan`, `signoff`, `land`) that apply to a PR into that base over the top-level ones. The entry named exactly as the PR's base (`baseRefName`, `--base`, else the default branch) wins over globs, the first declared matching glob over later ones; maps deep-merge and lists and scalars replace, never changing the top-level sections; the file is still read from `origin/<base>` only, and a file without `targets:` (or a base no entry names) reads exactly as before. Each entry is checked by the top-level sections' validators; any other section, a nested `targets:` among them, is refused. A new `loop.spec_required: false` (default `true`) lets a PR into the base merge with no approved spec and no issue, while the verifier's pass, the gate record and CI, evidence, threads, risk, sign-off and tracking hold it as they hold any loop PR, and `land` merges it; `loop.required: false` keeps its meaning. `push_merge_guard.py` skips a push of a branch the loop config's `loop.ignore_branches` names, asking no forge; `hold_guard.py` never reads the list. policy.md, Per-target-branch policy and Three scopes, documents them.
- `land --wait` now enqueues a draft turned ready, by `land` itself or by hand: on the REST path (a cloud session) the draft's head, whose CI runs were all finished skips, was kept as settled for 15 minutes, so the waiting land kept reading the draft's skips while a fresh `land` saw the ready PR's runs at once. A draft's head, and a head whose draft skip has no ready run yet, is no longer kept (#4335).
- Under `spec.auto: true`, a high-risk PR in a `bot.<name>` lane that waives `issue` and links no issue now waits for an approver's go on its head (`merge: go`) instead of landing on the gates alone, since no approved spec stood in for the go (#4434).
- gatekeeper: `land` posts the gate's own statuses the base requires (`loop:approvals`, `gatekeeper`) as `success` on a head right before its merge call, so a land right after `record approval merge` is no longer refused by GitHub for a `loop:approvals` the project's workflow left pending before the go (#4443).
- A pack bump whose tag ships a `skills/<name>/` folder with no `SKILL.md` (a package's script-only forwarders, which apm never deploys) is a pin target again: `deployed_is_tag()` no longer requires the lock to deploy such a folder, while a real skill (with `SKILL.md`) the lock leaves out still refuses and every deployed file is still checked byte for byte against the tag (#4445).

## 0.37.69 - 2026-12-15

- A pack bump whose lock deploys a package folder with no `SKILL.md`, such as a hooks-only package's files under `.claude/hooks/<package>/`, is now a pin target (`pin_target()`, `deployed_is_tag()`) when those files are the tag's byte for byte, so it takes the `bot.pack-bump` lane; a tampered one still refuses (#4419).

## 0.37.68 - 2026-12-15

- The push guards are the gatekeeper's: `scripts/push_merge_guard.py` and `scripts/hold_guard.py` (with their shared `scripts/_guard_common.py`), stdlib-only on Python 3.9+, run as git's `pre-push` hook (`--git-pre-push`) by any agent or person, and as Claude Code PreToolUse hooks through gatekeeper-hooks' wrappers; the package keeps no dependencies. `push_merge_guard.py` now skips a push when the line `Engineering loop: off` stands on its own in `AGENTS.local.md` or `CLAUDE.local.md` (a linked worktree reads its main checkout's), or when `gh api` answers that no branch the push updates has an open PR into the base; an offline or missing `gh` keeps it on. Both guards judge every ref a push updates by the commit pushed to it and on the remote it goes to (its repo's PRs, its default branch), under `pre-commit` too (which hands a hook only the first ref, so the guard finds the `git push` it runs under) and in Claude mode, at the URL it pushes to (git's hook `<url>`, `PRE_COMMIT_REMOTE_URL`, else the remote's `pushurl`); they read the refs from the push's arguments and ask git itself (`git push --dry-run --porcelain`, replaying only the options it knows, so `--no-dry-run` never makes it push) only when they depend on the remote's (`--all`, matching), never after an earlier step of the command moved `HEAD` or a branch tip; an opted-out push reaches no network, and a merge of the base stays pending on its branch after a `switch`; `hold_guard.py` reads the issues the pushed commits close, not the checked-out branch's. SKILL.md, Push guards, documents both (#4238).
- A cloud session's fallback record branch for an inputs-keyed gate step is now named `loop-gate/<tree>-<key>-<inputs>`, the step's inputs key's first 12 digits added, so two passes of one command on one tree with other inputs push side by side instead of failing non-fast-forward; `record_ref` reads either name under `refs/heads/loop-gate/` or `refs/loop/gate/`, the newest sound one winning, and the land sweep keeps treating such a name as no rerun; a host's `refs/loop/gate/` record with other inputs no longer blocks the fallback or reads as the same pass, `input_candidates` lists tailed names, and `events.py` reads a tailed record as no event (#4373).
- `approvals.py ... --record` (`affected-tests --record`, `local-ci --record`) writes its record again: `stale_copy()` read its own record names from `__file__`, which under the `approvals.py` shim is the shim, so it compared none against main's and refused every run; it now reads the module's `RECORD_BRANCH` and `RECORD_REF` (#4406).

## 0.37.67 - 2026-12-15

- `host.heavy_wrapper` in `~/.agents/loop.local.yml` now takes the host gate slot's place: `none` runs every heavy step directly with no slot and no slot folder (a pod or a VM of its own), and a command prefix runs each heavy step as `<prefix> <command>` with no slot, where before it ran under the prefix and the slot both; a host that relied on both sets a slice-wide limit in its wrapper or leaves the key unset. A prefix whose command is missing prints one line and the step runs unwrapped under the normal host slot settings; otherwise the prefix is never probed (no more `<prefix> true`) and its exit is the step's, so a busy or refusing wrapper never lets the step run, and one that can't be started is refused; a value off its form (blank, not a string, an unclosed quote) is refused naming the file. Unset, and `GATE_SLOTS=off`, behave as before. The slot folder is `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/` (was `engineering-loop/`): a host running two pack releases at once keeps two slot sets until both are on this one. The gatekeeper skill's docs and scripts no longer name the loop's skill, save `land`'s cloud setup `env-sync` call (#4239).
- A heavy step whose throttling `host.heavy_wrapper` owns carries `GATE_SLOTS=off`, and the template's `gate-slot` runs its command with no lock and no slot folder under `GATE_SLOTS=off`; `host.heavy_wrapper` also refuses `''`, `'' --flag` and a NUL byte (#4239).
- gatekeeper: `check session` and `check merge` (and `land`) fail closed on tracking for a loop PR: a body with no `Impl:` line is refused, and every closing issue needs an active claim record (`Assigned:` or `Handover:`, not released) and an assignee, the PR an assignee; a bot PR the policy exempts, an exact revert and a mechanical pack bump are left alone, and an `outside()` PR under `loop.required: false` keeps exit 4. With `loop.session_required: true` (new, the one switch that requires a session URL; `loop.session_field_id` only names where a session link is written, so a run with no session URL still claims) it also needs `Session: <url>` on `Impl:`, a matching `Owner:` record on the PR and each issue's `Session` field populated (read over REST `issue_field_values`). `claim()` (`check build <pr>`) now records `Assigned:` and sets the `Session` field on an issue already assigned, and fails `check build` when a record, assignee or the configured `Session` field write is refused; `approve spec`, `check build --issue` and `lint-issue` still never write the field. `session_link()` reads `LOOP_SESSION_URL`, then `OMNIGENT_SESSION_URL`, then `OMNIGENT_SESSION_LINK`, and no longer falls back to `OMNIGENT_RUNNER_PRIMARY_SESSION_ID`. `check build|merge|session --json` print one JSON document with the verb's exit code (#4287). Review fixes: a claim repairs missing assignees and the `Session` field on retry, and with `loop.session_required: true` refuses without a link before writing; a claim over an assignment the account held says `Preassigned:`, which release keeps; `--json` serializes a forge read error; the active lead after a `Handover:` is the owner, and the field; the `Impl:` signature must be `<harness>/<model>/<effort>`, and with `loop.session_required: true` it must also carry one validated `Session:` token; only a verified exact revert is exempt.
  Pass-2 fixes: `check build|merge|session --json` holds its whole preflight (`one_repo`, policy and PR lookups, `SystemExit`) in the one JSON boundary; an early `claim` over an assigned issue says `Preassigned: yes`, and `release` reads only the active claim epoch; a released `Handover:` is no lead; one `valid_session_url` reads every session link, and no active lead is a gap.
  Pass-3 fixes: every closing issue of an open PR needs its claim, assignee and field (only a merged PR's closed issues are skipped); `check build` records the loop's own assignment after an early claim (`By: loop`), so `release` keeps a person who assigned themselves; `session_link` skips a link `valid_session_url` rejects.
  Pass-5 fixes: `check session` no longer swallows a refused base policy (it refuses, as `build` and `merge` do); a refused second claim record after an early claim leaves the issue and PR unassigned.
- `land`'s post-merge `env-sync` check now honors `cloud.setup_script: null` / `none` opt-out, skips suggesting `--apply` when the base branch's setup script is marked incubating, and preserves multi-line unified diff output from `env-sync` (#4309).
- `push_record` refuses when this copy's record names (`RECORD_REF`, `RECORD_BRANCH`) differ from the gatekeeper in `origin/main`'s tree, so an older preinstalled copy fails closed instead of writing a record main's `gate-record` never reads (#4329).
- `approve spec` (and `approve plan`) on an issue that already carries its `approved:<point>` label takes the label off and adds it again, so a re-approval after an edit dates it anew instead of leaving the old label event; a claim held by another session never blocked `record approval`, and a test now pins that (#4330).
- `affected-tests --base <rev>` selects and records against the merge base of `<rev>` and HEAD, so a record gated after main moved is the one `queue-select` reads under the PR's branch point, and the queue no longer runs the whole tier for it. `rerun-tests` keeps the red run's own base for its fix comparison and reruns a fix against the red SHA itself, so a history rewrite that restored a failed test's file no longer drops that test. When `queue-select` finds no record but origin holds one on the head's tree under another key, it names both keys (#4334).
- `land --wait` on a PR already in GitHub's merge queue now waits until the PR merges or leaves the queue and exits with that result, instead of exiting 0 at once ([#4335](https://github.com/kzarzycki/agent-skills/issues/4335)).
- `affected-tests --record` and `local-ci --record` exit 0 when origin's record branch already holds the same tree, parent, description and env, saying so; a branch holding anything else is still refused (#4336).
- `gate-record <head>` with no command reads the narrowed record the selector picks under `checks.affected`, and prints the exact `gate-record <head> -- <command>` it read, instead of defaulting to the whole gate (#4338).
- `queue-select` refuses (exit 1, `ERROR:` lines and a `::error` annotation) when origin's record could not be read, instead of falling back to the whole-tier floor; a PR with no record still runs its floor (#4340).
- `bot.pack-bump`'s fallback (`pin_target`, `deployed_is_tag`) reads every package of the pack the lock resolves at the pinned commit, so skills deployed through transitive packages (`loop`, `gatekeeper`, `omnigent`) qualify (#4347).
- `gatekeeper.py check policy` reads only the base's `.gatekeeper.yml`, as every loop step does, and exits 1 with the refusal `land` would print (a legacy Markdown policy layout, a value off this pack's schema), so a session can learn at its start that its pack can't gate the repo ([#4364](https://github.com/kzarzycki/agent-skills/issues/4364)).
- `.gatekeeper.yml`'s reader no longer raises `UnboundLocalError` on an unknown section: the `bot.<login>.waive` check's local variable shadowed `unknown()` (#4374). The narrowed-gate and rerun tests now expect #4334's merge-base selection, which turned main red.

## 0.37.66 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.65 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.64 - 2026-12-14

- gatekeeper: accept `-dev` and legacy `-next` suffixes in `PACK_TAG` so `pin_target()` and `bot.pack-bump` match `-dev`/`-next` engineering pack bumps autonomously (#4275).

## 0.37.63 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.62 - 2026-12-14

- `.gatekeeper.yml` `practice.test`: accept a swappable testing skill name (or `none`) or a non-empty list of skill names, and add a light `check setup` check verifying PR CI workflows keep the deterministic `pr` PBT profile when a property-based testing skill is configured (#4225).

## 0.37.61 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.60 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.59 - 2026-12-14

- gatekeeper: switch `.github/workflows/loop-refs.yml` to `schedule` + `workflow_dispatch` sweeping `loop-gate/*`, `loop-event/*`, and `claude/loop-event/*` from the default branch (preserving `LOOP_RERUN` branches), and best-effort delete leftover fallback branches in `events.py` `emit()` after a successful ref push (#3712).
- gatekeeper: ship `loop-refs.yml` in the gatekeeper skill (preserving independent-rerun record branches whose `Env:` line sets `LOOP_RERUN`) and warn in `check setup` when a GitHub repo has no workflow moving cloud `loop-gate/` and `loop-event/` branches to `refs/loop/` (#4152).
- Add opt-in `land.auto_land` policy key (default `false`), `gatekeeper.py auto-land <pr> [--dry-run]` CLI verb, and shipped `auto-land.yml` GitHub Actions workflow template for forge-side squash-merging of verified `merge: gates` PRs pinned to their head SHA (#4200).

## 0.37.58 - 2026-12-14

- Default `gatekeeper.py land <pr>...` to landing only the named PR(s) (equivalent to `--only`), keep `--only` backward-compatible, add `--all` for batch-landing with named PRs, and document `merge: gates` as standing repo policy authorization (#4199).

## 0.37.57 - 2026-12-14

- gatekeeper: export `GATE_JOBS` (`max(1, cores // gate_slots())`) in `run_heavy()` whenever a heavy slot is held (`affected-tests`, `local-ci`, `heavy`, `shards`, `non_product_run`, `mutate.py`) unless a positive integer `GATE_JOBS` is already set; leaves `GATE_JOBS` untouched when heavy slots are disabled (`GATE_SLOTS=off`) (#4175).
- gatekeeper: fail closed in `policy_file()` and `check setup` when legacy `docs/agents/gatekeeper.md` or `docs/agents/loop.md` exists without `.gatekeeper.yml`, naming the migration path in `policy.md` (#4188).

## 0.37.56 - 2026-12-14

- `durations --check` judges only a project's fast tests: a test the durations log names on a `budget-exempt <node id>` line, which the project's runner writes, is still listed among the slowest but is over neither `timeouts.test_budget` nor its file's `timeouts.file_budget`. `durations --record` writes those tests and their seconds to `<out stem>.exempt.json`, which `--check` reads with or without `--tests`, and writes its two files as before (#4087).

## 0.37.55 - 2026-12-14

- Make `drop_records()` fail closed when `origin/<default_branch>` inputs cannot be read, and enforce the full inputs-keyed retention contract: keep the newest non-rerun record per `(step, inputs_key)` for 30 days, exclude rerun records, and prune superseded duplicates and expired records (#4176).

## 0.37.54 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.53 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.52 - 2026-12-14

- gatekeeper: `drop_records()` preserves origin pass records whose `Inputs:` key still matches a `checks.steps` declared `paths` key on the default branch or an open PR, and prunes them once those declared inputs change (#4162).

## 0.37.51 - 2026-12-14

- gatekeeper: `pipeline_down()` ignores jobs with `conclusion == "skipped"` (which have no steps by design) so an ordinary red run with skipped downstream jobs is not reported as pipeline down (#4135).

## 0.37.50 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.49 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.48 - 2026-12-13

- gatekeeper: `red_base` warns on a base push run whose jobs show the pipeline down instead of refusing, leaving hard merge blocking to the PR's own required checks, merge queue, local gate pass, and independent rerun (#4092).

## 0.37.47 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.46 - 2026-12-10

- `gate-record`, `land` and `check merge` ask a `gate_steps` step's `select` directly against `skip_base` when neither a pass nor a skip record exists (counting exit 10 as not needed, keeping the refusal on any other exit, an `unkeyed` step, or no skip base) (#4099).

## 0.37.45 - 2026-12-09

- gatekeeper: a host's capabilities and `placement: auto|manual` come from Omnigent's generic host rows (`GET /v1/hosts`, through `omnigent_agent.py hosts --json`, or the file `LOOP_HOSTS_JSON` names) when running with Omnigent, else from the `host:` map of `~/.agents/loop.local.yml`, which also holds `name`, `max_load`, `min_available_mb`, `max_swap_used_mb`, `load_wait_seconds` and `heavy_wrapper`; `land.needs` fails closed naming the missing capability, the host and its source, `match-hosts` never picks an offline, manual or `orchestration` host, a plain capability such as `orchestration` is accepted, `heavy` refuses on a host with the `orchestration` capability, and `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` (with its `offers*` keys, `orchestration_host` and `max_load_1m`) is no longer read; `loop.gate_exclude_hosts` is refused, pointing to `placement: manual` or the `orchestration` capability (#4040).

## 0.37.44 - 2026-12-09

- The policy is `.gatekeeper.yml` at the repo root, pure YAML 1.2 (only `true`/`false` are booleans), read whole from `origin/<base>`: `docs/agents/gatekeeper.md`'s `## Policy` block, `docs/agents/issue-tracker.md`'s `## Settings` block and `docs/agents/loop.md` are no longer read. Its `checks:` section holds the repo's check commands (`gate`, `steps`, `machine_exit`, `required`, `affected`, `report`, `cost`, `acceptance`, `gate_base`, `wall_clock_variable`; `loop.gate`, `loop.gate_steps`, `loop.machine_exit` and `loop.required_checks` are refused there, naming their `checks:` key), its `tracker:` section the tracker's `components`, `categories`, `labels`, `renames` and `board`; `check_setting` is the one reader of the checks. The opt-out `Gate: full` is gone: without `checks.affected` every gate runs the full check. `local-ci` and `affected-tests` alone read the working tree's `.gatekeeper.yml` where `origin/<base>` has none yet (the PR that adds it), saying so once; every merge-judging command keeps the base's. The cloud setup script is `.agents/scripts/cloud-setup.sh` unless the base's `.agents/loop.yml` names `cloud.setup_script`. `loop-migrate`, the `## Loop settings` block and every `Key: value` line reader (`Affected tests:`, `Test report:`, `Gate cost:`, `Cloud setup script:` ...) are deleted; `acceptance.py` reads `checks.acceptance.budget` (#4039).

## 0.37.43 - 2026-12-09

- `gate_steps` with one step beside `on_demand` steps keeps loop.md's `Affected tests:` narrowing: `affected-tests --record` records the narrowed run in that step's place, and `land` and `queue-select` reuse it, so a PR's tests run once, on its head; a `gate_steps` with two or more steps that are not `on_demand` can't narrow, and `check setup` and `check build` now say so in one line (#4060). A `where: host` step's narrowed run in a cloud session is left for a host, as any `host` step is, instead of failing (#4064).
- `queue-select` reads a PR's record on a squash merge queue too: the queue's one-parent commit is the PR its subject ends `(#<n>)` with, and the record counts only when that PR's head (`refs/pull/<n>/head`) merged onto the commit's parent gives the commit's tree; a rebase queue's batch still runs its affected tests whole, and `queue-select` says why (#4060).

## 0.37.42 - 2026-12-09

- `verifier.same_family: when_unavailable` reads the verdict's `Harnesses:` record (the launcher's `<report>.harnesses`: each candidate of the loop config's `agents.verifier`, harness and `fallback`, as `<harness>[/<model>]` with its availability) in place of the `Routes:` record and the host config's `verifier_routes` / `verifier_routes_off`, which are no longer read: a same-family verdict lands only when exactly one candidate is `selected`, on the verdict's own harness, and every candidate of another (or an unknown) model family, at least one of them, was `unavailable` (a record of the author's family alone is refused), `agy/gemini-*` being Gemini's family. `VERIFIER_ROUTES`, `route_for_family` and the `agy`/`antigravity` → `gemini` mapping are gone; `gemini` stays the model family `kin()` reads (#4038).

## 0.37.41 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.40 - 2026-12-09

- gatekeeper: `gatekeeper.py` loads the shared `_installed.py` from its own folder instead of its inline resolver: a sibling skill comes from the tree it runs from (a checkout's own included), else Claude Code's cache; the fixed user-level paths (#2664), `skips_checkout` and the "counts only with" note on a "not installed" line are gone (#4021)

## 0.37.39 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.38 - 2026-12-09

- gatekeeper: `approvals.py write-pending N [N ...]` writes the `gate` status and verifier events of the named PRs only, one PR read each, and the 403 hint names the form with the PR; with no number it walks every open PR from the open-PR list alone, with no extra read per PR (#3965)

## 0.37.37 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.36 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.35 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.34 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.33 - 2026-12-09

- A script that needs another package's skill and finds none, run from a git checkout of the pack, now says the checkout counts only with `AGENT_SKILLS_CHECKOUT=1`. Before, it said to install the package that ships the skill, though the skill sat beside it and only the checkout rule (#2485) had skipped it (#3600).

## 0.37.32 - 2026-12-09

- `approve spec` and `approve plan` under Omnigent add the recording session's `Session:` link to the record, as a claim does (#3970)

## 0.37.31 - 2026-12-09

- Gatekeeper tests: one left at the repository root reads the fixture project's policy, never this repo's live `docs/agents/gatekeeper.md`, so an edit to it no longer breaks them (#3990).

## 0.37.30 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.29 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.28 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.27 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.26 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.25 - 2026-12-08

- `check build` names the GitHub rate limit, with its reset time, when the read of an issue author's write permission or of the account running the loop went unanswered for it, instead of saying the author "can't write to the repo" or "the forge names none"; it still refuses. The forge port gains `throttle(login=None)` (#3953).

## 0.37.24 - 2026-12-08

- `approve spec` and `check build` (a PR's linked issues, and `--issue <n>` before the PR) lint each spec with `issue_lint.py` at the `spec` stage under the base policy's `issue_lint.mode`: `off` (the default) runs nothing, `warn` prints each finding on stderr and passes, `enforce` refuses on each error naming its rule and fix, `approve spec` posting nothing and adding no label. An issue created before `issue_lint.since`, compared as instants in UTC, passes with a one-line notice (one with no creation date is linted, and a `since` that is no date grandfathers nothing); `wayfinder:*`, `exempt_kinds` and `exempt_labels` pass silently. `check setup` refuses an `issue_lint.since` that is no ISO 8601 date, and, where the tracker is GitHub, `.github/ISSUE_TEMPLATE/` exists and github-tracker's `issue_forms.py` is installed, reports its `--check` drift as a problem; any of those absent, it skips the check. `issue_lint.py`'s check target also reads `**Check**:`, the colon outside the bold (#3929).

## 0.37.23 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.22 - 2026-12-08

- `gatekeeper.py lint-issue` lints an issue or its spec with the new tracker-agnostic `scripts/issue_lint.py`: hygiene (the deny list, local paths and private hosts in a public repo's issue, placeholders), labels, a title and a body, and the size-tiered canonical spec (`Problem`, `Solution`, `Acceptance` with `Before merge` checks and `After merge`, `Out of Scope`, plus `Implementation Decisions` and `Testing Decisions` at `size:M` and `size:L`). `--json` prints the Stage 2 verifier's payload, its `spec_sha256` the digest `approve spec` names the spec by; `--post-comment` keeps one sticky `<!-- issue-lint -->` comment, edited through the tracker port's new `edit_comment` operation. gatekeeper.md takes an `issue_lint` section (`mode` defaults to `off`; no gate point reads it yet) (#3928).
- The gate's `## Spec` comment lookup (`headed`) also skips a `> 🤖 AI` banner with words after it and reads CRLF as LF, through the linter's `issue_lint.first_line`, so `lint-issue` and `approve spec` always pick the same spec; `ROW` and `SIGNOFF` are now `issue_lint.py`'s (#3928).

## 0.37.21 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.20 - 2026-12-08

- gatekeeper: every line `land` prints about a candidate PR names that PR (`PR #8: the PR names no issue …`), since `land` judges every open PR into the base and another PR's gap read as one on the PR being landed (#3834).
- gatekeeper: `job.py`'s guardian no longer leaves SIGTERM ignored in the job it starts: an ignored signal survives exec, so every job, and every test it ran, ignored SIGTERM, and a terminate never stopped it (#3867)

## 0.37.19 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.18 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.17 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.16 - 2026-12-08

- gatekeeper: `apm.yml` lists `antigravity` in `targets:`, so a project that targets only Antigravity gets its skills in `.agents/skills/` (#3764)

## 0.37.15 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.14 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.13 - 2026-12-08

- `land --wait` runs its next round at the poll that sees every watched head's required checks turn green, instead of after the 5–9 minute nap, and at the first poll when they turned green while the round ran; a line it says again between rounds is stamped `[as read at HH:MM:SSZ]`, so a repeat no longer reads as a fresh read (#3839).

## 0.37.12 - 2026-12-08

- `check build` installs the git hooks a checkout lacks (or warns naming the install command), and `check-fast` now covers the changelog and whitespace checks of `lint-changed`.

## 0.37.11 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.10 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.9 - 2026-12-08

- Each skill's `scripts/` ships a `.gitignore` holding `__pycache__/` in place of the `__pycache__` marker file, which apm 0.39 no longer deploys into a skill: the bytecode a script run or an import writes into an installed skill stays out of the consumer's `git status`, and apm leaves it out of the lock (#428). `gatekeeper.py` sets `sys.dont_write_bytecode` before it loads its sibling modules, so a gatekeeper run writes bytecode for none of them (#3786).

## 0.37.8 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.7 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.6 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.5 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.4 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.3 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.2 - 2026-12-08

- `approvals.py local-ci --record` now exits 1 when pushing the gate record to origin fails, instead of exiting 0 with only a printed note; the record stays in the clone. The explicit local-only route, `--rerun --no-push`, still succeeds without pushing (#3783).

## 0.37.1 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.0 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.36.70 - 2026-12-08

- `gatekeeper`: a heavy step (`approvals.py heavy`, `affected-tests`, a `local-ci` step) takes the lead's `LOOP_HEAVY_LOCK` itself when the variable is set, so a host worker no longer wraps its runs in a `perl` flock. Its wait says so every 60 s and beats the gate event, as a slot wait does; a child the step starts never inherits the lock, even from an environment built before the step took it; and a process's every heavy step takes it, not only its first.

## 0.36.69 - 2026-12-07

- gatekeeper: a `gate_steps` step may name `select`, a selector run from the head's merge base; a step it doesn't pick gets a skip record, keyed by the tree, that base and the setting, which `land` counts as the step's pass, so a docs-only head needs no build of a step that doesn't read docs; `check merge` lists each step `land` needs and which has no record (#3745)

## 0.36.68 - 2026-12-07

- gatekeeper: `verdict` stays strict on a delta pass's new mutant, and its refusal now names the field to write (`Caught by: repro|test|acceptance|proof`, or the mutant as a path or name alone on the previous pass's `Mutants:` line) so the verifier rewrites its own report (#3725)

## 0.36.67 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.66 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.65 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.64 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.63 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.62 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.61 - 2026-12-06

- `gatekeeper.py`: support `--withdraw` on `approve spec` and `approve plan`, posting a `Withdrawn: <point>` record that supersedes earlier approvals (and closed spec-only findings), removing `approved:<point>`, and restoring `needs-owner` (#3639).

## 0.36.60 - 2026-12-06

- `gatekeeper`: preserve existing spec approvals when trailing `Before merge:` / `After merge:` test-file checklists are appended to an approved spec, while still invalidating approval on prose edits, non-checklist additions, or edits to owner-approved checklist items (#3613).
- `gatekeeper.py`: resolve `kin()` from the model word for multi-family harnesses such as `agy` (`agy/gemini-...` -> `gemini`, `agy/claude-...` -> `claude`, unknown or missing model -> `unknown`), so independent-family checks and route mapping treat agy-hosted models by their actual family (#3618).

## 0.36.59 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.58 - 2026-12-05

Harmonize `Caught by:` parsing across `_reproduced_finding` and `verifier_metrics` (`test` source, leading-token detail matching, backtick handling, and lowercase/semicolon test coverage) (#3627).

## 0.36.57 - 2026-12-05

- `gatekeeper.py`: print the blocking run's arguments, pid, and `kill -- -<pid>` stop command when `local-ci` waits behind or follows a live detached run, key `--step` detached runs by `(head, steps)` so a hung step does not block other steps, and treat zombie processes as dead in `since()` (#3620).

## 0.36.56 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.55 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.54 - 2026-12-05

- gatekeeper: update `policy.md`'s `bot.<login>` row to document multi-pack `kzarzycki/agent-skills/<pack>` bumps (including `-dev` and legacy `-next` tags) and `exempting()`'s `pin_target` path (#3601).

## 0.36.53 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.52 - 2026-12-05

- `gatekeeper`: `catch_up` carries a stacked PR's verdict across a clean rebase onto the base after its dependency squash-lands (including when the dependency contained merge commits of the base), once `git merge-tree` proves the dependency's changes are already absorbed into the new base and `git range-diff` marks every PR commit above it unchanged (#3614).

## 0.36.51 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.50 - 2026-12-05

- `gatekeeper`: allow a delta-pass `(major)` or `(blocker)` finding with an unlisted `Mutant:` line when its unfenced body declares a failing-test or concrete-reproduction `Caught by:` source (`repro`, `test`, `acceptance`, `proof`), keeping the `"a new survivor is a minor"` refusal for un-reproduced mutation survivors (#3616).

## 0.36.49 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.48 - 2026-12-03

- `claim` on a closed issue writes no `Assigned:` record and says the issue is closed (#2591).

## 0.36.47 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.46 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.45 - 2026-12-03

- gatekeeper: a removed policy key, section or value now warns on the base and is refused only by `check setup` on the working tree (#3428). Every loop step reads `origin/<base>`'s policy, so a PR that bumps the pins and deletes a removed key (such as `loop.delegate`) failed every step until it merged. Now each such read drops the key or section, or reads the value as its replacement (`levels.<level>.spec|merge: owner` as `approval`), with one `ignored: <file>'s `<key>` is gone (#<issue>): <fix>` line on stderr per run; `check setup` reads the working tree's policy strictly and exits 1 naming any removed key or value there, whatever the base sets, and still lists the base's other refusals (no block, off schema). The 0.36.8 note that a consumer deletes the #3181 keys "in the same PR that bumps its pins" now holds, and so does every later removal: none needs a two-step adoption. `affected-tests`' run budget and `omnigent_agent.py wait-for`'s gate stall limit now keep `timeouts.run` on a policy that still sets a removed key, where they fell back to the default.

## 0.36.44 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.43 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.42 - 2026-12-03

- `check merge` and `land` run from a PR's own checkout now say why they refuse and how to fix it: run from a clean checkout of `origin/<base>`, with the `git fetch` and `git checkout --detach` command (#2923).

## 0.36.41 - 2026-12-03

- Add `--breakdown` and `--json` to `scripts/verifier_metrics.py` for verifier ROI (addressed blockers/majors per verified PR), severity, pass-by-pass, pass-2+ `Origin:` (`missed`/`regression`/`repeat`/`new`), and detection-source (`review`/`repro`/`mutation`/`acceptance`/`proof`) metrics (#3521).

## 0.36.40 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.39 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.38 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.37 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.36 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.35 - 2026-12-03

- The pack's selector (`tools/affected_tests.py`) now selects the tests that import a changed script, directly or through other files of the repo (read from the AST), where the name match decides. A drift test that builds an app from its routes was skipped when only a route or schema module changed (#3262).

## 0.36.34 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.33 - 2026-12-03

- The default branch is what origin says its HEAD is now (`git ls-remote --symref`), and the clone's recorded `origin/HEAD` answers only when origin can't be reached: `git fetch` never moves the recorded one, so a clone made while the default was another branch read the policy, `local-ci`'s base, `check build`'s changed files and the `forge_remote` setting from that branch. One lookup, `events.default_branch`, serves them all and asks origin once per run (#3197).
- `mechanical()`'s docstring names the `-dev` pre-release refs, after their rename from `-next` (#3197).

## 0.36.32 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.31 - 2026-12-02

- `scripts/acceptance.py <issue>` skips a `# acceptance: live` check as `--all` does, unless `--live` asks for it, so a spec's run before its change merges is not red for a check that needs the merged change (#3397).

## 0.36.30 - 2026-12-02

- `land` runs the loop's `env-sync` after a landing whose diff touches the cloud setup script (`.claude/claude-cloud-setup.sh`, or loop.md's `Cloud setup script:` line) and prints the stale line with its apply command; a diff that leaves the script alone makes no environment call, and a failed check never fails the landing (#989).
- `local-ci --record --place` runs the gate on the Placement host with a free slot and the lowest load, as `omnigent_agent.py gate-host` picks it, and says in one line where it ran or why it stayed; the policy's `loop.gate_exclude_hosts` are never chosen, and a held gate slot now names its holder's pid in its lock file (#1139). `land` takes no `--place`: it runs no gate (the verifier's record on each head is its proof), so it has none to place.
- gatekeeper: `scripts/verifier_metrics.py` (`verifier-metrics <owner/repo>... --since <date> [--days N]`) prints, per verifier family and tier, the findings by resolution (`ADDRESSED`, `WONT_FIX`, `INVALID`), the `INVALID` share, reverts after a satisfied verdict on the PR's final head and passes per landed PR, read-only from GitHub. The lead's and worker's thread replies now start with the reason word, which the report reads. The replay set of past bad changes stays open (#1252).
- `durations --record` takes `--tests-out` for each test's time beside each file's, and `durations --check <durations.json> [--tests <file>]` lists the slowest files and tests and fails, naming the file, test, time and budget, for each one over `timeouts.file_budget` or `timeouts.test_budget`; both keys are optional in the policy's `timeouts` (#1400).
- `forge_remote` asks git for the remotes alone when the checkout has only `origin` (or none), since every rule ends in `origin` there: one git call instead of six, which halves the git calls of a `land` (#1400).
- loop.md's lines that scripts read move into one fenced `yaml` block under `## Loop settings` (`affected_tests`, `test_report`, `gate`, `gate_base`, `gate_cost`, `wall_clock_variable`, `acceptance`, `cloud_worker`, `placement`, `lead_autocompact`, `tools`, `verifier_session`, `orchestration_backend`), read by one loader, `loop_setting`, on the policy block's parser: an unknown key or a wrong type is refused naming the key, and a key set in the block and as its old line is refused. A loop.md with no block reads its lines as before. `approvals.py loop-migrate [<loop.md>] [--write]` writes the block from the old lines; policy.md, Loop settings, documents every key. `acceptance.py` reads its budget through the loader and now declares PyYAML (#2830). A second `yaml` block under `## Loop settings` is refused, naming it (#2830).
- A pack bump to a `-dev` tag skips the spec gate as a `-next` one does: `-dev` is the dev line's new suffix, and the old `-next` tags stay accepted (#3334).
- No changes in this package; bumped in lockstep.

## 0.36.29 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.28 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.27 - 2026-12-02

- `land --wait` on a base whose ruleset requires GitHub's merge queue is now `land` with no flag: it enqueues each PR, prints its queue position once and exits 0, and never sleeps or reads the queue again, so a waiting land no longer spends GraphQL quota; a later `land <pr>` still reads a removed entry (one comment, one enqueue, draft on the second red). The Mergify and local-queue waits are unchanged (#1287).

## 0.36.26 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.25 - 2026-12-02

- `approvals.py check build` refuses an issue assigned to anyone but the account running the loop, not anyone but its spec's approver: since anyone can add `approved:spec`, an issue a teammate approved and its assignee builds now passes (#3282).

## 0.36.24 - 2026-12-02

- `acceptance.py` runs a `*.py` check as `uv run python <check>` from the repo root, executable or not, so it imports the project's packages; it prints a `SKIP` line with the reason for every file it does not run, so a check committed without its exec bit is seen, and never runs a dotfile, `.md`, `.txt` or `.json` file, whatever its mode (#3216).

## 0.36.23 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.22 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.21 - 2026-12-01

- `check merge` no longer refuses a high-risk PR for a verdict whose heading names a lower tier (`mid`, `small`), and a pin bump's verdicts are no longer judged by the tag's own tier rule: per-risk models in `agents.yml` replace the tier word (#2979).

## 0.36.20 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.19 - 2026-12-01

- gatekeeper: `verifier_pass.py` is the one predicate of a Codex verifier pass on a head, read from a PR's REST reviews and comments by the rules of `passes()`: the verifier heading is the start of the body and the author is the PR's author, the account running the guard or a collaborator with write permission. A comment of `cloud_verifier.py`'s own (its `## Verifier report`, or a thread's `Head:` first) counts from such an author (#3003)
- `check merge` (and `land`) refuses an issue whose native parent carries an approver's stale `approved:spec`, with the parent's "an approver adds it again" line, whatever `spec.auto` says for the child (#3097).

## 0.36.18 - 2026-12-01

- `gatekeeper.py hold <n> [--why <reason>] [--release]`: sets (or lifts) the `loop:hold` label on an issue or PR with a comment naming who and why, the manager's stop or hold command; the pre-push and PR-create check in engineering-hooks refuse a held number's push and PR (#2998)

## 0.36.17 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.16 - 2026-12-01

- `local-ci --record` (and `affected-tests --record`, `--rerun`, `--step`, `--head-proof`) on a checkout with changes is refused at once, naming the changed files, before it detaches, reads a step name's plan or a narrowed base, or takes the host's heavy slot, instead of running the whole gate and then recording nothing (#3006).

## 0.36.15 - 2026-12-01

- `check merge`'s second risk line names only the sources that gave a rating (the label, the verdict or both), and conflicting labels with no verdict no longer "disagree" with a verdict (#2962).

## 0.36.14 - 2026-12-01

- gatekeeper: `check merge` reports a verifier pass with no blocker or major whose only unrun items are `Not run: <step>, owner action: <what>` lines as `waits for the owner: <each action>` (exit 3), not `not satisfied`; `approvals.py verdict` posts a report's `Not run:` lines in the review's visible block so the gate can read them; the lead posts one owner card listing the actions (#994).

## 0.36.13 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.12 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.11 - 2026-12-01

- gatekeeper: tests pin one `inputs` reuse rule for `local-ci --record`, `gate-record <head>` and `land`'s read (`reusable`): a step reused for unchanged `paths` (two keyed steps), an input change ending the reuse in all three, and `approvals/local-ci` shared by every worktree of the clone through `git rev-parse --git-common-dir`, on purpose. The refusal reported by a consuming project came from a pack older than #2042, which made `gate-record` read a keyed step by its tree alone; no code change was needed (#3277).

## 0.36.10 - 2026-12-01

- gatekeeper: a required check whose name holds spaces, such as a called workflow's `loop / check`, is read as one check, so `loop:approvals merge` no longer waits on `loop` and `/` (#3246).

## 0.36.9 - 2026-12-01

- **Breaking for `loop.required: false`: a PR outside the loop exits 4 at `check merge` (#3218).** A person's PR with no loop trail now exits 4, not 1, so it can pass a required `loop:approvals` status; `land` still refuses it. A consumer repo's `ci:approvals` task (or whatever posts `loop:approvals` from `check merge`) must map exit 4 to `success` and keep 1 as `failure`, in the same PR that bumps its pins: left as it is, every person's PR reads 4 as a failure, as it read 1 before. Repos with the default `required: true` see no change.
- A loop trail is only what the loop leaves: a verifier review, or on the PR or an issue it links a claim (`Assigned:` or `Handover:` record), an `Approved: spec` or `Approved: plan` record, or a `loop:*` label. A bare `approved:spec` label no longer puts a PR into the loop, since a team may label every issue that way as its own approval; it is still the approval a loop PR needs.
- An outside PR that matches a risk rule (`risk.paths`, `risk:high`, or another risk term) exits 1 at `check merge`, naming the rule, until a person adds `approved:merge` after the head's last push: the same label rule as a feature branch's merge, so a later push voids it and a bot's label never counts.

## 0.36.8 - 2026-12-01

- **Breaking: no setting names who approves (#3181).** `loop.owner`, `loop.delegate`, `loop.delegate_spec` and `loop.approvers` are gone: an approval is the label itself (`approved:spec`, `approved:plan`, `approved:merge`), or the go and the record someone writes. Any labeler's approval counts once the keys are gone (labelling takes triage access), with the freshness rule unchanged (an `approved:spec` label counts when added after the spec's last edit) and the head-pinned go still the only go into the default branch. A bot or an app never approves: a label, status, go or record written by an account GitHub types as a bot, or whose login ends in `[bot]`, counts for nothing; the type is now fetched for label events, comment authors and commit statuses.
- **What a consumer repo changes, in the same PR that bumps its pins** (the old pinned scripts refuse the new names and the new ones refuse the old): delete `owner`, `delegate`, `delegate_spec` and `approvers` from its policy file (a policy that still sets one is refused, naming the key, and `check setup` prints that refusal); rename the `owner` value of `levels.<level>.spec` and `levels.<level>.merge` to `approval` (`owner` is refused, naming the rename); and drop `--by` from any script that calls `approve spec|plan|merge|breakglass` (the record is written the same, `By: owner` stays its wire format so records already on open issues stay valid, and a script still passing `--by` is refused, naming the fix). `approve ... --by delegate` and the `delegate <pr>` verb are removed.
- `approval` means an explicit approval by someone, never a bot; it keeps the record with its text digest beside the label for specs and plans. Break-glass is recorded by any non-bot account with write access, its status and record staying as the audit trail; there is no login to name.
- gatekeeper: `check build` no longer reads the lead's session labels or prints the `inherit.work_items` advice line (#3235).

## 0.36.7 - 2026-12-01

- gatekeeper: under Omnigent, `check build` prints one advice line when the lead's session doesn't name the issues the PR builds in its `inherit.work_items` label. It reads the labels with the host's Omnigent login, prints nothing without a login or a server (as in a cloud VM), and never fails the check (#3226).

## 0.36.6 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.5 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.4 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.3 - 2026-11-30

- `check setup` warns, under its `on GitHub` group, when the repository's `allow_auto_merge` is off, and prints its findings under the same two group names as the new policy.md section "Where each setting lives", which lists every GitHub setting and every `docs/agents/gatekeeper.md` key the loop depends on and what happens when each is off (#3182).

## 0.36.2 - 2026-11-30

- gatekeeper: `loop.required` replaces `loop.opt_out`, inverted: `required: true` (the default) holds a PR with no loop trail, `required: false` lets it pass. A policy that still sets `opt_out` is refused at once, with no deprecation period, naming `required` (`check setup` prints the refusal). A consumer repo whose `docs/agents/gatekeeper.md` sets `loop.opt_out: true` must write `loop.required: false` before it bumps its pins; one that never set `opt_out` changes nothing (#3183).

## 0.36.1 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.0 - 2026-11-30

- gatekeeper: `land.needs` (capability tags such as `env:loop-work`, `net:forge-direct`) replaces `land.where`, which is gone and refused with a pointer to it: `land` refuses, naming the missing tags, the host config key and the matching environments, where the host or cloud route's offers (`offers`, `offers.<owner>/<repo>`, `host.<name>.offers*`, `cloud.<kind>.offers` in `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host`, defaults `os:<platform>` plus `net:forge-direct` on a host and `os:linux` plus `env:loop-work` in a cloud session) lack one; a malformed tag or unreadable host config is refused; new read-only `match-hosts [--repo] [--needs] [--json]` verb lists the matching environments (#3133).

## 0.1.43 - 2026-11-30

- gatekeeper: `verifier.same_family` adds `when_unavailable`, landing a same-family verdict at any risk level only when the verdict's `Routes:` record (read from `<report>.routes` and posted by `record verdict`) shows every other-family route from `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` (`verifier_routes`) off or unavailable at verifier start, refusing otherwise and naming the route that was available; removes the dated same-family policy override (#3132).

## 0.1.42 - 2026-11-29

- `heavy <command>` now runs inside `heavy_slot()`, exports `LOOP_GATE_SLOT_HELD` so nested `heavy` calls reuse the slot, and holds the slot until the command's process group and tracked detached descendants exit via `scripts/job.py` (moved to `gatekeeper` so `gatekeeper` needs no upward dependency on `loop`); `take_slot()` adds host-config load-ceiling (`max_load_1m`, `load_wait_seconds`) and concurrent-job memory/swap admission (`min_available_mb`, `max_swap_used_mb`) that free the slot and exit with `loop.machine_exit` on timeout; and `orchestration_host = true` makes `heavy` and `heavy --check` refuse with `machine_exit` before starting unless `--override <reason>` is supplied and logged (#3128).

## 0.1.41 - 2026-11-29

- `record verdict` skips posting a duplicate PR review and inline threads when an identical verdict (same head, review body and inline findings) is already on the PR (#3101).

## 0.1.40 - 2026-11-29

- `check merge` accepts a not-satisfied verdict on an unchanged head when a spec approval newer than it closes every finding in it by name (`Closes: F1 of the pass-<n> verdict on <sha>`, written by the new `approve spec --closes`), printing each finding with its approval and running no new pass; a finding left open, an earlier approval or one naming nothing still blocks (#2992).

## 0.1.39 - 2026-11-29

- `land` from a cloud session whose proxy refuses the REST merge with a path rule ("not permitted through this proxy") now names both fixes: attach the repo with push access (`add_repo`), or land from a host checkout (#1789).

## 0.1.38 - 2026-11-28

- gatekeeper: `write-pending`, run on the host that lands, writes the `gate` status of each open PR head whose pass record is on origin and pushes a cloud verifier's event branch to its `refs/loop/` ref, since a cloud session's proxy refuses both writes; it runs no gate and writes nothing no record backs. The refusal lines of `local-ci --record` and the events push name it (#3053).

## 0.1.37 - 2026-11-28

- `approvals.py report` and `verdict` refuse a blocker or major with a `Sibling: … not run` line unless the report's `Budget:` line says why (#3033).

## 0.1.36 - 2026-11-28

- `approvals.py verdict` (and `report --prior <previous report>`) refuses a delta pass's major whose `Mutant:` isn't on the previous pass's `Mutants:` lines (#3032).

## 0.1.35 - 2026-11-28

- The verifier-report `Path:` check reads a `Path:` line at the start of a line, in any case, outside a code fence, and the `present at` refusal reads the parsed `Origin:` value, so any spacing after `Origin:` is refused (#3051).

## 0.1.34 - 2026-11-28

- `loop.required_checks` in the policy lists check names that must be green on the head even when the forge requires none: `check merge` and `land` hold the merge on a listed check that is missing or not green, and name it. Where the forge does require checks, the list adds to them; a policy without the key behaves as before (#3023)

## 0.1.33 - 2026-11-28

- `approvals.py report` and `verdict` refuse a blocker or major with no `Breaks:` line (and no `Path:` line for a standing bar), refuse a delta finding with no `Origin:` line or a `present at` major that breaks no Acceptance line, and read `SATISFIED:` from the counts (#3031).

## 0.1.32 - 2026-11-28

- The `reviewed()`, `carries()` and `rerun_tests()` docstrings and `engineering-loop`'s R5 say what the code does: a clean merge of the base or a clean rebase carries a verdict with no setting, and only a failed test the change did not select again is a flake candidate (#2966).

## 0.1.31 - 2026-11-28

- `check merge` and `land` read loop.md's new `verifier.same_family` (`never`, the default, `low` or `high`): the highest risk level at which a verdict from the author's own family may land (a heading naming `same-family`, the family of the PR body's `Impl:` signature, or none), refusing above it and naming the setting; `verifier.same_family_until` (a quoted `YYYY-MM-DD`, checked when the policy loads) lifts it to `high` through that day for an outage and falls back after (#609).

## 0.1.30 - 2026-11-28

- `carry_over_main`, `loop.ci` and `loop.batch_queue` are gone: a policy that sets one is refused, naming the key. A merge of the base into a PR head keeps the verdict only when git shows it added nothing (same tree, or a clean merge with an empty `--remerge-diff`). `check queue` and `batch` were already gone; the narrowed `local-ci` of a repo with no CI and its rerun warning go with `ci`. (#654)

## 0.1.29 - 2026-11-28

- `gatekeeper.py --help`, `SKILL.md` and `verbs.md` say what the code does, in six places: check setup's Mergify drift check is named among the reads of the checkout's policy (and the differing-copy warning only where the base's copy is read); the verifier-review paragraph states its two exceptions; the `check`, `rerun-tests`, `gate-record` and `record approval` listings and usages say when the whole selection reruns, how a step is found by its inputs, what a head with no tree prints, and that a breakglass withdrawal still takes `--head`. Tests pin the wording (#2952).

## 0.1.28 - 2026-11-28

- `check merge`, `land` and `record verdict` print the risk a PR's `risk:*` label and the verifier's `Risk:` line state (`risk: medium`) instead of `risk: low` when no gate rule rates it higher, and name both when they disagree; `land` no longer reports "the PR closes no open issue" for a merged PR whose `Closes #n` issue the merge closed (#2876).

## 0.1.27 - 2026-11-28

- `gatekeeper.py`'s module docstring, and so `gatekeeper.py --help`, is a short summary (72 KB before); each verb has its own `--help`, and the full usage lines and prose it held are in the new `verbs.md` (#2834).

## 0.1.26 - 2026-11-28

- A generated bump of any pack of this repository counts as a mechanical pack bump: its `apm.yml` may change the `ref:` lines of several `kzarzycki/agent-skills/<pack>` dependencies at once, each to a stable or `-next` tag of its own pack (`omnigent-v0.1.34-next`), and its spec needs no approval (#2926).

## 0.1.25 - 2026-11-28

- `check merge` accepts a pass at the cap or later with only minors open once the PR body carries the lead's `Cap: #<follow-up>` line, as it does for majors; a blocker, a pass below the cap, a verdict with nothing open, or a verdict whose posted summary carries a `Not run:` line (a run never made) still refuses. `verdict` now keeps that `Not run:` line in the posted summary (#2925).

## 0.1.24 - 2026-11-28

- `approvals.py land --json` prints, after its usual output, one JSON line per PR it judged: `pr`, `head`, `state` (`merged`, `queued`, `waiting`, `needs-owner`, `refused`), `cause` and `url`, so a caller that routes on the exit code can tell a queued PR from a merged one, a red base from a PR's fault, and a running check from a wait on a person. Exit codes and the output without `--json` are unchanged (#2829).

## 0.1.23 - 2026-11-27

- `land` under `land.queue: mergify` tries a hand-over call GitHub answers with a 5xx again (after 2, 10 and 30 seconds); one that still fails ends `land` (and `land --wait`) with exit 1 and one line naming the error, so exit 0 means queued or merged (#2405).

## 0.1.22 - 2026-11-27

- `approvals.py check session <pr>` fails a PR body whose `Impl:` line has no `Session: <server>/c/<id>` part, and `check merge` runs the same check; a body with no `Impl:` line passes. A lead's `Impl:` signature carries its session link, and `lead.md` step 1 runs `claim <issue>` when it takes the issue (#2825).

## 0.1.21 - 2026-11-27

- Gate records and loop events move off `refs/heads/`: a host publishes a record at `refs/loop/gate/<tree>-<key>` and an event at `refs/loop/<kind>/<branch>`, and a cloud session whose push is refused still pushes the `loop-gate/` or `loop-event/` branch, which the new `loop-refs.yml` workflow moves and deletes. Every reader reads `refs/loop/` first, then the branch, and `drop_records` sweeps both names. The first `land` after the upgrade (and `prune-records`) runs one sweep that moves the old branches and deletes `claude/*` branches whose PR is merged or closed (#2821).

## 0.1.20 - 2026-11-26

- The `land` docstring now says the GitHub merge queue path still sweeps `loop-gate/` record branches (#2785).

## 0.1.19 - 2026-11-26

- The first claim from a cloud session now sets the issue `Session` field where no issue holds a value yet: `check setup` reads the field's id over GraphQL (else REST) and records it as `loop.session_field_id` in `docs/agents/gatekeeper.md` (commit it), and a claim where GraphQL is refused reads it first. A repo with no recorded id behaves as before (#2690).

## 0.1.18 - 2026-11-26

- gatekeeper: the forge's remote is the current branch's upstream's remote, else `forge_remote` in the policy's `loop` section, else `origin`, one helper (`events.forge_remote`) every fetch, push and policy read of `approvals.py` and the loop events goes through, so a worktree whose branch tracks a fork judges and lands against the fork's repo and base (#2710).

## 0.1.17 - 2026-11-26

gatekeeper: a cloud session's loop event is also pushed as the branch `loop-event/<kind>/<branch>`, which its proxy lets a VM write, so a supervisor reading `events.py read` sees a cloud lead's `wait-on`, `end-on done` and `end-on needs-owner`; `read`, `wait` and `clear` take the branch form (either `loop-event/` or `claude/loop-event/`) beside `refs/loop/`, so `land` and `reap` remove it with the PR's other refs (#1603).
- `loop-gate/<tree>-<key>` record branches no longer pile up on origin (#1869). Only `land`'s own merge deleted them, so a PR merged through Mergify or a merge queue, merged by hand, or closed unmerged left its records behind, and a cloud session cannot delete a ref. Now every `land` ends with the same sweep (new `approvals.py prune-records [--head <sha>...]` runs it by hand): it deletes the records of each named PR that is merged by then, and any record over a day old whose tree is no open PR's head. A refused delete or unreadable PR list is one warning line and never fails the land. A consuming repo gets this with the release, with no workflow to add.
- gatekeeper: a queue red on a diff no test can reach is retried, never counted against the head (#2146). When the PR's changed files hold no `select.build_inputs` file and touch no `select.checks` path (the cut `affected-tests` runs by), a `failed_checks` removal from GitHub's merge queue, or a dequeue by Mergify, leaves the PR ready and enqueues it again, so a flaky test or a loaded runner no longer turns an unrelated PR back to draft on its second red. After 3 such reds at one head the next counts as any other, so a suite broken everywhere still stops the PR; a diff that reaches a test, and a project with no `select`, count every red as before. The GitHub queue also retries a red whose every failed test (the `FAILED <id>` lines of the failing job's log) has an open `Flaky: <test id>` issue, counting it against the same 3 retries; a log with no such line, or one test without an issue, counts as before (Mergify's dequeue reads the failed jobs its status comment links for the last attempt, and retries on the same two grounds, only from a comment whose `left_at` is after the head's push, the last ready and the last retry record at the head; every red required check must be a known flake). A pre-push hook calls `affected-tests` for the same cut: a CI-only diff selects no product test.
gatekeeper: `land` writes the landed head's record into its `land` status before it deletes the record ref (`Landed: record <tree>-<key>`, or `Landed: no record`), and `loop-metrics` reads that status per merged PR and prints `merged with no record N of M` again, in place of `not measured yet (#2310)` (#2310).
- tests: the queue's select test (`test_the_floor_finds_a_select_prs_record_from_a_batch_checkout`) sets `GATE_SLOTS=off` and a cache of its own, so a bare run takes none of the host's real gate slots and no longer fails after 60 s on a host whose slots are all held (#2339).
gatekeeper: a `select.checks` command that `affected-tests` runs for a non-product change is stopped at `timeouts.run` with its process group, all the checks together, exiting 124 with one line naming the budget; it ran unbounded and held the host's heavy slot (#2346).
gatekeeper: a timed-out `affected-tests` run with no `Affected tests:` line names the missing line ("the whole suite (no `Affected tests:` line)"), not `Gate: full`, which the project may never have set (#2361). engineering-loop: worker.md says what `affected-tests --record` records nothing for (a run that fails, one with no `Affected tests:` line, the opt-out's full check, a gate with `gate_steps`), and SKILL.md says a selection over half the suite runs as picked, with a skill-text test against drifting back.
- `check merge` under `GITHUB_ACTIONS` refuses a checked-out commit only when it is not on the base's history (`git merge-base --is-ancestor`), not when it is no longer the base's tip: a base that moved during the job leaves an older base commit, which the drift check then judges by its script and rule files (#2464).
- `levels.<level>.rerun` now defaults to `false` at every level; `high` and `critical` used to default to `true`. A repo that has a workflow pushing the rerun record opts in with `levels: {high: {rerun: true}, critical: {rerun: true}}` in `docs/agents/gatekeeper.md`; until then a high-rated head merges on the worker's record (#2472).
- `check merge`, `land` and `check setup` name a missing rerun workflow: where `levels.<level>.rerun` is on, the repo has CI and no workflow runs `local-ci --record --rerun` (directly or through a mise task), the refusal says the rerun record can't come and gives both fixes, instead of reading as a wait; `check setup` prints the same line for each such level and exits as before (#2473).
- A setting or section the gatekeeper doesn't know, under `levels` too, now prints one line (`<file> sets <key>, which this gatekeeper (<version>) doesn't know: this repo's policy needs a newer pack; merge main`) and the run goes on as if the key were absent, instead of refusing every command: a repo's main may set a key only a newer pack knows. A key within a small edit distance of a known key in the same section (`rerunn`) is still refused, naming the key it probably meant, and so is a wrong type on a known key (#2475).
- gatekeeper: finds the `omnigent-agents` script in the installed copy of the pack, never a developer checkout: a checkout (a git tree holding the marketplace file) is searched only where `AGENT_SKILLS_CHECKOUT` is set, as the pack's own tests set it (#2485).
- `check build` writes an `Owner: <session link>` record on the PR whenever the run has a session to name, and exits 1 when it cannot write it; a run with no session writes none and is not refused (#2494).
- `session_link` reads the lead's own link from `OMNIGENT_SESSION_LINK` (a `<server>/c/<id>` link, with no query, fragment or credentials) when the server variables are absent, so a cloud lead's `Owner:` record and claim carry its link (#2495).
- `claim <issue>` leaves an early claim as an `Assigned: @` record on the issue with the lead's session link, `--takeover` a `Handover:` record and `--release` a `Released:` one; `check build` exits 1 naming the holder when another session holds an unreleased claim, whenever the run has a session to name; a run with no session writes and reads no claim and is not refused (#2498).
- `record waiting <pr> --on <what> [--within <span>]` writes a `Waiting on:` record with a `Deadline:` (default 24h) on a PR that waits on another agent tree's go, and `--clear` ends it; the gate reads nothing of it, so a project that never writes one changes nothing (#2501).
gatekeeper: `select.non_product` lists globs of config that no build or test reads; such a path is non-product as `docs/*` is, so a docs and config diff selects no suite (`0 selected: non-product`) and only the checks its files can fail. A `build_inputs` glob or a check's `paths` still wins, and a project without the setting keeps the old rule that an unclear path tests (#2511).
- gatekeeper: `land` hands a PR whose test selection is the whole suite (loop.md's `Gate: full`, no `Affected tests:` selector, or a build input under `select.build_inputs_in_queue: full`) to the merge queue with a `loop:solo` label, which the rendered `.mergify.yml`'s `solo` queue rule (`batch_size: 1`) takes, so it is tested and merged in a batch of its own and affected-tests PRs batch as before; `timeouts --check` fails when the file drifts from it (#2553).
- gatekeeper: the pack's own CI finds its scripts in the checkout it runs in: a checkout counts when it is the `GITHUB_WORKSPACE` of the job running there, so main's push run, the nightly and the tag check run `nightly.py moved` again (#2560).
- gatekeeper: `check merge` and `land` print one line per required check that failed on the base's tip (its latest push run), with the run's link, and go on: a warning, since a flaky test must not block every landing. A run that failed before any test ran (no failed-test artifact) is refused instead, and a forge read that fails is said, not silent (#2565).
gatekeeper: the deny list (`LOOP_DENY_LIST`) lets an Omnigent session link (`<scheme>://<host>[:port]/c/<32 hex id>`) through, so a listed host name inside one no longer refuses a post, and still refuses the same name anywhere else; `gatekeeper.py`, engineering-loop's `nightly.py` and `omnigent_agent.py` now share the one check in `scripts/denylist.py`, and engineering-loop's public-repo rule says session links may be posted (#2571).
gatekeeper: two tests pin that a cloud session's green `local-ci --record` records and pushes the head's pass, and a failing gate records and pushes nothing (#2579).
- `session_link` takes the lead's own `OMNIGENT_SESSION_LINK` before the runner's primary session, which names the root of the session tree and so a manager, not the lead, when the lead was started under one (#2583).
- engineering-loop: `affected-tests` runs no test for a change that selects the whole suite (a declared `select.whole_suite` file; `select.checks` still run) when the project's CI is the merge proof (`loop.ci` not false): it records `whole suite selected; CI runs it` as the head's tests pass, and `--local` runs the suite here (#2621).
gatekeeper: `installed_scripts()` also finds a skill installed at user level (`~/.agents/skills/<skill>`, `~/.claude/skills/<skill>`), after the existing layouts, so a gatekeeper run from a checkout's source tree reaps worker sessions and starts `own-pr` instead of reporting `omnigent_agent.py is not installed` (#2664).
- a cloud claim that cannot find the `Session` field's id says the supervisor sets the field from the claim's record, not that a person should set it by hand (#2677).
- gatekeeper: the queue-only variant of `mergify.yml` names an always-on `lint` job beside the gated gate, and ships `queue-only-ci.yml`, the CI it describes, so a lint failure no longer first shows in the merge queue (#2687). policy.md tells a project whose `docs/agents/gatekeeper.md` says a PR head runs nothing to rewrite it to the lint rule.

## 0.1.16 - 2026-11-25

- A `gate_steps` step may set `on_demand: true`: `local-ci` and `local-ci --record` skip it, saying so in one line, `land` never needs it, and a `gate_steps` with every step on demand is refused; `local-ci --record --step <name>` runs only the named steps and records, publishes and reuses each pass by its inputs key, writing no `gate` status (#2295).
- gatekeeper: a claim names the Omnigent session that holds the issue (#2324). Under Omnigent, `check build`'s `Assigned:` record adds `Session: <server>/c/<lead's session id>` (the lead's, also when a worker or verifier runs it) and the issue's `Session` issue field is set to the same link with `setIssueFieldValue`. The field is optional and the account's owner creates it: without it, or where GitHub refuses GraphQL, the run makes one lookup and prints one line, and the claim, the record and the exit code are as before; a refused write is one line. Outside Omnigent nothing changes. Where GitHub refuses GraphQL, the field is set over REST (`POST .../issues/<n>/issue-field-values`), with its id read off an issue already carrying a value. `check setup` reports a missing `Session` field in one line with the steps to create it on GitHub, and exits as before.
- queue-select prints the floor for a project with no `Affected tests:` line (the `select` cut, then the full check), so a batch never merges a PR with no record untested; the refusal for an empty selection stays as a guard (#2362).
- `check build` and `check merge` no longer record a delegate's `approved:spec` label (added under the owner's login) as the owner's approval; an issue with the delegate's current record is left alone (#2430).
- gatekeeper: `timeouts.run` stays the one gate budget, and a selection over it fails fast (#2445). `timeouts --check` now also names, one line each, a marked workflow job's `timeout-minutes` (`# timeouts.run` after it), the variable loop.md's `Wall-clock variable:` names, a hand-set `land.wait`, and a nightly workflow (`# timeouts: nightly`) whose push paths differ from `select.build_inputs`. `durations --record` turns the nightly's JUnit XML or `--durations=0` output into the durations file `shards --durations` reads. `affected-tests` estimates a whole-suite run (recorded seconds over `GATE_WORKERS`, plus `GATE_SETUP_SECONDS`; per shard under `select.shards`) and exits 124 in one line when it is over 80% of `timeouts.run`; with no recorded durations it says so and runs. Each run records its estimate beside its actual time, and `durations --report` flags drift over 25%. New `select.build_inputs_in_queue: floor | full` (default `floor`): in the merge queue a build input selects the other changed files' tests plus, for `uv.lock`, the tests that import a package whose version moved, and the run after merge covers the rest.

## 0.1.15 - 2026-11-24

- `rerun-tests` reads the JUnit XML report that loop.md's new `Test report: <path>` line names. If the report shows zero tests where the red run had some, the rerun prints `rerun did not run: zero tests collected` and exits 75, rather than reading as a flake that passed. Before the rerun starts, it removes any report an earlier run left. A red rerun that wrote no report failed before its tests ran, so it stays red again (#2277).

## 0.1.14 - 2026-11-24

- gatekeeper: breakglass.md names the re-run of the proof by what it runs, `approvals.py rerun-tests` on the failed ids (the red run's whole selection, R5), never the failed ids alone; this repo's `qualify` calls it on a rerun attempt of a red batch run and on a `tests` dispatch (#1794).
- `approvals.py land` starts the omnigent-agents skill's `omnigent_agent.py own-pr <owner/name#N>` detached for each PR it names, so a merge-queue dequeue of a PR a lead lands, or took over, reaches that lead (#2161).
- gatekeeper: `affected-tests` runs the narrowest set it can name where it can't tell exactly, instead of nothing: a `--base` git can't resolve (the all-zeros SHA of a new branch) selects against the merge base with the branch's base, and a loop.md with no `Affected tests:` line runs gatekeeper.md's `select` cut, then `mise run check` for a change the cut can't settle. Zero runs only for a change of non-product paths, saying `0 selected: non-product`. This repo's batch selector (`tools/affected_tests.py`) follows the same rule: a build input (`pyproject.toml`, `uv.lock`, `mise.toml`, the root `conftest.py`) runs the whole suite, a nested `conftest.py` the tests under its directory, a file a test reads by path that test, and a file no test names its package's or directory's tests; a selection of over half the test files still runs as picked (#2217).
- gatekeeper: `select.shards: <n>` in gatekeeper.md splits a whole-suite selection into `n` disjoint shards balanced by the last full run's durations (`approvals.py shards`, never more shards than items); a CI job records a shard's pass with `shards --record <head> --shard <i> --command <cmd>`, R1's record keyed by the tree and the shard's command, and the run passes when `shards --passed` finds every shard's. Off by default; a narrow selection is never split (#2229).
- gatekeeper: `scripts/loop_metrics.py` (`loop-metrics <owner/repo>... --since <date>`) prints one read-only line per repo for the week: merged PRs, median ready->merged time, runner-minutes per merged PR (a queue batch's minutes split evenly), reverts and red nights, and the week before beside them. `merged with no record` prints `not measured yet (#2310)`: a record ref is deleted at landing (#2233).
- gatekeeper: each `levels` entry takes `rerun` (default `false` for `low`, `true` for `high` and `critical`). With it on, `check merge` and `land` refuse a head whose only proof is the worker's record: they wait for an independent rerun of its selection on its tree, a `local-ci --record --rerun` record that an app pushed (a CI run) or that a verifier pass on the head names on a `Rerun: <commit>` line. `local-ci --record --rerun` reruns the selection reusing no pass and keys its record apart from the worker's. `check rerun <pr>` says whether a head needs a rerun, and `--no-push` keeps the rerun's record as a local branch for a CI job without a write token; this repo's `rerun.yml` runs the selection with a read-only token and pushes the record from a second job that runs none of the PR's code `verdict` carries the report's `Rerun:` line into the review, and `report` warns on a high-risk report naming none where there is no CI; a head of the same tree keeps the rerun its carried verdict named; `check rerun` says `not needed` wherever `check merge` asks no verifier pass; only the account `loop.rerun_pusher` names (default `github-actions[bot]`) counts as the CI's push `check rerun` writes nothing: it reads the owner's approval labels as `check merge` would record them, without recording them (policy.md, Independent rerun) (#2240).
- gatekeeper: a second queue timeout at the same head stops requeueing (#2308). The PR stays out of the queue with one line naming `timeouts.run` and its length, and `land` exits 3 as a wait on a person: raise the budget or shard the suite. The first timeout still requeues. GitHub's queue counts the head's timeout removals from its own timeline (`checks_timed_out`, or `failed_checks` whose required checks only timed out); Mergify's from the `Timed out in the merge queue` record land comments at the first, then a `Timed out twice in the merge queue` record, which a new head, a ready-again or a changed `timeouts.run` lifts; the GitHub queue leaves the same record at its stop, so its stop lifts the same ways. A Mergify stop that lifts asks Mergify to queue the head again (`@mergifyio queue`, as after an eviction), and a second timeout counts only when the timed-out queue check finished after the first record.
- `check build` and `check merge` say why a row line or `spec:paths` left a spec to the owner only while the owner's approval is missing; with the approval recorded, those lines no longer refuse the PR (#2392).

## 0.1.13 - 2026-11-24

- gatekeeper: gatekeeper.md's `select` (`build_inputs`, optional `checks`) cuts `affected-tests` and the narrowed gate (`local-ci --record`, with or without `--base`, and `local-ci <pr>` under `ci: false`) by build input: a change whose every file is non-product (docs, prose, `.agents/`, `.claude/`, the pack's `apm.yml` and lock, or a check's paths) skips the `Affected tests:` command and runs only the checks it touches, so a docs, skills or pack-bump PR skips the build and the suites; a moved file counts under both its names, and a path matching neither list and the policy files count as build inputs, and a project whose tests read a file under `docs/`, `.claude/`, `.agents/` or any `.md` lists it in `build_inputs`; the change is the head's commits since the base (`local-ci <pr>`, `land` and the merge queue read the PR's head from any checkout), and uncommitted or untracked changes, a diff git can't list, or `select` without `build_inputs` cut nothing; a narrowed record of a non-product change is keyed by the checks it ran, and `gate-record`, `land` and the merge queue find it (#1638).
- gatekeeper: one `timeouts` block in gatekeeper.md (`test: 60s`, `run: 60m` by default, today's values) sets every time limit of a run, so raising one moves the others: the Mergify queue's `checks_timeout` (`approvals.py queue-config`, and `gatekeeper.py timeouts --mergify`, render it into `.mergify.yml`, `timeouts --check` and `check setup` say when the file is out of step), a CI job's `timeout-minutes` (printed by `gatekeeper.py timeouts` for the templates that render workflows) and `land --wait`'s ceiling, the queue's checks timeout plus one more run (2 hours with nothing set, 8 hours with `run: 4h`). `land.wait` is deprecated: a set value still overrides the ceiling, with a `deprecated:` line. The landing lock's staleness stays 2 hours. A malformed duration is refused, naming the key. `affected-tests` stops a run still going at `timeouts.run` and exits 124 with one line naming the budget, the selection's size where it knows it (the whole suite under `Gate: full`; else unknown, with the count of changed files) and that it ran unsharded. A timeout is never a test's failure: a GitHub merge queue removal whose required checks only timed out counts for nothing, and a Mergify dequeue its check run calls a timeout is queued again instead of evicted (#2228).

## 0.1.12 - 2026-11-24

- gatekeeper: `approvals.py rerun-tests` runs the red head's own `docs/agents/loop.md` `Affected tests:` line, never the base's, so a head behind its base no longer runs a `mise` task its tree lacks. A rerun that ran no test (the command can't start, the red head has no `Affected tests:` line, or a red exit whose `mise run <task>` mise doesn't define) prints `rerun did not run: <why>` and exits 75, never "red again: the change caused it" (#2275).
- gatekeeper: `approvals.py queue-select [<base>]` ships R6's batch selection for a consumer's merge-queue job. Run on the batch checked out at HEAD, it splits the batch into PRs (Mergify's `Merge of PR <n>` and GitHub's `Merge pull request #<n>` commits), reads each PR's record of its `Affected tests:` run, and prints one command per line for the job to run, each to pass: the `select.unkeyed` checks, then `affected-tests --base <branch point>` for each PR with no record, so a PR with a record runs nothing. Where the commits don't split into PRs it prints the batch's `affected-tests --base <base>`. It exits 1 with `queue-select: refused: <why>` when that is nothing to run while a PR has no record. A project whose selection is a command rather than a per-test map needs nothing else; this repo's `test-batch` narrows the same split and records with its pytest map (#2279).

## 0.1.11 - 2026-11-24

- gatekeeper: a migration row's spec is credited to its approved parent story, whatever `spec.auto` says. A closing issue nothing else covers needs no approval of its own when it is a GitHub sub-issue whose body opens with `Part of #<parent> (row <name>)` naming that parent, the parent's spec carries `approved:spec` and a current record (checked as a direct link's, so a stale parent approval covers nothing), its author can write to the repo, and neither `risk:high` on the issue or the PR, the risk rule nor `risk.critical_paths` holds. `check` prints `#141: covered by #140's approved spec (row "pack pin")` for a credited row and names the missing piece for one it doesn't. The `sub-issue` kind and the row rule share one parent check (`parent_gaps`), and no forge call is added (#2266).

## 0.1.10 - 2026-11-24

- gatekeeper: `land.batch_size` sets the Mergify queue's PRs per batch (1: one PR per entry), and `approvals.py queue-config` renders `.mergify.yml` from the pack's mergify.yml with it and `batch_wait_seconds`. The template merges a batch only on `check-success = queue-run`, a CI job that passes once the batch's test step ran its selection, so a path that skips that step merges nothing (#2178). On the local queue, `land` refuses a head with no record of loop.md's `Affected tests:` run against its merge base (the record `affected-tests --record` writes and the batch floor reads, one key builder for both), naming that record and `affected-tests --record`; without an `Affected tests:` line, or under `Gate: full` or `gate_steps`, it reads the gate's record and names `local-ci --record`. A break-glass PR is not held (#2178). `affected-tests --record` records a passing narrowed run as `local-ci --record` records one, pushed as its `loop-gate/` branch, and `gate-record <head> -- <narrowed command>` reads it; a failing run, or one that can't tell, records nothing (#2178).

## 0.1.9 - 2026-11-24

- gatekeeper: `land <pr> --wait` on a PR in GitHub's merge queue, or queued for Mergify, waits until the queue merges it (exit 0) or takes it out, instead of exiting 0 once it is queued, which left a lead re-running `land` until the merge, each run re-reading the login, the permission, the rules and the merged high-risk PRs. Between rounds it reads only the PR's state, head, queue entry and labels, one GraphQL call a minute (two ETag reads on REST). A refused `gh api user` is kept for the process, and a REST read GitHub refused or rate-limited is not asked again within its round (#2101).
- `mergify.yml` sets `merge_conditions: [-conflict]` on the queue rule, so Mergify never checks a PR in place on its own branch (where the test step does not run): every merge goes through a draft PR (#2157). The header names the doc that says so; its comment on `max_checks_retries` no longer claims that setting keeps batches off the PR. A config test fails if in-place checks are allowed again. `tools/affected_tests.py` selects a package's whole test dir for a changed file under its `scripts/` or `src/` that no test names or ran.
- gatekeeper: a PR carrying `loop:hold` is refused at merge, by `land` and `check merge` alike, with `#<n> is held (loop:hold): see the hold comment on the PR`, so a bare `land` skips it and `land <n> --only` exits 1 without writing to it; `.mergify.yml` and its template take no PR carrying it, which lets a lead or another coordinator hold a PR it must not land (#2162).
- gatekeeper: a closing link to another repo's issue is no longer judged as the PR's own issue. `closing_issues()` keeps only GitHub's closing references into the PR's repo, as `closed()` does (the comparison is now `in_repo()`), so a PR body that closes a sibling repo's issue no longer fails `check merge` on that issue's missing spec record, nor passes on its approved one (#2165).
- gatekeeper: `land --wait` waits as long as the project's `land.wait` (a duration such as `2h` or `4h30m`; default 2 hours as before), so a project whose queue's checks run longer than 2 hours no longer has its land stopped while the PR is still being checked; the stop message names the configured time. A stop on a PR a merge queue holds, or whose checks run, leaves its `land` event `waiting` and writes no `needs-owner`; `needs-owner` stays for one nothing is moving. The landing lock's staleness stays 2 hours whatever `land.wait` is. `breakglass.max_age` shares the duration parser, so it also takes minutes and `1d12h` forms (#2172).
- gatekeeper: `approvals.py rerun-tests <failed-tests.json> --red <head> [--base <rev>]` is a red run's one rerun (R5): from the red run's failed test ids, its head and its base it recomputes the selection and runs loop.md's `Affected tests:` line against `<head>` when the change since the red reselects every failed test (the failed tests plus what the fix reaches), else against the base (the red run's whole selection, in its order); a failed test that passes there is named a flake, red again stays red, and one line says which case and why. Never the failed tests alone, and nothing is stored (#2177).
- gatekeeper: `select.unkeyed` in gatekeeper.md lists the checks whose pass is never reused, such as a step that reads a live service or the host itself. `local-ci`, `local-ci --record` and `reusable` always run such a step, and `no_pass` says why (#2180).
- gatekeeper: when the board refuses a `Low` risk, the line says the verifier's `Risk:` line alone shows the risk, instead of naming a `risk:high` label the PR doesn't carry (#2194).

## 0.1.8 - 2026-11-23

- gatekeeper: `check merge` runs loop.md's `pre_land` as `land` does (one shared run, `pre_land_run`), in a temporary worktree of the base's tip once nothing else holds the merge, so it never calls clear a PR `land` would refuse with "Refused by the pre-land check": a refusal prints `` `<cmd>` refuses it against <base> at <tip>, exiting <code>: land leaves it out `` with its output's end and exits 3 (a wait, since land keeps the PR ready), posting no comment. While something else holds the merge, or from a clone with no working tree, it prints `pre_land not run: <cmd>` instead (#2074).
- gatekeeper: `land.queue: github` is a valid policy value beside `mergify`. Where the base's ruleset requires a merge queue `land` hands PRs to GitHub's queue as before; where it requires none, `land` and `check stalled` refuse the setting and name the missing `merge_queue` rule, since `land` would otherwise merge each PR itself. `check stalled` now picks the queue in `land`'s order, so a base whose ruleset requires GitHub's queue is judged by it even under `queue: mergify` (#2091).
- gatekeeper: the GitHub adapter reads a PR's REST file list (`pulls/N/files`) once per run, forgetting it only after a write to GitHub or a wait's fresh read, so one brief on the REST path makes one call, not 30 to 60 (#2092).
- gatekeeper: `closes_nothing` no longer refuses a PR a `bot` section covers, such as a release workflow's own `cz bump` PR, whose `Part of` names a standing release epic that stays open across releases; an ordinary `Part of` PR, or the same PR with a person's commit on it, is still refused (#2103).

## 0.1.7 - 2026-11-23

- gatekeeper: `affected-tests` runs nothing when it can't tell what a change affects, says so in one line and exits 0, never the whole suite, which the nightly runs: a loop.md with no `Affected tests:` line, and a `--base` git can't resolve (the push of a new branch), no longer fall back to `mise run check`. Only the opt-out `Gate: full`, the project's own choice, still runs `check` (#1872).
- gatekeeper: a bump the gate proves mechanical (a pack bump whose `apm.yml` moves only the pack's `ref:` line, or a pin to a released pack tag) is no longer refused for naming no issue; any other PR, a `bot` section's other PRs and the release fold included, still needs its `Closes #<n>` (#2040).
- gatekeeper: a pack bump a cloud agent pushes to a `bot` section's `branch` gets the verifier-review exemption when its files are a released tag's byte for byte (`pin_target`), whoever its commits name, and a rename the tag makes no longer refuses it. The agent's `Claude <noreply@anthropic.com>` identity is the GitHub user `claude`'s, not no account, so its commits read as another account's push and the exemption never applied. A bump the tag doesn't prove keeps the commit-author check (#2059).

## 0.1.6 - 2026-11-23

- gatekeeper: a run answers a repeat of the same plain `gh api` read within 20 s from memory, emptied by any write, so one `approve merge` or `record verdict` no longer reads its PR three or four times (#2016).
- gatekeeper: under `land.queue: mergify`, a `land` success on a head counts as land's hand-over only when it is newer than land's last `Evicted from the merge queue` comment naming that head. A cloud eviction, whose `land: error` status is refused, left the old success newest, and Mergify labels `loop:dequeued` after every draft of a PR it held, so each re-land evicted the PR again and never handed it over. Now that label comes off as stale and the head is handed over again, in `land` and in `check stalled` (#2029).
- gatekeeper: a Mergify hand-over at a head `land` evicted before also comments `@mergifyio queue`, once per hand-over. Mergify does not take back a PR it dequeued for failing checks at an unchanged head through `.mergify.yml`'s `queue` action, only on that command (its merge-queue lifecycle docs; `requeue` is deprecated), so every such re-land was dropped and labelled `loop:dequeued` again (#2029).
- gatekeeper: `gate-record <head>` finds a gate step whose `paths` key it by its inputs as `local-ci` reuses one: by its inputs key on origin's record branches, on any tree, naming the tree and key the pass came from. It read such a step only on the head's tree, so a pass recorded on another tree with the same inputs read as no record and the verifier ran the step again. A step keyed by the tree keeps the tree match, and only origin's record branches count, as before (#2042).

## 0.1.5 - 2026-11-23

- gatekeeper: `loop.delegate_spec: false` restores owner-only specs and plans under `loop.delegate: all`: `approve spec|plan --by delegate` is refused, naming the key, and posts nothing; `check build` and `check merge` count no delegate's spec or plan record, with one line saying why; the delegate's go on a merge still counts. The key defaults to true, so a policy that doesn't set it keeps #1805's behaviour (#2018).
- gatekeeper: 0.1.5 is the first tag with #1872's no-gate `land` on a base with no merge queue, listed under 0.1.4 above, whose `gatekeeper-v0.1.4` tag predates it: read its upgrade note when moving from the 0.1.4 tag (#1872, #2026).

## 0.1.4 - 2026-11-23

- gatekeeper: `check stalled` judges every base, not only Mergify's: a PR `land` would take into a base it merges itself is listed while still open, and one into a base GitHub's merge queue holds while not in it; it also lists a PR whose newest verifier pass on its head is satisfied (or at the cap) but that still lacks its go or its `head_proof` record past `loop.stalled_after_hours` (default 4) since the later of its head's push and its newest verdict there, naming what is missing (`missing: go`); it reads the policy from the base and compares only the running code with the base's, so a worktree that edits or lags the policy files still judges; a PR it can't judge from this checkout (one stacked on another PR's branch, a base it can't fetch or whose policy is refused, a refused read) gets one `not judged` line, a last line counts them, and the rest are still judged (#1746).
- gatekeeper: under `loop.delegate: all`, `approve spec|plan <n> --by delegate` records the delegated approver's approval, under the owner's delegation, adds `approved:<point>` and lifts `needs-owner`; `check build` and `check merge` count it in place of the owner's record unless the PR touches `risk.critical_paths`. Without the setting it is refused. `approve breakglass` stays the owner's (#1805).
- gatekeeper: a `land --wait` that waits on a GitHub rate-limit reset resumes up to 3 minutes after it at random, not 1, so the lands that waited on one reset do not spend the fresh bucket in its first minute (#2000).
- gatekeeper: a cloud `land` after Mergify evicted a PR at an unchanged head posts a new `Queued for Mergify` record for the land-status workflow, rather than finding the old one and handing nothing over, since the eviction may have left `land: error` on that head (#2006).
- gatekeeper: behaviour change: on a base with no merge queue, `land` merges each landable PR on the verifier's record with no gate step. It runs no `loop.gate` or `gate_steps` command on the batch or on the base's new tip, reuses or asks for no recorded pass (a clone with no working tree no longer refuses a batch tree without one), publishes no `gate` status on main, and has no red-batch path left (no one-at-a-time retry, flake rerun, bare-base gate, eviction or `machine_exit` rerun); the `Landed` comment's `Gate:` line says `none at land, on the verifier's record of the head`. `check merge` waits only for the checks the base requires: a base that requires none waits for no aggregate `check` (fixes #349, where `check merge` held a PR `land` merged), and `ci: false` asks no `local-ci` pass. The verifier record, the owner's go and owner-only merges (`risk.critical_paths`, the levels), a `head_proof` and the base's required checks hold as before; the GitHub queue path is unchanged, and so is Mergify's hand-over but for one thing: on a Mergify base that requires no check, the hand-over at the end of `approve merge` and `record verdict` (which runs `check merge`) no longer waits for an aggregate `check`. Under `ci: false` an owner's break-glass still covers no required check, as before. The deprecated batch queue is gone: the `check queue` and `batch` verbs and the `Merge queue batch` proof. Upgrade note: `batch_queue` under `loop` and `land`'s `gate_on`, `cloud_gate_timeout_seconds` and `host_gate` now do nothing; a policy that still sets one parses, with one `ignored:` line on stderr naming it, so remove them at your next policy edit. `machine_exit` and `ci` still apply to `local-ci` (#1872).

## 0.1.3 - 2026-11-23

- Guidance: a known-red test gets a skip marker that links its issue, and the gatekeeper takes no expected-failures list.
- gatekeeper: `land --wait` asks GitHub only when what it waits on moved. Between two rounds it reads, every 30 s, only that: a land behind the landing lock reads the lock with one `git ls-remote` and makes no GitHub call until the lock moves past its holder's heartbeat (or stops beating for 15 minutes); a wait on a named PR's CI reads the base and the heads with one ls-remote and each head's check runs and statuses with an ETag (`If-None-Match`), which GitHub answers 304 at no quota while nothing changed, and runs the round again once a head, the base or a required check's state moved, or, for a land that left the free lock to an older waiter, that lock is freed, else after 15 minutes; it starts from what the round read, and a failed probe runs the round rather than ending the wait. The PR's `waiting` event and the land's place in the waiting order are still stamped every 5 minutes, by git push. `tests/test_land_wait_budget.py` counts the gh calls of one poll round of each wait state and fails above its budget (#1915).
- A cloud session's `land` with no merge queue merges over REST again. The proxy refuses `gh pr merge` as `non-200 OK status code: 403 Forbidden`, with no `HTTP 403`, which the GraphQL-refusal check now reads as a refusal; and the `land` status written just before the merge, which the proxy refuses, is now reported as not written instead of failing the land (#1917).

## 0.1.2 - 2026-11-22

- gatekeeper: `land: host_gate: false` makes `land` never run a gate on the host it runs on: a batch tree with no recorded pass, cloud or elsewhere, exits non-zero with `no cloud record for tree <t>` and starts nothing there, instead of falling back to a host gate (#1663).
- gatekeeper: `land --wait` spends less REST quota: `writer()` and `required_checks()` answers and a settled head's check runs are kept for up to 15 minutes (a head's commit statuses are still read every pass), the poll backs off from 300 s to 480 s while nothing changes, and `gh()` guards each call during the wait, waiting for the bucket's reset when fewer than 50 calls are left, or stopping with the reset time when that falls past the 2-hour ceiling (#1771).
- gatekeeper, upgrade note: a pack bump a cloud worker opens gets the `bot.<name>` fast path. Under a `branch` section a commit author with no GitHub account (a cloud worker's git identity) counts as the PR's author, as a committer with none already did; the head must still be this repository's own branch and every file match the section's `paths`. Such an exempt PR whose `apm.yml` changes only the `ref:` line of its `kzarzycki/agent-skills/engineering` dependency, to a release (a version, a range of one or the `engineering-v` tag, never a branch or a commit), the rest of the diff being the lock and generated files, needs no spec approval either; any other `apm.yml` change, and an exempt PR that leaves `apm.yml` alone (an updater's lock-only PR, a hand edit of a generated file), keeps the spec gate. A bump's branch is now `claude/ready-pack-bump-<tag>`, which a cloud session may push: before the next bump, change the policy's `bot.pack-bump.branch` from `pack-bump/` to `claude/ready-pack-bump-` and land it on the base, since the gatekeeper reads the policy from `origin/<base>` and the bump PR can't carry it; until then a `claude/ready-pack-bump-` bump goes through the full loop (#1800).
- gatekeeper: `approve merge` and a Mergify `land` work from a cloud session whose proxy refuses commit-status writes: the go's `Approved: merge` record, marked `Status: refused`, stands as the go on its head when written by a writer, and `land` hands over with `loop:queued` and a head-pinned `Queued for Mergify` record, which the new `land-status.yml` workflow turns into the `land` status (#1816).
- gatekeeper: the skill ships `mergify.yml`, the default Mergify queue for `land.queue: mergify`: a red batch is retried once, then split until only the failing PR leaves (`batch_max_failure_resolution_attempts: null`), and every batch runs on a draft PR from `mergify/merge-queue/`. A consumer copies it to `.mergify.yml` and gives its required check a step-level test `if` on that prefix, so a PR head runs only the cheap checks and each tree's tests run once, on its batch (#1821).
- gatekeeper: `approvals.py gate-record <head> [-- <command>]` says whether origin holds the gatekeeper's pass record of the gate (each `gate_steps` step), or of `<command>`, on the head's tree: exit 0 names the record branch, exit 1 names what has no record. A record is keyed by the tree and the command, so another tree or test list is never reused, and this clone's own record file never counts (#1822).

## 0.1.1 - 2026-11-22

- gatekeeper: `verdict` refuses an `Accepted on evidence:` phrase written inline in a `Manual:` line (a quote in prose, inline code or a fence takes nothing on evidence); verifier.md states the one-line form and the `Out of scope:` line, which blocks nothing (#1591).
- gatekeeper: `approve breakglass` and `breakglass-proof` record the owner's break-glass on one head with a red or missing required check, and `check merge` stops holding on that check while the record is current (#1722, part 1: the run-data proof and the refusals follow).
- gatekeeper: land verifies the break-glass proof from GitHub's run data (the failure on the head, its failed tests classified against main's runs, a re-run alone, a smoke run, earlier green runs) and leaves a verified PR unmerged for the owner's UI merge; `qualify` publishes the failed test ids as the `failed-tests` artifact and takes a `tests` input for the re-run (#1722, part 2).
- gatekeeper: no helper merges past the base's rules: `gh()` refuses the bypass flag and any REST merge field but the merge's own, the adapter's `merge` and `land` refuse any merge while a required check is red, pending or missing on the head, and a test asserts no script of the pack holds the bypass flag (#1722, part 3).
- gatekeeper: under `land.queue: mergify`, `approve merge` and `record verdict` each end by queueing the PR when `check merge` passes, and print what is missing otherwise; `check stalled` lists every open PR that has its go and a satisfied verdict but is neither queued nor merged (#1741).
- gatekeeper: behaviour change: session links now stay in squash bodies, PR bodies and comments. `land` merges with GitHub's default squash body (no `--body`, no REST `commit_message`) and edits no PR body or comment before a merge, an enqueue or a Mergify hand-over; `check merge` no longer names a text holding a session link, and the `commit-msg` verb is gone, so drop any hook that runs it (#1764).
- gatekeeper: a test pins that two successive merges of the base carry the old head's verdict (#1768).

## 0.1.0 - 2026-11-22

- gatekeeper: the first release, split out of `engineering`. The `gatekeeper` skill holds `scripts/gatekeeper.py`, its GitHub adapter `scripts/github_adapter.py` and the `scripts/approvals.py` shim, with their tests; it depends on no other package. `brief` and `release` leave it for the loop's own `scripts/loop.py` (#615).
- gatekeeper: a team that installs only the gatekeeper finds the policy it reads in this skill. `policy.md` holds every policy key with its type, default and an example block, and issue-tracker.md's settings block, which the loop's SKILL.md § Settings held; the gate's rules stay in the loop's SKILL.md § Approvals and proof. The helpers it loads from beside itself (`acceptance.py`, `events.py`, `folding.py`) and `events.md` move with it, and the omnigent-agents skill's driver is found by the host's install layout. Its references to the loop's role files no longer name them by file (#615).
- gatekeeper: a cloud session on a base without the merge queue and without `land.signed_squash_to` now lands over REST (`PUT pulls/N/merge`, squash, `sha` the gated head), which GitHub signs, so it needs no signing key; the adapter's `merge` takes this route whenever GitHub refuses GraphQL. A land that asks for `signed_squash_to` with no `ssh-keygen` installed is refused with that reason instead of a `FileNotFoundError` (#1712).
