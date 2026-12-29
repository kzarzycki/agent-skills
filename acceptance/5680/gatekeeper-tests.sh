#!/bin/sh
# #5680: the gatekeeper's tests, which hold the redaction of the session name in approval comments, public
# repository and unset variable alike.
set -eu
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest gatekeeper/tests/ -q
