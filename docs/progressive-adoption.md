# Progressive Adoption Guide

This framework is built around two design principles:

1. **Progressive adoption** — start with standalone engineering hygiene and deterministic merge gates (Rung 1), then scale step-by-step to a single coding agent, a lead/worker/verifier team, parallel teams, and Chief of Staff supervision. Lower rungs never depend on higher ones.
2. **Modular, pluggable craft & swappable flow** — every workflow stage can swap to external `SKILL.md` packs (Matt Pocock's skills, Superpowers, Compound Engineering, or your own), and a headless Software Factory (`Mode B`) can replace `engineering-loop` over the exact same `gatekeeper`, `craft`, and `adapters` contracts.

See [Planes, packages and contracts](layers.md) for the full architectural DAG and CLI/port contracts.

---

## The Adoption Ladder

| Rung | What you adopt | Packages | What it gives you |
|---|---|---|---|
| **1. Gatekeeping & hygiene** | `.gatekeeper.yml` + git `pre-push` / harness hooks | `gatekeeper`, `guards`, `guards-hooks` *(optional, Claude Code)* | Harness-independent git `pre-push` guards (`guards`' `hold_guard.py`, `push_merge_guard.py --git-pre-push`), narrowed affected-test runs, immutable policy read from `origin/<base>`, deterministic `check merge` / `land`. Add `guards-hooks` (`target: claude`) for Claude Code `PreToolUse` guards (`secret_env_guard`, push/hold wrappers). |
| **2. Solo agent** | Standalone craft skills (optional loop) | + `engineering` *(note below)* | Composable `SKILL.md` methods (`tdd`, `grilling`, `to-spec`, `code-review`, `diagnosing-bugs`, `property-testing`, `browsing`, `pr`) usable with any coding agent. |
| **3. Team (Lead / Worker / Verifier)** | Full engineering loop on a tracker & forge | + `loop`, `github` | Spec approval, branch/worktree isolation, worker builds, independent cross-family verifier reviews (`verifier.cross_family`), forge-backed proofs, autonomous landing through a merge queue. |
| **4. Multi-team fleet & Chief of Staff** | Multi-host/cloud sessions + portfolio supervision | + `omnigent`, `chief-of-staff` | Parallel leads across repos, cloud/host capability placement (`land.needs`), cross-repo supervision, and unattended overnight runs. |

### Rung 1: Start with gatekeeping only (no workflow lock-in)

Install `gatekeeper` (plus `guards`, and `guards-hooks` if using Claude Code) and commit a minimal `.gatekeeper.yml` at your repo root:

```yaml
risk:
  levels:
    - name: low
      reviewed_by: person  # a colleague's GitHub approval on the head commit is the review

checks:
  full: mise run check     # the merge check `local-ci` and CI verify
```

`reviewed_by: person` makes `check merge` and `land` wait for a GitHub review approving the PR's head commit by someone with write access who is not its author; a push after the approval puts the PR back to waiting. Agents use the developer's own GitHub login (separate agent accounts are not supported yet), so a PR an agent opens is the developer's, and a colleague approves it. A PR still needs an issue with an approved spec; set `spec.required` to `false` where PRs merge without one. Once a verifier runs (Rung 3), `reviewed_by: either`, the default, takes its pass or a person's approval.

Because `gatekeeper` reads `.gatekeeper.yml` from `origin/<base>` (never the working tree), a PR cannot weaken its own gate. `gatekeeper` itself is harness-independent: you get deterministic local check recording (`approvals.py local-ci --record`), merge-gate verification (`approvals.py check merge <pr>`), and, with the `guards` skill, stdlib git `pre-push` hooks (`hold_guard.py --git-pre-push`, `push_merge_guard.py --git-pre-push`) without adopting any agent workflow. If you use Claude Code, adding `guards-hooks` (`target: claude`, depends on `guards`) wraps the same guards plus `secret_env_guard` as `PreToolUse` hooks.

### Rung 2: Add composable craft skills

Add the `engineering` package (`apm.yml` or native Claude plugin). Its skills live on the `craft` plane (`tdd`, `grilling`, `to-spec`, `code-review`, `codebase-design`, `diagnosing-bugs`, `pr`) and carry no plane dependency on `loop` or `gatekeeper`, so a developer working with a single agent can invoke any craft skill on demand. *(Transition note: for the current release line, `engineering`'s package manifest still pulls in the sibling packages for backward compatibility — see [docs/layers.md](layers.md) and `#611` — though the craft skills themselves remain standalone and usable without enabling the loop.)*

### Rung 3: Scale to Lead + Worker + Independent Verifier

Add `loop` and `github`, commit `.agents/loop.yml` (operational config: backend, harnesses, cloud/host placement) and `.agents/loop.md` (project-specific proof/worktree notes), and add the loop line at the top of `AGENTS.md`:

```markdown
> Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless `workflow.enabled: false` is set in `.agents/loop.local.yml`, load the `engineering-loop` skill. In a linked worktree, read the main checkout's too; the worktree's own win.
```

Policy in `.gatekeeper.yml` scales enforcement smoothly per branch and risk level:

- `spec.auto` — auto-approve low-risk specs (`bug`, `follow-up`, `sub-issue`, or `true`), while holding everything else for owner approval.
- `branches.<branch-glob>` + `spec.required: false` — let `spike/*` or incubating branches skip up-front specs while keeping tests, verification, and merge gates.
- `verifier.cross_family: required` — hard team gate: no same-family verifier verdict lands (see Cross-family verification, below).

### Cross-family verification (optional)

Off by default. Opt in personally or as a team gate: [guides/cross-family.md](guides/cross-family.md).

### Rung 4: Scale to parallel teams and Chief of Staff

Add `omnigent` (host & cloud runner adapter) and `chief-of-staff` (`supervision` plane) when you run multiple concurrent leads across repositories:

- Operational routing stays in symmetrical YAML (`~/.agents/loop.yml`, `~/.agents/loop.local.yml`, `<repo>/.agents/loop.yml`, `<repo>/.agents/loop.local.yml`) — never hardcoded in skills.
- Repos declare required capabilities (`land.needs`) rather than hostnames; Omnigent matches them against online hosts and cloud environments.

### Scaffolding a rung

Two small scripts write the files of a rung, so Day 1 needs no hand-authored YAML. Each adds only keys the repo has not set, keeps comments, writes nothing on a rerun, and refuses (exit 1, nothing written) a lower rung than the repo's without `--allow-downgrade` and a file that is not a YAML mapping. `--dry-run` prints the files it would write; `--check` validates the result.

```
uv run <gatekeeper skill>/scripts/init.py --rung <1|2|3|gatekeeper|solo|team> [--repo DIR] [--gate-cmd CMD] [--dry-run] [--check] [--allow-downgrade]
uv run <engineering-loop skill>/scripts/init_loop.py --rung <2|3|solo|team> [--repo DIR] [--dry-run] [--check] [--allow-downgrade]
```

- **Rung 1**: `init.py` writes `.gatekeeper.yml` (`checks.full`, default `mise run check`, and `risk.levels` with `reviewed_by: person`) and prints the git `pre-push` wiring of the guards. A new file also gets `spec: auto` and a `high` level whose spec waits for an approval (`--approval-friction bugs-only` or `manual` to ask more).
- **Rung 2**: `init.py --rung 2` writes the same policy with `reviewed_by: either`; `init_loop.py --rung 2` adds `.agents/loop.yml` (`workflow.max_passes`) and a starter `.agents/loop.md` where none exists.
- **Rung 3**: `init.py --rung 3` adds `verifier.cross_family: required`, `spec: auto` where the file sets no `spec` (`--approval-friction` picks another), a `low` level (`merge: gates`) and a `high` level (`risk:high`, `spec: approval`, `merge: gates`); `init_loop.py --rung 3` adds `backend: native` where `backend` is unset.

The two are separate because the gatekeeper (`enforcement` plane) reads and names no loop file, and rung 1 needs no loop. `--check` runs `gatekeeper.py check setup`, and the agent runner's `loop_config.py check` for the loop's files.

---

## Swapping Practices (Pluggable `SKILL.md` Craft)

The loop fixes the **output contract** and keeps all durable state and merging on the forge; `.agents/loop.yml`'s `workflow.stage_skills` lets any repo swap the skill that executes a stage (`.gatekeeper.yml`'s `practice:` before #4681):

```yaml
workflow:
  stage_skills:
    intent: grilling                  # or any interviewing skill
    spec: to-spec                     # or your own spec-writing skill
    spec_challenge: spec-challenger   # one read-only critique of a larger enhancement's spec, or `none`
    plan: writing-plans               # e.g., Superpowers / Compound Engineering
    build: tdd                        # or your preferred build methodology
    test: [tdd, property-testing]     # single skill, list of skills, or `none`
    review: code-review               # run by the independent verifier
    land: pr                          # PR body authoring
```

Because `engineering-loop` owns issue state, approvals, and `land`, any practice skill's private merge or state-keeping step is overridden — preventing two state writers from drifting while letting you mix skills from Matt Pocock's pack, Superpowers, Compound Engineering, or internal repos.

A repo can also add review passes of its own: `.agents/loop.yml`'s `verifier.angles.<name>` declares an independent verifier pass, the skill it follows and the paths, diff patterns, labels or risk levels that trigger it (#5217). `security` is the worked example. Every angle is off by default, and a PR that triggers none costs nothing extra.

---

## Building a Software Factory on Top (`Mode B`)

`engineering-loop` (`flow` plane) is an orchestrator, not a privilege boundary. Because every durable proof (spec approvals, check records, verifier verdicts, holds) lives on the forge under `enforcement`, and the loop's claims are forge records no gate reads (#4679), an external deterministic workflow engine (DAG runner, CI state machine, or custom factory) can replace the conversational lead completely:

- **Gate decisions:** call `gatekeeper.py check build|merge <pr> --json` (exit `0` allowed, `1` refused, `3` waiting, `4` outside loop).
- **Structured evidence & landing:** call `gatekeeper.py report <file> --json` and `gatekeeper.py land <pr> --json`.
- **Execution & craft:** dispatch `craft` role briefs through any `runner` adapter (`spawn` / `await` / `watch` / `place`).

You can switch between conversational leads (`Mode A`) and a deterministic Software Factory (`Mode B`) without changing `.gatekeeper.yml`, your merge gates, or your `craft` skills.
