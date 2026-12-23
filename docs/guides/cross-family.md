# Cross-family verification (optional)

Off by default: any model family may verify, and no `Harnesses:` proof is asked (#4632).

Personal opt-in, in `~/.agents/loop.yml`: try another family first, fall back to the author's own, silently.

```yaml
agents:
  verifier:
    harness: codex
    fallback: [{harness: claude}]
    cross_family: preferred
```

Another family needs its harness in `harnesses:` (`~/.agents/loop.local.yml`, say `[claude, codex]`): with no list
only the harness you are using runs.

Team hard gate, in `.gatekeeper.yml`: no same-family verdict lands.

```yaml
verifier:
  cross_family: required
```

| Where | Value | Effect |
|---|---|---|
| nowhere | (omitted) | any family verifies |
| `~/.agents/loop.yml` | `preferred` | other family first among your harnesses; never blocks |
| `.gatekeeper.yml` | `required` | same-family verdicts are refused |

`preferred` in `.gatekeeper.yml` is deprecated: it asks nothing and prints a notice naming the loop.yml key.
