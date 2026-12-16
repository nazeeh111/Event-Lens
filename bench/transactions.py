"""Read committed evidence from a second connection on the speed fixtures."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from eventlens.fixture import trial
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule

from .temporal import CASES, cues, raw, support

ROOT = Path(__file__).resolve().parents[1]


def count(rows):
    pairs = [pair for row in rows for run in row["queries"] for pair in run["commits"]]
    return {"pairs": len(pairs), "separate_commits": sum(a != b for a, b in pairs)}


def proof(records):
    return [
        dict(start=r["start"], end=r["end"], decision=r["decision"], evidence=r["evidence"])
        for r in records
    ]


def run(root, inputs=None):
    root.mkdir(exist_ok=False, parents=True)
    db = Project(root / "index")
    base = Rule.parse(json.loads((ROOT / "examples/tone-flash.json").read_text()))
    results = []
    for seed, speed, offset, fps, size in CASES:
        path = (inputs or root) / f"trial-{seed}.mp4"
        if inputs is None:
            trial(path, seed, speed=speed, shift=offset, fps=fps)
        commits = []
        locations = {}

        def observe(data):
            # Each callback runs after the transaction has closed. Read from
            # another connection so uncommitted rows cannot appear.
            assert not data.get("reused")
            with db.connect() as connection:
                records = connection.execute(
                    """SELECT lane,text,start,ready FROM facts
                   WHERE source=? AND ((lane='sound' AND text='tone') OR (lane='visual' AND text='flash'))
                   ORDER BY rowid""",
                    (data["id"],),
                )
                added = []
                for row in records:
                    cue = tuple(row)
                    if cue not in locations:
                        assert row["ready"] <= data["through"]
                        locations[cue] = len(commits) + 1
                        added.append(cue)
            commits.append(dict(through=data["through"], new=added))

        sid = db.index(path, chunk_ms=size, progress=observe)
        queries = []
        for width in (2000, 5000):
            rule = replace(base, within_ms=width)
            hits = db.search(rule, sid)["matches"]
            numbers = []
            for h in hits:
                numbers.append(
                    [locations[f["lane"], f["text"], f["start"], f["ready"]] for f in h["evidence"]]
                )
            queries.append(
                dict(
                    window_ms=width,
                    stored=proof(hits),
                    commits=numbers,
                    direct=proof(raw(path, rule)),
                    replay=proof(replay(path, rule, source=sid)["events"]),
                )
            )
        results.append(
            dict(source=sid, seed=seed, nominal_chunk_ms=size, transactions=commits, queries=queries)
        )
        print(seed, count(results), flush=True)
    out = dict(summary=count(results), sources=results)
    (root / "transactions.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def verify(record, original):
    indexed = {(r["seed"], r["window_ms"]): r for r in original}
    assert record["summary"] == count(record["sources"])
    seen = set()
    for video in record["sources"]:
        for query in video["queries"]:
            key = video["seed"], query["window_ms"]
            assert key not in seen
            seen.add(key)
            case = indexed[key]
            assert video["source"] == case["source"]
            for method in ("direct", "stored", "replay"):
                assert cues(query[method]) == case[method]
                assert support(query[method], case["truth"]) == case[method + "_support"]
            assert len(query["commits"]) == len(query["stored"])
            for event, indices in zip(query["stored"], query["commits"]):
                assert len(indices) == len(event["evidence"]) == 2
                assert 1 <= indices[0] <= indices[1] <= len(video["transactions"])
                for index, f in zip(indices, event["evidence"]):
                    tx = video["transactions"][index - 1]
                    assert f["ready"] <= tx["through"]
                    assert [f["lane"], f["text"], f["start"], f["ready"]] in tx["new"]
    assert seen == set(indexed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--inputs", type=Path)
    args = parser.parse_args()
    run(args.output, args.inputs)
