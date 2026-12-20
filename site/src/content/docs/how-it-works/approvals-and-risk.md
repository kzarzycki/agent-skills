---
title: Approvals and risk
description: Who may say yes, and what asks for a person.
---

**Only people approve.** Never a bot, and never an agent on its own judgment. Where nobody was asked, the authority is the owner's policy in `.gatekeeper.yml`.

## Decision flow

```mermaid
flowchart TD
  PR[PR] --> R{risk level}
  R -->|low| G["merge: gates<br/>machine check passes: lands"]
  R -->|high| GO["merge: go<br/>a person says go on this head"]
  R -->|critical| AP["merge: approval<br/>explicit approval by a person"]
  G --> L[land]
  GO --> L
  AP --> L
```

## What sets the level

```mermaid
flowchart LR
  A[labels: size, area] --> X((level))
  B[paths: .github/**] --> X
  C[critical_paths] --> X
  D[verifier's Risk: line] --> X
```

The lead may raise risk (`risk:high`), never lower it. The verifier judges risk each pass.

## Labels you will see

| Label | Meaning |
|---|---|
| `approved:spec` | a person approved the spec text (tied to its hash, so an edit needs approving again) |
| `needs-owner` | waiting on the owner. Merge refused |
| `loop:hold` | a hold. Merge refused, push refused |
| `risk:high` | owner's eye needed at merge |
| `size:L` / `size:XL` | can trigger risk or a plan, per policy |

## Recording a go

```bash
uv run <gatekeeper>/scripts/approvals.py approve spec 42
uv run <gatekeeper>/scripts/approvals.py approve merge 57 --head <sha>
```

A go names the exact head. Push again and it no longer applies.

## Standing authorization

When `check merge <pr>` exits `0` with `merge: gates`, that machine-checked pass is the owner's standing authorization to run `land`. Only `go` and `approval` need a person.
