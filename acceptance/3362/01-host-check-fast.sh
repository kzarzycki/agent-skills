#!/bin/sh
# #3362: with vendir pinned as github:carvel-dev/vendir, mise resolves it on the host and `mise run check-fast`
# passes, vendor-engineering-check's vendir sync included.
set -e
cd "$(git rev-parse --show-toplevel)"
grep -qx '"github:carvel-dev/vendir" = "[0-9.]*"' mise.toml
mise install
mise run check-fast
