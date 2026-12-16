"""Authenticated per-launch local API. No remote binding or cross-origin access."""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .media import thumbnail
from .service import Service

ASSETS = {"index.html", "app.js", "capture.js", "style.css", "audio.js", "mark.svg"}
ROOT = Path(__file__).with_name("ui")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "EventLens"
    sys_version = ""

    def log_message(self, *args):
        # Avoid persisting file names, search terms and media capabilities.
        pass

    def security(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; worker-src 'self' blob:; form-action 'none'",
        )

    def send(self, body, status=200, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.security()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def authorized(self):
        return hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), ("Bearer " + self.server.token).encode()
        )

    def local(self):
        return (
            self.headers.get("Host") == self.server.address
            and self.headers.get("Origin", self.server.origin) == self.server.origin
            and self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin")
        )

    def do_POST(self):
        try:
            if not self.local() or not self.authorized():
                self.close_connection = True
                return self.send({"error": "Unauthorized"}, 403)
            if (
                not self.path.startswith("/api/")
                or self.headers.get_content_type() != "application/json"
            ):
                self.close_connection = True
                return self.send({"error": "POST JSON to an API operation"}, 400)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 12 * 1024 * 1024 or self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return self.send({"error": "Unsupported request length"}, 413)
            obj = json.loads(self.rfile.read(n))
            if not isinstance(obj, dict):
                raise ValueError("JSON object required")
            op = self.path[5:]
            if op == "ticket":
                kind, key = obj["kind"], obj["key"]
                if kind not in ("media", "clip", "download", "still"):
                    raise ValueError("Unsupported asset")
                self.server.app.video("media" if kind == "still" else kind, key)
                t = max(0, int(obj.get("ms", 0)))
                path = f"/{kind}/{key}/{t}"
                result = {"url": path + "?key=" + self.server.ticket(path)}
            else:
                result = self.server.app.control(op, obj)
            self.send(result)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.send({"error": str(exc) or type(exc).__name__}, 400)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.local():
                return self.send({"error": "Local requests only"}, 403)
            url = urlsplit(self.path)
            asset = url.path[1:] or "index.html"
            if asset in ASSETS:
                mime = {
                    ".js": "text/javascript",
                    ".css": "text/css",
                    ".html": "text/html",
                    ".svg": "image/svg+xml",
                }
                return self.send(
                    (ROOT / asset).read_bytes(), mime=mime[Path(asset).suffix] + "; charset=utf-8"
                )
            match = re.fullmatch(r"(media|clip|download|still)/([0-9a-f]{24,64})/(\d+)", asset)
            if not match:
                return self.send({"error": "Not found"}, 404)
            query = parse_qs(url.query)
            if not self.authorized() and not hmac.compare_digest(
                query.get("key", [""])[0].encode(), self.server.ticket(url.path).encode()
            ):
                return self.send({"error": "Unauthorized"}, 403)
            kind, key, ms = match.groups()
            app = self.server.app
            if kind == "still":
                return self.send(thumbnail(app.video("media", key), int(ms)), mime="image/jpeg")
            path = app.video(kind, key)
            with path.open("rb") as f:
                size = path.stat().st_size
                start, end = 0, size - 1
                r = self.headers.get("Range")
                if r:
                    m = re.fullmatch(r"bytes=(\d*)-(\d*)", r)
                    if not m or not any(m.groups()):
                        return self.send({"error": "Invalid byte range"}, 416)
                    start = int(m[1]) if m[1] else max(0, size - int(m[2]))
                    end = min(end, int(m[2])) if m[2] and m[1] else end
                    if start > end or start >= size:
                        return self.send({"error": "Range exceeds file"}, 416)
                self.send_response(206 if r else 200)
                self.send_header(
                    "Content-Type", mimetypes.guess_type(str(path))[0] or "application/octet-stream"
                )
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                if r:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                if kind == "download":
                    self.send_header(
                        "Content-Disposition", f'attachment; filename="Event Lens{path.suffix}"'
                    )
                self.security()
                self.end_headers()
                if self.command == "HEAD":
                    return
                f.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = f.read(min(1024 * 256, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, OSError) as exc:
            self.send({"error": str(exc)}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, folder, port=0, *, shared=None):
        self._owns_service = shared is None
        self.app = Service(folder) if self._owns_service else shared
        self.token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.address = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.address
        self.url = self.origin + "/#" + self.token

    def ticket(self, path):
        return hmac.new(self.token.encode(), path.encode(), hashlib.sha256).hexdigest()

    def service_actions(self):
        if self.app.monitor and time.monotonic() - self.app.last_contact > 30:
            self.app.control("stop", {})

    def launch(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def server_close(self):
        if self._owns_service:
            self.app.shutdown()
        super().server_close()
