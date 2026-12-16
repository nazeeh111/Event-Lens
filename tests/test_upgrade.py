"""A new model profile must not replace a working index with incomplete output."""

import json

import pytest

from eventlens.fixture import trial
from eventlens.project import Project
from eventlens.rules import Fact, Rule


class NewChannel:
    profile = "signal+text"

    def __init__(self, fail=False):
        self.fail = fail

    def reset(self):
        pass

    def watermark(self):
        return 10**15

    def audio(self, *args):
        return ()

    def video(self, image, t, now):
        if self.fail and t > 2300:
            raise ValueError("Test recognition interrupted")
        return [Fact("text", "READY", t, t, now)]

    def finish(self, now):
        return ()


def test_failed_rebuild_and_atomic_resume(tmp_path):
    source = tmp_path / "upgrade.mp4"
    trial(source, fps=10)
    folder = tmp_path / "project"
    p = Project(folder)
    sid = p.index(source)
    rule = Rule.parse("tone then flash")
    before = p.search(rule)
    assert before["complete"] and before["count"] == 1
    with pytest.raises(ValueError, match="interrupted"):
        p.index(source, models=NewChannel(True), chunk_ms=1000)
    assert p.search(rule) == before
    assert p.sources()[0]["rebuild"]["checkpoint"] >= 2000
    assert p.resume_profile(sid) == ["text"]
    progress = []
    p = Project(folder)
    p.index(source, models=NewChannel(), progress=progress.append, chunk_ms=1000)
    assert progress[0]["through"] >= 3000
    assert p.row(sid)["profile"] == "signal+text"
    assert not p.sources()[0]["rebuild"]
    assert p.search(Rule.parse("text:READY"))["complete"]
    assert p.search(rule)["count"] == 1
    frames = list(p.facts(sid, ["frame"]))
    assert len({f.start for f in frames}) == len(frames)


def test_deletion_removes_pending_rebuild(tmp_path):
    source = tmp_path / "paused.mp4"
    trial(source, fps=10)
    p = Project(tmp_path / "project")
    sid = p.index(source)
    done = []
    p.index(source, models=NewChannel(), progress=done.append, cancel=lambda: bool(done), chunk_ms=1000)
    assert p.sources()[0]["rebuild"]["checkpoint"] > 0
    p.delete(sid)
    with p.connect() as db:
        for table in ("rebuilds", "rebuild_facts", "sources", "facts", "frontiers"):
            assert not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
    assert source.exists()


def test_partial_transfer_carries_only_settled_coverage(tmp_path):
    source = tmp_path / "pending.mp4"
    trial(source, fps=10)
    p = Project(tmp_path / "origin")
    done = []
    sid = p.index(source, progress=done.append, cancel=lambda: bool(done), chunk_ms=4000)
    rule = Rule.parse("tone then flash")
    before = p.search(rule)
    assert not before["complete"] and before["count"] == 1 and before["analyzed_ms"] > 0
    packet = tmp_path / "copy.eventlens"
    p.transfer(packet)
    dst = Project(tmp_path / "target")
    dst.restore(packet)
    dst.relink(sid, source)
    assert dst.search(rule) == before
    data = [json.loads(line) for line in packet.read_text().splitlines()]
    meta = next(obj for kind, obj in data if kind == "source")
    meta["frontier"]["video"] = 10**14
    invalid = tmp_path / "broken.eventlens"
    invalid.write_text("".join(json.dumps(row) + "\n" for row in data))
    with pytest.raises(ValueError):
        Project(tmp_path / "third").restore(invalid)
