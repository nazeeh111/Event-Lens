"""Exercise the actual HTTP handler even on hosts that block listen(2)."""

import io
import json
from types import SimpleNamespace

import pytest

from eventlens.bridge import Native, page
from eventlens.server import Handler, Server
from eventlens.service import Service


class Connection:
    def __init__(self, request):
        self.request = io.BytesIO(request)
        self.response = io.BytesIO()

    def makefile(self, *args, **kwargs):
        return self.request

    def sendall(self, data):
        self.response.write(data)


def test_bridge(tmp_path):
    service = Service(tmp_path)
    bridge = Native(service)
    result = json.loads(bridge.invoke("parse", json.dumps({"description": "flash after tone"})))
    assert result["steps"][0]["text"] == "tone"
    assert "window.eventLensBridge=true" in page()
    assert "http://127.0.0.1" not in page()
    assert json.loads(bridge.invoke("start", json.dumps({"confirmed": True}))).get("error")
    assert not json.loads(bridge.invoke("status", "{}"))["job"]["busy"]


def test_bound_desktop_picker_is_only_used_when_attached(tmp_path):
    app = Service(tmp_path)
    assert not app.control("status", {})["file_picker"]
    with pytest.raises(ValueError):
        app.control("choose", {"purpose": "index"})
    app.chooser = lambda purpose: [purpose + ".mp4"]
    assert app.control("status", {})["file_picker"]
    assert app.control("choose", {"purpose": "index"}) == ["index.mp4"]
    with pytest.raises(ValueError):
        app.control("choose", {"purpose": "unknown"})


def test_transient_downloads_are_removed_and_named_outputs_stay(tmp_path):
    service = Service(tmp_path / "store")
    keep = tmp_path / "saved.eventlens"
    service.control("transfer", {"path": str(keep)})
    download = service.control("transfer", {})
    scratch = service.video("download", download["download"])
    assert keep.read_bytes() == scratch.read_bytes()
    service.shutdown()
    assert not scratch.exists() and keep.exists()


def test_browser_rule_link_is_not_recording_consent(tmp_path, monkeypatch):
    app = Service(tmp_path)
    params = dict(rule="tone then flash within 5 seconds", mode="screen", audio=True, retain=7)
    plan = app.control("preview", params)
    code = app.control("handoff", params)
    with pytest.raises(ValueError):
        app.control("start", dict(confirmed=True, preview=plan["preview"]))
    page = app.control("receive", code)
    assert page["rule"]["within_ms"] == 5000 and page["retain"] == 7
    assert page["mode"] == "screen" and page["audio"] and "preview" not in page
    assert not app.control("device", {})
    with pytest.raises(ValueError):
        app.control("receive", code)
    token = app.control("handoff", params)
    with monkeypatch.context() as m:
        m.setattr("eventlens.service.time.monotonic", lambda: 10**15)
        with pytest.raises(ValueError, match="expired"):
            app.control("receive", token)
    plan = app.control("preview", page)
    status = app.control("start", dict(confirmed=True, preview=plan["preview"]))
    assert app.control("device", {})["source"] == status["source"]
    app.shutdown()
    assert not app.control("device", {})


def test_requests(tmp_path):
    server = SimpleNamespace(
        app=Service(tmp_path), address="127.0.0.1:8463", origin="http://127.0.0.1:8463", token="demo"
    )
    server.ticket = lambda path: Server.ticket(server, path)

    def ask(op="status", origin=None, auth=True, args=None, host=None):
        body = json.dumps(args or {}).encode()
        request = (
            f"POST /api/{op} HTTP/1.1\r\nHost: {host or server.address}\r\nOrigin: {origin or server.origin}\r\n"
            f"Authorization: Bearer {'demo' if auth else 'no'}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode() + body
        sock = Connection(request)
        Handler(sock, ("127.0.0.1", 15000), server)
        head, payload = sock.response.getvalue().split(b"\r\n\r\n")
        return int(head.split(b" ")[1]), json.loads(payload)

    assert ask()[0] == 200
    assert ask(origin="https://example.com")[0] == 403
    assert ask(auth=False)[0] == 403
    assert ask(host="untrusted.invalid")[0] == 403
    assert ask("start", args=dict(confirmed=True))[0] == 400
    status, data = ask("preview", args=dict(rule="tone then flash", mode="camera"))
    assert status == 200 and data["ready"]
    body = dict(confirmed=True, preview=data["preview"])
    assert ask("start", args=body)[0] == 200
    assert ask("stop")[0] == 200
    assert ask("start", args=body)[0] == 400
