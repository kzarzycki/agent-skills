#!/usr/bin/env bash
# MIGRATING.md has the apm.yml entry a project that uses chief-of-staff adds
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
section="$(awk '/^## /{on = /#5307/} on' MIGRATING.md)"
grep -qF 'git: kzarzycki/agent-skills/chief-of-staff' <<<"$section"
