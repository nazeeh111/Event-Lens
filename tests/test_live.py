import json
from pathlib import Path

import numpy as np
import pytest

from eventlens.analyze import Analyzer
from eventlens.fixture import trial
from eventlens.live import Monitor, replay
from eventlens.media import HEIGHT, WIDTH, Packet, packets, probe
from eventlens.project import Project
from eventlens.rules import Rule


def rule(ms=2000):
    obj = json.loads(Path("examples/tone-flash.json").read_text())
    return Rule.parse(dict(obj, within_ms=ms))


@pytest.mark.parametrize("seed", [1, 4])
def test_acceptance(tmp_path, seed):
    path = tmp_path / "video.mp4"
    plan = trial(path, seed)
    assert plan["speech"]
    db = Project(tmp_path / "index")
    source = db.index(path, chunk_ms=2100)
    for window, allowed in [(2000, [0]), (5000, [0, 2])]:
        event = rule(window)
        indexed = db.search(event)
        sent = []
        clips = tmp_path / f"clips-{window}"
        live = replay(path, event, source=source, evidence=clips, notify=sent.append)
        assert indexed["count"] == live["alerts"] == len(sent) == len(allowed)
        assert not live["gaps"]
        assert [m["id"] for m in indexed["matches"]] == [a["id"] for a in sent]
        assert len(list(clips.glob("*.mp4"))) == len(allowed)
        for i, match, alert in zip(allowed, indexed["matches"], live["events"]):
            assert [f["start"] for f in alert["evidence"]] == [plan["tone"][i], plan["flash"][i]]
            assert match["start"] == alert["start"]
            assert alert["state"] == "complete" and alert["playable"]
            assert alert["play_from"] < alert["start"] < alert["decision"] < alert["play_to"]
            assert alert["decision"] - alert["evidence"][-1]["ready"] <= 50
            p = clips / (alert["id"] + ".mp4")
            assert probe(p)["duration"] == pytest.approx(alert["play_to"] - alert["play_from"], abs=100)
            a = Analyzer()
            evidence = [f for pkt in packets(p) for f in a.process(pkt)]
            assert {"tone", "flash"}.issubset({f.text for f in evidence})


def test_prefix_invariance_and_gaps():
    samples = np.arange(800)
    beep = (np.sin(samples * 2 * np.pi * 880 / 16000) * 15000).astype("<i2").tobytes()
    for future in (0, 255):
        m = Monitor(rule())
        for t in range(0, 1150, 50):
            m.push(Packet("video", t, t, bytes([245 if t >= 1000 else 32]) * WIDTH * HEIGHT * 3))
            m.push(Packet("audio", t, t + 50, beep if t < 300 else bytes(1600)))
        snapshot = m.status()
        assert snapshot["alerts"] == 1
        m.push(Packet("video", 1150, 1150, bytes([future]) * WIDTH * HEIGHT * 3))
        assert m.close()["alerts"] == 1
    m = Monitor(rule())
    m.push(Packet("video", 0, 0, bytes(WIDTH * HEIGHT * 3)))
    m.push(Packet("audio", 0, 50, beep))
    m.gap(50, 1000, "dropped", 4)
    m.push(Packet("video", 1000, 1000, bytes([255]) * WIDTH * HEIGHT * 3))
    assert m.close()["alerts"] == 0
    assert m.status()["dropped_packets"] == 4
