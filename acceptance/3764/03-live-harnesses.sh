#!/bin/sh
# acceptance: live
# #3764: on the host, Claude Code, Codex and agy each load engineering-loop with the loop line in AGENTS.md, and
# don't with `Engineering loop: off` in CLAUDE.local.md or AGENTS.local.md. Needs the three CLIs logged in,
# ANTHROPIC_API_KEY and OPENAI_API_KEY, and the loop line SKILL.md quotes (#3746); its log goes in the PR.
set -e
exec mise run test-engineering-agents
