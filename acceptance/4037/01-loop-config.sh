#!/bin/sh
# #4037: the Layer-0 loop_config.py resolver, one Before merge line per selection: layer precedence (layer first),
# strict validation with YAML 1.2 strings, roles and concrete harnesses (claude-cloud-run --model, #3039, #3757),
# the cloud VM's fail-closed verify and secret-free export, cloud.env as the one source and supervise's reload, and
# no literal model id in a skill's scripts with the env-reads invariant.
set -e
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config.py -k precedence
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config.py -k validation
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config.py -k roles_and_harness
uv run pytest -q -p no:cacheprovider -n0 loop/tests/test_cloud_verifier_config.py
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config.py -k cloud_and_reload
# two runs: a -k selection applies to every path, so one run with both would deselect test_env_reads.py's tests
uv run pytest -q -p no:cacheprovider -n0 tests/test_env_reads.py
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config.py -k no_literal_model
