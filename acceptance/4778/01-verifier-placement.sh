#!/bin/sh
# #4778 Before merge lines 1-4: land.needs places only a landing session (a verifier and a worker start through main in
# a repo whose needs no host offers, a lead is still refused), a never-briefed verifier session is no pass on its head
# and a briefed one refuses naming its harness, and a host that had to wait takes a start only on room twice in a row,
# a retry after a missed brief waiting first.
set -e
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_verifier_placement_4778.py
