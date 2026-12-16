"""Pinned inputs. Download explicitly for reproduction, never during local app use."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.request import urlopen

from eventlens import media

MOMENT = "b7e553ac3b0c898ee6b85e03ee507c064eab89ca"
CV = "8044e5099303044e14312b13557c0da98a379bee"
VIDEO = "RoripwjYFp8_60.0_210.0"
TRACKS = {
    "david": (
        "55da2df86a3e3bce934ebed5a3ff4c60dcf2e5ac",
        "187349b35909821c6161e56e4f2f3301e65f7bb6",
        300,
    ),
    "dudek": ("2f9d6839d6727540fac34093809776ecb8e1667b", "09da9a5ea5f24addeb9b0744047eb4e96aeb4ae0", 1),
    "faceocc2": (
        "a4fab139ca5a5ae04ef785bf77dc7ab8cf11f9f6",
        "d626f5c9517778b760d8180b2233997b3064e306",
        1,
    ),
}


def get(url, path, expected):
    if not path.exists():
        with urlopen("https://raw.githubusercontent.com/" + url, timeout=90) as response:
            path.write_bytes(response.read(16000000))
    data = path.read_bytes()
    actual = (
        hashlib.sha256(data).hexdigest()
        if len(expected) == 64
        else hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    )
    if actual != expected:
        raise ValueError("Wrong content for " + path.name)
    return path


def combine(cells):
    out = []
    for t in sorted(set(cells)):
        if out and out[-1][1] == t:
            out[-1][1] = t + 1000
        else:
            out.append([t, t + 1000])
    return out


def dimensions(path):
    text = subprocess.run(media.command() + media.local(path), capture_output=True).stderr.decode(
        errors="replace"
    )
    match = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})(?:[ ,]|$)", text)
    if not match:
        raise ValueError("No video geometry")
    return int(match[1]), int(match[2])


def boxes(path):
    return [
        tuple(float(x) for x in line.split(","))
        for line in path.read_text().splitlines()
        if line.strip()
    ]


def prepare(folder):
    root = Path(folder)
    root.mkdir(exist_ok=True, parents=True)
    base = f"jayleicn/moment_detr/{MOMENT}/"
    # Separate the query from temporal labels before inference.
    video = get(
        base + "run_on_video/example/" + VIDEO + ".mp4",
        root / "video.mp4",
        "e847dbe79219afc6d70225117684a7e03563e1580b6f455ece13f89747cb5a50",
    )
    label = get(
        base + "data/highlight_val_release.jsonl",
        root / "val_release.jsonl",
        "f668a1eaea156ec5315e14718999cea043a8cf948d3cafbd8e8d655318c3cd02",
    )
    rows = [json.loads(line) for line in label.read_text(encoding="utf8").splitlines() if VIDEO in line]
    assert len(rows) == 1 and rows[0]["vid"] == VIDEO
    items = [dict(name="qv", path=video, query=rows[0]["query"], task="description", duration=150000)]
    truth = {"qv": [[round(1000 * x) for x in w] for w in rows[0]["relevant_windows"]]}
    for seq, (file_id, annotation_id, start) in TRACKS.items():
        prefix = f"opencv/opencv_extra/{CV}/testdata/cv/tracking/{seq}/"
        path = get(prefix + "data/" + seq + ".webm", root / (seq + ".webm"), file_id)
        gt = get(prefix + "gt.txt", root / (seq + ".txt"), annotation_id)
        info = media.probe(path)
        w, h = dimensions(path)
        rects = boxes(gt)
        fps = info["fps"]
        count = round(info["duration"] * fps / 1000)
        skip = start - 1
        if abs(count - len(rects)) <= 2:
            skip = 0
        if abs(count - skip - len(rects)) > 3:
            raise ValueError(f"Cannot align boxes in {seq}, got {count} frames vs {len(rects)} boxes")
        if skip:
            trim = root / (seq + "-trim.mp4")
            if not trim.is_file():
                media.export(path, round(skip * 1000 / fps), info["duration"], trim)
            path = trim
        duration = int(len(rects) / fps) * 1000
        for direction, sign in (("right", 1), ("left", -1)):
            name = f"{seq}-{direction}"
            items.append(
                dict(
                    name=name,
                    path=path,
                    task="motion",
                    duration=duration,
                    query="a person moving to the " + direction,
                    direction=direction,
                )
            )
            cells = []
            for ms in range(0, duration, 1000):
                a = rects[round(ms / 1000 * fps)]
                b = rects[round((ms / 1000 + 1) * fps) - 1]
                if len(a) != 4 or len(b) != 4 or a[2] <= 0 or b[2] <= 0:
                    raise ValueError("Missing external box")
                if sign * (b[0] + b[2] / 2 - a[0] - a[2] / 2) >= 0.05 * w:
                    cells.append(ms)
            truth[name] = combine(cells)
        print(
            dict(video=seq, geometry=(w, h), fps=fps, frames=count, boxes=len(rects), skip=skip),
            flush=True,
        )
    return items, truth


if __name__ == "__main__":
    import sys

    jobs, _ = prepare(sys.argv[1])
    print(len(jobs), "public queries ready")
