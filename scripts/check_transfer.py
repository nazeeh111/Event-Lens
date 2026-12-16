"""Reopen each other operating system's two transferred recordings and rule."""

import argparse
from dataclasses import replace
from pathlib import Path

from eventlens.live import replay
from eventlens.media import digest, thumbnail
from eventlens.project import Project
from eventlens.rules import Rule


def check(root):
    db = Project(root / "destination")
    db.restore(next(root.rglob("review.eventlens")))
    definitions = db.rules()
    assert len(definitions) == 1
    wide = Rule.parse(definitions[0])
    assert wide.within_ms == 5000
    narrow = replace(wide, within_ms=2000)
    before = db.search(narrow)
    assert before["count"] == 0 and not before["complete"]
    assert len(before["sources"]) == 2 and all(s["status"] == "unlinked" for s in before["sources"])
    videos = sorted(root.rglob("trial-*.mp4"))
    assert len(videos) == 2
    for i, file in enumerate(videos):
        name = root / f"new location Δ {i}.mp4"
        file.rename(name)
        sid = digest(name)
        db.relink(sid, name)
        saved = db.search(wide, sid)
        assert saved["complete"] and saved["count"] == 2
        for match in saved["matches"]:
            assert thumbnail(name, match["start"]).startswith(b"\xff\xd8")
        live = replay(name, wide, source=sid)
        assert [m["id"] for m in saved["matches"]] == [m["id"] for m in live["events"]]
    assert db.search(narrow)["count"] == 2
    assert db.search(wide)["count"] == 4


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    systems = {"Linux", "macOS", "Windows"}
    parser.add_argument("--destination", choices=sorted(systems))
    args = parser.parse_args()
    if args.destination:
        for origin in sorted(systems - {args.destination}):
            check(args.folder / ("portable-fixture-" + origin))
            print(
                f"::notice title=Cross-platform replay::{origin} to {args.destination} verified at both limits, including saved and replayed IDs"
            )
    else:
        check(args.folder)
