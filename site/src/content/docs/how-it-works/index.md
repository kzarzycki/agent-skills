---
title: How it works
description: The planes, the packages and who may depend on whom.
---

## Planes

Skills are split into planes. 

```mermaid
flowchart TB
  sup["supervision<br/>chief-of-staff"] --> flow
  flow["flow<br/>engineering-loop"] --> craft["craft<br/>tdd, grilling, code-review"]
  flow --> adp["adapters<br/>github-tracker, omnigent-agents"]
  flow --> enf["enforcement<br/>gatekeeper"]
  adp --> enf
```

An arrow means "may name". `craft` and `enforcement` point at nothing, so each installs alone.

| Plane | Holds | Standalone? |
|---|---|---|
| `craft` | methods | yes |
| `enforcement` | the gate, agent-independent | yes |
| `adapters` | code behind a port (GitHub, Omnigent) | needs `enforcement` |
| `flow` | who sequences the work | needs the three above |
| `supervision` | one person's view across leads | needs all |

## Where proof lives

Everything durable is on the **forge**, never in an agent's memory.

```mermaid
flowchart LR
  subgraph Agents
    L[Lead] ~~~ W[Worker] ~~~ V[Verifier]
  end
  subgraph Forge["Forge (GitHub PR + issue)"]
    SP[Approved spec]
    CR[Check record on the head]
    VD[Verifier review on the head]
    GO[Owner go, if risk asks]
  end
  Agents -->|write| Forge
  Forge -->|read| GK{{gatekeeper}}
  GK --> M[merge]
```

Kill every agent mid-run and the next one picks up from the PR.

## Ports

The gate and loop talk to tools only through ports.

| Port | Asked | GitHub adapter |
|---|---|---|
| tracker | read an item, set a label, children | yes |
| forge | PR, head SHA, reviews, checks, merge | yes |
| evidence | approvals and verdicts, keyed by head SHA | yes |
| runner | spawn, await, watch, place | Omnigent, native, Herdr |

## Pluggable flow

The loop is a conversational lead (**Mode A**). A deterministic workflow engine can replace it (**Mode B**) over the same contracts:

```bash
gatekeeper.py check merge <pr> --json   # exit 0 / 1 / 3 / 4
gatekeeper.py report <file> --json
gatekeeper.py land <pr> --json
```

Same `.gatekeeper.yml`, same gates, same craft skills.
