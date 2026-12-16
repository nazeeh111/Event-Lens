"""Recovery, incomplete input and races in prefix-only decisions."""

import random
from dataclasses import replace

import pytest

from eventlens import live, media
from eventlens.project import Project
from eventlens.rules import Fact, JoinedSpeech, Matcher, Rule, Timeline


class Recognizer:
    profile = "signal+speech"

    def __init__(self, words):
        self.words = words
        self.reset()

    def reset(self):
        self.through = -1
        self.first = None

    def watermark(self):
        return self.through

    def video(self, *args):
        return ()

    def audio(self, samples, start, end):
        if self.first is None:
            self.first = start
        if end // 4000 > self.first // 4000:
            yield from self.finish(end)

    def finish(self, end):
        if self.first is not None:
            start = self.first
            self.first, self.through = None, end - 1
            if text := self.words.get(start):
                yield Fact("speech", text, start, end, end)


def recording(
    tmp_path,
    monkeypatch,
    *,
    duration=8000,
    flashes=(1050,),
    audio_end=None,
    skip=None,
    offset=0,
    final_video=False,
):
    path = tmp_path / "speech.mp4"
    path.write_bytes(b"controlled audio and image packets")
    db = Project(tmp_path / "project")
    info = dict(duration=duration, fps=10, audio=True)
    monkeypatch.setattr(media, "probe", lambda p: info)
    dim = bytes(320 * 180 * 3)
    white = b"\xff" * len(dim)
    stop = audio_end or duration
    audio = [
        media.Packet("audio", t, t + 50, bytes(1600))
        for t in range(offset, stop, 50)
        if not skip or not skip[0] <= t < skip[1]
    ]
    stamps = list(range(50, duration, 100))
    if final_video:
        stamps.append(duration)
    video = [media.Packet("video", t, t, white if t in flashes else dim) for t in stamps]
    packets = sorted(audio + video, key=lambda p: p.ready)
    state = []

    def stream(*args, **kw):
        for p in packets:
            state.append(p.ready)
            yield p

    monkeypatch.setattr(media, "packets", stream)
    monkeypatch.setattr(live, "packets", stream)
    monkeypatch.setattr(live, "probe", lambda p: info)
    return db, path, state


def test_short_audio_tail_does_not_erase_a_spoken_veto(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, audio_end=7000, final_video=True)
    model = Recognizer({0: "red", 4000: "door"})
    sid = db.index(path, models=model)
    for name, expected in [('"red door"', 1), ('flash without "red door"', 0)]:
        rule = Rule.parse(name)
        saved = db.search(rule)
        stream = live.replay(path, rule, source=sid, models=model)
        assert saved["count"] == stream["alerts"] == expected
        assert saved["sources"][0]["gap_ms"] == stream["dropped_ms"] == 1000
        if expected:
            assert saved["matches"][0]["end"] == stream["events"][0]["end"] == 7000


def test_discarded_recognition_cannot_clear_an_exclusion(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, skip=(2000, 3000))
    model = Recognizer({0: "stop"})
    db.index(path, models=model)
    veto = Rule.parse('flash without "stop"')
    saved = db.search(veto)
    stream = live.replay(path, veto, models=model)
    assert saved["count"] == stream["alerts"] == 0
    assert saved["sources"][0]["gaps"] == [[0, 3000]]
    assert stream["dropped_ms"] == 3000
    assert db.search(Rule.parse("flash"))["count"] == 1


def test_cancellation_is_not_eof(tmp_path, monkeypatch):
    rule = Rule.parse('flash without "red door"')
    model = Recognizer({0: "red", 4000: "door"})
    _, path, state = recording(tmp_path, monkeypatch)
    cut = live.replay(path, rule, models=model, stop=lambda: state[-1] > 4000)
    assert cut["alerts"] == 0 and cut["dropped_ms"] == 4000
    assert live.replay(path, rule, models=model)["alerts"] == 0
    _, path, _ = recording(tmp_path, monkeypatch, duration=4000)
    assert live.replay(path, rule, models=model)["alerts"] == 1


def test_normal_last_frame_can_settle_a_natural_end(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, flashes=())
    rule = Rule.parse('"red door" without flash')
    model = Recognizer({0: "red", 4000: "door"})
    sid = db.index(path, models=model)
    assert (
        db.search(rule)["matches"][0]["id"]
        == live.replay(path, rule, models=model, source=sid)["events"][0]["id"]
    )


@pytest.mark.parametrize(
    ("continuation", "name"), [("door", '"red door"'), ("stairs", 'flash without "red door"')]
)
def test_pause_relink_resume_do_not_lose_a_settled_hit(tmp_path, monkeypatch, continuation, name):
    db, path, _ = recording(tmp_path, monkeypatch, duration=12000)
    model = Recognizer({0: "red", 4000: continuation})
    stop = []
    sid = db.index(path, models=model, chunk_ms=8000, progress=stop.append, cancel=lambda: bool(stop))
    rule = Rule.parse(name)
    before = db.search(rule)
    assert before["count"] == 1 and not before["complete"]
    assert before["matches"][0]["decision"] == 8000
    if continuation == "door":
        assert before["analyzed_ms"] == 8000
    copy = Project(tmp_path / "second")
    bundle = tmp_path / "transfer.eventlens"
    db.transfer(bundle)
    copy.restore(bundle)
    copy.relink(sid, path)
    assert copy.search(rule) == before
    copy.index(path, models=model)
    resumed = copy.search(rule)
    assert resumed["complete"] and resumed["count"] == 1
    hit = before["matches"][0]
    if continuation == "door":
        assert hit["play_to"] == 8000
        assert resumed["matches"] == [dict(hit, play_to=10000)]
    else:
        assert resumed["matches"] == [hit]
        assert hit["play_to"] > hit["end"]


def test_untyped_words_at_the_same_start_keep_the_most_precise_onset():
    timeline = Timeline(Matcher(Rule.parse("red door then flash within 2 seconds")))
    assert not timeline.advance([Fact("text", "red door", 0, 0, 0, 0.9)], 0, -1)
    assert not timeline.advance([Fact("visual", "flash", 1050, 1050, 1050)], 1050, -1)
    assert not timeline.advance([Fact("speech", "red", 0, 4000, 4000)], 4000, 3999)
    hits = timeline.advance([Fact("speech", "door", 4000, 8000, 8000)], 8000, 7999)
    assert len(hits) == 1 and hits[0].evidence[0].lane == "text"


def test_vetoed_event_never_starts_cooldown():
    m = Matcher(replace(Rule.parse('"red door" without flash'), cooldown_ms=1000))
    assert not m.feed([JoinedSpeech("speech", "red door", 0, 8000, 8000, boundary=4000)], 8000)
    assert not m.feed([Fact("visual", "flash", 6000, 6000, 6000)], 8000)
    assert not m.feed([Fact("speech", "red door", 8000, 12000, 12000)], 12000)
    hits = m.settle(11999, 12000)
    assert len(hits) == 1 and hits[0].start == 8000


def test_end_of_exclusion_is_exclusive():
    m = Matcher(Rule.parse('flash without "red door"'))
    m.feed([JoinedSpeech("speech", "red door", 0, 8000, 8000, boundary=4000)], 8000)
    assert not m.feed([Fact("visual", "flash", 7999, 7999, 7999)], 8000)
    assert len(m.feed([Fact("visual", "flash", 8000, 8000, 8000)], 8000)) == 1


def test_buffer_contains_first_word_until_last_veto_settles(tmp_path, monkeypatch):
    _, path, _ = recording(tmp_path, monkeypatch, duration=12000)
    snapshots = []

    def check(prefix, start, end, dest, **kwargs):
        snapshots.append((start, min(p.start for p in prefix if p.kind == "audio"), end))
        dest.write_bytes(b"snapshot check")

    monkeypatch.setattr(live, "render_ring", check)
    rule = replace(Rule.parse('"red door" without "go now"'), within_ms=500, pre_ms=0, post_ms=0)
    result = live.replay(
        path,
        rule,
        models=Recognizer({0: "red", 4000: "door go", 8000: "away"}),
        evidence=tmp_path / "clips",
    )
    assert result["alerts"] == 1 and result["events"][0]["decision"] == 12000
    assert snapshots == [(0, 0, 12000)]


def test_silent_window_uses_actual_release_time(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, duration=8003, offset=3)
    rule = Rule.parse('flash without "red door"')
    model = Recognizer({3: "red"})
    sid = db.index(path, models=model)
    saved = db.search(rule)
    stream = live.replay(path, rule, source=sid, models=model)
    assert saved["matches"][0]["decision"] == stream["events"][0]["decision"] == 8003


def test_reader_sees_one_snapshot_during_model_replacement(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch)
    sid = db.index(path, models=Recognizer({0: "red", 4000: "door"}))
    rule = Rule.parse('flash without "red door"')
    prior = db.search(rule)
    assert prior["complete"] and prior["count"] == 0
    original = db._facts
    swapped = []

    def read(*args, **kw):
        if not swapped:
            swapped.append(True)
            with db.connect() as conn:
                conn.execute("DELETE FROM facts WHERE source=? AND lane IN ('window','speech')", (sid,))
                conn.execute("UPDATE sources SET profile='signal' WHERE id=?", (sid,))
        yield from original(*args, **kw)

    monkeypatch.setattr(db, "_facts", read)
    assert db.search(rule) == prior and swapped
    new = db.search(rule)
    assert not new["complete"] and new["count"] == 0 and new["sources"][0]["missing"] == ["speech"]


def test_ordered_rules_at_varied_window_and_commit_boundaries(tmp_path, monkeypatch):
    """Thirty-two deterministic input timelines queried ten ways each."""
    rng = random.Random(50523)
    descriptions = (
        'flash without "red door"',
        '"red door" without flash',
        '"red door" without "go now"',
        '"red door" then flash within 12 seconds',
        'flash then "red door" within 12 seconds',
        'flash without "stop"',
        '"red door"',
        '"red door" without "stop"',
        '"door" then "stop" within 12 seconds',
        '"red" without "door"',
    )
    vocab = [
        "red",
        "door",
        "door go",
        "red door",
        "stop",
        "go now",
        "now",
        "red door red",
        "",
        "open",
        "other",
    ]
    for index in range(32):
        folder = tmp_path / str(index)
        folder.mkdir()
        duration = rng.choice([11900, 16000, 18500, 24000])
        offset = rng.choice([0, 0, 0, 3, 16])
        duration += offset
        skip = rng.choice([None, None, None, (2000, 3000), (8000, 9000)])
        starts = [offset + 4000 * i for i in range(duration // 4000 + 1)]
        if skip:
            starts.append(skip[1] + offset)
        model = Recognizer({t: rng.choice(vocab) for t in starts})
        flashes = sorted(rng.sample(list(range(550, duration - 250, 500)), 4))
        with monkeypatch.context() as scope:
            db, path, _ = recording(
                folder, scope, duration=duration, flashes=flashes, offset=offset, skip=skip
            )
            sid = db.index(path, models=model, chunk_ms=rng.choice([1650, 3800, 4250]))
            for text in descriptions:
                rule = replace(Rule.parse(text), cooldown_ms=rng.choice([0, 0, 1000]))
                hits = db.search(rule, sid)["matches"]
                stream = live.replay(path, rule, source=sid, models=model)["events"]
                assert [h["id"] for h in hits] == [e["id"] for e in stream], (index, text)
                for h, e in zip(hits, stream, strict=True):
                    # The video takes one sample every 100 ms.
                    assert h["decision"] + 100 >= e["decision"], (index, text)
                    assert all(f["ready"] <= e["decision"] for f in e["evidence"])


def test_short_unobserved_tail_cannot_clear_a_veto_and_survives_transfer(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, duration=8100, flashes=(8050,), audio_end=8000)
    sid = db.index(path)
    rule = Rule.parse("flash without tone")
    saved = db.search(rule)
    assert not saved["complete"]
    assert saved["sources"][0]["gaps"] == [[8000, 8100]]
    assert saved["count"] == live.replay(path, rule, source=sid)["alerts"] == 0
    # The light itself is observable without a soundtrack.
    visual = db.search(Rule.parse("flash"))
    assert visual["count"] == 1 and visual["complete"]
    assert db.sources()[0]["coverage"]["gap_ms"] == 100
    with db.connect() as conn:
        conn.execute("DELETE FROM facts WHERE source=? AND lane='gap'", (sid,))
    for _ in range(2):
        db = Project(db.root)
        assert len(list(db.facts(sid, ["gap"]))) == 1
        assert db.search(rule) == saved
    bundle = tmp_path / "edge.eventlens"
    db.transfer(bundle)
    new = Project(tmp_path / "destination")
    new.restore(bundle)
    new.relink(sid, path)
    assert new.search(rule) == saved


def test_late_audio_start_cannot_certify_earlier_frame(tmp_path, monkeypatch):
    path = tmp_path / "delayed.mp4"
    path.write_bytes(b"controlled late audio")
    db = Project(tmp_path / "delayed")
    info = dict(duration=100, audio=True, fps=40)
    packets = [
        media.Packet("video", 0, 0, bytes(320 * 180 * 3)),
        media.Packet("video", 25, 25, bytes([255]) * (320 * 180 * 3)),
        media.Packet("audio", 50, 100, bytes(1600)),
    ]
    for module in (media, live):
        monkeypatch.setattr(module, "probe", lambda path: info)
        monkeypatch.setattr(module, "packets", lambda *args, **kw: (p for p in packets))
    sid = db.index(path)
    assert db.search(Rule.parse("tone"))["sources"][0]["gaps"] == [[0, 50]]
    flash = db.search(Rule.parse("flash"))
    assert flash["complete"] and flash["count"] == 1
    blocked = Rule.parse("flash without tone")
    assert db.search(blocked)["count"] == live.replay(path, blocked)["alerts"] == 0
    assert [f.end for f in db.facts(sid, ["gap"])] == [50]


def test_missing_continuation_is_not_a_verified_absence(tmp_path, monkeypatch):
    db, path, _ = recording(tmp_path, monkeypatch, duration=4100, audio_end=4000)
    model = Recognizer({0: "red"})
    rule = Rule.parse('flash without "red door"')
    db.index(path, models=model)
    result = db.search(rule)
    stream = live.replay(path, rule, models=model)
    assert result["count"] == stream["alerts"] == 0
    assert result["analyzed_ms"] == stream["covered_ms"] == 0
