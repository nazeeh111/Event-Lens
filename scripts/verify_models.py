"""Smoke all five real CPU inference paths. No source images are bundled."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import socket
import sys
import traceback
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from eventlens import media, models
from eventlens.fixture import trial
from eventlens.live import replay
from eventlens.project import Project
from eventlens.rules import Rule, canonical
from eventlens.service import Service


def report(data):
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    print(payload, flush=True)
    if os.getenv("GITHUB_ACTIONS"):
        print("::notice title=Event Lens verification::" + payload.replace("%", "%25"), flush=True)


def block_network():
    def check(name, args):
        if name == "socket.connect" and args[0].family in (socket.AF_INET, socket.AF_INET6):
            raise AssertionError("Unexpected network connection during local inference")

    sys.addaudithook(check)


def check_multiple(folder, photo, sign, cpu, project):
    """Order object recognition before OCR, using the same local file on replay."""
    # A separate generated recording puts two visually distinct states in
    # consecutive three-second intervals. It never leaves the test runner.
    target = folder / "object-text.mp4"
    for idx, image in enumerate((photo, sign)):
        ImageOps.pad(image, (640, 360), color="white").save(folder / f"cell-{idx}.png")
    media.encode(
        [
            "-framerate",
            "1/3",
            "-start_number",
            "0",
            "-i",
            str(folder / "cell-%d.png"),
            "-vf",
            "fps=10",
            "-t",
            "6",
        ],
        target,
    )
    sid = project.index(target, models=cpu, chunk_ms=1450)
    rule = Rule.parse("object:dog then text:READY within 5 seconds")
    all_sources = project.search(rule)
    evidence = [(f.lane, f.text[:40], f.start) for f in project.facts(sid, ["object", "text"])]
    report(dict(ordered_visual=evidence[:12], matches=all_sources["count"]))
    assert len(all_sources["sources"]) == 2 and all_sources["complete"]
    assert all_sources["count"] == 1 and all_sources["matches"][0]["source"] == sid
    assert not project.search(Rule.parse("text:READY then object:dog within 5 seconds"), sid)["count"]
    live = replay(target, rule, models=models.Models(["object", "text"]), source=sid)
    assert live["alerts"] == 1 and live["events"][0]["id"] == all_sources["matches"][0]["id"]
    app = Service(project.root)
    try:
        query = dict(source=sid, rule="a dog in the snow")
        rows = app.control("candidates", query)
        assert rows and rows[0]["evidence"][0]["start"] < 3000
        response = app.control("ask", dict(rule=rule.json(), question="Why did it match?"))
        assert [c["lane"] for c in response["citations"]] == ["object", "text"]
        report(
            dict(
                two_sources=True,
                ordered_replay=live["alerts"],
                candidate=rows[0]["evidence"][0]["start"],
                citations=len(response["citations"]),
            )
        )
    finally:
        app.shutdown()


def verify(folder, image=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    block_network()
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
    enabled = models.available()
    report(
        dict(
            os=platform.system(),
            enabled=enabled,
            tokenizer=media.digest(models.model_dir() / "tokenizer.json"),
            versions={
                name: importlib.metadata.version(name)
                for name in (
                    "sherpa-onnx",
                    "rapidocr-onnxruntime",
                    "onnxruntime",
                    "tokenizers",
                    "numpy",
                    "imageio-ffmpeg",
                )
            },
        )
    )
    assert set(enabled) == set(models.ARTIFACTS)
    cpu = models.Models(enabled)
    raw = Path(models.__file__).with_name("decoy.wav")
    with wave.open(str(raw)) as f:
        samples = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32) / 32768
    end = round(len(samples) / 16)
    facts = list(cpu.audio(samples, 0, end)) + list(cpu.finish(end))
    report(dict(audio=[f.public() for f in facts]))
    assert any(f.lane == "speech" and f.text.strip() for f in facts)
    assert any(f.lane == "sound" for f in facts)
    picture = Image.new("RGB", (640, 320), "white")
    ImageDraw.Draw(picture).text(
        (36, 72), "READY 42", font=ImageFont.load_default(size=86), fill="black"
    )
    tags = list(cpu.video(picture, 0, 0))
    report(dict(visual=[f.public() for f in tags]))
    assert any(f.lane == "text" and "ready" in f.text.lower() for f in tags)
    query = cpu.compile(
        Rule.parse({"steps": [dict(lane="scene", text="a printed sign", threshold=0.0)]})
    )
    assert any(query.steps[0].match(f) is not None for f in tags)
    if image:
        photo = Image.open(image).convert("RGB")
        items = list(cpu.video(photo, 1000, 1000))
        report(dict(objects=[f.public() for f in items if f.lane == "object"]))
        assert any(f.lane == "object" and f.text == "dog" for f in items)
    video = folder / "offline.mp4"
    trial(video)
    project = Project(folder / "desk")
    source = project.index(video, models=cpu)
    rule = Rule.parse("tone then flash")
    saved = project.search(rule, source)
    assert saved["complete"] and saved["count"] == 1
    assert project.search(Rule.parse("tone then flash within 5 seconds"), source)["count"] == 2
    speech = list(project.facts(source, ["speech"]))
    report(dict(speech=[f.public() for f in speech]))
    assert speech
    assert (
        project.search(Rule.parse(dict(steps=[dict(lane="speech", text=speech[0].text)])))["count"] >= 1
    )
    # Check retrieval over what the recognizer actually returned, independently
    # of whether the transcript is faithful to the spoken script.
    words = {s.start: canonical(s.text).split() for s in speech}
    if words.get(8000) and words.get(12000):
        phrase = " ".join((words[8000][-1], words[12000][0]))
        spoken_rule = Rule.parse({"steps": [{"lane": "speech", "text": phrase}]})
        held = project.search(spoken_rule, source)
        voiced = replay(video, spoken_rule, source=source, models=models.Models(["speech"]))
        assert [e["id"] for e in held["matches"]] == [e["id"] for e in voiced["events"]]
        assert any(
            e["evidence"][0].get("boundary") == 12000 and e["decision"] >= 16000
            for e in voiced["events"]
        )
        print("Located adjacent recognized words across 12 seconds on disk and in replay", flush=True)
    else:
        print("No adjacent recognized words spanning 12 seconds", flush=True)
    stream = replay(video, rule, evidence=folder / "clips")
    assert stream["alerts"] == 1 and stream["events"][0]["playable"]
    out = media.export(video, 500, 4000, folder / "range.mp4")
    assert media.probe(out)["duration"] >= 3400
    if image:
        check_multiple(folder, photo, picture, cpu, project)
    report(
        dict(
            os=platform.system(),
            channels=cpu.profile,
            ok=True,
            saved=saved["count"],
            alert=stream["alerts"],
            time_ms=saved["analyzed_ms"],
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--photo")
    args = p.parse_args()
    try:
        verify(args.folder, args.photo)
    except Exception as err:
        report(
            dict(
                failure=type(err).__name__,
                at=traceback.extract_tb(err.__traceback__)[-1].lineno,
                detail=str(err).split("?")[0][-350:],
            )
        )
        raise
