import json
import urllib.request as request
from urllib.error import HTTPError

import pytest
from PIL import Image

from eventlens.alignment import align
from eventlens.analyze import descriptor
from eventlens.bridge import Native
from eventlens.rules import Fact
from eventlens.server import Server


def call(server, op, params=None, auth=True, origin=None):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + server.token
    if origin:
        headers["Origin"] = origin
    req = request.Request(
        server.origin + "/api/" + op, data=json.dumps(params or {}).encode(), headers=headers
    )
    with request.urlopen(req) as response:
        return json.load(response)


def test_local_guard_and_preview(tmp_path):
    with Server(tmp_path).launch() as server:
        try:
            with pytest.raises(HTTPError) as e:
                call(server, "status", auth=False)
            assert e.value.code == 403
            with pytest.raises(HTTPError):
                call(server, "status", origin="https://example.org")
            assert not call(server, "status")["job"]["busy"]
            rule = call(server, "parse", dict(description="tone then flash within 5 seconds"))
            assert rule["within_ms"] == 5000
            with pytest.raises(HTTPError):
                call(server, "start", dict(confirmed=True))
            missing = call(server, "preview", dict(rule=rule, mode="screen", audio=False))
            assert not missing["ready"]
            check = call(server, "preview", dict(rule=rule, mode="camera", audio=True))
            assert check["ready"]
            obj = dict(confirmed=True, preview=check["preview"])
            assert not call(server, "start", obj)["done"]
            assert call(server, "stop")["live"]["done"]
            with pytest.raises(HTTPError):
                call(server, "start", obj)
            bridge = Native(server.app)
            assert bridge._server is None
            try:
                url = json.loads(bridge.invoke("local_link", "{}"))["url"]
                assert url == bridge._server.url and url.startswith("http://127.0.0.1:")
                code = call(bridge._server, "handoff", dict(rule="tone then flash", mode="camera"))
                assert call(server, "receive", code)["mode"] == "camera"
                assert not server.app.monitor
            finally:
                bridge._close_link()
            assert not call(server, "status")["job"]["busy"]
        finally:
            server.shutdown()


def test_run_alignment():
    def sequence(values):
        return [
            Fact(
                "frame",
                "keyframe",
                i * 500,
                i * 500,
                i * 500,
                vector=descriptor(Image.new("RGB", (32, 18), c)),
            )
            for i, c in enumerate(values)
        ]

    ref = sequence(["red"] * 6 + ["blue"] * 6 + ["white"] * 8)
    other = sequence(["red"] * 10 + ["blue"] * 4 + ["white"] * 5)
    assert align(ref, other)["divergence"] is None
    change = sequence(["red"] * 10 + ["yellow"] * 4 + ["white"] * 5)
    reason = align(ref, change)
    assert reason["divergence"]["first"]["a"] == 3000
    assert reason["divergence"]["first"]["b"] == 5000
