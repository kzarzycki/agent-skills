# TypeScript (`vitest` / `jest` + `fast-check`)

## Profile helper

Centralize `numRuns` and `seed` in one small test helper so PR runs stay deterministic (`pr` default) while `verify` and `nightly` draw fresh seeds:

```ts
import fc from "fast-check";

export type PbtProfile = "pr" | "verify" | "nightly";

const PROFILES: Record<PbtProfile, { numRuns: number; fixedSeed?: number }> = {
  pr: { numRuns: 75, fixedSeed: 42 },
  verify: { numRuns: 250 },
  nightly: { numRuns: 1000 },
};

export function pbtParams(profile: PbtProfile = "pr"): fc.Parameters<unknown> {
  const cfg = PROFILES[profile];
  const seed = cfg.fixedSeed ?? Date.now();
  return { numRuns: cfg.numRuns, seed, endOnFailure: false };
}
```

Wire the profile through your test runner config or CLI arg (defaulting to `"pr"` when unset):
- PR / local default: fixed seed (`42`), `numRuns: 75`.
- Verifier probe (PR property files only): `verify` profile, fresh seed, `numRuns: 250`.
- Nightly deep run: `nightly` profile, fresh logged seed, `numRuns: 1000`.

## Replay and permanent regressions

- On failure, `fast-check` prints `{ seed, path }` and the shrunk counterexample; replay with `fc.assert(prop, { seed: <seed>, path: "<path>" })`.
- Commit every shrunk counterexample as a dedicated `it("regression: ...", ...)` anchor test beside the property so it runs on every future PR.

## Heavy stateful tests

Keep `fc.commands` / model-based properties in `*.nightly.test.ts` (or tagged for the nightly suite) so fast PR suites stay within the test budget.
