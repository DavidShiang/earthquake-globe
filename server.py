#!/usr/bin/env python3
"""Serve the earthquake 3D globe web app locally (stdlib only).

Usage:
    python server.py                 # serve on the first free port >= 8765 and open the browser
    python server.py --port 9000
    python server.py --no-open       # do not launch a browser
"""
from __future__ import annotations

import argparse
import gzip
import http.server
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB_DIR = (ROOT / "web").resolve()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def log_message(self, fmt, *args):  # keep stdout clean, log one line per request
        sys.stderr.write("[server] %s %s\n" % (self.address_string(), fmt % args))

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        rel = urllib.parse.unquote(parsed.path)
        if rel == "/":
            rel = "/index.html"
        try:
            target = (WEB_DIR / rel.lstrip("/")).resolve()
            target.relative_to(WEB_DIR)
        except ValueError:
            self.send_error(403, "Forbidden")
            return

        gz = target.with_name(target.name + ".gz")
        accepts_gzip = "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

        # Pre-compressed payloads (e.g. data/earthquakes.json.gz) are served directly.
        if not target.exists() and gz.exists():
            body = gz.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if accepts_gzip:
                self.send_header("Content-Encoding", "gzip")
            else:
                body = gzip.decompress(body)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        super().do_GET()


def main() -> int:
    ap = argparse.ArgumentParser(description="Serve the earthquake 3D globe locally.")
    ap.add_argument("--port", type=int, default=8765, help="first port to try (default 8765)")
    ap.add_argument("--no-open", action="store_true", help="do not open the default browser")
    args = ap.parse_args()

    payload = WEB_DIR / "data" / "earthquakes.json.gz"
    if not payload.exists():
        print("缺少 web/data/earthquakes.json.gz。请先运行：")
        print("  python scripts/fetch_usgs.py")
        print("  python scripts/build_dataset.py")
        return 1

    httpd = None
    port = args.port
    for _ in range(30):
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            port += 1
    if httpd is None:
        print("找不到可用端口，请用 --port 指定。", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{port}/"
    print(f"全球历史地震 3D 地球已启动：{url}")
    print("按 Ctrl+C 停止服务。")
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
