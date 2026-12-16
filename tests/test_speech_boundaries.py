"""Identical recognition-window boundaries for indexed and causal speech searches."""

import pytest

from eventlens import media
from eventlens.live import Monitor, preview
from eventlens.project import Project
from eventlens.rules import Fact, Matcher, Rule, Timeline, canonical


def phrase(text, start=0, end=4000):
    return Fact("speech", text, start, end, end)


def test_two_recognized_windows_are_one_observation_never_a_word_duplicate():
    rule = Rule.parse('"red door"')
    timeline = Timeline(Matcher(rule))
    assert not timeline.advance([phrase("There is a red.")], 4000, 3999)
    assert timeline.watermark == -1
    assert not timeline.advance([], 5999, 3999)
    joined = timeline.advance([phrase("DOOR now.", 4000, 8000)], 8000, 7999)
    assert len(joined) == 1
    hit = joined[0].public()
    cue = hit["evidence"][0]
    assert [hit["start"], cue["boundary"], hit["end"], hit["decision"]] == [0, 4000, 8000, 8000]
    assert cue["text"] == "red door" and cue["ready"] == 8000
    assert Rule.parse('"red"').steps[0].match(joined[0].evidence[0]) is None
    assert not timeline.advance([], 8500, 7999)
    assert preview(rule, SpeechModel())["buffer_ms"] >= 8000 + rule.pre_ms


@pytest.mark.parametrize("tail", ["open door", "doors", "door"])
def test_veto_withheld_until_continuation_settles(tail):
    rule = Rule.parse('flash without "red door"')
    timeline = Timeline(Matcher(rule))
    assert not timeline.advance([Fact("visual", "flash", 1000, 1000, 1000)], 1000, -1)
    assert not timeline.advance([phrase("red")], 4000, 3999)
    hits = timeline.advance([phrase(tail, 4000, 8000)], 8000, 7999)
    assert len(hits) == int(tail != "door")
    assert all(hit.decision == 8000 for hit in hits)


def test_no_join_over_a_gap_or_silent_window_or_a_partial_word():
    for gap in (True, False):
        timeline = Timeline(Matcher(Rule.parse('"red door"')))
        timeline.advance([phrase("red")], 4000, 3999)
        fs = [Fact("gap", "audio", 4000, 8000, 8000)] if gap else []
        assert not timeline.advance(fs, 8000, 7999)
        assert timeline.watermark == 7999
        assert not timeline.advance([phrase("door", 8000, 12000)], 12000, 11999)
    timeline = Timeline(Matcher(Rule.parse('"red door"')))
    timeline.advance([phrase("hundred")], 4000, 3999)
    assert timeline.watermark == 3999
    assert not timeline.advance([phrase("door", 4000, 8000)], 8000, 7999)


class SpeechModel:
    profile = "signal+speech"

    def reset(self):
        self.settled = -1

    def watermark(self):
        return self.settled

    def audio(self, samples, t, now):
        if now in (4000, 8000):
            self.settled = now - 1
            yield phrase("RED" if now == 4000 else "door ahead", now - 4000, now)

    def finish(self, now):
        return []

    def video(self, image, t, ready):
        return []


def test_pause_restart_and_live_share_recognized_phrase_and_veto(tmp_path, monkeypatch):
    file = tmp_path / "recognized.mp4"
    file.write_bytes(b"controlled transcript test")
    db = Project(tmp_path / "desk")
    monkeypatch.setattr(media, "probe", lambda p: dict(duration=8000, audio=True, fps=10))

    def packets(*args):
        for end in range(50, 8001, 50):
            if end % 100 == 50:
                yield media.Packet(
                    "video", end, end, bytes([255 if end == 1050 else 0]) * (320 * 180 * 3)
                )
            yield media.Packet("audio", end - 50, end, bytes(1600))

    monkeypatch.setattr(media, "packets", packets)
    stop = []
    sid = db.index(
        file,
        models=SpeechModel(),
        chunk_ms=4000,
        progress=stop.append,
        cancel=lambda: bool(stop),
    )
    rule = Rule.parse('"red door"')
    veto = Rule.parse('flash without "red door"')
    pending = db.search(veto)
    assert pending["count"] == 0 and not pending["complete"]
    assert pending["analyzed_ms"] == 0
    assert db.index(file, models=SpeechModel(), chunk_ms=4000) == sid
    saved = db.search(rule)
    assert saved["count"] == 1 and db.search(veto)["count"] == 0
    assert db.search(Rule.parse('"red"'))["count"] == 1
    assert canonical(saved["matches"][0]["evidence"][0]["text"]) == "red door"
    for r, expected in ((rule, 1), (veto, 0)):
        m = Monitor(r, source=sid, models=SpeechModel())
        for packet in packets():
            decisions = m.push(packet)
            if packet.ready < 8000:
                assert not decisions
        final = m.close()
        assert final["alerts"] == expected
        if expected:
            assert final["events"][0]["id"] == saved["matches"][0]["id"]
            assert final["events"][0]["decision"] == 8000
