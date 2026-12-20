---
title: Independent verification
description: A fresh reviewer, optionally from another model family, judges the pushed head.
---

The author never grades their own work. A fresh verifier reads the spec first, writes its own criteria, then reviews the pushed head.

```mermaid
flowchart TD
  A[Spec] --> B["Verifier writes criteria<br/>from the spec alone"]
  B --> C[Reads worker evidence]
  C --> D[Runs checks and repros itself]
  D --> E[Mutates the fix to see tests fail]
  E --> F["Report:<br/>VERDICT · SATISFIED · Risk"]
  F --> G[Posted as a review on the head SHA]
```

## What the report ends with

```text
VERDICT: 0 blocker, 1 major, 2 minor
SATISFIED: no
Risk: low — docs and config only
```

The gatekeeper reads these lines. The JSON form (`report --json`) is derived from the text, so a human and a machine can't disagree.

## Cross-family: off by default

Same-family review shares blind spots. Opt in, personally or as a team rule.

| Where | Value | Effect |
|---|---|---|
| nowhere | (omitted) | any family verifies |
| `~/.agents/loop.yml` | `preferred` | other family first, falls back silently, never blocks |
| `.gatekeeper.yml` | `required` | a same-family verdict is refused |

```yaml title="~/.agents/loop.yml (personal)"
agents:
  verifier:
    harness: codex
    fallback: [{harness: claude}]
    cross_family: preferred
```

```yaml title=".gatekeeper.yml (team gate)"
verifier:
  cross_family: required
```

A same-family verdict says `verifier: same family` in the PR body.

## Rules the verifier follows

- Leaves the tree exactly as found. No commits, no pushes.
- Reads no memory store, so the author's assumptions stay out.
- Runs the acceptance command itself. A worker's log counts for nothing.
- A pass after the first reviews only the diff since the last verdict (R4).
- Any commit after a verdict needs a new verdict, unless the tree is identical.
