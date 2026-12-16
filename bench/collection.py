"""Post-selection test of the shipped review API across the original 138 videos."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from eventlens import media, models
from eventlens.service import Service

from .charades import BUNDLE_SHA, LABELS_SHA, chunks, prepare
from .endurance import Monitor
from .rule_eval import PRIOR
from .scoring import summary


def stage(folder):
    folder.mkdir(exist_ok=False, parents=True)
    items, _, _ = prepare(folder)
    safe = [dict(name=i["name"], path=str(i["path"]), query=i["query"]) for i in items]
    (folder / "inputs.json").write_text(json.dumps(safe))
    if errors := models.install(["scene"]):
        raise ValueError(str(errors))


def score(data):
    first = json.loads((PRIOR / "charades-lens.json").read_text(encoding="utf8"))
    truth = {c["name"]: c["truth"] for c in first["cases"] if c["method"] == "lens_rank"}
    corpus = first["corpus"]["videos"]
    files = sorted(set(corpus.values()))
    assert data["archive_sha256"] == BUNDLE_SHA and data["labels_sha256"] == LABELS_SHA
    assert len(files) == 138 and [r["file"] for r in data["index"]] == files
    assert len(data["cases"]) == len(truth) == len({r["name"] for r in data["cases"]}) == 150
    grouped = []
    ranks = []
    for row in data["cases"]:
        key = row["name"]
        target = files.index(corpus[key])
        order = row["order"]
        assert len(order) == len(set(order)) and all(0 <= i < len(files) for i in order)
        assert bool(order) == (row["first_frame_s"] is not None)
        result = dict(predictions=[], citation_ms=[], evidence=[], truth=truth[key])
        match = row["target"]
        if target in order:
            ranks.append(order.index(target) + 1)
            a, b, t = match
            assert 0 <= a <= t < b
            result.update(
                predictions=[[a, b]], citation_ms=[t], evidence=[any(x <= t < y for x, y in truth[key])]
            )
        else:
            assert match is None
        grouped.append(result)
    return dict(
        known_source={str(n): sum(r <= n for r in ranks) for n in (1, 5, 10, 138)},
        within_source=summary(grouped),
    )


def run(folder):
    inputs = json.loads((folder / "inputs.json").read_text())
    files = sorted({Path(row["path"]) for row in inputs})
    rows, indexes, file_ids = [], [], {}
    with Monitor() as usage:
        app = Service(folder / "index")
        try:
            encoder = models.Models(["scene"])
            encoder.net("vision")
            for i, path in enumerate(files):
                t = time.perf_counter()
                source = app.project.index(path, models=encoder)
                file_ids[source] = i
                indexes.append(
                    dict(file=path.name, source=source, index_s=round(time.perf_counter() - t, 6))
                )
            assert len(file_ids) == len(files) == 138
            for row in inputs:
                query = dict(rule=dict(steps=[dict(lane="scene", text=row["query"])]))
                t = time.perf_counter()
                results = app.control("candidates", query)
                query_s = time.perf_counter() - t
                ready = None
                if results:
                    best = results[0]
                    assert (
                        media.thumbnail(files[file_ids[best["source"]]], best["start"])[:2]
                        == b"\xff\xd8"
                    )
                    ready = round(time.perf_counter() - t, 6)
                assert [h["rank"] for h in results] == list(range(1, len(results) + 1))
                assert all(a["score"] >= b["score"] for a, b in zip(results, results[1:]))
                target = next((hit for hit in results if hit["name"] == Path(row["path"]).name), None)
                rows.append(
                    dict(
                        name=row["name"],
                        order=[file_ids[hit["source"]] for hit in results],
                        query_s=round(query_s, 6),
                        first_frame_s=ready,
                        target=[target["start"], target["end"], target["evidence"][0]["start"]]
                        if target
                        else None,
                    )
                )
                if len(rows) % 10 == 0:
                    print("whole collection searches", len(rows), flush=True)
            resources = usage.info()
        finally:
            app.shutdown()
    data = dict(
        index=indexes,
        cases=rows,
        archive_sha256=BUNDLE_SHA,
        labels_sha256=LABELS_SHA,
        resources=resources,
    )
    data["results"] = score(data)
    (folder / "collection.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data["results"]), flush=True)
    for part in chunks(data):
        print(json.dumps(part, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=("prepare", "run"))
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    (stage if args.stage == "prepare" else run)(args.folder)
