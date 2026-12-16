"""Local native transport for hosts that disallow opening a socket."""

from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path

from . import media
from .service import Service


def page():
    ui = Path(__file__).with_name("ui")

    def read(name):
        return (ui / name).read_text(encoding="utf8")

    html = read("index.html")
    html = html.replace(
        "<head>",
        """<head>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' blob:; worker-src blob:; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; base-uri 'none'; form-action 'none'">""",
    )
    logo = "data:image/svg+xml;base64," + base64.b64encode((ui / "mark.svg").read_bytes()).decode()
    html = html.replace('href="mark.svg"', f'href="{logo}"').replace('src="mark.svg"', f'src="{logo}"')
    html = html.replace(
        '<link rel="stylesheet" href="style.css">', "<style>" + read("style.css") + "</style>"
    )
    proc = json.dumps(read("audio.js"))
    capture = (
        read("capture.js")
        .replace("export async function", "async function")
        .replace("'/audio.js'", "URL.createObjectURL(new Blob([" + proc + "],{type:'text/javascript'}))")
    )
    script = read("app.js").replace("import {capture} from './capture.js'", capture)
    script = "window.eventLensBridge=true;\n" + script
    html = html.replace('<script type="module" src="app.js"></script>', "")
    return html.replace("</body>", '<script type="module">' + script + "</script></body>")


class Native:
    def __init__(self, service: Service):
        self._service = service
        self._server = None

    def _close_link(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def invoke(self, op, payload):
        try:
            params = json.loads(payload)
            if op == "local_link":
                # The Mac app normally has no listening socket. Enable a
                # private loopback link only on an explicit desktop request.
                from .server import Server

                with self._service.lock:
                    if self._server is None:
                        self._server = Server(self._service.root, shared=self._service).launch()
                    answer = dict(url=self._server.url)
            elif op == "ticket":
                kind = params["kind"]
                key = params["key"]
                path = self._service.video("media" if kind == "still" else kind, key)
                if kind == "still":
                    value = media.thumbnail(path, int(params["ms"]))
                    mime = "image/jpeg"
                else:
                    if path.stat().st_size > 12 * 1024 * 1024:
                        raise ValueError("Use a bounded playback preview for this file")
                    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
                    value = path.read_bytes()
                answer = dict(url="data:" + mime + ";base64," + base64.b64encode(value).decode())
            else:
                answer = self._service.control(op, params)
            return json.dumps(answer, allow_nan=False)
        except Exception as e:
            return json.dumps(dict(error=str(e)))
