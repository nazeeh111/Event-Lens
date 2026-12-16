from eventlens.fixture import trial
from eventlens.media import probe, thumbnail, web_preview


def test_webm_fallback(tmp_path):
    source = tmp_path / "source.mp4"
    trial(source)
    proxy = tmp_path / "view.webm"
    proxy.write_bytes(web_preview(source, 800, 3600))
    content = probe(proxy)
    assert 3500 <= content["duration"] <= 3750
    assert content["audio"]
    assert thumbnail(proxy, 1000)[:2] == b"\xff\xd8"
