"""Installed-app acceptance test. Supply a new folder, never a real project."""

import argparse
import json
import shutil
from pathlib import Path

from eventlens import media
from eventlens.analyze import Analyzer
from eventlens.fixture import trial
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule


def check(root, path, pace=False, fixtures=None):
    root.mkdir(parents=True, exist_ok=False)
    db = Project(root / "review")
    base = json.loads(path.read_text())
    supplied = {}
    if fixtures:
        metadata = json.loads((fixtures / "trials.json").read_text())
        supplied = {item["file"]: item for item in metadata["trials"]}
        assert set(supplied) == {"trial-1.mp4", "trial-4.mp4"}
        assert json.loads((fixtures / "tone-flash.json").read_text()) == base
    results = []
    for seed in (1, 4):
        video = root / f"trial-{seed}.mp4"
        if fixtures:
            reference = supplied[video.name]
            shutil.copyfile(fixtures / video.name, video)
            labels = reference["labels"]
            assert media.digest(video) == reference["sha256"]
        else:
            labels = trial(video, seed=seed)
        sid = db.index(video, chunk_ms=2100)
        assert labels["speech"]
        per_trial = {"trial": seed, "labels": labels, "sha256": sid, "runs": []}
        for window, expected in ((2000, [0]), (5000, [0, 2])):
            definition = Rule.parse(dict(base, within_ms=window))
            db.save_rule(definition)
            saved = db.search(definition, sid)
            clips = root / f"clips-{seed}-{window}"
            sent = []
            live = replay(video, definition, pace=pace, notify=sent.append, source=sid, evidence=clips)
            points = [[labels["tone"][i], labels["flash"][i]] for i in expected]
            if fixtures:
                assert reference["expected_ms"][str(window)] == points
            assert saved["complete"]
            assert len(sent) == saved["count"] == live["alerts"] == len(points)
            assert [e["id"] for e in sent] == [e["id"] for e in saved["matches"]]
            assert [[f["start"] for f in h["evidence"]] for h in saved["matches"]] == points
            assert live["dropped_ms"] == 0 and not live["gaps"]
            assert len(list(clips.glob("*.mp4"))) == len(points)
            for ev in live["events"]:
                assert ev["state"] == "complete" and ev["playable"]
                assert ev["play_from"] < ev["start"] < ev["decision"] < ev["play_to"]
                assert all(f["ready"] <= ev["decision"] for f in ev["evidence"])
                a = Analyzer()
                clip = clips / (ev["id"] + ".mp4")
                cues = {f.text for p in media.packets(clip) for f in a.process(p)}
                assert {"tone", "flash"} <= cues
            per_trial["runs"].append(
                dict(
                    window=window,
                    points=points,
                    saved=saved["count"],
                    alerts=live["alerts"],
                    notifications=len(sent),
                    coverage=live["covered_ms"],
                    events=live["events"],
                    peak_backlog_ms=live["peak_backlog_ms"],
                )
            )
        results.append(per_trial)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--rule", type=Path, default=Path("examples/tone-flash.json"))
    p.add_argument("--pace", action="store_true")
    p.add_argument("--fixtures", type=Path, help="Use the extracted Event-Lens-trials.zip files")
    args = p.parse_args()
    payload = check(args.folder, args.rule, args.pace, args.fixtures)
    (args.folder / "acceptance.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Both saved/live trials passed at 2 and 5 seconds")
