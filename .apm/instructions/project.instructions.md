---
description: Instructions for maintaining the agent-skills repository
applyTo: "**"
---

> Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless `workflow.enabled: false` is set in `.agents/loop.local.yml`, load the `engineering-loop` skill. In a linked worktree, read the main checkout's copies of these gitignored files too; the worktree's own win.

# kzarzycki-agent-skills

A marketplace of Claude Code plugins. Each local plugin is a top-level directory with a `.claude-plugin/plugin.json`; every plugin, local or upstream-sourced, is registered in `.claude-plugin/marketplace.json`.

## Layout

- **Local plugins** — `research`, `engineering`, `gatekeeper`, `loop`, `github`, `chief-of-staff`, `omnigent`, `content`, `playwright`, `experimental`, `utilities`. Each holds `skills/`; `docs/layers.md` maps the engineering packages and their planes. `cos-console` (under `chief-of-staff/`) is a mod (a hooks module, no skills): see its README.
- **Upstream plugins** — tracked from GitHub with no local copy, registered in `marketplace.json` via a `source` ref: `google-workspace`, `dagu`, `goal-creator`, `project-templates`.
- **Imported engineering skills** — generated leaves under `engineering/skills/`, declared by `engineering/vendir.yml` and reproduced from the lock, the overlays in `engineering/overlays/skills/` and `engineering/provenance.yml`. Edit a tuned skill at its overlay and run `mise run vendor-engineering`; never edit a generated leaf. `engineering/AGENTS.md` has the package rules.
- `docs/` — design notes.

## Conventions

- A plugin's own `AGENTS.md` (e.g. `engineering/AGENTS.md`) is authoritative for that plugin — read it before working there. Package folders (with `apm.yml`) keep no root `CLAUDE.md` (APM imports a dependency's `CLAUDE.md` into consumers); maintainer notes live in `AGENTS.md`, imported below (`tests/test_package_notes.py`).
- Marketplace descriptions stay plugin-level; individual skills self-describe once installed.
- This repo is public: issues, PRs, commits and docs name no private project, product, customer, hostname, env id or local path (how the loop works is not secret; whose project it ran on is — describe cases generically, e.g. "a project whose main uses a merge queue").
- Every file in a skill folder (apart from `agents/`, tests and credits) is named in `SKILL.md` or a file it points to, with when to read it: harnesses load only `SKILL.md`, so an unnamed file is never read (`tests/test_skill_references.py`).
- Every skill has a plane in `docs/layers.md` (`craft`, `enforcement`, `adapters`, `flow`, `supervision` or `tooling`) and names only allowed planes so teams can install lower planes without higher ones (`tests/test_skill_layers.py`).
- Scripts needing tools beyond git/POSIX declare `metadata.requires` in `SKILL.md` frontmatter (quoted space-separated `tool>=version` or `tool` mise names) for host installers and doctors; harnesses hide it until read (`tests/test_skill_requires.py`).
- Skills teach **methods**; **policies** belong to the consuming project's `.gatekeeper.yml` and `.agents/` files (`engineering-loop` states its method's policies; project values stay in project config).
- Telemetry is opt-in per deployment: off-machine usage, spend or error reporting stays off until a deployment turns it on, since teams installing the pack never agreed to be measured.

## Design rules

- **Progressive adoption ladder.** Teams can start at Rung 1 (`gatekeeper` + `guards` — standalone hooks, static checks and merge gates) and scale rung-by-rung to solo agent, lead/worker/verifier, parallel teams and Chief of Staff (`docs/progressive-adoption.md`). Lower planes never depend on higher ones.
- **Modular, pluggable craft & swappable flow.** Workflow stages swap to external `SKILL.md` packs via `.agents/loop.yml` `workflow.stage_skills`, and an external deterministic Software Factory (`Mode B`) can replace `engineering-loop` over the same `gatekeeper`, `craft` and `adapters` contracts (`docs/layers.md`).
- **Choices that change often live in config, not in skills.** Models, effort, routes, hosts and budgets are set in YAML (never parsed from `.md` prose or env vars), naming concrete harness/model ids with no literal model ids in skill code (enforced by test) and one validating resolver.
  - Repo policy is `.gatekeeper.yml` at repo root, read from `origin/<base>` so a PR cannot weaken its own gate.
  - Operational config is the symmetrical `loop.yml` / `loop.local.yml` pair (`~/.agents/` setup and machine, `<repo>/.agents/` repo and checkout, then flags); deepest value wins, unset defers to harness defaults.
- **Cloud and host execution fail closed.** A pinned harness/model that can't run or an unmet `land.needs` capability refuses naming what is missing and where it was read; never silently fall back.
- **Omnigent stays loop-agnostic.** Omnigent knows only generic host metadata (`capabilities`, `placement: auto` / `placement: manual`, `max_load`, `status`) and server defaults; `~/.agents/loop.yml` comes from the user's setup, never Omnigent.

## Package notes

@engineering/AGENTS.md
@loop/AGENTS.md
