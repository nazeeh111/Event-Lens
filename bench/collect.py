"""Reassemble public result records emitted by score_public, then rescore."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from . import charades
from .scoring import summary


def validate(data):
    seen = set()
    for case in data["cases"]:
        key = (case["method"], case["name"])
        if key in seen:
            raise ValueError("Duplicate query result")
        seen.add(key)
        if case.get("citation_ms") is not None and len(case["citation_ms"]) != len(case["predictions"]):
            raise ValueError("Missing candidate citation")
        if case.get("citation_ms") is not None and case.get("evidence") != [
            any(a <= t < b for a, b in case["truth"]) for t in case["citation_ms"]
        ]:
            raise ValueError("Incorrect citation support")
    if {(c["method"], c["task"]) for c in data["cases"]} != {
        (s["method"], s["task"]) for s in data["summary"]
    }:
        raise ValueError("Incomplete summary")
    for report in data["summary"]:
        cases = [
            c for c in data["cases"] if (c["method"], c["task"]) == (report["method"], report["task"])
        ]
        if not cases or report["metrics"] != summary(cases):
            raise ValueError("Cannot reproduce the published scores")
    if data.get("corpus"):
        corpus = data["corpus"]
        if (
            corpus["split"] != charades.SPLIT
            or corpus["revision"] != charades.SHA
            or corpus["videos_sha256"] != charades.BUNDLE_SHA
            or corpus["labels_sha256"] != charades.LABELS_SHA
        ):
            raise ValueError("Unpinned benchmark inputs")
        expected = {f"sta-{i:03d}" for i in range(150)}
        files = {i["file"] for i in data["indexes"]}
        if (
            set(corpus["videos"]) != expected
            or len(files) != 138
            or len(data["indexes"]) != 138
            or files != set(corpus["videos"].values())
        ):
            raise ValueError("Incomplete Charades split")
        variants = {s["method"] for s in data["summary"]}
        if seen != {(method, query) for method in variants for query in expected}:
            raise ValueError("Incomplete method on test set")
    elif len(data["indexes"]) != 4 or len({c["name"] for c in data["cases"]}) != 7:
        raise ValueError("Incomplete set of recordings or queries")


def qualify(data):
    """Preserve older one-second transcript bins without treating them as evidence."""
    changed = False
    for case in data["cases"]:
        if case["method"] == "transcript" and case.get("citation_ms") is not None:
            case["score_bins_ms"] = case["citation_ms"]
            case["citation_ms"] = None
            case.pop("evidence", None)
            changed = True
    if changed:
        for item in data["summary"]:
            if item["method"] == "transcript":
                item["metrics"] = summary(
                    [
                        c
                        for c in data["cases"]
                        if c["method"] == "transcript" and c["task"] == item["task"]
                    ]
                )
    validate(data)
    return data


def collect(records):
    if blocks := [row for row in records if "block" in row]:
        data = charades.unpack(blocks)
        validate(data)
        return qualify(data)
    heading = [row for row in records if "system" in row]
    totals = [row for row in records if "summary" in row]
    if len(heading) != 1 or len(totals) != 1:
        raise ValueError("Job failed or the report was incomplete")
    parts = sorted([r for r in records if "part" in r], key=lambda r: r["part"])
    data = dict(heading[0], **totals[0], cases=[case for part in parts for case in part["cases"]])
    validate(data)
    return qualify(data)


def log_blocks(text):
    # The annotations endpoint may truncate a long message at 4 KiB.
    # The evaluator also emits each unabridged block on its own log line.
    pattern = r'^\S+Z\s+(\{"digest":"[0-9a-f]{64}","offset":\d+,"block":"[A-Za-z0-9+/=]+"\})\s*$'
    return [json.loads(m) for m in re.findall(pattern, text, re.MULTILINE)]


def get_records(repo, check):
    base = f"repos/{repo}"
    lines = subprocess.check_output(
        [
            "gh",
            "api",
            f"{base}/check-runs/{check}/annotations",
            "--jq",
            '.[]|select(.title=="Public evaluation")|.message',
        ],
        text=True,
    ).splitlines()
    try:
        return [json.loads(line) for line in lines if line.strip()]
    except json.JSONDecodeError:
        logs = subprocess.check_output(["gh", "api", f"{base}/actions/jobs/{check}/logs"], text=True)
        return log_blocks(logs)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("check", type=int)
    p.add_argument("out", type=Path)
    p.add_argument("--from-jsonl", type=Path)
    p.add_argument("--repo", default="nazeeh111/Event-Lens")
    args = p.parse_args()
    if args.from_jsonl:
        lines = args.from_jsonl.read_text().splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
    else:
        records = get_records(args.repo, args.check)
    data = collect(records)
    data["job_id"] = args.check
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(args.out, data["system"], len(data["cases"]), "verified cases")


if __name__ == "__main__":
    main()
