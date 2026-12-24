#!/bin/sh
# Every test but the browser's, on Linux. Used by .githooks/pre-push.
PATH="$HOME/.local/bin:$PATH"
uv sync -q --locked && exec uv run -q --no-sync pytest -q -n 4 --ignore tests/test_widget_browser.py -rs
