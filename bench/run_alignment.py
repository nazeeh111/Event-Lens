"""Change playback pace in three sections and substitute one real scene."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import numpy as np

from eventlens import media
from eventlens.alignment import compare
from eventlens.project import Project

from .charades import chunks
from .public_data import MOMENT, VIDEO, get

SEED = "e847dbe79219afc6d70225117684a7e03563e1580b6f455ece13f89747cb5a50"
# First second, last second, output seconds per input second.
PARTS = ((0, 18, 1.5), (18, 24, 0.5), (24, 36, 0.5), (36, 60, 1.25))


def expected(t):
    return sum(min(max(0, t - a * 1000), (b - a) * 1000) * scale for a, b, scale in PARTS)


def encode(seed, destination, *, changed=False, original=False):
    parts = []
    for i, (start, end, stretch) in enumerate(PARTS):
        if i == 2 and changed:
            start, end = 90, 102
        factor = 1.0 if original else stretch
        parts.append(f"[0:v]trim=start={start}:end={end},setpts={factor}*(PTS-STARTPTS)[v{i}]")
    parts.append("[v0][v1][v2][v3]concat=n=4:v=1:a=0,fps=12,scale=480:270,setsar=1[out]")
    media.encode(
        media.local(seed)
        + ["-filter_complex_threads", "1", "-filter_complex", ";".join(parts), "-map", "[out]", "-an"],
        destination,
    )


def score(clean, changed):
    for data in [clean, changed]:
        path = data["path"]
        assert path and all(p["a"] <= q["a"] and p["b"] <= q["b"] for p, q in zip(path, path[1:]))
        if witness := data["divergence"]:
            points = [witness[k] for k in ("shared", "first", "through")]
            assert all(pt in path for pt in points)
            assert points[0]["distance"] <= data["threshold"] * 0.6 + 1e-5
            assert points[1]["distance"] >= data["threshold"] - 1e-5
            interval = path[path.index(points[1]) : path.index(points[2]) + 1]
            assert min(len({p[k] for p in interval}) for k in ("a", "b")) >= 3
    errors = [abs(expected(p["a"]) - p["b"]) for p in clean["path"]]
    first = changed["divergence"]["first"] if changed["divergence"] else None
    delta = [first["a"] - 24000, first["b"] - int(expected(24000))] if first else None
    return dict(
        unchanged_alert=clean["divergence"] is not None,
        median_path_error_ms=round(statistics.median(errors), 3),
        p95_path_error_ms=round(float(np.percentile(errors, 95)), 3),
        first=first,
        delta_ms=delta,
        within_one_second=bool(delta and max(map(abs, delta)) <= 1000),
    )


def run(folder, source_file=None):
    folder.mkdir(parents=True, exist_ok=False)
    if source_file is None:
        seed = get(
            f"jayleicn/moment_detr/{MOMENT}/run_on_video/example/{VIDEO}.mp4", folder / "seed.mp4", SEED
        )
    else:
        if media.digest(source_file) != SEED:
            raise ValueError("The supplied recording differs from the public example")
        seed = source_file
    source, control, different = [folder / (n + ".mp4") for n in ("reference", "retimed", "different")]
    encode(seed, source, original=True)
    encode(seed, control)
    encode(seed, different, changed=True)
    project = Project(folder / "project")
    files = [source, control, different]
    ids = [project.index(p, chunk_ms=3150) for p in files]
    clean, changed = (compare(project, ids[0], sid) for sid in ids[1:])
    seeks = []
    for result, other in ((clean, control), (changed, different)):
        if not result["divergence"]:
            continue
        for cue in ("shared", "first", "through"):
            w = result["divergence"][cue]
            for side, path in (("a", source), ("b", other)):
                assert media.thumbnail(path, w[side]).startswith(b"\xff\xd8")
                seeks.append([path.stem, w[side]])
    data = dict(
        seed=SEED,
        media=[media.probe(p) for p in files],
        control=clean,
        changed=changed,
        readable=seeks,
        results=score(clean, changed),
    )
    (folder / "alignment.json").write_text(json.dumps(data, indent=2) + "\n")
    print("Alignment", json.dumps(data["results"]), flush=True)
    for block in chunks(data):
        print(json.dumps(block, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument(
        "--input", type=Path, help="Use a previously downloaded copy of the pinned example"
    )
    parsed = args.parse_args()
    run(parsed.folder, parsed.input)
