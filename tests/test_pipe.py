import io
import json

from eventlens.pipe import run


def test_inherited_pipe_only(tmp_path):
    req = dict(
        op="parse", payload=json.dumps({"description": "tone then flash within 5 seconds"}), id=10
    )
    written = io.StringIO()
    run(tmp_path, io.StringIO(json.dumps(req) + "\n"), written)
    first, result = map(json.loads, written.getvalue().splitlines())
    assert "window.eventLensBridge=true" in first["page"]
    assert result["id"] == 10
    assert json.loads(result["reply"])["within_ms"] == 5000
