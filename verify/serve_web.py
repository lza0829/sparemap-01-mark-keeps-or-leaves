#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 frontend/dist 静态产物挂出来，并把 /api/* 反代到后端，
供 Playwright 按真实构建产物做四段截图（等价 nginx + api 的 compose 拓扑）。

用法：
  .venv/bin/python verify/serve_web.py --port 7700 --api http://127.0.0.1:12700 \
      --dist /workspace/frontend/dist
"""
from __future__ import annotations

import argparse
import http.client
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
              "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


class Handler(BaseHTTPRequestHandler):
    dist: Path = None  # type: ignore[assignment]
    api: str = ""

    def log_message(self, fmt, *args):
        sys.stderr.write("[web] %s - %s\n" % (self.address_string(), fmt % args))

    def _proxy(self):
        parts = urlsplit(self.api)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        fwd_headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        fwd_headers["Host"] = parts.netloc
        try:
            conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=30)
            conn.request(self.command, self.path, body=body, headers=fwd_headers)
            resp = conn.getresponse()
            data = resp.read()
        except Exception as e:  # 后端没起来时给出明确 502
            msg = f'{{"detail":"web 代理到后端失败: {e}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() in HOP_BY_HOP or k.lower() == "content-length":
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        conn.close()

    def _static(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self._proxy()
        rel = path.lstrip("/")
        target = (self.dist / rel).resolve()
        try:
            target.relative_to(self.dist.resolve())
        except ValueError:
            target = None
        if target is None or not target.is_file():
            # SPA 回退
            target = self.dist / "index.html"
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix in (".js", ".css", ".html"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._static()

    def do_POST(self):
        if urlsplit(self.path).path.startswith("/api/"):
            self._proxy()
        else:
            self.send_error(405)

    def do_PUT(self):
        self._proxy() if urlsplit(self.path).path.startswith("/api/") else self.send_error(405)

    def do_DELETE(self):
        self._proxy() if urlsplit(self.path).path.startswith("/api/") else self.send_error(405)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7700)
    ap.add_argument("--api", default="http://127.0.0.1:12700")
    ap.add_argument("--dist", default="/workspace/frontend/dist")
    args = ap.parse_args()
    Handler.dist = Path(args.dist)
    Handler.api = args.api.rstrip("/")
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[serve_web] dist={Handler.dist} web=http://127.0.0.1:{args.port} -> api={Handler.api}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
