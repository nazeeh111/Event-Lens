"""Reassemble public result records emitted by score_public, then rescore."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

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
    for report in data["summary"]:
        cases = [
            c for c in data["cases"] if (c["method"], c["task"]) == (report["method"], report["task"])
        ]
        if not cases or report["metrics"] != summary(cases):
            raise ValueError("Cannot reproduce the published scores")
    if len(data["indexes"]) != 4 or len({c["name"] for c in data["cases"]}) != 7:
        raise ValueError("Incomplete set of recordings or queries")


def collect(records):
    heading = [row for row in records if "system" in row]
    totals = [row for row in records if "summary" in row]
    if len(heading) != 1 or len(totals) != 1:
        raise ValueError("Job failed or the report was incomplete")
    parts = sorted([r for r in records if "part" in r], key=lambda r: r["part"])
    data = dict(heading[0], **totals[0], cases=[case for part in parts for case in part["cases"]])
    validate(data)
    return data


def main():
    p = argparse.ArgumentParser()
    p.add_argument("check", type=int)
    p.add_argument("out", type=Path)
    p.add_argument("--from-jsonl", type=Path)
    p.add_argument("--repo", default="nazeeh111/Event-Lens")
    args = p.parse_args()
    if args.from_jsonl:
        lines = args.from_jsonl.read_text().splitlines()
    else:
        lines = subprocess.check_output(
            [
                "gh",
                "api",
                f"repos/{args.repo}/check-runs/{args.check}/annotations",
                "--jq",
                '.[]|select(.title=="Public evaluation")|.message',
            ],
            text=True,
        ).splitlines()
    data = collect([json.loads(line) for line in lines if line.strip()])
    data["job_id"] = args.check
    args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(args.out, data["system"], len(data["cases"]), "verified cases")


if __name__ == "__main__":
    main()
