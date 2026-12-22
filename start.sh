#!/bin/sh
# Start the glyph editor and open it in the browser.
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q fonttools skia-pathops brotli; }
(sleep 1; xdg-open http://127.0.0.1:8790/ >/dev/null 2>&1) &
exec .venv/bin/python serve.py 8790
