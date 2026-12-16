"""Encode and actually decode a long low-rate file. Keep stress data local."""

import argparse
import json
import platform
import sys
import threading
import time
from pathlib import Path

import psutil

from eventlens import media
from eventlens.fixture import trial
from eventlens.project import Project
from eventlens.rules import Rule


class Monitor:
    def __init__(self):
        self.stop = threading.Event()
        self.proc = psutil.Process()
        self.peak = self.own = 0
        self.started = time.monotonic()

    def run(self):
        while not self.stop.wait(0.2):
            try:
                mine = self.proc.memory_info().rss
                rss = mine
                for p in self.proc.children(recursive=True):
                    try:
                        rss += p.memory_info().rss
                    except psutil.Error:
                        pass
                self.peak = max(self.peak, rss)
                self.own = max(self.own, mine)
            except (psutil.Error, PermissionError):
                self.own = max(self.own, self.proc.memory_info().rss)

    def __enter__(self):
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()

    def info(self):
        return {
            "peak_process_rss": self.own,
            "sampled_tree_rss": self.peak or None,
            "elapsed_s": round(time.monotonic() - self.started, 4),
        }


def stress(folder, seconds, fps):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    seed = folder / "seed.mp4"
    if not seed.exists():
        trial(seed, seed=7, fps=fps)
    path = folder / f"loop-{seconds}-{fps}.mp4"
    if not path.exists():
        # Loop a short encoded signal fixture. Re-encode just the audio once so
        # AAC encoder padding cannot create a gap at every loop point.
        media.sp.run(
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
                str(path),
            ],
            check=True,
        )
    info = media.probe(path)
    print("input", info, flush=True)
    project = Project(folder / "index")
    log = []

    def report(p):
        log.append(p)
        if len(log) % 5 == 1 or p.get("complete"):
            print(p, m.info(), flush=True)

    with Monitor() as m:
        t0 = time.monotonic()
        sid = project.index(path, chunk_ms=30000, progress=report)
        stats = m.info()
        stats["index_s"] = round(time.monotonic() - t0, 5)
    result = project.search(Rule.parse("tone then flash"), sid=sid)
    stats.update(
        media=info,
        platform=platform.system(),
        architecture=platform.machine(),
        python=sys.version.split()[0],
        source=sid,
        bytes=path.stat().st_size,
        profile="signal",
        matches=result["count"],
        coverage=result["sources"][0],
        commits=len(log),
        reused=bool(log[-1].get("reused")),
        speed_x=round(info["duration"] / 1000 / stats["index_s"], 4),
    )
    print(json.dumps(stats, indent=2), flush=True)
    (folder / "endurance.json").write_text(json.dumps(stats, indent=2) + "\n")
    assert result["sources"][0]["frames"] > seconds * fps * 0.98
    assert info["duration"] >= seconds * 1000 - 200
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--seconds", type=int, default=7200)
    p.add_argument("--fps", type=int, default=4)
    args = p.parse_args()
    stress(args.folder, args.seconds, args.fps)
