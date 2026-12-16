"""Operate the desktop's capture, AudioWorklet, IPC and recorder with generated input only."""

import argparse
import json
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import webview

from bench.endurance import Monitor
from eventlens import media
from eventlens.server import Server


def run(cycles):
    assert 1 <= cycles <= 180
    with (
        Monitor() as resources,
        tempfile.TemporaryDirectory() as d,
        Server(Path(d) / "desk").launch() as server,
    ):
        duration = 20 * cycles
        win = webview.create_window(
            "Event Lens generated camera test", server.url, width=1300, height=870
        )
        result = []
        events = []

        def read(expression):
            raw = win.run_js(expression)
            if isinstance(raw, str):
                try:
                    return json.loads(raw)
                except ValueError:
                    pass
            return raw

        def wait(check, timeout=20):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if check():
                    return
                time.sleep(0.15)
            raise TimeoutError("Desktop step timed out")

        def jswait(expr, timeout=20):
            try:
                wait(lambda: read(expr), timeout)
            except TimeoutError as e:
                raise TimeoutError(expr) from e

        def click(name):
            read(f"document.getElementById('{name}').click()")

        def operate():
            try:
                jswait("document.querySelectorAll('#steps .step').length===2")
                read(f"window.lensCycles={cycles}")
                injected = read(Path(__file__).with_name("generated_stream.js").read_text())
                if injected is not True:
                    raise RuntimeError("Missing generated media devices. No capture will start")
                click("toLive")
                read(
                    "document.getElementById('captureMode').value='camera';document.getElementById('captureMode').dispatchEvent(new Event('change'))"
                )
                read("document.getElementById('retain').value=5")
                click("preview")
                jswait("!document.getElementById('go').hidden")
                assert server.app.monitor is None and read("window.lensFixture.requests") == 0
                click("go")
                wait(lambda: server.app.monitor is not None)
                monitor = server.app.monitor
                monitor.notify = events.append
                tick = time.monotonic()
                checkpoint = 60000
                read("document.querySelector('[data-view=search]').click()")
                jswait("!document.getElementById('globalStop').hidden")
                while True:
                    stamp = read("Math.floor(window.lensFixture.elapsed*1000)")
                    if stamp >= duration * 1000 - 100:
                        break
                    if stamp >= checkpoint:
                        info = monitor.status()
                        print(
                            "Observed",
                            stamp,
                            info["alerts"],
                            info["gap_count"],
                            resources.info(),
                            flush=True,
                        )
                        checkpoint += 60000
                    if monitor.done or time.monotonic() - tick > duration + 30:
                        raise RuntimeError("Generated camera stalled")
                    time.sleep(0.25)
                click("globalStop")
                wait(lambda: server.app.monitor is None, 60)
                jswait("window.lensFixture.tracks.every(t=>t.readyState==='ended')")
                assert read("window.lensFixture.requests") == 1
                read("window.lensFixture.stop()")
                final = server.app.latest
                errors = []
                observed = []
                for item in events:
                    tone, flash = (f["start"] for f in item["evidence"])
                    k = round((flash - 4000) / 20000)
                    if (
                        abs(flash - 4000 - k * 20000) > 1500
                        or k not in range(cycles)
                        or k in observed
                        or abs(flash - tone - 1000) > 350
                    ):
                        errors.append([tone, flash])
                    else:
                        observed.append(k)
                clips = server.app.control("recordings", {})
                decoded = sum(
                    media.probe(server.app.video("clip", c["id"]))["duration"] > 0
                    for c in clips
                    if c["playable"]
                )
                metric = dict(
                    generated=True,
                    seconds=duration,
                    trials=cycles,
                    matched=len(observed),
                    missed=cycles - len(observed),
                    false_alerts=len(errors),
                    false_per_hour=round(len(errors) * 3600 / duration, 6),
                    frames=final["frames"],
                    audio_ms=final["samples"] // 16,
                    through_ms=final["through_ms"],
                    dropped_ms=final["dropped_ms"],
                    gap_count=final["gap_count"],
                    peak_backlog_ms=final["peak_backlog_ms"],
                    retained=final["retained"],
                    decoded=decoded,
                    alert_delay_ms=[
                        round(float(np.percentile([e["wall_delay_ms"] for e in events], p)), 3)
                        for p in (50, 95)
                    ]
                    if events
                    else [],
                    evidence_errors=final["evidence_errors"],
                    resources=resources.info(),
                    occurrences=[
                        [e["start"], e["end"], e["decision"], e["wall_delay_ms"]] for e in events
                    ],
                )
                Path("camera-result.json").write_text(json.dumps(metric, indent=2) + "\n")
                print(
                    "Generated observations " + json.dumps(metric["occurrences"], separators=(",", ":")),
                    flush=True,
                )
                print(
                    "::notice title=Generated capture::"
                    + json.dumps({k: v for k, v in metric.items() if k != "occurrences"}),
                    flush=True,
                )
                assert not errors and len(observed) > 0 and decoded == min(len(observed), 5)
                assert final["alerts"] == len(events) and final["evidence_errors"] == 0
                result.append(True)
            except Exception:
                traceback.print_exc()
                print(
                    read(
                        "JSON.stringify([window.lensFixture?.error,window.lensFixture?.clock?.state,window.lensFixture?.elapsed,document.getElementById('toast')?.textContent,document.getElementById('stats')?.innerText])"
                    )
                )
            finally:
                win.destroy()

        timer = threading.Timer(duration + 150, win.destroy)
        timer.daemon = True
        timer.start()
        try:
            webview.start(operate, private_mode=True, debug=False)
        finally:
            timer.cancel()
            server.shutdown()
        assert result, "Generated stream failed"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cycles", type=int, default=2)
    run(p.parse_args().cycles)
