"""Consume Linux-generated derived data and relink the exact bytes on another OS."""

import sys
from pathlib import Path

from eventlens.media import digest, thumbnail
from eventlens.project import Project
from eventlens.rules import Rule

root = Path(sys.argv[1])
db = Project(root / "destination")
db.restore(next(root.rglob("review.eventlens")))
rule = Rule.parse("tone then flash")
assert db.search(rule)["count"] == 0
for i, file in enumerate(sorted(root.rglob("trial-*.mp4"))):
    name = root / f"new location Δ {i}.mp4"
    file.rename(name)
    db.relink(digest(name), name)
    assert thumbnail(name, 1000)
assert db.search(rule)["count"] == 2
assert db.search(Rule.parse("tone then flash within 5 seconds"))["count"] == 4
print("Two Linux sources relinked and replayed on", sys.platform)
