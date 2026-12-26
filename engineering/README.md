# Engineering capability pack

Project-scoped engineering workflows for coding agents. The package combines
reviewed upstream skills with repository-owned skills and ships the same
skill inventory to Claude Code, Codex and Antigravity (APM's target `antigravity`).

## Install with APM

APM is the project installer. Add one dependency to the consuming repository:

```yaml
dependencies:
  apm:
    - git: kzarzycki/agent-skills/engineering
      ref: ^0.37.197
```

Then run:

```sh
apm install
apm compile --validate
apm audit --ci --no-policy
```

The Claude adapter writes skills to `.claude/skills/`. The Codex adapter writes
the same inventory to `.agents/skills/`. Those paths are generated; edit the
package sources: tuned skills under `engineering/overlays/skills/`, owned skills
under `engineering/skills/`.

Each skill's `scripts/` ships a `.gitignore` holding `__pycache__/`, so the bytecode a script
run or an import writes into an installed skill stays out of the consumer's `git status`; apm
leaves it out of the lock too, so `apm install --frozen` stays clean (#428, #3786).

## Turn on the engineering loop

The `engineering-loop` skill runs every change as intent, spec, build, gates,
proof, an independent verifier and landing. A project turns it on with one line
in its `AGENTS.md`, for example "Every change that lands as a PR runs the
`engineering-loop` skill", and states its own facts in files it owns:

- its mise tasks, each described in `mise tasks ls`: `check` before every push,
  the `check:` parts that CI and the merge queue run, and `loop:approvals
  <build|merge> [pr]`, the proofs (`scripts/approvals.py check`), run by the loop
  and CI;
- `.gatekeeper.yml`: the gatekeeping policy, pure YAML at the root: its check
  commands (`checks`), the skill for each stage it changes, where a person must
  approve too, its tracker's components (`tracker`);
- `.agents/loop.yml`: the loop's operational config: the orchestration backend,
  harnesses and models, cloud workers, placement, the ledger path;
- `.agents/loop.md`: prose for agents: the owner, how to prove a change,
  acceptance references, the worktree command, what must never reach the
  tracker;
- `docs/coding-standards.md`: the domain's facts.

The files the loop runs on (CI, git hooks, mise tasks, the ruleset) come
from kzarzycki/project-templates; the skill's § Adopting the loop lists them.

Each developer picks how agents run (the `orchestrating-agents` skill) with
`backend: <native|omnigent|herdr-link>` in the loop config (`.agents/loop.yml`, or
their own gitignored `.agents/loop.local.yml`); unset means this machine, with no server. Either way
`harnesses: [codex, claude]` in `~/.agents/loop.local.yml` lets a Claude session have Codex verify, and the reverse. A
verifier of the author's own family is named so in the PR body: `verifier: same family`.

## Start a chief of staff

A chief of staff is an optional session you talk to while leads do the work.
Without one, every session you start is a lead, as before.

`engineering` does not install it: add the `chief-of-staff` package to your
project's `apm.yml` ([MIGRATING.md](../MIGRATING.md) has the snippet), or in
Claude Code run `/plugin install chief-of-staff@kzarzycki-agent-skills`.

- One per project, or one across projects from a home repo of its own. It runs
  in the directory its project's instructions name, by default the project's
  main checkout. Its state is the handover file and the memory bank those
  instructions name: by default `tmp/loop/chief-of-staff.md` in the directory it
  runs in and the bank `coding-agent-<repo>`. A handover file in a repo with a remote is pushed once at the end of a turn that changed it, and when a lead starts or finishes, so a
  successor on another host pulls it.
- Switch it at any time, to either harness: the handover file is one page the
  chief rewrites whenever its state changes, and a successor takes over by
  reading that file alone.
- A project can span sibling repos: name them to it. It starts a lead for a
  change across them in their parent directory, so the lead can work in all of
  them, and each PR still follows its own repo's `.gatekeeper.yml` and `.agents/` files.
- Start it through Omnigent in that directory, in Claude or Codex,
  and ask it to act as the project's chief of staff (`/chief-of-staff` in Claude
  Code). Each lead it starts is a top-level session in either harness, which you
  can open and talk to directly.
- It hears from its leads through Omnigent session subscriptions, so it needs no
  process of its own running. An Omnigent without them leaves it to `watch`
  each lead from its session.
- Memory is used when `~/.hindsight/coding-agent.json` exists: the chief of staff
  recalls and retains your decisions (the skill's Memory section).

The package is released under independently versioned `engineering-vX.Y.Z` tags. APM resolves
the consumer constraint against package-prefixed tags and records the selected
tag and commit in `apm.lock.yaml`. [RELEASING.md](RELEASING.md) is the release procedure, including the smoke run
that precedes the tag.

## Changing a skill for one repo

Take the first rung that holds:

1. **Fill a fact** in the repo's `.gatekeeper.yml`, `.agents/loop.yml` or `.agents/loop.md`.
2. **Extend:** a project skill under `.apm/skills/` with a different name that
   says "follow `<skill>` with these differences". It keeps receiving pack fixes.
3. **Fork: not supported yet.** A same-name copy in `.apm/skills/` replaces
   the pack's skill, but on APM 0.30.0 no setup passes `mise run agent-sync`
   reliably. Without a `skills:` subset, `apm audit --ci` reports the copy as
   drift. With a subset that leaves the skill out, the copy is removed and
   restored on alternate syncs, so every other sync fails audit. A subset is
   also an allow-list, so skills the pack adds later would not be installed
   until listed. Declarative overrides are proposed upstream in
   [microsoft/apm#2413](https://github.com/microsoft/apm/issues/2413); until
   then, extend instead or change the pack.
4. **Change the pack** upstream, here.

## Upgrading the pack

A bump can break every loop step while the repo's own `mise run check` stays green, because the loop's scripts read the repo's `.gatekeeper.yml` and its mise tasks and workflows. Before a bump to 0.29 or later, land one migration PR on the base, then the bump:

- **Policy in `.gatekeeper.yml`.** The gatekeeper reads its policy only from `.gatekeeper.yml` at the repo root, pure YAML (the gatekeeper skill's policy.md has every key): what an older pack read from `docs/agents/gatekeeper.md`'s block, issue-tracker.md's settings (now `tracker:`) and loop.md's check lines (now `checks:`). The loop's operational lines go to `.agents/loop.yml` (orchestrating-agents' references/loop-config.md, Model and effort) and loop.md's prose to `.agents/loop.md`. It reads the policy from `origin/<base>`, so the bump PR cannot migrate it: land `.gatekeeper.yml` first, which an older pack ignores, then the bump, which deletes the old files.
- **`uv run` for the scripts.** From 0.29.0, `approvals.py` and `labels.py` are `uv run --script` scripts that import PyYAML. Call them with `uv run <script>` (never `python3 <script>`), and let the approvals workflow install uv: `install_args: uv` on `jdx/mise-action`, not `install: false`.
- **The bump branch.** Push a bump to `claude/ready-pack-bump-<tag>` (a cloud session may push only `claude/ready-*` branches), and name that prefix in the policy's `bot_lanes.pack-bump` section: `branch: claude/ready-pack-bump-`, with `paths` for `apm.yml`, the lock and the generated agent files. The gatekeeper then needs no verifier review and no spec approval for a bump whose `apm.yml` changes only `ref:` lines of its `kzarzycki/agent-skills/<pack>` dependencies (one or several), each to a release of its own pack (a version, a range of one, or that pack's own `<pack>-v<ver>` tag including `-dev` and legacy `-next`, never a branch, a commit, or another pack's tag), whoever's cloud worker committed it. The policy change lands on the base before the bump, as the policy migration above does.
- **The gate step.** `uv run --python '>=3.11' .agents/skills/engineering-loop/scripts/approvals.py check setup` (no PR, no GitHub) reads the policy as the loop does and scans the repo's mise config and workflows for the two mistakes above. Put it in the repo's `check` task, so the next bump fails its own gate, not every loop step.

- **Pull the bump, per consumer.** Instead of a lead session, a repository can call this repository's reusable [bump-pack.yml](https://github.com/kzarzycki/agent-skills/blob/main/.github/workflows/bump-pack.yml) on a schedule. The consumer owns its schedule, token, PR and merge; this repository knows no consumer and needs no App, secret or variable of its own. The caller:

  ```yaml
  name: Pack bump
  on:
    schedule: [{cron: "*/15 * * * *"}]   # dev stream; use "17 3 * * *" for stable
    workflow_dispatch:
  permissions: {contents: write, pull-requests: write}
  jobs:
    bump:
      uses: kzarzycki/agent-skills/.github/workflows/bump-pack.yml@<pinned release tag or sha>
      with: {stream: dev}                # or: stable
  ```

  Two streams: `stable` follows `engineering-vX.Y.Z` releases only; `dev` also follows `engineering-vX.Y.Z-dev` and the old `engineering-vX.Y.Z-next` tags (a `-dev` counts as newer than the pin only until the stable of the same number exists, and sorts below it). A tick first reads the pin from the default branch's `apm.yml` and lists the pack's tags with `git ls-remote`: that is a git-protocol call, about two seconds, and spends no GitHub API quota, so a tick with nothing new checks out and installs nothing. For a newer tag it runs `prepare-consumer` and `agent-sync --refresh`, commits the candidate, replays it with `agent-sync --frozen` and the Codex inventory assertion (any failure pushes no branch; the next tick retries), then opens one **ready** PR `chore: adopt <tag>` on `claude/ready-pack-bump-<tag>` and closes every older open `claude/ready-pack-bump-*` PR with "superseded by #<n>" and deletes its branch. A bump branch that already exists on the consumer counts as an open bump: delete it to have the tick open that tag again. The repository needs the `agent-sync` mise task, "Allow GitHub Actions to create and approve pull requests" and, to merge unattended, "Allow auto-merge". A PR opened with `GITHUB_TOKEN` starts no checks of its own and a bump that changes workflow files needs a token with workflow write: pass one as the caller's `secrets: {token: ${{ secrets.<name> }}}` and the workflow uses it for the clone, the push and the PR.
- **Bump in steps across a big gap.** The loop judges a bump PR with the base's own gate, and a PR's own copy of the gate is refused, so a bump from a pin whose gate cannot read the new release's files (a different check record, the policy moved between files) cannot land: seen from 0.24 to 0.35, where the old gatekeeper refused, the base's `approvals.py` did not read the new check record and local-ci read the settings from a file that had moved. Each release ships [bump-from.yml](bump-from.yml): `oldest`, the oldest pin it can be bumped from in one PR, and `via`, the release to stop at first. The pin updater reads it at the new tag and, for an older pin, moves nothing and says which release to bump to and land first. Do the same by hand when you bump without the updater.

## Install from the Claude marketplace

The native Claude plugin remains available as
`engineering@kzarzycki-agent-skills`. Its marketplace source is
`./engineering`.

The former floating `mattpocock-skills` marketplace entry was removed. The
engineering package now supplies reviewed, pinned upstream material through its
own release instead of installing the upstream `main` branch directly.

## Package maintenance

Three kinds of source ship under `engineering/skills/`:

- Owned skills, edited in place: `audit-third-party-software`,
  `chief-of-staff`, `context-extractor`, `demo`, `engineering-loop`, `omnigent-telemetry`,
  `operating-omnigent`, `orchestrating-agents`, `property-testing`, `security-review`,
  `spec-challenger`, `ux-review`.
- Owned overlays under `overlays/skills/<name>/`, reproduced into
  `skills/<name>/`: every imported skill tuned for current models (listed
  under `owned_overlays` in `upstream.yml`).
- Imported skills not yet tuned, generated from the locked upstream source with
  the `substitutions` in `upstream.yml` applied.

Refresh with:

```sh
mise run vendor-engineering
```

### Tuned skills and upstream intake

A tuned skill keeps only what a strong model would not do unprompted (the
contract is in `AGENTS.md`), so its text drifts too far from upstream for a
textual patch to survive. The intake still syncs upstream and records its raw
hashes in `provenance.yml`. When upstream changes a tuned skill,
`mise run vendor-engineering` stops with exit 5 and saves each delta, commit
subjects then diff, to `artifacts/engineering-deltas/deltas/<skill>.diff`. The
maintenance routine ports the intent or declines it and records the decision in
`upstream-intake.yml`. A row counts only for the commit the lock moves to, so the
next upstream change to a tuned skill stops the intake again. An upstream
deletion of a tuned skill fails the intake outright.

To retire a skill, remove its `vendir.yml` entry and, for a tuned one, its
overlay directory and `owned_overlays` entry, then run the refresh: it prunes
the generated leaf and proposes a minor version.

### Upstream beta skills

`claude-handoff` and `loop-me` come from upstream's
`in-progress` bucket rather than `engineering`. Upstream excludes that bucket
from its own plugin and reserves the right to change or delete those skills
without warning, so treat them as beta.

### Substitutions

`upstream.yml` carries `substitutions`: literal find/replace rules applied
across the imported inventory. Use one for a rename that upstream rewording
would otherwise keep breaking. A rule that matches nothing fails the intake,
so a literal disappearing upstream stays visible.

Do not edit generated files directly. Before committing package changes,
reproduce the locked import and run its checks:

```sh
mise run vendor-engineering-check
mise run test-engineering-package
```

## Maintenance routine

[ROUTINE.md](ROUTINE.md) keeps the package current when an agent host runs it on a
schedule: the `vendoring` skill's routine with this repository's values. Each run:

- It pulls upstream `main`, ports or declines each change to a tuned skill, and
  tunes any new upstream skill.
- A verifier with a fresh context checks every port before anything lands.
- It lands its own PR through `approvals.py land` and the merge queue, with a
  `changelog.d/` entry; the Release workflow releases and tags it like any other merge
  ([RELEASING.md](RELEASING.md)), so a red tag check or release never stops intake.
- It stops and opens an `engineering-routine:blocked` issue instead of landing
  when upstream removes a skill, the upstream licence changes, the gates fail for a
  reason the change caused, or the verifier still finds a blocker at the cap. Later runs
  stop until a person closes that issue.

To schedule it, point an agent host at this repository with the prompt "Run the
maintenance routine in `engineering/ROUTINE.md`." The host needs:

- `mise`, with network access to the tools it installs (Python, Node, uv, `vendir`,
  `apm`) and to PyPI;
- `git` and `gh` credentials that can push a branch, open PRs and issues and add labels
  here. A cloud session, which may push only `claude/` branches, can run it.

The tag check's consumer-sync PR is not the routine's: it uses the GitHub App credentials in the
`engineering-updater-publish` environment (`UPDATER_APP_ID`,
`UPDATER_APP_PRIVATE_KEY`). The App is installed only on this repository, with
metadata read, contents write and pull requests write.
