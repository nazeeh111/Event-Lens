"""Optional inference. Only install() can access public model hosts."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tarfile
import tempfile
from dataclasses import replace
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image, ImageOps

from .media import digest
from .rules import FAST, Fact, pack_vector

SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
CLIP = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/d15189d7028b43f1d3e65039190477f6af591c2a/"
TOKENIZER_SHA = "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd"
ASR = "sherpa-onnx-whisper-tiny.en"
TAG = "sherpa-onnx-ced-tiny-audio-tagging-2024-04-19"
ARTIFACTS = {
    "speech": [
        (
            SHERPA + "asr-models/" + ASR + ".tar.bz2",
            "2bd6cf965c8bb3e068ef9fa2191387ee63a9dfa2a4e37582a8109641c20005dd",
            [
                ASR + "/" + n
                for n in ("tiny.en-encoder.int8.onnx", "tiny.en-decoder.int8.onnx", "tiny.en-tokens.txt")
            ],
        )
    ],
    "sound": [
        (
            SHERPA + "audio-tagging-models/" + TAG + ".tar.bz2",
            "84baf315b57d61aa69480c4fee878dab54cbc7be3e877db334e65d8b087e23c3",
            [TAG + "/model.int8.onnx", TAG + "/class_labels_indices.csv"],
        )
    ],
    "object": [
        (
            "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx",
            "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
            [],
        )
    ],
    "scene": [
        (
            CLIP + "onnx/vision_model_quantized.onnx",
            "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
            [],
        ),
        (
            CLIP + "onnx/text_model_quantized.onnx",
            "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
            [],
        ),
        (CLIP + "tokenizer.json", TOKENIZER_SHA, []),
    ],
    "text": [],  # RapidOCR's detection, angle and recognition weights are installed in its wheel.
}
DEPS = {
    "speech": ("sherpa_onnx",),
    "sound": ("sherpa_onnx",),
    "object": ("onnxruntime",),
    "scene": ("onnxruntime", "tokenizers"),
    "text": ("rapidocr_onnxruntime",),
}
OBJECTS = (
    "person|bicycle|car|motorcycle|airplane|bus|train|truck|boat|traffic light|fire hydrant|stop sign|"
    "parking meter|bench|bird|cat|dog|horse|sheep|cow|elephant|bear|zebra|giraffe|backpack|umbrella|handbag|"
    "tie|suitcase|frisbee|skis|snowboard|sports ball|kite|baseball bat|baseball glove|skateboard|surfboard|"
    "tennis racket|bottle|wine glass|cup|fork|knife|spoon|bowl|banana|apple|sandwich|orange|broccoli|carrot|"
    "hot dog|pizza|donut|cake|chair|couch|potted plant|bed|dining table|toilet|tv|laptop|mouse|remote|keyboard|"
    "cell phone|microwave|oven|toaster|sink|refrigerator|book|clock|vase|scissors|teddy bear|hair drier|"
    "toothbrush"
).split("|")


def data_dir():
    if root := os.getenv("EVENT_LENS_HOME"):
        return Path(root).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Event Lens"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Event Lens"
    return Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "event-lens"


def model_dir():
    return data_dir() / "models" / "v1"


def needed(channel):
    return [
        name
        for url, _, members in ARTIFACTS[channel]
        for name in ([Path(m).name for m in members] if members else [url.split("/")[-1]])
    ]


def ready(channel, root, deep=False):
    if not all(importlib.util.find_spec(dep) for dep in DEPS[channel]):
        return False
    return installed(channel, root, deep)


def installed(channel, root, deep=False):
    if not ARTIFACTS[channel]:
        return True
    try:
        record = json.loads((root / (channel + ".json")).read_text())
        # Earlier preview receipts already contain this exact pinned tokenizer.
        # Preserve those working installations without a second download.
        verified_old = (
            channel == "scene"
            and record["version"] == "fc03ad091786ca3a"
            and record["files"]["tokenizer.json"] == TOKENIZER_SHA
        )
        if record["version"] != signature(channel) and not verified_old:
            return False
        return all(
            (root / filename).is_file()
            and (not deep or digest(root / filename) == record["files"][filename])
            for filename in needed(channel)
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def signature(channel):
    return hashlib.sha256(json.dumps(ARTIFACTS[channel]).encode()).hexdigest()[:16]


def available(root=None):
    return [c for c in ARTIFACTS if ready(c, root or model_dir())]


def _fetch(url, sha, dest, cache=None):
    source = (Path(cache) / dest.name) if cache else None
    if source and source.is_file() and sha:
        shutil.copyfile(source, dest)
    else:
        with urlopen(
            Request(url, headers={"User-Agent": "event-lens-model-setup/1"}), timeout=90
        ) as response:
            if not response.geturl().startswith("https://"):
                raise ValueError("Model download switched to a non-HTTPS URL")
            with dest.open("xb") as out:
                while block := response.read(1024 * 512):
                    out.write(block)
                    if out.tell() > 240_000_000:
                        raise ValueError("Model file exceeds the setup limit")
    if sha and digest(dest) != sha:
        raise ValueError(f"Wrong digest for {dest.name}")
    if dest.name == "tokenizer.json":
        obj = json.loads(dest.read_text(encoding="utf8"))
        if not isinstance(obj.get("model", {}).get("vocab"), dict):
            raise ValueError("Invalid CLIP tokenizer")


def install(channels=None, *, root=None, cache=None, progress=None):
    """Download selected weights, check content and unpack only explicitly named regular files."""
    root = root or model_dir()
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    failures = {}
    for channel in channels or ARTIFACTS:
        if channel not in ARTIFACTS:
            raise ValueError("Unknown model")
        if progress:
            progress(channel)
        try:
            if not installed(channel, root, True):
                with tempfile.TemporaryDirectory() as d:
                    temp = Path(d)
                    for url, sha, members in ARTIFACTS[channel]:
                        dst = temp / url.split("/")[-1]
                        _fetch(url, sha, dst, cache)
                        if members:
                            with tarfile.open(dst, "r|bz2") as archive:
                                for member in archive:
                                    if member.name not in members or not member.isfile():
                                        continue
                                    with (
                                        archive.extractfile(member) as src,
                                        (temp / Path(member.name).name).open("xb") as out,
                                    ):
                                        shutil.copyfileobj(src, out)
                    hashes = {file: digest(temp / file) for file in needed(channel)}
                    for file in hashes:
                        atomic_copy(temp / file, root / file)
                    receipt = temp / (channel + ".json")
                    receipt.write_text(
                        json.dumps(dict(version=signature(channel), files=hashes), indent=2)
                    )
                    atomic_copy(receipt, root / receipt.name)
            if not ready(channel, root, True):
                raise RuntimeError("Weights present. Install event-lens[models] for the CPU runtime.")
        except Exception as exc:
            failures[channel] = str(exc)
    return failures


def atomic_copy(src, dest):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp, src.open("rb") as f:
        shutil.copyfileobj(f, temp)
    try:
        os.replace(temp.name, dest)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def local_runtime():
    import onnxruntime as ort

    ort.disable_telemetry_events()
    return ort


def session(model):
    ort = local_runtime()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    return ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])


def run_model(net, **params):
    return net.run(None, {i.name: params[i.name] for i in net.get_inputs()})[0]


def yolo_detections(net, image, threshold=0.38):
    # Official YOLOX-S export takes top-left letterboxed BGR in [0,255].
    size = 640
    im = ImageOps.contain(image, (size, size), method=Image.Resampling.BILINEAR)
    data = np.full((size, size, 3), 114, dtype=np.float32)
    data[: im.height, : im.width] = np.asarray(im)[:, :, ::-1]
    tensor = np.ascontiguousarray(data.transpose(2, 0, 1)[None])
    rows = net.run(None, {net.get_inputs()[0].name: tensor})[0][0]
    scores = np.max(rows[:, 4:5] * rows[:, 5:], axis=0)
    return [(OBJECTS[i], float(v)) for i, v in enumerate(scores) if v >= threshold]


class Models:
    """Session instances are per index/monitor job. Inference never downloads."""

    def __init__(self, channels, root=None):
        self.root = root or model_dir()
        self.channels = set(channels)
        self.profile = "+".join(["signal"] + sorted(self.channels))
        self.nets = {}
        for c in self.channels:
            if not ready(c, self.root, True):
                raise ValueError(f"{c} is unavailable. Run setup and retry.")
        self.reset()

    def reset(self):
        self.samples = []
        self.begin = None
        self.received = 0
        self.last_ready = -1
        self.previous = None

    def net(self, key):
        if key in self.nets:
            return self.nets[key]
        root = self.root
        if key in ("sound", "speech"):
            import sherpa_onnx as so

            if key == "speech":
                net = so.OfflineRecognizer.from_whisper(
                    encoder=str(root / "tiny.en-encoder.int8.onnx"),
                    decoder=str(root / "tiny.en-decoder.int8.onnx"),
                    tokens=str(root / "tiny.en-tokens.txt"),
                    num_threads=2,
                    provider="cpu",
                    debug=False,
                )
            else:
                config = so.AudioTaggingConfig(
                    model=so.AudioTaggingModelConfig(
                        ced=str(root / "model.int8.onnx"), num_threads=2, provider="cpu", debug=False
                    ),
                    labels=str(root / "class_labels_indices.csv"),
                    top_k=5,
                )
                if not config.validate():
                    raise ValueError("Invalid CED configuration")
                net = so.AudioTagging(config)
        elif key == "text":
            local_runtime()
            from rapidocr_onnxruntime import RapidOCR

            net = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        elif key == "tokens":
            from tokenizers import Tokenizer

            net = Tokenizer.from_file(str(root / "tokenizer.json"))
        elif key == "object":
            net = session(root / "yolox_s.onnx")
        else:
            net = session(
                root
                / ("text_model_quantized.onnx" if key == "text_clip" else "vision_model_quantized.onnx")
            )
        self.nets[key] = net
        return net

    def text_vector(self, text):
        toks = self.net("tokens").encode(text)
        # CLIP has 77 positions. Preserve its final end-of-text token even
        # when a later tokenizer changes the mutable truncation API.
        ids = list(toks.ids)
        if len(ids) > 77:
            ids = ids[:76] + [ids[-1]]
        return pack_vector(
            run_model(
                self.net("text_clip"),
                input_ids=np.array([ids], dtype=np.int64),
                attention_mask=np.ones((1, len(ids)), dtype=np.int64),
            )[0]
        )

    def compile(self, rule):
        def term(t):
            if t.lane == "scene" and not t.positive and "scene" not in self.channels:
                raise ValueError("Description search requires the scene model")
            if "scene" in self.channels and t.lane in ("any", "scene", "action") and not t.positive:
                if t.lane == "action" and t.text.lower() in FAST:
                    return t
                prompt = ("a video frame of " + t.text) if t.lane == "action" else t.text
                return replace(t, positive=(self.text_vector(prompt),))
            return t

        return replace(rule, steps=tuple(map(term, rule.steps)), exclude=tuple(map(term, rule.exclude)))

    def video(self, image, t, now):
        if "scene" in self.channels:
            crop = ImageOps.fit(image, (224, 224), method=Image.Resampling.BICUBIC)
            a = np.asarray(crop, dtype=np.float32) / 255
            a = (a - np.array([0.48145466, 0.4578275, 0.40821073], np.float32)) / np.array(
                [0.26862954, 0.26130258, 0.27577711], np.float32
            )
            v = run_model(
                self.net("vision"), pixel_values=np.ascontiguousarray(a.transpose(2, 0, 1)[None])
            )[0]
            yield Fact("scene", "visual description", t, t, now, vector=pack_vector(v))
            if self.previous is not None:
                previous, prev_t = self.previous
                if prev_t < t <= prev_t + 1800:
                    yield Fact(
                        "action",
                        "visual action candidate",
                        t,
                        t,
                        now,
                        vector=pack_vector(0.5 * (v + previous)),
                    )
            self.previous = (v, t)
        if "object" in self.channels:
            for label, score in yolo_detections(self.net("object"), image):
                yield Fact("object", label, t, t, now, score)
        if "text" in self.channels:
            result, _ = self.net("text")(np.asarray(image)[:, :, ::-1].copy())
            for _, line, score in result or []:
                if float(score) >= 0.55:
                    yield Fact("text", line[:4096], t, t, now, min(1.0, float(score)))

    def watermark(self):
        if not self.channels.intersection(("speech", "sound")):
            return 10**12
        return self.last_ready

    def audio(self, samples, t, now):
        if not self.channels.intersection(("speech", "sound")):
            return
        if self.begin is None:
            self.begin = t
        self.samples.append(samples)
        self.received += len(samples)
        if now // 4000 > self.begin // 4000:
            yield from self.finish(now)

    def finish(self, now):
        if not self.samples:
            return
        signal = np.concatenate(self.samples)
        start = self.begin
        self.begin, self.samples, self.received = None, [], 0
        self.last_ready = now - 1
        if len(signal) < 3200 or np.max(np.abs(signal)) < 0.02:
            return
        if "sound" in self.channels:
            tagger = self.net("sound")
            stream = tagger.create_stream()
            stream.accept_waveform(sample_rate=16000, waveform=signal)
            for e in tagger.compute(stream):
                if e.prob >= 0.15 and e.name.lower() not in ("tone", "clap", "silence"):
                    yield Fact("sound", e.name, start, now, now, min(1.0, float(e.prob)))
        if "speech" in self.channels:
            recognizer = self.net("speech")
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, signal)
            recognizer.decode_stream(stream)
            text = stream.result.text.strip()
            if text:
                yield Fact("speech", text[:4096], start, now, now)
