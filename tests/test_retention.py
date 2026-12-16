"""Several occurrences in one client update, and retention across restarts."""

import json
import os

from eventlens import media
from eventlens.live import Monitor
from eventlens.rules import Fact, Matcher, Rule, pack_vector
from eventlens.service import Service


def frame(t, bright):
    raw = bytes([247 if bright else 15]) * (media.WIDTH * media.HEIGHT * 3)
    return media.Packet("video", t, t, raw)


def test_continuous_sampled_action_is_one_occurrence():
    ref = pack_vector([0, 1])
    matcher = Matcher(Rule.parse({"steps": [{"lane": "action", "text": "dancing", "positive": [ref]}]}))
    starts = []
    for t in (0, 1000, 2000, 3000, 5000, 6000):
        fact = Fact("action", "visual action candidate", t, t, t, vector=ref)
        starts.extend(hit.start for hit in matcher.feed([fact], t))
    assert starts == [0, 5000]


def test_notices_survive_small_clip_budget():
    sent = []
    monitor = Monitor(Rule.parse("flash"), audio=False, retain=1, notify=sent.append)
    for t in range(0, 1050, 100):
        monitor.push(frame(t, t in (200, 500, 800)))
    first = monitor.status()
    last = monitor.close()
    assert len(sent) == first["alerts"] == last["alerts"] == 3
    assert (
        first["notices"]
        == last["notices"]
        == [{"sequence": i, "start": t} for i, t in enumerate((200, 500, 800), 1)]
    )
    assert last["retained"] == 1
    assert last["events"][0]["id"] == sent[-1]["id"]
    assert last["events"][0]["sequence"] == 3


def test_retention_applies_on_start_and_while_running(tmp_path):
    app = Service(tmp_path)
    old = [f"{i:024x}" for i in range(3)]
    for i, key in enumerate(old):
        clip = app.captures / (key + ".mp4")
        clip.write_bytes(b"old")
        clip.with_suffix(".json").write_text(json.dumps(dict(id=key, issued_at_ms=50 + i)))
    # Late context writes must not make older occurrences appear to be newer.
    os.utime(app.captures / (old[0] + ".json"), None)
    preview = app.control("preview", dict(rule="flash", mode="camera", audio=False, retain=2))
    assert preview["existing"] == 3 and preview["removed_on_start"] == 1
    assert len(app.control("recordings", {})) == 3
    state = app.control("start", dict(preview=preview["preview"], confirmed=True))
    assert state["retained"] == 2
    assert [r["id"] for r in app.control("recordings", {})] == old[1:][::-1]
    app.monitor.push(frame(0, False))
    (event,) = app.monitor.push(frame(150, True))
    assert not (app.captures / (old[1] + ".mp4")).exists()
    assert [r["id"] for r in app.control("recordings", {})] == [event["id"], old[-1]]
    assert app.monitor.status()["retained"] == 2
    app.monitor.push(frame(250, False))
    app.control("stop", {})
    assert len(list(app.captures.glob("*.mp4"))) == 2
    events = app.control("recordings", {})
    assert events[0]["id"] == event["id"] and events[0]["playable"]
    assert events[0]["state"] == "partial"
    app.control("purge", {})
    assert app.control("recordings", {}) == []
    assert app.control("status", {})["live"] is None


def test_prefix_plays_before_the_final_context_and_updates_in_place(tmp_path):
    sent = []
    r = Rule.parse(dict(Rule.parse("flash").json(), pre_ms=750, post_ms=1000))
    m = Monitor(r, audio=False, evidence=tmp_path, notify=sent.append)
    for t in range(0, 1001, 100):
        m.push(frame(t, t == 1000))
    m.writer.submit(lambda: None).result(timeout=60)
    initial = m.status()["events"][0]
    clip = tmp_path / (initial["id"] + ".mp4")
    assert initial["state"] == "appending" and initial["playable"]
    assert initial["play_from"] == 250 and initial["play_to"] == 1000
    assert media.probe(clip)["duration"] < 1000
    assert media.thumbnail(clip, 0).startswith(b"\xff\xd8")
    for t in range(1100, 2100, 100):
        m.push(frame(t, False))
    final = m.close()["events"][0]
    assert final["state"] == "complete" and final["id"] == initial["id"]
    assert len(sent) == 1 and sent[0]["observed_through"] == 1000
    assert len(list(tmp_path.glob("*.mp4"))) == 1
    assert media.probe(clip)["duration"] >= 1700
    assert media.thumbnail(clip, 1550).startswith(b"\xff\xd8")


def test_slow_writer_replaces_obsolete_prefix_and_respects_retention(tmp_path, monkeypatch):
    from threading import Event

    busy, release = Event(), Event()
    calls = []

    def slow(packets, start, end, target, **kwargs):
        calls.append((start, end))
        busy.set()
        assert release.wait(10)
        target.write_bytes(b"test")

    monkeypatch.setattr("eventlens.live.render_ring", slow)
    r = Rule.parse(dict(Rule.parse("flash").json(), pre_ms=200, post_ms=300))
    m = Monitor(r, audio=False, evidence=tmp_path, retain=1)
    for t in range(0, 501, 100):
        m.push(frame(t, t == 500))
    assert busy.wait(5)
    for t in range(600, 1501, 100):
        m.push(frame(t, t == 1000))
    release.set()
    result = m.close()
    assert calls == [(300, 500), (800, 1300)]
    assert result["alerts"] == 2 and result["coalesced_writes"] == 1
    assert result["writing"] == result["evidence_errors"] == 0
    assert len(list(tmp_path.glob("*.mp4"))) == len(list(tmp_path.glob("*.json"))) == 1
    assert result["events"][0]["state"] == "complete"
