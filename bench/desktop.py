"""Collect only measurements from completed real desktop installer jobs."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def get(repo, route):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{route}"], text=True))


def collect(repo, run):
    jobs = get(repo, f"actions/runs/{run}/jobs")["jobs"]
    data = []
    for job in jobs:
        if not job["name"].startswith("install ("):
            continue
        if job["conclusion"] != "success":
            raise ValueError(f"Installer job {job['id']} has not passed")
        notes = get(repo, f"check-runs/{job['id']}/annotations")
        desktop = [n["message"] for n in notes if n["title"] == "Desktop verification"]
        cpu = [json.loads(n["message"]) for n in notes if n["title"] == "Event Lens verification"]
        versions = next(n for n in cpu if "versions" in n)
        inference = next(n for n in cpu if n.get("ok") is True)
        if not any("paced replay and two clips passed" in m for m in desktop):
            raise ValueError("Incomplete playback or replay check")

        def time_mark(key):
            return round(float(next(n[len(key) :] for n in desktop if n.startswith(key))))

        data.append(
            dict(
                os=versions["os"],
                revision=job["head_sha"],
                run=run,
                job=job["id"],
                sample_to_canplay_ms=time_mark("Sample click to first canplay ms "),
                second_to_seeked_ms=time_mark("Second match click to seeked ms "),
                webm=any("webm fallback true" in m.lower() for m in desktop),
                models=versions["enabled"],
                versions=versions["versions"],
                ms=inference["time_ms"],
                matches=inference["saved"],
                alerts=inference["alert"],
                probes=[
                    x["name"]
                    for x in job["steps"]
                    if x["conclusion"] == "success"
                    and (
                        "Exercise the desktop" in x["name"]
                        or "after setup" in x["name"]
                        or "network" in x["name"]
                    )
                ],
            )
        )
    if {r["os"] for r in data} != {"Darwin", "Linux", "Windows"} or len(
        {r["revision"] for r in data}
    ) != 1:
        raise ValueError("Expected the same revision on three systems")
    return sorted(data, key=lambda d: d["os"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run", type=int)
    p.add_argument("output", type=Path)
    p.add_argument("--repo", default="nazeeh111/Event-Lens")
    args = p.parse_args()
    rows = collect(args.repo, args.run)
    args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")
    for row in rows:
        print(row["os"], row["sample_to_canplay_ms"], row["second_to_seeked_ms"], row["webm"])
