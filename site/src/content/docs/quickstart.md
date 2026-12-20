---
title: Quickstart
description: A merge gate in a real repo in about ten minutes.
---

Goal: a PR in your repo cannot merge until your checks and your policy say so. No agent needed yet.

## 1. Install the gatekeeper

Add to your `apm.yml` (use the newest `gatekeeper-v*` tag as the range base):

```yaml
dependencies:
  apm:
    - git: kzarzycki/agent-skills/gatekeeper
      ref: ^0.37.0
    - git: kzarzycki/agent-skills/gatekeeper-hooks   # optional: Claude Code guards
      ref: ^0.37.0
```

```bash
apm install
```

Prefer native Claude plugins?

```text
/plugin marketplace add kzarzycki/agent-skills
/plugin install gatekeeper@kzarzycki-agent-skills
```

## 2. Write the policy

Commit this at the repo root, on your default branch:

```yaml title=".gatekeeper.yml"
loop:
  required: false          # people can still merge the way they do today

checks:
  gate: mise run check     # whatever command proves your repo is healthy
```

:::note
The gatekeeper reads this file from `origin/<base>`, never from the PR's own branch. A PR cannot loosen its own gate.
:::

## 3. Ask the gate

```bash
uv run <gatekeeper>/scripts/gatekeeper.py check merge 123
```

`<gatekeeper>` is the installed skill folder (`.../skills/gatekeeper`).

| Exit | Meaning |
|---|---|
| `0` | allowed |
| `1` | refused, one line per missing proof |
| `3` | waiting (checks still running): run it again |
| `4` | PR is outside the loop (`loop.required: false`) |

## 4. Where next?

```mermaid
flowchart TD
  A[Gate works] --> B{What hurts now?}
  B -->|Agents write sloppy specs and tests| C[Step 0: craft skills]
  B -->|PRs merge with no independent review| D[Step 2: the loop]
  B -->|Many repos, many agents| E[Step 3: fleet]
```

Start at [Adopt step by step](/agent-skills/adopt/).
