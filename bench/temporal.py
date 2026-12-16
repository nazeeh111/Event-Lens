"""Counterfactual timing checks over previously unused speeds, offsets and codecs."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from itertools import groupby
from pathlib import Path
from time import perf_counter

from eventlens import media
from eventlens.analyze import Analyzer
from eventlens.fixture import trial
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Matcher, Rule

from .endurance import Monitor as Memory
from .scoring import summary

# Held separate from the two acceptance seeds and 1x development rate.
# These labels come from deterministic synthesis, never human annotation.
CASES = [
    (11, 0.77, 150, 24, 2450),
    (13, 1.17, 420, 25, 1900),
    (17, 1.81, 183, 30, 1350),
    (23, 2.37, 750, 20, 1100),
    (29, 1.00, 450, 25, 2000),
    (31, 1.33, 661, 24, 1650),
]


def cues(events):
    return [[h["start"], h["end"]] for h in events]


def support(events, truth):
    out = []
    for event in events:
        ev = event["evidence"]
        out.append(
            len(ev) == 2
            and ev[0]["lane"] == "sound"
            and ev[0]["text"] == "tone"
            and ev[1]["lane"] == "visual"
            and ev[1]["text"] == "flash"
            and all(f["ready"] <= event["decision"] for f in ev)
            and any(abs(ev[0]["start"] - x) <= 100 and abs(ev[1]["start"] - y) <= 100 for x, y in truth)
        )
    return out


def offline_rule(facts, rule):
    m = Matcher(rule)
    events = []
    for t, group in groupby(sorted(facts, key=lambda f: f.start), key=lambda f: f.start):
        group = list(group)
        events.extend(h.public() for h in m.feed(group, max(m.clock, max(f.ready for f in group))))
    return events


def raw(path, rule):
    # This is the same feature algorithm with no persistent index. It is
    # separate from the direct native video-language model comparison.
    a = Analyzer(terms=rule.steps + rule.exclude)
    events = [f for p in media.packets(path) for f in a.process(p)]
    return offline_rule(events, rule)


def best_unordered(tones, flashes, window):
    pairs = []
    for t in tones:
        choices = [f for f in flashes if 0 < abs(t - f) <= window]
        if choices:
            f = min(choices, key=lambda f: abs(t - f))
            pairs.append(sorted((t, f)))
    return pairs


def run(folder, cases=CASES):
    folder = Path(folder)
    folder.mkdir(exist_ok=False, parents=True)
    index = Project(folder / "db")
    rule = Rule.parse(json.loads(Path("examples/tone-flash.json").read_text()))
    rows = []
    for seed, speed, shift, fps, chunk in cases:
        path = folder / f"trial-{seed}.mp4"
        plan = trial(path, seed, speed=speed, shift=shift, fps=fps)
        with Memory() as resources:
            start = perf_counter()
            sid = index.index(path, chunk_ms=chunk)
            index_s = perf_counter() - start
            mem = resources.info()
        facts = list(index.facts(sid, ["sound", "visual"]))
        tones = [x.start for x in facts if x.lane == "sound" and x.text == "tone"]
        flashes = [x.start for x in facts if x.lane == "visual" and x.text == "flash"]
        duration = index.row(sid)["duration"]
        for window in (2000, 5000):
            r = replace(rule, within_ms=window)
            gold = [[a, b] for a, b in zip(plan["tone"], plan["flash"]) if 0 < b - a <= window]
            t = perf_counter()
            found = index.search(r, sid)
            search_s = perf_counter() - t
            decode_s = None
            if found["matches"]:
                m = found["matches"][0]
                thumbnail = media.thumbnail(path, m["play_from"])
                assert thumbnail[:2] == b"\xff\xd8"
                decode_s = perf_counter() - t
            t = perf_counter()
            direct = raw(path, r)
            direct_s = perf_counter() - t
            live = replay(path, r, source=sid)
            row = dict(
                seed=seed,
                speed=speed,
                shift=shift,
                fps=fps,
                chunk_ms=chunk,
                window_ms=window,
                duration_ms=duration,
                source=sid,
                truth=gold,
                index_s=round(index_s, 5),
                indexed_search_s=round(search_s, 6),
                warm_first_frame_s=round(decode_s, 5) if decode_s else None,
                raw_s=round(direct_s, 5),
                memory=mem,
                coverage=found["sources"][0]["fraction"],
                stored=cues(found["matches"]),
                stored_support=support(found["matches"], gold),
                direct=cues(direct),
                direct_support=support(direct, gold),
                replay=cues(live["events"]),
                replay_support=support(live["events"], gold),
                unordered=best_unordered(tones, flashes, window),
                alert_delay_media_ms=[a["delay_ms"] for a in live["events"]],
                dropped_ms=live["dropped_ms"],
                boundary_crossing=[a // chunk != b // chunk for a, b in gold],
            )
            rows.append(row)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            (folder / "cases.json").write_text(json.dumps(rows, indent=2) + "\n")
    report = aggregate(rows)
    (folder / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def aggregate(rows):
    stats = {}
    for name in ("stored", "direct", "replay", "unordered"):
        evaluations = []
        for row in rows:
            item = {"truth": row["truth"], "predictions": row[name]}
            if name + "_support" in row:
                item["evidence"] = row[name + "_support"]
            evaluations.append(item)
        stats[name] = summary(evaluations)
    seconds = sum(r["duration_ms"] for r in rows) / 2000
    indexing = sum(r["index_s"] for r in rows) / 2
    stats.update(
        unique_source_s=round(seconds, 5),
        index_s=round(indexing, 5),
        index_x=round(seconds / indexing, 5),
        warm_search_s=sum(r["indexed_search_s"] for r in rows),
        raw_two_rules_s=sum(r["raw_s"] for r in rows),
        across_chunks=sum(sum(row["boundary_crossing"]) for row in rows),
        uncached_and_stored_equal=all(r["stored"] == r["direct"] for r in rows),
        stream_and_stored_equal=all(r["stored"] == r["replay"] for r in rows),
    )
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    args = p.parse_args()
    print(json.dumps(run(args.folder), indent=2))
