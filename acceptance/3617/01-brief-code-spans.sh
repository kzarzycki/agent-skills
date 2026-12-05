#!/bin/sh
# #3617 Before merge lines 1 to 3: CommonMark multi-backtick inline code spans pass omnigent_agent.start()
# while real empty `` spans (including next to valid spans or after unclosed openers) still fail with the
# exact line number, and existing empty-span tests stay green.
set -e
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_agent.py -k "empty_backtick_span or double_backtick or commonmark or empty_spans"
