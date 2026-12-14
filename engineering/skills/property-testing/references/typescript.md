# TypeScript (`vitest` / `jest` + `fast-check`)

## Profile helper

Centralize `numRuns` and `seed` in one small test helper so PR runs stay deterministic (`pr` default) while `verify` and `nightly` draw fresh logged seeds and support one-command replay via `PBT_PROFILE` / `PBT_SEED`:

```ts
import fc from "fast-check";

export type PbtProfile = "pr" | "verify" | "nightly";

const PROFILES: Record<PbtProfile, { numRuns: number; fixedSeed?: number }> = {
  pr: { numRuns: 75, fixedSeed: 42 },
  verify: { numRuns: 250 },
  nightly: { numRuns: 1000 },
};

export function pbtParams(
  profile: PbtProfile = (process.env.PBT_PROFILE as PbtProfile) ?? "pr",
): fc.Parameters<unknown> {
  const cfg = PROFILES[profile] ?? PROFILES.pr;
  const envSeed = process.env.PBT_SEED ? Number(process.env.PBT_SEED) : undefined;
  const seed = envSeed ?? cfg.fixedSeed ?? Date.now();
  return { numRuns: cfg.numRuns, seed, endOnFailure: false };
}
```

Select profiles via `PBT_PROFILE` (defaulting to `"pr"` when unset):
- PR / local default: `vitest run` (fixed seed `42`, `numRuns: 75`).
- Verifier probe (PR property files only): `PBT_PROFILE=verify vitest run <pbt_files>` (fresh seed, `numRuns: 250`).
- Nightly deep run: `PBT_PROFILE=nightly vitest run` (fresh seed, `numRuns: 1000`).

## Replay and permanent regressions

- On failure, `fast-check` prints `{ seed, path }` and the shrunk counterexample; replay in one command with `PBT_PROFILE=<profile> PBT_SEED=<seed> vitest run <test_file>` (or pass `{ seed, path }` directly to `fc.assert`).
- Commit every shrunk counterexample as a dedicated `it("regression: ...", ...)` anchor test beside the property so it runs on every future PR.

## Heavy stateful tests

Keep `fc.commands` / model-based properties in `*.nightly.test.ts` (excluded from the default PR test glob and included in the nightly command) so fast PR suites stay within the test budget.
