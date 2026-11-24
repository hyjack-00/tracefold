#!/usr/bin/env python3
"""Small local Agent Trace service.

The service keeps trace bundles under .trace and exposes the generated viewer
as well as a read-only inventory API.  It intentionally uses only the Python
standard library so it can be started on a clean machine.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
STORE = ROOT / ".trace"


def inventory() -> list[dict]:
    items = []
    if not STORE.exists():
        return items
    for path in sorted(STORE.iterdir()):
        if not path.is_dir() or not path.name.startswith("TRACE_"):
            continue
        manifest = path / "manifest.json"
        data = {}
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except Exception as exc:
                data = {"error": f"manifest.json: {exc}"}
        items.append({"id": path.name, "path": str(path.relative_to(ROOT)), **data})
    return items


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/traces":
            payload = json.dumps({"traces": inventory()}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path == "/" or parsed.path == "/index.html":
            self.path = "/examples/report.html"
        super().do_GET()


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Agent Trace viewer on port 2333.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=2333)
    args = parser.parse_args()
    STORE.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Agent Trace service: http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
