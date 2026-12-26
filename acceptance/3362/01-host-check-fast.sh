#!/bin/sh
# #3362: with vendir pinned as github:carvel-dev/vendir, mise resolves it on the host and `mise run check-fast`
# passes, vendor-engineering-check's vendir sync included. #4030: the cloud setup (.agents/scripts/cloud-setup.sh)
# leaves vendir to `mise install` like every pin, then requires `mise which vendir` to resolve, and uses no ubi
# backend; tests/test_cloud_setup.py runs the setup where it can (not on macOS, #3393), so this checks it on the host.
set -e
cd "$(git rev-parse --show-toplevel)"
grep -qx '"github:carvel-dev/vendir" = "[0-9.]*"' mise.toml
! grep -q 'ubi:' mise.toml || exit 1
grep -Eq '^for tool in ([a-z-]+ )*vendir( [a-z-]+)*; do mise which ' .agents/scripts/cloud-setup.sh
! grep -q 'ubi' .agents/scripts/cloud-setup.sh || exit 1
mise install
mise run check-fast
