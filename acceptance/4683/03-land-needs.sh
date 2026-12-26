#!/bin/sh
# #4683 Before merge line 3: `land.needs` refuses on a host whose loop.local.yml lacks a needed capability and passes
# when it has it, in and out of a cloud session (a fake HOME holding loop.local.yml, the cloud marker set).
root=$(git rev-parse --show-toplevel) || exit 1
cd "$root" || exit 1
exec uv run pytest -q -p no:cacheprovider gatekeeper/ -k "needs or capabilit"
