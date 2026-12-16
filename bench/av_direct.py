"""Direct joint audio/video control on identical bytes to the indexed and replay arms."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import time
import traceback
from importlib.metadata import version
from pathlib import Path

import numpy as np

from eventlens import media

from .endurance import Monitor
from .scoring import summary
from .systems import parse_native
from .temporal import aggregate
from .temporal import run as run_temporal

MODEL = "google/gemma-4-E2B-it"
REVISION = "4adf15748de9e1a0097b6274cee9c15836c41c37"
# Two original trials and four additional rates below the 30-second audio limit.
PLAN = [
    (1, 1.0, 0, 20, 2100),
    (4, 1.0, 0, 20, 2100),
    (37, 0.87, 133, 24, 2750),
    (41, 1.19, 611, 30, 1100),
    (43, 1.77, 57, 25, 900),
    (47, 2.49, 770, 24, 735),
]
QUESTION = (
    "This video and soundtrack start together and last {duration:g} seconds. "
    "Locate each brief high-pitched tone followed by a bright full-screen flash within {limit:g} seconds. "
    "Ignore speech describing the event, flashes before tones, and flashes outside the limit. "
    "Return only a JSON list of [tone onset, flash onset] pairs in decimal seconds. "
    "If absent return []."
)


def decode(path):
    """Full continuous waveform and all frames. No timestamp or semantic feature extraction."""

    def raw(flags):
        return subprocess.check_output(
            media.command() + ["-v", "error"] + media.local(path) + flags + ["pipe:1"]
        )

    samples = np.frombuffer(
        raw(["-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le"]), "<f4"
    ).copy()
    pixels = np.frombuffer(
        raw(["-map", "0:V:0", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo"]), "u1"
    )
    return samples, pixels.reshape(-1, 360, 640, 3)


def log(obj):
    body = json.dumps(obj, separators=(",", ":"), allow_nan=False)
    print(body, flush=True)
    if os.getenv("GITHUB_ACTIONS"):
        print("::notice title=Audio video control::" + body.replace("%", "%25"), flush=True)


class Direct:
    def __init__(self):
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        torch.set_num_threads(3)
        torch.manual_seed(0)
        self.processor = AutoProcessor.from_pretrained(MODEL, revision=REVISION)
        self.model = AutoModelForMultimodalLM.from_pretrained(
            MODEL,
            revision=REVISION,
            device_map={"": "cpu"},
            dtype=torch.bfloat16,
            use_safetensors=True,
        ).eval()

    def analyze(self, path, window_ms):
        """Only the raw file, its duration and the user's timing limit are supplied."""
        import torch
        from transformers.video_utils import VideoMetadata

        t = time.perf_counter()
        info = media.probe(path)
        samples, frames = decode(path)
        if not 0 < len(samples) <= 30 * 16000:
            raise ValueError("Audio outside the model limit")
        prompt = QUESTION.format(duration=info["duration"] / 1000, limit=window_ms / 1000)
        messages = [
            dict(
                role="user",
                content=[dict(type="video"), dict(type="text", text=prompt), dict(type="audio")],
            )
        ]
        proc = self.processor
        text = proc.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        metadata = VideoMetadata(
            total_num_frames=len(frames), fps=info["fps"], duration=len(frames) / info["fps"]
        )
        inputs = proc(
            text=text,
            videos=[frames],
            audio=[samples],
            sampling_rate=16000,
            video_metadata=[metadata],
            num_frames=32,
            do_sample_frames=True,
            return_tensors="pt",
        )
        shapes = {k: list(v.shape) for k, v in inputs.items() if torch.is_tensor(v)}
        if not any("video" in k and "pixel" in k for k in shapes) or "input_features" not in shapes:
            raise ValueError(f"Missing joint processor inputs {shapes}")
        print("Native model inputs", shapes, flush=True)
        del samples, frames
        tokens = inputs.input_ids.shape[1]
        with torch.inference_mode():
            generated = self.model.generate(
                **inputs.to(dtype=torch.bfloat16), do_sample=False, max_new_tokens=96
            )
        out = proc.decode(generated[0, tokens:], skip_special_tokens=True)
        pred = parse_native(out, info["duration"])
        query_s = time.perf_counter() - t
        first = None
        if pred:
            assert media.thumbnail(path, pred[0][0])[:2] == b"\xff\xd8"
            first = round(time.perf_counter() - t, 5)
        return dict(
            predictions=pred,
            response=out,
            shapes=shapes,
            query_s=round(query_s, 5),
            first_frame_s=first,
        )


def verify(data):
    rows = data["rows"]
    assert len(rows) == len(PLAN) * 2
    assert {(r["signal"]["seed"], r["signal"]["window_ms"]) for r in rows} == {
        (s, w) for s, *_ in PLAN for w in (2000, 5000)
    }
    assert aggregate([r["signal"] for r in rows]) == data["signal"]
    assert (
        summary([dict(truth=r["signal"]["truth"], predictions=r["direct"]["predictions"]) for r in rows])
        == data["native"]
    )
    for r in rows:
        assert r["direct"]["predictions"] == parse_native(
            r["direct"]["response"], r["signal"]["duration_ms"]
        )
        assert r["direct"]["shapes"]["input_features"]
        assert r["direct"]["shapes"]["pixel_values_videos"][0] == 32


def run(root):
    signal = run_temporal(root, PLAN)
    tests = json.loads((root / "cases.json").read_text())
    responses = []
    with Monitor() as resources:
        start = time.perf_counter()
        model = Direct()
        setup = round(time.perf_counter() - start, 5)
        for row in tests:
            path = root / f"trial-{row['seed']}.mp4"
            assert row["source"] == media.digest(path)
            observation = dict(signal=row, direct=model.analyze(path, row["window_ms"]))
            responses.append(observation)
            line = json.dumps(observation, separators=(",", ":"), allow_nan=False)
            with (root / "responses.jsonl").open("a", encoding="utf8") as saved:
                print(line, file=saved)
            print("Native result " + line, flush=True)
        usage = resources.info()
    direct = summary(
        [dict(truth=r["signal"]["truth"], predictions=r["direct"]["predictions"]) for r in responses]
    )
    header = dict(
        model=MODEL,
        revision=REVISION,
        platform=platform.system(),
        prompt=QUESTION,
        resources=usage,
        setup_s=setup,
        native=direct,
        signal=signal,
        versions={k: version(k) for k in ("transformers", "torch", "numpy", "imageio-ffmpeg")},
    )
    data = dict(header, rows=responses)
    verify(data)
    (root / "av.json").write_text(json.dumps(data, indent=2) + "\n")
    log(header)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    try:
        run(p.parse_args().root)
    except Exception as error:
        log(
            dict(
                failure=type(error).__name__,
                at=[
                    f"{Path(x.filename).name}@{x.lineno}"
                    for x in traceback.extract_tb(error.__traceback__)[-6:]
                ],
                detail=re.sub(r"https?://\S+", "[url]", str(error))[-650:],
            )
        )
        raise
