#!/bin/sh
# #4239: loop_config.py takes `host.heavy_wrapper` as `none` or a command prefix a shell can split, only in the machine
# layer (~/.agents/loop.local.yml), refuses it in the setup, repo and checkout files and for a value off its form, and
# `loop_config.py check` refuses an unsplittable one in the machine file under HOME.
set -e
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_loop_config_heavy_wrapper.py
