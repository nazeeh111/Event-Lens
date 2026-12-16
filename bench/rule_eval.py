"""Real two-action definitions and collection-wide clip queries on disjoint recordings."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path

from eventlens import media, models
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule, Term, canonical, similarity
from eventlens.service import describe_image, example

from .charades import chunks, fetch, inputs
from .endurance import Monitor
from .scoring import division, summary
from .visual_encoder import ARCHIVE, LABELS

N = 64
PRIOR = Path(__file__).resolve().parents[1] / "docs" / "results"


def previously_used():
    def read(file):
        return json.loads((PRIOR / file).read_text(encoding="utf8"))

    main = set(read("charades-lens.json")["corpus"]["videos"].values())
    paired = {c["file"] for c in read("paired-clip.json")["cases"]}
    assert len(main | paired) == 266
    return {Path(f).stem for f in main | paired}


def select(lines, excluded, count=N, offset=0):
    """One disjoint pair per recording. Only the evaluator sees labels."""
    groups = defaultdict(list)
    for i, line in enumerate(lines):
        head, text = line.split("##", 1)
        file, a, b = head.split()
        start, end = (round(float(x) * 1000) for x in (a, b))
        if file not in excluded and 0 <= start < end and canonical(text):
            groups[file].append((i, start, end, text.strip()))
    keys = sorted(
        groups, key=lambda k: hashlib.sha256(("Event Lens sequence v1 " + k).encode()).digest()
    )
    chosen = []
    for key in keys:
        pair = next(
            (
                (a, b)
                for a in groups[key]
                for b in groups[key]
                if a[2] <= b[1] and 2000 <= b[1] - a[1] <= 20000 and canonical(a[3]) != canonical(b[3])
            ),
            None,
        )
        if pair:
            chosen.append((key, *pair))
    if len(chosen) < count + offset:
        raise ValueError("Insufficient disjoint recording pairs")
    return chosen[offset : offset + count]


def prepare(folder, offset):
    folder.mkdir(parents=True, exist_ok=False)
    labels = fetch(folder, "charades_sta_test.txt", 500000, LABELS)
    selected = select(labels.read_text(encoding="utf8").splitlines(), previously_used(), offset=offset)
    table = folder / "selected.csv"
    with table.open("w", newline="", encoding="utf8") as fp:
        writer = csv.writer(fp)
        writer.writerow(("video", "start", "end", "query"))
        for key, a, b in selected:
            for _, start, end, text in (a, b):
                writer.writerow((key, start / 1000, end / 1000, text))
    archive = fetch(folder, "videos.zip", 6_900_000_000, ARCHIVE)
    items, truth = inputs(table, archive, folder)
    plans, references = [], {}
    for (key, a, b), left, right in zip(selected, items[::2], items[1::2], strict=True):
        assert left["path"].stem == key == right["path"].stem
        plans.append(
            dict(
                file=left["path"].name, duration=left["duration"], words=[left["query"], right["query"]]
            )
        )
        references[key] = dict(
            annotation_rows=[a[0], b[0]],
            cues=[truth[left["name"]][0], truth[right["name"]][0]],
        )
    (folder / "inputs.json").write_text(json.dumps(plans))
    (folder / "references.json").write_text(json.dumps(references))
    if errors := models.install(["scene"]):
        raise RuntimeError("Unable to stage visual model " + str(errors))


def action_query(encoder, db, path, source, words):
    start = time.perf_counter()
    rule = encoder.compile(Rule("Two actions", tuple(Term("action", w) for w in words), within_ms=20000))
    saved = db.search(rule, source, limit=10000)
    query_s = time.perf_counter() - start
    assert not saved["truncated"] and not saved["sources"][0]["missing"]
    first = None
    if saved["matches"]:
        assert media.thumbnail(path, saved["matches"][0]["start"])[:2] == b"\xff\xd8"
        first = time.perf_counter() - start
    start = time.perf_counter()
    live = replay(path, rule, source=source, models=encoder, retain=500)
    stream_s = time.perf_counter() - start
    assert live["alerts"] == len(live["events"])

    def observations(events):
        values = []
        for e in events:
            assert all(f["ready"] <= e["decision"] for f in e["evidence"])
            assert [e["start"], e["end"]] == [f["start"] for f in e["evidence"]]
            values.append([e["start"], e["end"]])
        return values

    return dict(
        saved=observations(saved["matches"]),
        replay=observations(live["events"]),
        same_ids=[e["id"] for e in saved["matches"]] == [e["id"] for e in live["events"]],
        query_s=round(query_s, 6),
        first_frame_s=round(first, 6) if first is not None else None,
        stream_s=round(stream_s, 6),
        gap_ms=saved["sources"][0]["gap_ms"],
        stream_gap_ms=live["dropped_ms"],
    )


def original_clip(path, duration, start, end):
    """Frozen first-release method from 4f3e2a7 for a paired check."""
    steps = []
    count = max(1, min(4, 1 + (end - start) // 650))
    for i in range(count):
        t = start + round(i * (end - start) / count)
        v = describe_image(media.thumbnail(path, t))
        if steps and similarity(steps[-1].positive[0], v, "frame") >= 0.93:
            continue
        steps.append(Term("frame", "Example " + str(i + 1), (v,), threshold=0.89))
    return Rule(
        "Original clip", tuple(steps), within_ms=min(300000, max(2000, round((end - start) * 1.7)))
    )


def clip_query(db, path, duration, sources, output, *, compare=False):
    """Export by a fixed clock fraction, independently of the annotated actions."""
    start = int(0.3 * duration)
    end = min(start + 4000, duration)
    media.export(path, start, end, output)
    if compare:
        prior = find_excerpt(db, sources, output, start, end, original_clip)
        current = find_excerpt(db, sources, output, start, end, example)
        return prior, current
    return find_excerpt(db, sources, output, start, end, example)


def find_excerpt(db, sources, output, start, end, build):
    t = time.perf_counter()
    measured = media.probe(output)["duration"]
    rule = build(output, measured, 0, measured)
    t2 = time.perf_counter()
    hits = db.search(rule, limit=10000)
    query_s = time.perf_counter() - t2
    assert not hits["truncated"] and len(hits["sources"]) == len(sources)
    positions = [[sources[h["source"]], h["start"], h["end"]] for h in hits["matches"]]
    return dict(
        excerpt=[start, end],
        landmarks=len(rule.steps),
        observations=positions,
        example_s=round(t2 - t, 6),
        query_s=round(query_s, 6),
    )


def scores(rows):
    def score(method):
        cases = []
        for row in rows:
            (a, b), (c, d) = row["cues"]
            predictions = row["action"][method]
            cases.append(
                dict(
                    truth=[[a, c]],
                    predictions=predictions,
                    evidence=[a <= x < b and c <= y < d for x, y in predictions],
                )
            )
        return summary(cases)

    returned = found = localized = 0
    for i, r in enumerate(rows):
        clip = r["clip"]
        a, b = clip["excerpt"]
        files = {h[0] for h in clip["observations"]}
        returned += len(files)
        found += i in files
        localized += any(f == i and a <= start <= end < b for f, start, end in clip["observations"])
    result = dict(
        saved=score("saved"),
        replay=score("replay"),
        identical_ids=sum(r["action"]["same_ids"] for r in rows),
        clip=dict(
            files_returned=returned,
            correct_file=found,
            inside_excerpt=localized,
            precision=division(found, returned),
            recall=division(found, len(rows)),
        ),
    )
    if rows and "original_clip" in rows[0]:
        baseline = [dict(cues=r["cues"], action=r["action"], clip=r["original_clip"]) for r in rows]
        result["original_clip"] = scores(baseline)["clip"]
    return result


def verify(data):
    assert data["labels_sha256"] == LABELS and data["archive_sha256"] == ARCHIVE
    rows = data["rows"]
    assert len(rows) == len({r["file"] for r in rows}) == len({r["source"] for r in rows}) == N
    assert {Path(r["file"]).stem for r in rows}.isdisjoint(previously_used())
    for row in rows:
        (a, b), (c, d) = row["cues"]
        assert 0 <= a < b <= c < d and 2000 <= c - a <= 20000
        assert len(set(row["annotation_rows"])) == 2
        action = row["action"]
        assert all(0 <= a < b <= a + 20000 for key in ("saved", "replay") for a, b in action[key])
        if action["same_ids"]:
            assert action["saved"] == action["replay"]
        assert bool(action["saved"]) == (action["first_frame_s"] is not None)
        clip = row["clip"]
        assert 1 <= clip["landmarks"] <= 4
        assert all(0 <= f < N and 0 <= a <= b for f, a, b in clip["observations"])
    assert data["scores"] == scores(rows)


def run(folder, offset):
    plans = json.loads((folder / "inputs.json").read_text())
    db = Project(folder / "project")
    rows = []
    with Monitor() as monitor:
        t = time.perf_counter()
        encoder = models.Models(["scene"])
        encoder.text_vector("a person walking")
        encoder.net("vision")
        setup_s = time.perf_counter() - t
        for i, plan in enumerate(plans):
            path = folder / plan["file"]
            t = time.perf_counter()
            source = db.index(path, models=encoder, chunk_ms=3150)
            index_s = time.perf_counter() - t
            action = action_query(encoder, db, path, source, plan["words"])
            rows.append(
                dict(
                    file=path.name,
                    source=source,
                    duration_ms=plan["duration"],
                    index_s=round(index_s, 6),
                    action=action,
                )
            )
            if i % 8 == 7:
                print("completed action queries", i + 1, flush=True)
        sources = {r["source"]: i for i, r in enumerate(rows)}
        for i, row in enumerate(rows):
            row["original_clip"], row["clip"] = clip_query(
                db,
                folder / row["file"],
                row["duration_ms"],
                sources,
                folder / f"excerpt-{i}.mp4",
                compare=True,
            )
        stats = monitor.info()
    references = json.loads((folder / "references.json").read_text())
    for r in rows:
        r.update(references[Path(r["file"]).stem])
    data = dict(
        offset=offset,
        archive_sha256=ARCHIVE,
        labels_sha256=LABELS,
        rows=rows,
        scores=scores(rows),
        setup_s=round(setup_s, 6),
        resources=stats,
        versions={k: version(k) for k in ("onnxruntime", "tokenizers", "numpy", "imageio-ffmpeg")},
    )
    verify(data)
    (folder / "events.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data["scores"]), flush=True)
    for block in chunks(data):
        print(json.dumps(block, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=("prepare", "run"))
    p.add_argument("folder", type=Path)
    p.add_argument("--offset", type=int, default=0)
    args = p.parse_args()
    (prepare if args.stage == "prepare" else run)(args.folder, args.offset)
