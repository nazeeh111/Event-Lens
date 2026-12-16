"""Audit decoder behavior on a fixed external corpus without reading scoring output."""

from __future__ import annotations

import json
from pathlib import Path

from eventlens import media

from . import charades
from .score_public import output


def audit(path):
    result = {}
    for lane in ("audio", "video"):
        info = media.probe(path)
        if lane == "audio" and not info["audio"]:
            continue
        end = count = missed = overlaps = worst = 0
        examples = []
        for t, data in media._raw(path, lane, 0, 18, 32):
            count += 1
            delta = t - end
            if delta < -2:
                overlaps += 1
                worst = max(worst, -delta)
                if len(examples) < 4:
                    examples.append([count, round(end, 3), t, len(data)])
            elif delta > (5 if lane == "audio" else 350):
                missed += 1
            end = t + (len(data) / 32 if lane == "audio" else 0)
        result[lane] = dict(
            count=count, gaps=missed, overlaps=overlaps, worst_ms=worst, examples=examples
        )
    return result


def main():
    items, _, _ = charades.prepare(Path(".work/public"))
    report = {}
    for path in dict.fromkeys(x["path"] for x in items):
        report[path.name] = audit(path)
    output(
        dict(
            audited=len(report),
            anomalous={
                name: {lane: row for lane, row in stats.items() if row["overlaps"]}
                for name, stats in report.items()
                if any(row["overlaps"] for row in stats.values())
            },
        )
    )
    root = Path("results")
    root.mkdir(exist_ok=True)
    (root / "timestamps.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
