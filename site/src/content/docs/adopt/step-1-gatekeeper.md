---
title: "Step 1 · Gatekeeper"
description: A deterministic answer to "may this change merge?", plus risk tiers.
---

The gatekeeper decides from **proof on the forge** and **policy in YAML**. Never from an agent's word. Same answer on a laptop and in CI.

```mermaid
flowchart LR
  P[".gatekeeper.yml<br/>from origin/base"] --> G{gatekeeper.py<br/>check merge}
  E["Proof on the PR<br/>approvals · verdicts · check records"] --> G
  G -->|exit 0| L[land]
  G -->|exit 1| R[refused: what is missing]
  G -->|exit 3| W[waiting: rerun]
```

## Minimal policy

```yaml title=".gatekeeper.yml"
checks:
  gate: mise run check-fast      # the merge check
  affected: mise run check-affected   # narrowed run: only tests the PR reaches
```

## Add risk tiers

Name what is dangerous. Everything else stays low.

```yaml title=".gatekeeper.yml"
risk:
  labels: [size:L, size:XL, area:billing]
  paths: [".github/**", CODEOWNERS]
  critical_paths: ["src/orders/**"]

levels:                        # defaults shown
  low:      { spec: policy, merge: gates }
  high:     { spec: policy, merge: go }
  critical: { spec: policy, merge: approval }
```

| Level | Merge needs | Who |
|---|---|---|
| low | `gates`: machine-checked pass | nobody, it lands |
| high | `go`: a person says go on that head | a person |
| critical | `approval`: explicit approval | a person, never a bot |

## Push guards

Git `pre-push` hooks work with any agent or shell:

```bash
hold_guard.py --git-pre-push
push_merge_guard.py --git-pre-push
```

On Claude Code, `gatekeeper-hooks` wraps the same guards (plus a secret-env guard) as `PreToolUse` hooks.

## Try it

```bash
uv run <gatekeeper>/scripts/gatekeeper.py check merge 123
uv run <gatekeeper>/scripts/gatekeeper.py land 123 --wait   # only after exit 0
```

`land` re-checks every proof, then merges pinned to the head SHA it checked.

:::caution
A PR with the label `needs-owner` or `loop:hold` is refused at merge, whatever else is green.
:::
