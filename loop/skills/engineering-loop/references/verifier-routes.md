# Verifier routes

**Verifier route.** Verifier routes and their availability come from the environment, never from repo policy:
   `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` lists `verifier_routes` in order (default `codex, gemini, claude`)
   and any routes switched off in `verifier_routes_off`, so switching a family off or on is a host config edit, not a PR.
   Without `verifier_routes` there, the launcher reads agents.yml's `verifier.route` and `verifier.fallback`
   (omnigent-agents' SKILL.md, Model and effort), and `--verifier-route` and
   `$OMNIGENT_VERIFIER_ROUTE` override the choice for one start. When a route refuses a start (or fails a turn) for a usage
   limit or login problem, the launcher records it unavailable in `${XDG_CACHE_HOME:-~/.cache}/engineering-loop/verifier-routes.json`
   until the provider's reset time where given, skips off and unavailable routes on the next verifier start, and uses the
   route again automatically after that time. Each verifier start writes its `Routes:` record beside the report
   (`<report>.routes`), which `record verdict` carries into the posted review:
   `gemini` runs agy's Gemini (experimental) on a `--host` that has agy logged in, in bypass mode (a lead in a cloud VM can't start it, since the VM has no Omnigent server route: it asks its coordinator to start the Gemini verifier, and `start` refuses at once from the cloud), with agents.yml's verifier model, else one
   from that host's `agy models` (verifier.md's `Verifier:` line names it as
   `agy/<model>/<effort>`), and the PR body's review line says "verifier ran on Gemini (experimental
   fallback)"; where the worker is a claude-cloud VM, try `cloud_verifier.py verify --harness gemini` in it first
   (references/cloud-worker.md, Gemini verifier in the worker's VM): exit 5 means no agy login there (or a host worker), so start
   the host route above; the VM runs the same `agy`, so use an id the host's `agy models` lists; `claude`, only when other-family routes are off or unavailable, starts a fresh Claude session with no
   author context, the report labelled `Verifier: claude,
   same-family, pass <n>` and the PR body's review line "same-family verifier". A satisfied Gemini fallback verdict lands a change of any risk the way a Codex one does: A same-family verdict lands under gatekeeper.md's `verifier.same_family` (default `never`, `low`, `high`, or `when_unavailable`, which lands at any risk level only when the verdict's `Routes:` record shows every other-family route off or unavailable at verifier start), and `check merge` names the setting or the available route when it refuses. agy on another host takes the brief
   as a file there (the `omnigent-agents` skill).
