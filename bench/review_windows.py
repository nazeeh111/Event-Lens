"""One-result localization on fresh descriptions, holding the visual index fixed."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from importlib.metadata import version
from pathlib import Path

from eventlens import media, models
from eventlens.project import Project
from eventlens.ranking import clusters, review_window
from eventlens.rules import similarity

from .charades import chunks, fetch, inputs
from .endurance import Monitor
from .rule_eval import PRIOR, previously_used
from .scoring import summary
from .visual_encoder import ARCHIVE, LABELS

SIZE = 192
METHODS = ("cluster", "mean", "peak", "start")


def previous():
    used = previously_used()
    for name in ("events", "events-paired"):
        data = json.loads((PRIOR / (name + ".json")).read_text(encoding="utf8"))
        used.update(Path(r["file"]).stem for r in data["rows"])
    assert len(used) == 394
    return used


def prepare(root, confirm=False):
    root.mkdir(parents=True, exist_ok=False)
    labels = fetch(root, "charades_sta_test.txt", 500000, LABELS)
    choices = {}
    excluded = previous()
    for i, line in enumerate(labels.read_text(encoding="utf8").splitlines()):
        head, text = line.split("##", 1)
        name, a, b = head.split()
        if name not in excluded:
            choices.setdefault(name, (i, a, b, text.strip()))
    files = sorted(
        choices, key=lambda k: hashlib.sha256(("Event Lens review v1 " + k).encode()).digest()
    )[SIZE if confirm else 0 : 2 * SIZE if confirm else SIZE]
    assert len(files) == SIZE
    table = root / "labels.csv"
    with table.open("w", newline="", encoding="utf8") as fp:
        writer = csv.writer(fp)
        writer.writerow(["video", "start", "end", "query"])
        for file in files:
            writer.writerow((file, *choices[file][1:]))
    archive = fetch(root, "videos.zip", 6_900_000_000, ARCHIVE)
    items, truth = inputs(table, archive, root)
    for source, row in zip(files, items, strict=True):
        row["path"] = row["path"].name
        row["annotation_row"] = choices[source][0]
    (root / "query.json").write_text(json.dumps(items))
    (root / "offset").write_text(str(SIZE if confirm else 0))
    (root / "reference.json").write_text(json.dumps(truth))
    if errors := models.install(["scene"]):
        raise ValueError(str(errors))


def windows(samples, duration):
    spans = clusters(samples, duration)
    mean = review_window(samples, duration, spans)
    peak = review_window(samples, duration, spans, centered=True)
    assert sum(b - a for a, b in mean) <= sum(b - a for a, b in spans)
    assert sum(b - a for a, b in peak) == sum(b - a for a, b in mean)
    start = [[0, mean[0][1] - mean[0][0]]] if mean else []
    return dict(cluster=spans[:1], mean=mean, peak=peak, start=start), sum(b - a for a, b in spans)


def evaluate(cases):
    groups = {m: [] for m in METHODS}
    budget = 0
    for case in cases:
        pred, original_ms = windows(case["samples"], case["duration_ms"])
        budget += original_ms
        for method, output in pred.items():
            row = dict(predictions=output, truth=case["truth"])
            if method != "start":
                times = [
                    max((p for p in case["samples"] if a <= p[0] < b), key=lambda p: p[1])[0]
                    for a, b in output
                ]
                row.update(
                    citation_ms=times,
                    evidence=[any(a <= t < b for a, b in case["truth"]) for t in times],
                )
            groups[method].append(row)
    results = {
        k: dict(metrics=summary(g), seconds=sum(b - a for r in g for a, b in r["predictions"]) / 1000)
        for k, g in groups.items()
    }
    return dict(full_list_seconds=budget / 1000, methods=results)


def verify(data):
    assert data["archive_sha256"] == ARCHIVE and data["labels_sha256"] == LABELS
    rows = data["cases"]
    assert len(rows) == len({r["file"] for r in rows}) == len({r["source"] for r in rows}) == SIZE
    assert {Path(r["file"]).stem for r in rows}.isdisjoint(previous())
    assert all(
        0 <= t < r["duration_ms"] and -1.001 <= sim <= 1.001 for r in rows for t, sim in r["samples"]
    )
    if data.get("offset", 0):
        assert data["offset"] == SIZE
        first = json.loads((PRIOR / "review.json").read_text(encoding="utf8"))
        for prop in ("source", "file", "annotation_row"):
            assert {r[prop] for r in rows}.isdisjoint(r[prop] for r in first["cases"])
    assert data["results"] == evaluate(rows)


def run(root):
    items = json.loads((root / "query.json").read_text())
    project = Project(root / "index")
    cases = []
    with Monitor() as monitor:
        t = time.perf_counter()
        model = models.Models(["scene"])
        model.text_vector("a person walking")
        model.net("vision")
        setup = time.perf_counter() - t
        for row in items:
            file = root / row["path"]
            t = time.perf_counter()
            sid = project.index(file, models=model)
            indexed = time.perf_counter() - t
            duration = row["duration"]
            t = time.perf_counter()
            x = model.text_vector(row["query"])
            samples = [
                [f.start, similarity(f.vector, x, "scene")]
                for f in project.facts(sid, ["scene"])
                if f.start < duration
            ]
            results, _ = windows(samples, duration)
            query = time.perf_counter() - t
            frame = {}
            for m, spans in results.items():
                if spans:
                    stamp = time.perf_counter()
                    assert media.thumbnail(file, spans[0][0])[:2] == b"\xff\xd8"
                    frame[m] = round(time.perf_counter() - stamp, 6)
            cases.append(
                dict(
                    file=file.name,
                    source=sid,
                    annotation_row=row["annotation_row"],
                    duration_ms=duration,
                    samples=samples,
                    index_s=round(indexed, 6),
                    query_s=round(query, 6),
                    frame_s=frame,
                )
            )
            if len(cases) % 16 == 0:
                print("videos evaluated", len(cases), flush=True)
        resources = monitor.info()
    reference = json.loads((root / "reference.json").read_text())
    for row, item in zip(cases, items, strict=True):
        row["truth"] = reference[item["name"]]
    data = dict(
        offset=int((root / "offset").read_text()),
        cases=cases,
        results=evaluate(cases),
        setup_s=round(setup, 6),
        resources=resources,
        archive_sha256=ARCHIVE,
        labels_sha256=LABELS,
        versions={k: version(k) for k in ("numpy", "onnxruntime", "tokenizers", "imageio-ffmpeg")},
    )
    verify(data)
    (root / "review.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data["results"]), flush=True)
    for part in chunks(data):
        print(json.dumps(part, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["prepare", "run"])
    p.add_argument("folder", type=Path)
    p.add_argument("--confirm", action="store_true")
    args = p.parse_args()
    if args.stage == "prepare":
        prepare(args.folder, args.confirm)
    else:
        run(args.folder)
