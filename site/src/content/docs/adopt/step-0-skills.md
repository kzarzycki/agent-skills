---
title: "Step 0 · Skills"
description: Reusable methods for one agent. No policy, no gate.
---

A skill is a `SKILL.md` your agent loads when the task matches. Install the `engineering` package and call them by name.

```yaml title="apm.yml"
dependencies:
  apm:
    - git: kzarzycki/agent-skills/engineering
      ref: ^0.37.0
```

## What you get

| Say this | Skill | Output |
|---|---|---|
| "grill me on this idea" | `grilling` | decisions settled, one question at a time |
| "write the spec" | `to-spec` | spec with Before/After merge examples |
| "build it test first" | `tdd` | red-green slices at agreed seams |
| "something is broken" | `diagnosing-bugs` | a reproduce-then-fix loop |
| "review since main" | `code-review` | findings on two axes: standards and spec |
| "write the PR body" | `pr` | Summary, Evidence, Merge Danger |

## Swap any of them

Don't like `tdd`? The loop (step 2) lets a repo name its own skill per stage:

```yaml title=".gatekeeper.yml"
practice:
  intent: grilling
  spec: to-spec
  build: tdd
  test: [tdd, property-testing]
  review: code-review
  land: pr
```

Each stage only has to **produce** its output (open questions settled, a spec, commits, findings, a PR body). Who writes it is your choice.

:::note
For the current release line, `engineering` still pulls in sibling packages for backward compatibility. The craft skills themselves work without the loop.
:::
