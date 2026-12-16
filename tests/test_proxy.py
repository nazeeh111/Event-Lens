import pytest

from eventlens.fixture import trial
from eventlens.media import probe, thumbnail, web_preview


@pytest.mark.parametrize("container", ["mp4", "webm"])
def test_bounded_playback(tmp_path, container):
    source = tmp_path / "source.mp4"
    trial(source)
    proxy = tmp_path / ("view." + container)
    proxy.write_bytes(web_preview(source, 800, 3600, container))
    content = probe(proxy)
    assert 3500 <= content["duration"] <= 3750
    assert content["audio"]
    assert thumbnail(proxy, 1000)[:2] == b"\xff\xd8"
