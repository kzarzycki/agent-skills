# Inspect a PR demo

Run `python3 scripts/demo_inspect.py <pr>` (`scripts/` relative to this skill's folder; `--mode native` skips keyframe extraction for video-capable models) to verify the newest `## Demo` comment's `Head:` matches the PR head and download its media locally.

## Media demo

Open every downloaded image, native video (when your model reads video), or extracted keyframe PNG and judge the demo as a real user:

- Does it actually prove the spec's user-visible behavior works end-to-end on this head?
- Does anything in any frame look wrong, broken, or unexpected (crash dialogs, error banners, clipped or overlapping layouts, stale or placeholder states, missing assets, wrong copy)?
- Does it capture the app's own window or viewport cleanly where possible (rather than a full desktop polluted by OS overlays or unrelated dialogs obscuring the view)?

File any broken behavior, visual defect, or mismatch with the spec as a finding in your review.

## `Demo: not-demoable` escape valve

When `demo_inspect.py` reports `Status: not-demoable`, audit the `Reason:` line against the diff and spec:

- Confirm the change genuinely has no user-visible surface to record (e.g., an internal refactor, type-only, or test-only change).
- If the change alters user-visible behavior or UI and the claim is bogus, file a major finding requiring a real demo.

## Attestation

Include one closing line after `Head:` in your review report:

- `Demo: verified — <one-line summary of what you saw, or why not-demoable holds>` when clean, or
- `Demo: findings — <one-line summary>` when you filed a finding on the demo or `not-demoable` claim.
