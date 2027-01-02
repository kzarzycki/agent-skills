---
title: Bot lanes
description: Let dependency updaters and release bots through without weakening the gate.
---

Dependency bumps have no issue and no human-written body. A **lane** names a bot and what it may skip.

```yaml title=".gatekeeper.yml"
bot:
  dependabot[bot]:
    paths: [uv.lock, "**/package.json"]    # quoted: a leading * is a YAML alias
  renovate:
    branch: renovate/                      # an updater under a person's token: named by branch
    verifier: required                     # still needs a satisfied verdict
    waive: [issue, evidence]               # skips body checks a bot can't write
```

## Lane test

```mermaid
flowchart TD
  P[PR from a bot] --> Q{matches the lane?}
  Q -->|"author or branch, and paths"| OK[lane rules apply]
  Q -->|any other file touched| NO[normal bar applies]
  OK --> K["CI, risk and merge approval<br/>still enforced"]
```

| `verifier:` | Meaning |
|---|---|
| `exempt` (default) | no verifier review |
| `required` | keep waivers, still need a satisfied verdict |
| `tag-pin` | no review only if the files equal a released tag byte for byte |

:::caution
A high-risk PR in a lane still waits for a person's go. A lane waives paperwork, never risk.
:::
