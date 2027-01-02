---
title: Lifecycle of a change
description: From "fix this" to landed, and what each step prevents.
---

```mermaid
stateDiagram-v2
  [*] --> Intent
  Intent --> Spec: issue filed
  Spec --> Build: approved:spec or policy
  Build --> Proof: worker pushes
  Proof --> Verify: Before-merge list green
  Verify --> Build: findings to fix (under the pass cap)
  Verify --> Land: satisfied verdict on head
  Land --> Accept: merged
  Accept --> [*]
```

| Step | Prevents | Proof left on GitHub |
|---|---|---|
| **Intent** | building the wrong thing | the issue |
| **Spec** | a decision the owner never saw | `approved:spec`, Before/After merge lists |
| **Build** | nothing, this step scales | commits on a draft PR |
| **Gates** | a broken change | check record on the head |
| **Proof** | "works in tests, not in use" | logs naming the commit |
| **Verify** | the author's blind spots | review with the verdict |
| **Land** | a disk full of finished runs | `Landed` comment |

## The spec has two lists

```markdown
## Acceptance
### Before merge
- `parse("")` returns `[]` — test_parse_empty
- Manual: new screen renders with long names — screenshot
### After merge
- nightly acceptance run is green on main
```

*Before merge* runs on the PR branch. *After merge* only what needs the merged branch or a deployed environment, or `none`.

## Run only what can fail

A check runs only if the change can make it fail.

| Rule | In one line |
|---|---|
| R1 | never rerun a test set on a tree it already passed on |
| R2 | docs-only change runs no product suite |
| R3 | affected tests only |
| R4 | a fix round runs only what its diff reaches |
| R5 | a red reruns once, after someone reads it |
| R6 | the merge queue runs only the cross-change check |
| R7 | after merge, run only a tree nobody tested |

## Triage a finding

Judge by how the system is really used, not by what a hostile input could do.

| Path ↓ / Cost → | Silent (wrong result, leak) | Visible |
|---|---|---|
| **core** (every run) | fix now | fix now |
| **edge** (rare) | one-liner: fix. else guard + ledger | ledger |
| **theoretical** | reject, one line why | reject |

## The pass cap

Default 3 verifier passes (`loop.cap`). Past it, a blocker or major still open is fixed once more or filed as a follow-up. Minors go to the ledger and the PR lands.

## Revert first

Main red after a merge? First fix is a **revert PR** off main. The real fix is a new change.
