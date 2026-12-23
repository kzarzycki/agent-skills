#!/bin/sh
# #4202: the queue-environment selector rerun passes with room under its 60 s `timeouts.test` limit, and the
# pinned-project package test passes under the 30 s `timeouts.test_budget`, each run alone here.
set -e
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
mise exec -- uv run pytest -q -p no:cacheprovider -n0 --junitxml="$out/junit.xml" \
  "tests/test_env_reads.py::test_the_selector_tests_pass_in_the_queues_environment" \
  "tests/test_packages.py::test_a_project_pinned_to_engineering_keeps_the_old_script_paths"
python3 - "$out/junit.xml" <<'EOF'
import sys
import xml.etree.ElementTree as ET

cases = {case.get("name"): float(case.get("time")) for case in ET.parse(sys.argv[1]).iter("testcase")}
limits = {
    "test_the_selector_tests_pass_in_the_queues_environment": 30.0,  # half its 60 s limit: room for a loaded runner
    "test_a_project_pinned_to_engineering_keeps_the_old_script_paths": 30.0,  # timeouts.test_budget
}
for name, limit in limits.items():
    print(f"{name}: {cases[name]:.1f} s (under {limit:.0f} s)")
    assert cases[name] < limit, f"{name} took {cases[name]:.1f} s, over {limit:.0f} s"
EOF
