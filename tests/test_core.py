import pytest

from eventlens.analyze import Analyzer
from eventlens.fixture import trial
from eventlens.media import export, packets, probe, thumbnail
from eventlens.rules import Fact, Matcher, Rule, Timeline


def test_order_exclusion_and_causality():
    r = Rule.parse("flash after tone within 2 seconds without speech:stop")
    m = Matcher(r)
    tone = Fact("sound", "tone", 50, 100, 100)
    flash = Fact("visual", "flash", 1050, 1050, 1050)
    assert m.feed([tone], 100) == []
    with pytest.raises(ValueError):
        m.feed([flash], 100)
    assert m.feed([flash], 1050)[0].decision == 1050
    assert m.feed([flash], 1050) == []
    m = Matcher(r)
    assert not m.feed([tone], 100)
    assert not m.feed([Fact("speech", "please stop", 300, 700, 800)], 800)
    assert not m.feed([flash], 1050)
    m = Timeline(Matcher(r))
    assert not m.advance([tone, flash], 1050, 49)
    assert not m.advance([Fact("speech", "stop", 600, 800, 1400)], 1400, 1399)


def test_media(tmp_path):
    path = tmp_path / "file with spaces.mp4"
    plan = trial(path)
    info = probe(path)
    assert info["duration"] >= 24000
    assert info["audio"]
    a = Analyzer()
    facts = [f for p in packets(path) for f in a.process(p)]
    assert not [f for f in facts if f.lane == "gap"]
    for label in ("tone", "flash"):
        assert [f.start for f in facts if f.text == label] == pytest.approx(plan[label], abs=50)
    assert thumbnail(path, 1700).startswith(b"\xff\xd8")
    clip = export(path, 1200, 3600, tmp_path / "out.mp4")
    assert probe(clip)["duration"] == pytest.approx(2400, abs=80)
    start = next(iter(packets(path, 5000))).start
    assert 4950 <= start <= 5100
