"""Public retrieval comparison. Only this outer scorer receives the answer intervals."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
import time
import traceback
from importlib import metadata
from pathlib import Path

from eventlens import media

from . import charades
from .endurance import Monitor
from .public_data import prepare
from .scoring import summary


def output(record):
    data = json.dumps(record, separators=(",", ":"), allow_nan=False)
    print(data, flush=True)
    if os.getenv("GITHUB_ACTIONS"):
        print("::notice title=Public evaluation::" + data.replace("%", "%25"), flush=True)


def assess(predictions, truth):
    for case in predictions:
        case["truth"] = truth[case["name"]]
        if case.get("citation_ms") is not None:
            case["evidence"] = [any(a <= t < b for a, b in case["truth"]) for t in case["citation_ms"]]
    return predictions


def timer(func):
    start = time.perf_counter()
    out = func()
    return out, round(time.perf_counter() - start, 6)


def run(method, root, assets, dataset="pilot"):
    corpus = None
    if dataset == "charades":
        items, truth, corpus = charades.prepare(assets)
        output(dict(ready=corpus["split"], queries=len(items), labels_sha256=corpus["labels_sha256"]))
    else:
        items, truth = prepare(assets)
    if method == "lens":
        from .systems import Indexed as Method
    elif method == "vidxp":
        from .systems import VidXP as Method
    elif method == "action":
        from .systems import Action as Method
    elif method == "qwen":
        from .systems import Qwen as Method
    elif method == "control":
        from .systems import PromptControl as Method
    elif method == "native":
        from .systems import Native as Method
    else:
        raise ValueError("Unknown method")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    cases = []
    with Monitor() as monitor:
        system, setup = timer(lambda: Method(root))
        indexes = []
        for path in dict.fromkeys(x["path"] for x in items):
            tasks = [item for item in items if item["path"] == path]
            info = media.probe(path)
            index, index_s = timer(lambda: system.index(path))
            indexes.append(
                dict(
                    file=path.name,
                    seconds=index_s if index else None,
                    duration_ms=info["duration"],
                    audio=info["audio"],
                    details=index,
                )
            )
            print(json.dumps(dict(method=method, index=indexes[-1])), flush=True)
            for item in tasks:
                for variant in system.variants(item):
                    start = time.perf_counter()
                    pred, tags = system.search(item, variant)
                    query_s = time.perf_counter() - start
                    if pred:
                        first = media.thumbnail(path, int(pred[0][0]))
                        assert first.startswith(b"\xff\xd8")
                        first_frame = round(time.perf_counter() - start, 6)
                    else:
                        first_frame = None
                    cases.append(
                        dict(
                            diagnostic=getattr(system, "diagnostic", None),
                            name=item["name"],
                            method=variant,
                            task=item["task"],
                            predictions=pred,
                            citation_ms=tags,
                            query_s=round(query_s, 6),
                            first_frame_s=first_frame,
                        )
                    )
        timings = monitor.info()
    assess(cases, truth)
    reports = []
    for task, variant in sorted(set((x["task"], x["method"]) for x in cases)):
        subset = [c for c in cases if c["method"] == variant and c["task"] == task]
        reports.append(dict(method=variant, task=task, metrics=summary(subset)))

    outcome = dict(
        versions={
            dist.metadata["Name"]: dist.version
            for dist in metadata.distributions()
            if dist.metadata.get("Name", "").lower()
            in {
                "vidxp",
                "opencv-python-headless",
                "transformers",
                "torch",
                "tokenizers",
                "sherpa-onnx",
                "onnxruntime",
                "imageio-ffmpeg",
                "numpy",
                "pillow",
                "av",
                "chromadb",
            }
        },
        system=method,
        platform=platform.system(),
        python=sys.version.split()[0],
        setup_s=setup,
        indexes=indexes,
        resources=timings,
        cases=cases,
        summary=reports,
    )
    if corpus:
        outcome["corpus"] = corpus
        for part in charades.chunks(outcome):
            output(part)
    else:
        output({k: v for k, v in outcome.items() if k not in ("cases", "summary")})
        for i in range(0, len(cases), 3):
            output(dict(part=i, cases=cases[i : i + 3]))
    output(dict(summary=reports))
    (root / "result.json").write_text(json.dumps(outcome, indent=2) + "\n")
    return outcome


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("method", choices=["lens", "vidxp", "action", "native", "qwen", "control"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--assets", type=Path, default=Path(".work/public"))
    parser.add_argument("--dataset", choices=["pilot", "charades"], default="pilot")
    args = parser.parse_args()
    try:
        run(args.method, args.folder, args.assets, args.dataset)
    except Exception as exc:
        tb = traceback.extract_tb(exc.__traceback__)
        output(
            dict(
                failed=args.method,
                exception=type(exc).__name__,
                frames=[f"{Path(s.filename).name}@{s.lineno}" for s in tb[-6:]],
                error=re.sub(r"https?://[^\s]+", "[URL]", str(exc))[-600:],
            )
        )
        raise
