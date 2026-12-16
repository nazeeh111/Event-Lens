"""Regressions for stale media, unobserved tails and delayed channels."""

import os

import numpy as np
import pytest

from eventlens import media
from eventlens.live import Monitor, preview
from eventlens.project import Project, state
from eventlens.rules import Fact, Matcher, Rule, pack_vector
from eventlens.service import Service


def image(t, value):
    return media.Packet("video", t, t, bytes([value]) * media.WIDTH * media.HEIGHT * 3)


def test_stop_never_promotes_unknown_absence():
    m = Monitor(Rule.parse("flash without tone"))
    for t in range(0, 2100, 50):
        m.push(image(t, 255 if t == 1000 else 32))
        if t < 100:
            m.push(media.Packet("audio", t, t + 50, bytes(1600)))
    result = m.close()
    assert result["alerts"] == 0
    assert result["covered_ms"] == 100
    assert result["gaps"][-1]["start"] == 100


def test_terminal_flash_included_off_grid(tmp_path):
    rule = Rule.parse(dict(Rule.parse("flash").json(), pre_ms=813, post_ms=0))
    monitor = Monitor(rule, audio=False, evidence=tmp_path)
    for t in range(0, 1001, 50):
        monitor.push(image(t, 32))
    assert len(monitor.push(image(1017, 255))) == 1
    monitor.push(image(1028, 32))
    result = monitor.close()
    alert = result["events"][0]
    assert alert["state"] == "complete"
    assert alert["observed_through"] == 1017
    path = tmp_path / (alert["id"] + ".mp4")
    levels = [np.frombuffer(p.data, np.uint8).mean() for p in media.packets(path) if p.kind == "video"]
    assert levels[0] < 50 and levels[-1] > 225


@pytest.mark.parametrize("lane", ["speech", "sound"])
def test_interval_uncertainty_cannot_establish_order(lane):
    for first in (True, False):
        rule = Rule.parse(
            {"steps": [f"{lane}:go", "flash"] if first else ["flash", f"{lane}:go"], "within_ms": 5000}
        )
        m = Matcher(rule)
        assert not m.feed([Fact(lane, "go", 0, 4000, 4000)], 4000)
        assert not m.feed([Fact("visual", "flash", 1000, 1000, 1000)], 4000)
    m = Matcher(Rule.parse({"steps": [f"{lane}:go", "flash"], "within_ms": 5000}))
    assert not m.feed([Fact(lane, "go", 0, 4000, 4000)], 4000)
    assert len(m.feed([Fact("visual", "flash", 4300, 4300, 4300)], 4300)) == 1


def test_action_requires_evidence():
    term = dict(lane="action", text="dancing", positive=[pack_vector([0, 1])])
    for exc in (term, "action:dancing"):
        rule = Rule.parse(dict(steps=["flash"], exclude=[exc]))
        assert not preview(rule)["ready"]
        with pytest.raises(ValueError, match="action description"):
            Monitor(rule)


def test_metadata_only_change_and_replay_identity(tmp_path, monkeypatch):
    app = Service(tmp_path / "data")
    path = tmp_path / "input.mp4"
    path.write_bytes(b"original bytes")

    def alter(p):
        os.chmod(p, 0o600)
        return dict(duration=10000, audio=True, fps=20)

    monkeypatch.setattr(media, "probe", alter)
    row = app.project._prepare(path, "signal")
    assert state(row) == "paused"
    row["changed"] -= 1
    assert state(row) == "paused"
    key = app.control("preview", dict(rule="tone then flash", mode="replay", source=row["id"]))[
        "preview"
    ]
    path.write_bytes(b"modified bytes")
    os.utime(path, ns=(row["modified"], row["modified"]))
    assert state(row, deep=True) == "stale"
    with pytest.raises(ValueError):
        app.control("start", dict(preview=key, confirmed=True))
    assert not app.job["busy"]


@pytest.mark.parametrize("spoken", [True, False])
def test_paused_exclusion_waits_for_recognition(tmp_path, monkeypatch, spoken):
    p = Project(tmp_path / "db")
    f = tmp_path / "sample.mp4"
    f.write_bytes(b"video")
    monkeypatch.setattr(media, "probe", lambda path: dict(duration=4000, audio=True, fps=20))
    sid = p._prepare(f, "signal+speech")["id"]
    rule = Rule.parse("tone then flash without speech:stop")
    with p.connect() as db:
        db.execute("UPDATE sources SET checkpoint=1500 WHERE id=?", (sid,))
        db.execute("INSERT INTO frontiers VALUES(?,?,?,?)", (sid, 1500, 1500, 0))
        db.execute(
            "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)", (sid, "sound", "tone", 100, 150, 150, 1, "")
        )
        db.execute(
            "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
            (sid, "visual", "flash", 1100, 1100, 1100, 1, ""),
        )
    result = p.search(rule)
    assert not result["count"] and not result["complete"] and result["analyzed_ms"] == 0
    with p.connect() as db:
        db.execute("UPDATE sources SET checkpoint=4000,complete=1 WHERE id=?", (sid,))
        if spoken:
            db.execute(
                "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
                (sid, "speech", "stop", 0, 4000, 4000, 1, ""),
            )
    result = p.search(rule)
    assert result["count"] == int(not spoken)
    if not spoken:
        assert result["matches"][0]["decision"] == 4000
