"""Offline, interrupted and resumed, all five models on a multi-hour public loop."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

from eventlens import media, models
from eventlens.project import Project
from eventlens.rules import Rule

from .endurance import Monitor
from .public_data import MOMENT, VIDEO, get


def stage(root):
    root.mkdir(exist_ok=False, parents=True)
    get(
        f"jayleicn/moment_detr/{MOMENT}/run_on_video/example/{VIDEO}.mp4",
        root / "seed.mp4",
        "e847dbe79219afc6d70225117684a7e03563e1580b6f455ece13f89747cb5a50",
    )
    errors = models.install()
    if errors:
        raise ValueError("Model setup failed for " + ", ".join(errors))


def repeat(seed, path, seconds):
    if path.exists():
        raise FileExistsError("Use a fresh output directory")
    subprocess.run(
        media.command()
        + [
            "-v",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(seed),
            "-t",
            str(seconds),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-af",
            "aresample=async=1:first_pts=0",
            "-movflags",
            "+faststart",
            "-map_metadata",
            "-1",
            str(path),
        ],
        check=True,
    )


def exercise(root, seconds=7200, *, channels=None):
    seed, path = root / "seed.mp4", root / "repeated.mp4"
    repeat(seed, path, seconds)
    src = media.probe(path)
    if not src["audio"] or src["duration"] < seconds * 1000 - 500:
        raise ValueError("The loop did not have the requested duration or soundtrack")
    print("source", src, flush=True)
    profile = list(models.ARTIFACTS) if channels is None else channels
    database = root / "project"
    signal = Rule.parse("tone then flash")
    cached = []
    cut = False

    def report(item):
        nonlocal cut
        cached.append(item)
        cut = item["through"] >= seconds * 500
        if len(cached) % 10 == 1:
            print("commit", len(cached), item["through"], monitor.info(), flush=True)

    with Monitor() as monitor:
        start = time.perf_counter()
        db = Project(database)
        sid = db.index(
            path,
            models=models.Models(profile) if profile else None,
            progress=report,
            chunk_ms=min(30000, seconds * 100),
            cancel=lambda: cut,
        )
        first = time.perf_counter() - start
        partial = db.search(signal, sid)
        point = db.row(sid)["checkpoint"]
        assert not partial["complete"] and partial["sources"][0]["status"] == "paused"
        print("pause", point, round(first, 3), flush=True)
        checkpoint_count = len(cached)
        # Discard both the Python database and model instances. Only the saved
        # project can carry information between the two index calls.
        db = Project(database)
        t = time.perf_counter()
        assert (
            db.index(
                path,
                models=models.Models(profile) if profile else None,
                progress=report,
                chunk_ms=min(30000, seconds * 100),
            )
            == sid
        )
        second = time.perf_counter() - t
        size = monitor.info()
    assert cached[checkpoint_count]["through"] > point
    assert not any(item.get("reused") for item in cached)
    result = db.search(signal, sid)
    row = result["sources"][0]
    assert row["status"] == "ready"
    with db.connect() as conn:
        counts = dict(
            conn.execute("SELECT lane,count(*) FROM facts WHERE source=? GROUP BY lane", (sid,))
        )
        dup = conn.execute(
            """SELECT count(*) FROM (
          SELECT start, lane, text FROM facts WHERE source=? AND lane IN ('frame','scene','speech')
          GROUP BY start,lane,text HAVING count(*)>1)""",
            (sid,),
        ).fetchone()[0]
    assert not dup, "Duplicate keyframes, scene or speech rows at a resume point"
    assert row["frames"] >= seconds * src["fps"] * 0.97
    t = time.perf_counter()
    assert media.thumbnail(path, point + 1000)[:2] == b"\xff\xd8"
    seek = time.perf_counter() - t
    stats = dict(
        platform=platform.system(),
        architecture=platform.machine(),
        python=sys.version.split()[0],
        seed=media.digest(seed),
        source=sid,
        bytes=path.stat().st_size,
        media=src,
        profile=row["profile"],
        coverage=row,
        counts=counts,
        paused_ms=point,
        partial_analyzed_ms=partial["analyzed_ms"],
        first_s=round(first, 4),
        resumed_s=round(second, 4),
        index_s=round(first + second, 4),
        speed_x=round(src["duration"] / 1000 / (first + second), 4),
        resources=size,
        commits=len(cached),
        db_bytes=db.db.stat().st_size,
        duplicate_rows=dup,
        frame_seek_s=round(seek, 4),
    )
    (root / "long-result.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats), flush=True)
    if os.getenv("GITHUB_ACTIONS"):
        print(
            "::notice title=Long video::" + json.dumps(stats, separators=(",", ":")).replace("%", "%25")
        )
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--stage", action="store_true")
    args = p.parse_args()
    try:
        if args.stage:
            stage(args.root)
        else:
            exercise(args.root)
    except Exception as e:
        if os.getenv("GITHUB_ACTIONS"):
            print(
                "::error title=Long video failure::"
                + re.sub(r"https?://\S+", "[url]", str(e)).replace("\n", " ")[-500:]
            )
        raise
