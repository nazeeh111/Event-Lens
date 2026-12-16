import json
import shutil
from pathlib import Path

import pytest

from eventlens.fixture import trial
from eventlens.project import Project
from eventlens.rules import Rule


def test_resume_transfer_and_stale(tmp_path):
    original = tmp_path / "Δ test space.mp4"
    trial(original, seed=3)
    project = Project(tmp_path / "store")
    rule = Rule.parse(json.loads(Path("examples/tone-flash.json").read_text()))
    project.save_rule(rule)
    done = []
    sid = project.index(original, progress=done.append, cancel=lambda: bool(done), chunk_ms=1750)
    assert not project.search(rule)["complete"]
    assert project.row(sid)["checkpoint"] < 3000
    project.index(original, chunk_ms=4200)
    assert project.search(rule)["count"] == 1
    wide = Rule.parse(dict(rule.json(), within_ms=5000))
    result = project.search(wide)
    assert result["count"] == 2
    assert result["complete"]
    assert result["matches"][0]["start"] == 1650
    assert len(project.chapters(sid)) >= 2
    assert project.index(original) == sid
    bundle = tmp_path / "project.eventlens"
    project.transfer(bundle)
    assert str(original.parent) not in bundle.read_text()
    copy = Project(tmp_path / "other")
    copy.restore(bundle)
    assert copy.search(wide)["count"] == 0
    assert copy.rules() == [rule.json()]
    replacement = tmp_path / "other" / "renamed.mp4"
    shutil.copyfile(original, replacement)
    copy.relink(sid, replacement)
    assert copy.search(wide) == result or copy.search(wide)["count"] == 2
    with replacement.open("ab") as fp:
        fp.write(b"a")
    assert copy.search(rule)["count"] == 0
    with pytest.raises(ValueError):
        copy.relink(sid, replacement)
    copy.delete(sid)
    assert not list(copy.facts(sid))
    assert replacement.is_file()
    assert project.search(rule)["count"] == 1
