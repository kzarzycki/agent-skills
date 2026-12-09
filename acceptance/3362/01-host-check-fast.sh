#!/bin/sh
# #3362: with vendir pinned as github:carvel-dev/vendir, mise resolves it on the host and `mise run check-fast`
# passes, vendor-engineering-check's vendir sync included. #3397: the cloud setup script reads the same pin key and
# installs vendir where the github backend looks for it, which tests/test_cloud_setup.py checks where it can run
# (not on macOS, #3393), so this does on the host.
set -e
cd "$(git rev-parse --show-toplevel)"
grep -qx '"github:carvel-dev/vendir" = "[0-9.]*"' mise.toml
! grep -q 'ubi:' mise.toml || exit 1
grep -q 'pin github:carvel-dev/vendir' .agents/scripts/cloud-setup.sh
grep -q '/github-carvel-dev-vendir/\$v/vendir' .agents/scripts/cloud-setup.sh
! grep -q 'ubi' .agents/scripts/cloud-setup.sh || exit 1
mise install
mise run check-fast
