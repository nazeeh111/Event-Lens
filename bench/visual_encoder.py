"""Paired CPU visual encoder test, independent of the first 138 recordings."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import time
import traceback
from importlib.metadata import version
from pathlib import Path

import numpy as np
from PIL import Image

from eventlens import media, models
from eventlens.project import Project
from eventlens.rules import Fact, pack_vector

from .charades import LABELS_SHA, SPLIT, digest, fetch, inputs
from .endurance import Monitor
from .scoring import summary

ARCHIVE = "86857f45f73792d5d313680ddbe95608d510b3dc2316cddb8eeca95adbe8e950"
LABELS = "fab341679c20b0917173dcffffde367a71113fe63f3a645558cef2ebfbfefb55"
REVISION = "dedd1e35000301332db9d8d769b3c0f9d5af72ad"
BASE = f"https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/{REVISION}/"
NETWORKS = {
    "onnx/text_model_int8.onnx": "3a0603d3a00c05a80a6ded4743c16aaac7b1e62cdcc7e362e7ce418659b96400",
    "onnx/vision_model_int8.onnx": "0dd31785a2713f1113ef2272472165c69d580473dae38d7b47568ac587795e70",
    "tokenizer.json": "cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322",
}
N = 128


def notice(text):
    print(text, flush=True)
    if os.getenv("GITHUB_ACTIONS"):
        print("::notice title=Encoder check::" + text.replace("%", "%25").replace("\n", " "), flush=True)


def split(excluded, source, count=N):
    """One first-listed query per file. Selection hashes names before reading labels."""
    import hashlib

    choices = {}
    for row, line in enumerate(source):
        meta, query = line.split("##", 1)
        name, a, b = meta.split()
        if name not in excluded:
            choices.setdefault(name, (row, a, b, query.strip()))
    names = sorted(choices, key=lambda name: hashlib.sha256(("Event Lens v1 " + name).encode()).digest())
    if len(names) < count:
        raise ValueError("Insufficient previously unused videos")
    return [(name, *choices[name]) for name in names[:count]]


def prepare(root):
    root.mkdir(exist_ok=False, parents=True)
    prior = fetch(root, SPLIT + ".csv", 100000, LABELS_SHA)
    with prior.open(encoding="utf-8-sig") as fp:
        excluded = {r["video"].removesuffix(".mp4") for r in csv.DictReader(fp)}
    assert len(excluded) == 138
    labels = fetch(root, "charades_sta_test.txt", 500000, LABELS)
    rows = split(excluded, labels.read_text(encoding="utf8").splitlines())
    csv_path = root / "holdout.csv"
    with csv_path.open("w", newline="", encoding="utf8") as fp:
        writer = csv.writer(fp)
        writer.writerow(("video", "start", "end", "query"))
        for name, _, a, b, q in rows:
            writer.writerow((name, a, b, q))
    archive = fetch(root, "videos.zip", 6900000000, ARCHIVE)
    items, truth = inputs(csv_path, archive, root)
    for item, (_, row, *_) in zip(items, rows):
        item["annotation_row"] = row
        item["path"] = str(item["path"])
    (root / "prepared.json").write_text(
        json.dumps(dict(items=items, labels=digest(labels), truth=truth))
    )
    notice(f"Prepared {len(rows)} disjoint files. Labels SHA-256 {digest(labels)}")
    if errors := models.install(["scene"]):
        raise ValueError("CLIP model setup failed " + str(errors))
    for name, expected in NETWORKS.items():
        p = root / Path(name).name
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "--retry",
                "3",
                "--max-time",
                "400",
                "--max-filesize",
                "300000000",
                BASE + name,
                "-o",
                str(p),
            ],
            check=True,
        )
        if digest(p) != expected:
            raise ValueError("Wrong digest for " + name)
    alt = Second(root)
    alt.text_vector("a person walking")
    assert list(alt.video(Image.new("RGB", (320, 180), "blue"), 0, 0))


class Second:
    """Offline SigLIP2 for the same project index and relative-ranking API."""

    profile = "signal+scene"

    def __init__(self, root):
        from tokenizers import Tokenizer

        self.tokens = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.text = models.session(root / "text_model_int8.onnx")
        self.vision = models.session(root / "vision_model_int8.onnx")
        for net in (self.vision, self.text):
            notice(
                "Inputs "
                + str([(n.name, n.shape) for n in net.get_inputs()])
                + " outputs "
                + str([(n.name, n.shape) for n in net.get_outputs()])
            )

    def text_vector(self, text):
        ids = self.tokens.encode(text.strip().lower(), add_special_tokens=False).ids[:63]
        end = self.tokens.token_to_id("<eos>")
        pad = self.tokens.token_to_id("<pad>")
        if end is None or pad is None:
            raise ValueError("Unknown tokenizer special IDs")
        ids.append(end)
        mask = [1] * len(ids) + [0] * (64 - len(ids))
        ids += [pad] * (64 - len(ids))
        return self.encode(
            self.text,
            input_ids=np.asarray([ids], dtype=np.int64),
            attention_mask=np.asarray([mask], dtype=np.int64),
        )

    def encode(self, net, **kw):
        values = net.run(None, {n.name: kw[n.name] for n in net.get_inputs()})
        pooled = next(x for x in values if x.ndim == 2 and x.shape == (1, 768))
        return pack_vector(pooled[0])

    def video(self, image, t, now):
        img = image.resize((224, 224), Image.Resampling.BICUBIC)
        x = np.asarray(img, dtype=np.float32) / 127.5 - 1.0
        v = self.encode(self.vision, pixel_values=np.ascontiguousarray(x.transpose(2, 0, 1)[None]))
        yield Fact("scene", "visual description", t, t, now, vector=v)

    def reset(self):
        pass

    def watermark(self):
        return 10**12

    def audio(self, *args):
        return ()

    def finish(self, now):
        return ()


def assess(method, root):
    data = json.loads((root / "prepared.json").read_text())
    project = Project(root / method)
    rows = []
    with Monitor() as resources:
        start = time.perf_counter()
        encoder = Second(root) if method == "siglip2" else models.Models(["scene"])
        encoder.text_vector("a person walking")
        if method == "clip":
            encoder.net("vision")
        setup = time.perf_counter() - start
        for item in data["items"]:
            path = Path(item["path"])
            start = time.perf_counter()
            sid = project.index(path, models=encoder)
            built = time.perf_counter() - start
            start = time.perf_counter()
            pred, tags = project.rank_visual(sid, encoder.text_vector(item["query"]), item["duration"])
            query = time.perf_counter() - start
            ready = None
            if pred:
                assert media.thumbnail(path, pred[0][0])[:2] == b"\xff\xd8"
                ready = round(time.perf_counter() - start, 6)
            r = dict(
                file=path.name,
                source=sid,
                annotation_row=item["annotation_row"],
                duration_ms=item["duration"],
                predictions=pred,
                citation_ms=tags,
                query_s=round(query, 6),
                index_s=round(built, 6),
                first_frame_s=ready,
            )
            rows.append(r)
            if len(rows) % 10 == 0:
                print("processed", len(rows), resources.info(), flush=True)
        stats = resources.info()
    for entry, item in zip(rows, data["items"]):
        gold = data["truth"][item["name"]]
        entry["truth"] = gold
        entry["evidence"] = [any(a <= t < b for a, b in gold) for t in entry["citation_ms"]]
        print("Paired observation " + json.dumps(entry, separators=(",", ":")), flush=True)
    result = dict(
        encoder=method,
        labels_sha256=data["labels"],
        archive_sha256=ARCHIVE,
        setup_s=round(setup, 6),
        index_s=round(sum(r["index_s"] for r in rows), 6),
        versions={k: version(k) for k in ("onnxruntime", "tokenizers", "imageio-ffmpeg", "pillow")},
        resources=stats,
        metrics=summary(rows),
    )
    notice(json.dumps(result, separators=(",", ":")))
    (root / f"{method}-results.json").write_text(json.dumps(dict(result, cases=rows), indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("method", choices=["prepare", "clip", "siglip2"])
    p.add_argument("root", type=Path)
    args = p.parse_args()
    try:
        prepare(args.root) if args.method == "prepare" else assess(args.method, args.root)
    except Exception as error:
        safe = re.sub(r"https?://\S+", "[url]", str(error))[-500:]
        notice(
            str(type(error).__name__)
            + " "
            + str(
                [
                    f"{Path(x.filename).name}@{x.lineno}"
                    for x in traceback.extract_tb(error.__traceback__)[-5:]
                ]
            )
            + " "
            + safe
        )
        raise
