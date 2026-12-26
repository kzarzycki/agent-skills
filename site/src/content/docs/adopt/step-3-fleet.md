---
title: "Step 3 · Fleet"
description: Many leads, many repos, cloud workers, unattended runs.
---

Add `omnigent` (the runner) and `chief-of-staff` (one person's view across leads and repos).

## Repos say what they need, not where to run

```yaml title=".gatekeeper.yml"
land:
  needs: [env:loop-work]       # a capability tag, never a hostname
```

Hosts offer capabilities. The runner matches them.

```mermaid
flowchart LR
  R["Repo asks:<br/>land.needs"] --> M{place}
  M -->|match| C[Cloud session]
  M -->|needs a device or secret| H[A specific host]
  M -->|none match| X["Refuse and name what is missing"]
```

## Config lives in four YAML files

Deepest value wins:

| Scope | File |
|---|---|
| setup (all repos) | `~/.agents/loop.yml` |
| this machine | `~/.agents/loop.local.yml` |
| the repo | `<repo>/.agents/loop.yml` |
| this checkout | `<repo>/.agents/loop.local.yml` (gitignored) |

:::note
Cloud and host execution **fail closed**. A pinned harness that cannot run, or a capability nobody offers, stops the run and says why. It never silently falls back.
:::

## Runner seams

| Seam | Does |
|---|---|
| `spawn` | start, message, list, close an agent |
| `await` | wake when a child finishes or fails |
| `watch` | wake on a PR, CI, queue or timer event |
| `place` | match capabilities to hosts |
