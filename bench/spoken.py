"""Evaluate exact speech queries with externally transcribed test-clean recordings."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path

from eventlens import media, models
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule, canonical

from .charades import chunks
from .endurance import Monitor
from .scoring import division

ARCHIVE = "39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23"
HOSTS = ("www.openslr.org", "openslr.trmal.net", "openslr.elda.org")
IDENTIFIER = re.compile(r"[0-9]+-[0-9]+-[0-9]{4}")
TOTAL = 120


def select(labels, per_speaker=3):
    groups = defaultdict(list)
    for key in labels:
        if not IDENTIFIER.fullmatch(key):
            raise ValueError("Unexpected recording ID")
        groups[key.split("-")[0]].append(key)

    def order(key):
        return hashlib.sha256(("Event Lens speech v1 " + key).encode()).digest()

    return [key for group in sorted(groups) for key in sorted(groups[group], key=order)[:per_speaker]]


def middle(words):
    left = max(0, (len(words) - 3) // 2)
    return words[left : left + 3]


def edit_distance(a, b):
    cost = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        new = [i]
        for j, other in enumerate(b, 1):
            new.append(min(cost[j] + 1, new[-1] + 1, cost[j - 1] + (word != other)))
        cost = new
    return cost[-1]


def fetch(folder):
    archive = folder / "test-clean.tar.gz"
    for host in HOSTS:
        result = subprocess.run(
            [
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "--retry",
                "2",
                "--max-time",
                "450",
                "--max-filesize",
                "390000000",
                f"https://{host}/resources/12/test-clean.tar.gz",
                "-o",
                str(archive),
            ]
        )
        if result.returncode == 0 and media.digest(archive) == ARCHIVE:
            return archive
    raise ValueError("No mirror provided the pinned test-clean archive")


def stage(folder):
    folder.mkdir(parents=True, exist_ok=False)
    archive = fetch(folder)
    labels = {}
    with tarfile.open(archive, "r|gz") as src:
        for file in src:
            if file.isfile() and file.name.endswith(".trans.txt"):
                for line in src.extractfile(file).read().decode("utf8").splitlines():
                    key, text = line.split(" ", 1)
                    assert key not in labels
                    labels[key] = canonical(text).split()
    selected = select(labels)
    assert len(selected) == TOTAL and all(labels[k] for k in selected)
    with tarfile.open(archive, "r|gz") as src:
        for file in src:
            name = Path(file.name)
            if file.isfile() and name.suffix == ".flac" and name.stem in selected:
                with (folder / name.name).open("xb") as out:
                    out.write(src.extractfile(file).read())
    assert len(list(folder.glob("*.flac"))) == TOTAL
    (folder / "references.json").write_text(json.dumps({k: labels[k] for k in selected}))
    if errors := models.install(["speech"]):
        raise ValueError("Speech setup failed for " + ", ".join(errors))


def mux(folder, key):
    target = folder / (key + ".mkv")
    subprocess.run(
        media.command()
        + [
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x243044:s=320x180:r=10",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "flac",
            "-i",
            str(folder / (key + ".flac")),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "1",
            "-c:a",
            "copy",
            "-shortest",
            "-map_metadata",
            "-1",
            str(target),
        ],
        check=True,
    )
    return target


def scores(rows):
    nwords = sum(r["words"] for r in rows)
    edits = sum(r["edits"] for r in rows)
    totals = dict(
        reference_tokens=nwords,
        edits=edits,
        token_error_rate=division(edits, nwords),
        identical_replay=sum(r["same_ids"] for r in rows),
        speakers=len({r["id"].split("-")[0] for r in rows}),
    )
    for kind in ("single", "joined"):
        gold = reported = correct = 0
        for r in rows:
            refs, hits = set(r["reference"]), set(r[kind])
            gold += len(refs)
            reported += len(hits)
            correct += len(refs & hits)
        totals[kind] = dict(
            hits=correct,
            references=gold,
            returned=reported,
            precision=division(correct, reported),
            recall=division(correct, gold),
        )
    return totals


def verify(data):
    rows = data["rows"]
    assert data["archive_sha256"] == ARCHIVE
    assert len(rows) == len({r["id"] for r in rows}) == TOTAL
    assert len({r["source"] for r in rows}) == TOTAL
    assert select([r["id"] for r in rows]) == [r["id"] for r in rows]
    assert data["scores"] == scores(rows) and data["scores"]["speakers"] == 40
    for i, r in enumerate(rows):
        assert i in r["reference"] and r["words"] >= r["query_length"] >= 1
        for group in ("single", "joined", "reference"):
            assert sorted(set(r[group])) == r[group]
            assert all(0 <= v < TOTAL for v in r[group])
        assert bool(r["intervals"]) == (i in r["joined"])
        assert all(0 <= a < b <= t for a, b, t in r["intervals"])
        assert 0 <= r["gap_ms"] <= r["duration_ms"]


def run(folder):
    labels = json.loads((folder / "references.json").read_text())
    keys = list(labels)
    files = [mux(folder, k) for k in keys]
    db = Project(folder / "project")
    rows = []
    with Monitor() as rss:
        model = models.Models(["speech"])
        model.net("speech")
        observed = []
        for key, path in zip(keys, files, strict=True):
            start = time.perf_counter()
            sid = db.index(path, models=model, chunk_ms=2700)
            elapsed = time.perf_counter() - start
            spoken = list(db.facts(sid, ["speech"]))
            observed.append(spoken)
            tokens = [w for f in spoken for w in canonical(f.text).split()]
            rows.append(
                dict(
                    id=key,
                    source=sid,
                    words=len(labels[key]),
                    edits=edit_distance(labels[key], tokens),
                    index_s=round(elapsed, 6),
                    duration_ms=db.row(sid)["duration"],
                )
            )
        index = {r["source"]: i for i, r in enumerate(rows)}
        for i, row in enumerate(rows):
            phrase = middle(labels[row["id"]])
            words = " ".join(phrase)
            rule = Rule.parse(dict(steps=[dict(lane="speech", text=words)]))
            start = time.perf_counter()
            results = db.search(rule, limit=10000)
            query = time.perf_counter() - start
            assert not results["truncated"] and len(results["sources"]) == TOTAL
            row["query_s"] = round(query, 6)
            row["query_length"] = len(phrase)
            row["reference"] = [
                j for j, key in enumerate(keys) if " " + words + " " in " " + " ".join(labels[key]) + " "
            ]
            row["single"] = [
                j for j, fs in enumerate(observed) if any(rule.steps[0].match(f) is not None for f in fs)
            ]
            row["joined"] = sorted({index[h["source"]] for h in results["matches"]})
            mine = [h for h in results["matches"] if h["source"] == row["source"]]
            row["intervals"] = [[h["start"], h["end"], h["decision"]] for h in mine]
            row["gap_ms"] = next(d["gap_ms"] for d in results["sources"] if d["id"] == row["source"])
            stream = replay(files[i], rule, source=row["source"], models=model, retain=500)
            row["same_ids"] = [h["id"] for h in mine] == [h["id"] for h in stream["events"]]
            if i % 20 == 19:
                print("speech queries completed", i + 1, flush=True)
        resources = rss.info()
    data = dict(
        archive_sha256=ARCHIVE,
        rows=rows,
        scores=scores(rows),
        resources=resources,
        versions={k: version(k) for k in ("sherpa-onnx", "numpy", "imageio-ffmpeg")},
    )
    verify(data)
    (folder / "measurements.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data["scores"]), flush=True)
    for part in chunks(data):
        print(json.dumps(part, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "run"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    (stage if args.mode == "prepare" else run)(args.folder)
