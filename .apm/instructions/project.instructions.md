---
description: Instructions for maintaining the agent-skills repository
applyTo: "**"
---

> Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless `loop.enabled: false` is set in `.agents/loop.local.yml` or `.agents/loop.yml` (or, deprecated, one says `Engineering loop: off`), load the `engineering-loop` skill.

# kzarzycki-agent-skills

A marketplace of Claude Code plugins. Each local plugin is a top-level directory with a `.claude-plugin/plugin.json`; every plugin, local or upstream-sourced, is registered in `.claude-plugin/marketplace.json`.

## Layout

- **Local plugins** — `research`, `engineering`, `gatekeeper`, `loop`, `github`, `chief-of-staff`, `omnigent`, `content`, `playwright`, `experimental`, `utilities`. Each holds `skills/`; `docs/layers.md` maps the engineering packages and their planes. `cos-console` (under `chief-of-staff/`) is a mod (a hooks module, no skills): see its README.
- **Upstream plugins** — tracked from GitHub with no local copy, registered in `marketplace.json` via a `source` ref: `google-workspace`, `dagu`, `goal-creator`, `project-templates`.
- **Imported engineering skills** — generated leaves under `engineering/skills/`, declared by `engineering/vendir.yml` and reproduced from the lock, the overlays in `engineering/overlays/skills/` and `engineering/provenance.yml`. Edit a tuned skill at its overlay and run `mise run vendor-engineering`; never edit a generated leaf. `engineering/AGENTS.md` has the package rules.
- `docs/` — design notes.

## Conventions

- A plugin's own `AGENTS.md` (e.g. `engineering/AGENTS.md`) is authoritative for that plugin — read it before working there. A package folder (one with an `apm.yml`) has no root `CLAUDE.md`: APM imports a dependency's root `CLAUDE.md` into every consumer's `CLAUDE.md`, so a package's maintainer notes are its `AGENTS.md`, imported below for this repo's sessions. `tests/test_package_notes.py` enforces this.
- Marketplace descriptions stay plugin-level; individual skills self-describe once a plugin is installed.
- This repo is public. Issues, PRs, commits and docs name no private or internal project, product or customer, nor its tickets or links: describe the case generically ("a project whose main uses a merge queue"). How the loop works is not secret; whose project it ran on is.
- Every file in a skill folder, apart from `agents/`, tests and credits, is named in `SKILL.md` or in a file it points to, with when to read it: harnesses load only `SKILL.md`, so an unnamed file is never read. `tests/test_skill_references.py` enforces this.
- Every skill has a plane in `docs/layers.md` (`craft`, `enforcement`, `adapters`, `flow`, `supervision` or `tooling`) and names only the planes its plane may name, so a team can install a plane without the ones that sit above it. `tests/test_skill_layers.py` enforces this; the note holds the rule and its exceptions.
- A skill whose scripts need a tool declares it in its `SKILL.md` frontmatter as `metadata.requires`, a quoted, space-separated list of `tool>=version` or bare `tool` entries (`requires: "gh>=2.99.0"`), where `tool` is both the command and its mise tool name. It names every tool the scripts run beyond git and the POSIX base, not only the one a version gate checks. It is data for a host installer, which provides each tool, and its doctor, which reports one a host lacks. No harness lists it to the model, so a requirement costs nothing until the skill is read. `tests/test_skill_requires.py` checks the format.
- Skills teach **methods** (how a tool behaves, a pattern that holds anywhere); **policies** (when to ask, branch/worktree layout, gates, effort rules) belong to the consuming project's own instructions. A skill may say "put the project's rule here", never state the rule. The exception is `engineering-loop`: its policies (when to ask, gates, landing) are the method it ships, so it states them; the project's values (owner, gate command, worktree layout, approvals) still live in the project's `.gatekeeper.yml` and `.agents/` files.
- Telemetry in the pack is opt-in per deployment: a skill or script that reports usage, spend or errors off the machine stays off until the deployment's own values turn it on, since a team installing the pack never agreed to be measured by it.

## Design rules

- **Choices that change often live in config, not in skills.** Models, effort, routes, hosts and budgets depend on today's prices, quotas and releases, and they differ per repo and per person.
  - Choices are set in YAML config files. They're never parsed out of `.md` prose and never read from environment variables.
  - The repo's policy is `.gatekeeper.yml` at the repo root, immutable for a PR: the gatekeeper reads it from `origin/<base>`, never the working tree, so a PR can't weaken its own gate.
  - Operational config is one symmetrical pair of files, `loop.yml` and `loop.local.yml`, read layer first: the setup (`~/.agents/loop.yml`), the machine (`~/.agents/loop.local.yml`), the repo (`<repo>/.agents/loop.yml`), the checkout (`<repo>/.agents/loop.local.yml`), then flags. Within each file a value can be set at any level, and the deepest one wins. With nothing set, the harness's own config decides.
  - Config names concrete harness and model ids. Code doesn't map tier words to models.
  - Code keeps only the mechanism: one resolver, printing where each value came from, and refusing an invalid or stale value.
  - No literal model id in skill code. A test enforces it.
- **Cloud and host execution fail closed.** A pinned harness or model that can't run, or a capability a step needs (`land.needs`) that no eligible host offers, refuses naming what is missing and where it was read; it never silently falls back to another harness, model or host.
- **Omnigent stays loop-agnostic.** Omnigent knows only generic host metadata (`capabilities`, `placement: auto` or `placement: manual`, `max_load`, `status`) and server-wide harness defaults. The loop matches its needs against those capabilities, or, without Omnigent, against the `host:` block of `~/.agents/loop.local.yml`. `~/.agents/loop.yml` is delivered by the user's own setup (dotfiles), never by Omnigent.

## Package notes

@engineering/AGENTS.md
@loop/AGENTS.md
