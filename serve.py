#!/usr/bin/env python3
"""Local server for the glyph editor: http://127.0.0.1:8790

GET  /                 editor.html
GET  /api/font         font.json
PUT  /api/font         save font.json (previous copy kept as font.json.bak)
POST /api/build        compile build/*.otf, *.ttf, *.woff2
GET  /build/<file>     compiled fonts
"""
import importlib
import json
import os
import sys
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT = HERE / "font.json"
BUILD = HERE / "build"
sys.path.insert(0, str(HERE))
import build as builder  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(HERE), **kw)

    def log_message(self, fmt, *args):
        if args and "/api/" in str(args[0]):
            return
        super().log_message(fmt, *args)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if self.path.startswith("/build/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/":
            self.path = "/editor.html"
        elif path == "/api/font":
            if FONT.exists():
                return self.send_json(json.loads(FONT.read_text()))
            return self.send_json(None)
        elif not (path == "/editor.html" or path.startswith("/build/")):
            return self.send_error(404)
        return super().do_GET()

    def do_PUT(self):
        if self.path != "/api/font":
            return self.send_error(404)
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            data = json.loads(raw)
            assert isinstance(data, dict) and "glyphs" in data and "params" in data
        except Exception as e:
            return self.send_json({"ok": False, "error": f"bad data: {e}"}, 400)
        if FONT.exists():
            os.replace(FONT, FONT.with_suffix(".json.bak"))
        tmp = FONT.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        os.replace(tmp, FONT)
        self.send_json({"ok": True})

    def do_POST(self):
        if self.path != "/api/build":
            return self.send_error(404)
        try:
            importlib.reload(builder)
            res = builder.build(FONT, BUILD)
            self.send_json({"ok": True, **res})
        except Exception as e:
            traceback.print_exc()
            self.send_json({"ok": False, "error": str(e)}, 500)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    print(f"Glyph editor: http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
