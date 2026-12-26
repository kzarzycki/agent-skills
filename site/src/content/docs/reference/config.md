---
title: Config cheat sheet
description: Which file holds what.
---

| File | Holds | Read from |
|---|---|---|
| `.gatekeeper.yml` | **policy**: gates, risk, levels, lanes, landing | `origin/<base>`, never the PR |
| `.agents/loop.yml` | **operations**: backend, harness, cloud, placement | four layers, deepest wins |
| `.agents/loop.md` | **prose** for agents: proof on a branch, how to judge a finding | the checkout |
| `AGENTS.md` | the one loop line | the checkout |

## Rule of thumb

```text
choice changes often (model, host, budget)  →  YAML config
rule about merging                          →  .gatekeeper.yml
how this project works, in words            →  .agents/loop.md
never                                       →  env vars or prose parsed by tools
```

## `.gatekeeper.yml` sections

| Section | Controls |
|---|---|
| `spec` | which specs a policy approves without a person |
| `checks` | the merge gate, affected-tests command, acceptance command |
| `loop` | pass cap, `required`, `spec_required` |
| `practice` | which skill runs each stage |
| `risk` | labels and paths that raise risk |
| `levels` | what low, high, critical each need |
| `verifier` | `cross_family: required` |
| `bot` | lanes for updaters |
| `land` | queue, signing, `needs` capability tags |
| `targets` | overrides keyed by the base branch |

Every key is optional. A mistyped or unknown key is refused by name, never read as a rule nobody wrote.

## Check your config

```bash
uv run <gatekeeper>/scripts/gatekeeper.py check policy    # can this release read the policy?
uv run <gatekeeper>/scripts/gatekeeper.py check setup     # consumer's gate on a pack upgrade
```
