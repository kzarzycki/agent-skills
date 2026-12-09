#!/bin/sh
# #4039: the policy is .gatekeeper.yml, read from origin/<base> (a PR can't weaken its own gate; the PR that adds the
# file runs its own checks on local-ci and affected-tests alone), its checks: and tracker: read by the gatekeeper and
# the tracker scripts; the git pre-push guards activate on .gatekeeper.yml and loop-config check validates it with
# .agents/loop.yml; this repo dogfoods the layout with docs/agents/ gone; the Markdown config parsers are deleted.
# One Before merge line per run.
set -e
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_gatekeeper_yml.py
uv run pytest -q -p no:cacheprovider -n0 engineering/tests/test_git_pre_push.py gatekeeper/tests/test_gatekeeper_yml.py -k hook_and_check
uv run pytest -q -p no:cacheprovider -n0 tests/test_skill_references.py tests/test_skill_layers.py tests/test_own_loop_settings.py tests/test_mergify_config.py
test ! -e docs/agents
for f in .gatekeeper.yml .agents/loop.yml .agents/loop.md .agents/scripts/cloud-setup.sh docs/coding-standards.md; do test -f "$f"; done
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_no_markdown_config_parsers.py
