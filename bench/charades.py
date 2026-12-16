"""External test split. Only the evaluator sees the reference times."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path

from eventlens import media

SHA = "64f4545c5c6d15e0983ca50d7af0ec3282b79e33"
LABELS_SHA = "1ad4fbe39e819761c7b456fb30650ed8a2f3cd64b38e1043fdf2066e1ca8911e"
BUNDLE_SHA = "434b2388e356342c3cda766bdda810d48413fadd2235ff63cd65a9a54d025808"
ROOT = f"https://huggingface.co/datasets/jwnt4/charades-sta-test/resolve/{SHA}/"
SPLIT = "charades-sta-test-small"


def digest(path):
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def fetch(root, name, limit, expected=None):
    target = root / name
    if not target.is_file():
        part = root / (name + ".part")
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "4",
                "--max-time",
                "600",
                "--proto",
                "=https",
                "--max-filesize",
                str(limit),
                ROOT + name,
                "-o",
                str(part),
            ],
            check=True,
        )
        if expected and digest(part) != expected:
            raise ValueError(f"Unexpected hash for {name}")
        part.replace(target)
    elif expected and digest(target) != expected:
        raise ValueError(f"Unexpected hash for {name}")
    return target


def inputs(annotations, bundle, root):
    """Extract only named MP4 bytes, without trusting archive paths or permissions."""
    records = []
    truth = {}
    sources = {}
    with annotations.open(encoding="utf-8-sig", newline="") as fp, zipfile.ZipFile(bundle) as archive:
        names = {}
        for member in archive.infolist():
            stem = Path(member.filename).name
            if re.fullmatch(r"[a-zA-Z0-9]{5}\.mp4", stem):
                if stem in names or member.file_size > 110 * 1024**2:
                    raise ValueError("Invalid or duplicate input")
                names[stem] = member
        for row, data in enumerate(csv.DictReader(fp)):
            file = data["video"].strip().removesuffix(".mp4") + ".mp4"
            if file not in names:
                raise ValueError(f"Unlinked input for row {row}")
            path = root / file
            if file not in sources:
                # Use only bytes from the pinned archive, even when reusing a cache.
                with archive.open(names[file]) as source, path.open("wb") as dest:
                    shutil.copyfileobj(source, dest)
                sources[file] = media.probe(path)["duration"]
            start, end = (round(float(data[k]) * 1000) for k in ("start", "end"))
            if not (0 <= start < end):
                raise ValueError(f"Invalid event duration on row {row}")
            key = f"sta-{row:03d}"
            records.append(
                dict(
                    name=key,
                    path=path,
                    query=data["query"].strip(),
                    task="description",
                    duration=sources[file],
                )
            )
            truth[key] = [[start, end]]
    return records, truth


def prepare(folder):
    root = Path(folder) / SPLIT
    root.mkdir(exist_ok=True, parents=True)
    annotations = fetch(root, SPLIT + ".csv", 100_000, LABELS_SHA)
    bundle = fetch(root, "videos_small.zip", 750_000_000, BUNDLE_SHA)
    records, truth = inputs(annotations, bundle, root)
    if len(records) != 150 or len({r["path"] for r in records}) != 138:
        raise ValueError("The published 150-query split was incomplete")
    return (
        records,
        truth,
        dict(
            split=SPLIT,
            revision=SHA,
            labels_sha256=digest(annotations),
            videos_sha256=BUNDLE_SHA,
            videos={r["name"]: r["path"].name for r in records},
        ),
    )


def chunks(outcome):
    """A compressed, checksummed copy of numeric results for the check log."""
    raw = json.dumps(outcome, separators=(",", ":"), allow_nan=False).encode("utf8")
    data = base64.b64encode(zlib.compress(raw, level=9)).decode("ascii")
    size = max(6000, (len(data) + 6) // 7)
    checksum = hashlib.sha256(raw).hexdigest()
    for index in range(0, len(data), size):
        yield dict(digest=checksum, offset=index, block=data[index : index + size])


def unpack(rows):
    ordered = sorted(rows, key=lambda r: r["offset"])
    encoded = ""
    for row in ordered:
        if row["offset"] != len(encoded):
            raise ValueError("Missing or overlapping result block")
        encoded += row["block"]
    raw = zlib.decompress(base64.b64decode(encoded, validate=True))
    if {r["digest"] for r in ordered} != {hashlib.sha256(raw).hexdigest()}:
        raise ValueError("Result checksum mismatch")
    return json.loads(raw)
