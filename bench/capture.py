"""Paced input through the desktop capture protocol, without touching any devices."""

from __future__ import annotations

import argparse
import base64
import json
import platform
import sys
import time
from pathlib import Path

from eventlens import media
from eventlens.fixture import trial
from eventlens.service import Service

from .endurance import Monitor as RSS


def summarize(numbers):
    import numpy as np

    return (
        {
            key: round(float(np.percentile(numbers, p)), 3)
            for key, p in (("p50", 50), ("p95", 95), ("max", 100))
        }
        if numbers
        else None
    )


def prepare(folder):
    video = folder / "source.mp4"
    plan = trial(video, seed=4, fps=10)
    cycle = plan["duration"]
    packets = []
    for p in media.packets(video):
        if p.ready > cycle or (p.kind == "audio" and len(p.data) != 1600):
            continue
        data = media.jpeg(p.data) if p.kind == "video" else p.data
        packets.append(
            dict(kind=p.kind, start=p.start, ready=p.ready, data=base64.b64encode(data).decode())
        )
    assert len([p for p in packets if p["kind"] == "audio"]) == cycle // 50
    assert len([p for p in packets if p["kind"] == "video"]) == cycle // 100
    return packets, plan


def exercise(folder, seconds, limit_ms=1500, post=2000):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    data, plan = prepare(folder)
    cycle = plan["duration"]
    span = seconds * 1000
    app = Service(folder / "desk")
    rule = json.loads(Path("examples/tone-flash.json").read_text())
    rule["post_ms"] = post
    preview = app.control("preview", dict(rule=rule, mode="camera", audio=True, retain=5))
    assert preview["ready"]
    status = app.control("start", dict(preview=preview["preview"], confirmed=True))
    source = status["source"]
    frames = []
    for base in range(0, span, cycle):
        if base + plan["flash"][0] < span:
            frames.append(base + plan["flash"][0])
    alerts = {}
    pending = set()
    print(dict(seconds=seconds, packets=len(data), period_ms=cycle, expected=len(frames)), flush=True)
    with RSS() as resources:
        started = time.monotonic()
        app.monitor.wall_start = started

        def elapsed():
            return (time.monotonic() - started) * 1000

        def track(record):
            alerts[record["id"]] = dict(
                trigger=record["evidence"][-1]["start"],
                issued=round(elapsed(), 3),
                media_delay=record["delay_ms"],
                wall_delay=record["wall_delay_ms"],
            )
            pending.add(record["id"])

        app.monitor.notify = track
        pos = 0
        lag_samples = []
        report_at = 60000
        skipped = 0
        total = 0
        for end in range(100, span + 1, 100):
            if elapsed() < end:
                time.sleep(max(0, (end - elapsed()) / 1000))
            elapsed_ms = round(elapsed())
            batch = []
            while True:
                repeat, i = divmod(pos, len(data))
                shift = repeat * cycle
                packet = data[i]
                if shift + packet["ready"] > end:
                    break
                total += 1
                pos += 1
                if elapsed_ms - end > limit_ms:
                    skipped += 1
                else:
                    batch.append(
                        dict(packet, start=shift + packet["start"], ready=shift + packet["ready"])
                    )
            if not batch:
                continue
            request = dict(
                source=source,
                packets=batch,
                sent=end,
                dropped=skipped,
                resume=max(status["through_ms"], batch[0]["start"]),
            )
            # Include serialization at the capture transport boundary.
            status = app.control("push", json.loads(json.dumps(request)))
            skipped = 0
            lag_samples.append(max(0, elapsed() - end))
            for ident in list(pending):
                if (app.captures / (ident + ".mp4")).is_file():
                    alerts[ident]["first_file_ms"] = round(elapsed() - alerts[ident]["trigger"], 3)
                    pending.remove(ident)
            if end >= report_at:
                print(end, status["alerts"], status["dropped_packets"], resources.info(), flush=True)
                report_at += 60000
        if skipped:
            app.monitor.gap(status["through_ms"], span, "capture overload at end", skipped)
        status = app.control("stop", {})["live"]
        stop = elapsed()
        measured = resources.info()
    unmatched = frames.copy()
    false = 0
    for a in alerts.values():
        if a["trigger"] in unmatched:
            unmatched.remove(a["trigger"])
        else:
            false += 1
    received = len(alerts)
    tp = received - false
    result = dict(
        simulated=True,
        transport="in-process JSON JPEG + PCM",
        video_fps=10,
        hardware=platform.machine(),
        platform=platform.system(),
        python=sys.version.split()[0],
        period_ms=cycle,
        source_ms=span,
        wall_ms=round(stop, 3),
        offered_packets=total,
        delivered_frames=status["frames"],
        delivered_audio_ms=round(status["samples"] / 16),
        dropped_packets=status["dropped_packets"],
        gaps=status["gap_count"],
        dropped_ms=status["dropped_ms"],
        dropped_fraction=round(status["dropped_ms"] / span, 6),
        peak_backlog_ms=status["peak_backlog_ms"],
        backlog_ms=summarize(lag_samples),
        matched=tp,
        false_alerts=false,
        missed=len(unmatched),
        precision=tp / received if received else None,
        recall=tp / len(frames) if frames else None,
        false_alerts_per_source_hour=false * 3600000 / span,
        alert_delay_from_decidable_ms=summarize([a["issued"] - a["trigger"] for a in alerts.values()]),
        first_mp4_file_ms=summarize(
            [a["first_file_ms"] for a in alerts.values() if "first_file_ms" in a]
        ),
        max_retained=status["retention"],
        retained=status["retained"],
        first_files_observed=sum("first_file_ms" in a for a in alerts.values()),
        coalesced_writes=status["coalesced_writes"],
        evidence_errors=status["evidence_errors"],
        resources=measured,
    )
    (folder / "alerts.json").write_text(json.dumps(list(alerts.values()), indent=2) + "\n")
    (folder / "capture.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result), flush=True)
    assert status["retained"] <= 5 and len(list(app.captures.glob("*.mp4"))) <= 5
    for event in status["events"]:
        if event.get("playable"):
            assert media.probe(app.captures / (event["id"] + ".mp4"))["duration"] > 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--seconds", type=int, default=3600)
    args = p.parse_args()
    exercise(args.folder, args.seconds)
