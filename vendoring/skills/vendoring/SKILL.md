---
name: vendoring
description: Pull skills from an upstream repo into a capability pack by a vendir lock, keep your own overlays over them, prove the result reproduces from the lock, and release it with a package-scoped tag. Use when updating or checking a vendored pack (mise run vendor-engineering, vendor-engineering-check), porting an upstream change into a tuned skill, or running the pack's maintenance routine.
metadata:
  requires: "uv vendir apm gh"
---

# Vendoring

A capability pack (here `engineering/`) ships skills it does not write. vendir copies
them from an upstream repo at the commit in the pack's lock, and the pack replaces or
patches each one it tunes. Nothing generated is edited by hand: the tool rebuilds the
generated skills from the pack's inputs, so a check can prove the committed files are
exactly what the lock and the overlays produce.

## A pack's inputs

Paths are relative to the pack's folder.

- `vendir.yml` and `vendir.lock.yml`: which upstream folders land under `skills/`, and the
  commit they come from.
- `upstream.yml`: the upstream repo (`repository`) and tracked ref (`tracked_ref`), the
  upstream folder whose every skill the pack imports (`skills_path`, so a skill new there
  joins on `update`), the skills the pack writes itself (`owned_skills`), each tuned
  skill's overlay (`owned_overlays`, a folder under `overlays/skills/` that replaces the
  upstream text whole), substitutions for an untuned skill, and exclusions. Every Git
  source in `vendir.yml` must be `repository`, at `tracked_ref` or an exact commit, so the
  lock can only come from the upstream the pack declares.
- `provenance.yml`: written by the tool. The upstream commit and the hash of every
  imported and overlaid file, so an upstream change under a tuned skill stays visible
  though its text no longer ships.
- `upstream-intake.yml`: one row per upstream change to a tuned skill, ported or declined,
  against the commit the lock moves to.

## The tool

`scripts/capability_pack/` is a Python package (3.14, with PyYAML), and `scripts/vendor.py`
runs it. Run the launcher from the repository root; `uv run` provisions Python and PyYAML
from its PEP 723 header, so the project needs no Python environment of its own:

```sh
uv run <this skill>/scripts/vendor.py check <pack>
```

`check` and `update` run a pack's own `tests/`, when it has them, with the tool's
interpreter (`python -m pytest`), which the launcher's environment lacks. A pack with tests
runs the package as a module from a project environment that has pytest and whatever the
tests import: `PYTHONPATH=<this skill>/scripts uv run python -m capability_pack.cli check <pack>`.
This repository's mise tasks and workflows use that form for `engineering`.

| Command | Does |
|---|---|
| `check <pack>` | rebuilds the pack from its lock in a staging copy and fails on any difference; `mise run vendor-engineering-check` |
| `update <pack>` | moves the lock to upstream's tracked ref, rebuilds, bumps the version when a shipped skill changed; `mise run vendor-engineering` |
| `release-check <pack> <tag>` | the tag is `<pack>-vX.Y.Z` with the version both manifests declare, and the tagged commit changes no other package's manifest |
| `regenerate <pack>` | rewrites the generated skills and provenance at the locked commit, after an overlay or substitution edit; `mise run vendor-engineering-regenerate` |
| `cut-release`, `release-verify`, `changelog-check`, `release-tags` | the release of every package in lockstep from its `changelog.d/` entries: cut it, prove a tree is exactly that cut, refuse a misnamed entry, print its tags |
| `prepare-consumer`, `assert-codex-inventory`, `reconcile-pr` | a consumer's bump to a released tag of this repository: move its APM ref, check what Codex gets, open the PR |
| `smoke-run <commit>` | on demand: run a smoke workflow in a repository your configuration names |

The release and consumer commands are written for this repository's packages (its owner, its `engineering` dependency).

Exit codes:

- `0`: qualified (for `update`, with or without changes to commit).
- `2`: a configuration error in the pack's inputs.
- `3`: breaking drift: upstream removed or renamed a skill, changed its licence, or
  collides with an owned skill.
- `4`: qualification failed (a patch, a test, a command).
- `5`: upstream changed a tuned skill. Each delta is saved to
  `artifacts/<pack>-deltas/deltas/<skill>.diff` beside the pack; port or decline it,
  record the decision in `upstream-intake.yml` and rerun.

## Vendoring from this repository

A fork pulls a package from here the same way this repo pulls `engineering` from its
upstream: a pack folder whose `upstream.yml` names this repository as `repository`, with
`skills_path: engineering/skills` (or another package's `skills/`), a `vendir.yml` leaf per
skill it takes, and its own overlays. A first `vendir sync --chdir <pack>` writes the
lock; from then on the launcher's `update` and `check` keep it, and an overlay survives
every update.

## Maintenance routine

[ROUTINE.md](ROUTINE.md) is a pack's intake-to-landing procedure, meant for an agent host
on a schedule: finish earlier work, intake, branch, gates, an independent check of every
port, land. A manual intake follows it too. Read it when running an intake; its slots
(such as branch, gates and landing) take the project's own values from its instructions.
