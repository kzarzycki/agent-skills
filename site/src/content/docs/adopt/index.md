---
title: Adopt step by step
description: Four steps. Each stands alone. Stop whenever it is enough.
---

```mermaid
flowchart LR
  subgraph craft [craft plane]
    S0["Step 0<br/>Skills"]
  end
  subgraph enforcement [enforcement plane]
    S1["Step 1<br/>Gatekeeper"]
  end
  subgraph flow [flow plane]
    S2["Step 2<br/>Loop"]
  end
  subgraph supervision [supervision plane]
    S3["Step 3<br/>Fleet"]
  end
  S0 -. optional .-> S2
  S1 --> S2 --> S3
```

| Step | You add | Packages | You get | Cost to adopt |
|---|---|---|---|---|
| **0 · Skills** | Method files for your agent | `engineering` | `tdd`, `grilling`, `to-spec`, `code-review`, `pr` on demand | install only |
| **1 · Gatekeeper** | `.gatekeeper.yml` + hooks | `gatekeeper`, `gatekeeper-hooks` | Merge gate, risk tiers, push guards | one YAML file |
| **2 · Loop** | Loop line in `AGENTS.md`, `.agents/loop.yml` | `loop`, `github` | Spec, build, independent review, auto-land | a tracker + config |
| **3 · Fleet** | Hosts and cloud placement | `omnigent`, `chief-of-staff` | Parallel leads, unattended runs | a runner |

:::tip[Order is not strict]
In the repo's own docs, the gatekeeper is "Rung 1" and craft skills "Rung 2". They are independent: `craft` and `enforcement` depend on nothing but themselves. Start with whichever hurts more.
:::

## The one rule

> Lower layers never depend on higher ones.

So you can install step 1 and never see an agent role, or take step 0 and never write a policy. `tests/test_skill_layers.py` enforces this in the repo.
