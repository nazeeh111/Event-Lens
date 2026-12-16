"""Methods receive only source paths, queries, requested directions and durations."""

from __future__ import annotations

import json
import re
import statistics
from contextlib import ExitStack
from pathlib import Path

from eventlens import models
from eventlens.project import Project
from eventlens.ranking import clusters
from eventlens.rules import Rule, canonical, similarity

from .public_data import combine


def cited(rows, duration):
    spans = clusters(rows, duration)
    tags = []
    for a, b in spans:
        tags.append(max((pair for pair in rows if a <= pair[0] < b), key=lambda p: p[1])[0])
    return spans, tags


def zscore(values):
    sd = statistics.pstdev(values) if values else 0
    mean = statistics.mean(values) if values else 0
    return [(x - mean) / max(1e-8, sd) for x in values]


class Indexed:
    def __init__(self, root):
        self.db = Project(root / "index")
        requested = ["scene", "speech"]
        failures = models.install(requested)
        if failures:
            raise RuntimeError(str(failures))
        self.nets = models.Models(requested)
        self.nets.net("vision")
        self.nets.net("speech")
        self.nets.text_vector("ready")

    def index(self, path):
        self.sid = self.db.index(path, models=self.nets)
        src = next(x for x in self.db.sources() if x["id"] == self.sid)
        cov = src["coverage"]
        return dict(frames=cov["frames"], fraction=cov["fraction"], gap_ms=cov["gap_ms"])

    def variants(self, item):
        return (
            ["frame", "transcript", "frame_transcript", "lens_rank"]
            if item["task"] == "description"
            else ["frame", "lens_motion"]
        )

    def search(self, item, variant):
        duration = item["duration"]
        if variant == "lens_motion":
            result = self.db.search(Rule.parse("moves " + item["direction"]), self.sid, limit=10000)
            onsets = [m["start"] for m in result["matches"] if m["start"] < duration]
            spans = combine([t // 1000 * 1000 for t in onsets])[:5]
            return spans, [next(t for t in onsets if a <= t < b) for a, b in spans]
        query = item["query"]
        if variant == "lens_rank":
            return self.db.rank_visual(self.sid, self.nets.text_vector(query), duration)
        speech = {}
        frames = {}
        if variant != "frame":
            words = set(canonical(query).split())
            for segment in self.db.facts(self.sid, ["speech"]):
                similarity_score = len(words.intersection(canonical(segment.text).split())) / max(
                    1, len(words)
                )
                for cell in range(segment.start // 1000, (segment.end + 999) // 1000):
                    speech[cell] = max(similarity_score, speech.get(cell, 0.0))
        if variant != "transcript":
            q = self.nets.text_vector(query)
            for f in self.db.facts(self.sid, ["scene"]):
                if f.start < duration and f.start // 1000 not in frames:
                    frames[f.start // 1000] = (f.start, similarity(f.vector, q, "scene"))
        if variant == "frame":
            rows = list(frames.values())
        elif variant == "transcript":
            rows = [(i * 1000, speech.get(i, 0.0)) for i in range(duration // 1000)]
            # These are scoring bins. They cannot serve as observed word times.
            return clusters(rows, duration), None
        else:
            visual = zscore([s for _, s in frames.values()])
            words = zscore([speech.get(idx, 0.0) for idx in frames])
            rows = [(t, a + b) for (t, _), a, b in zip(frames.values(), visual, words)]
        return cited(rows, duration)


class VidXP:
    """Run the selected upstream index, storage and search paths."""

    mode = "scene"

    def __init__(self, root):
        from vidxp.capabilities.registry import create_capability_registry
        from vidxp.capabilities.scene.models import get_scene_model
        from vidxp.infrastructure.local_index import LOCAL_INDEX_RUNTIME_CHECKS
        from vidxp.runtime import ModelRuntime
        from vidxp.settings import VidXPSettings

        self.root = root.resolve()
        self.registry = create_capability_registry(platform_runtime_checks=LOCAL_INDEX_RUNTIME_CHECKS)
        self.runtime = ModelRuntime(
            VidXPSettings(repository_root=self.root, runtime_backend="cpu"),
            allowed_specs=self.registry.model_specs(),
        )
        if self.mode == "action":
            from vidxp.capabilities.action.models import get_videoprism_model

            get_videoprism_model(self.runtime, download=True)
        else:
            get_scene_model(self.runtime, download=True)
        self.stack = ExitStack()

    def index(self, path):
        from vidxp.benchmarks.common import benchmark_generation_id, benchmark_media_id
        from vidxp.core.contracts import IndexConfig, VideoSource
        from vidxp.core.manifest import ManifestStore
        from vidxp.core.runner import run_index
        from vidxp.core.storage import IndexStorage

        self.stack.close()
        name = path.stem.replace("-", "_")
        self.vid = benchmark_media_id("lens", name)
        config = IndexConfig(
            dataset="lens",
            split="validation",
            run_id=name,
            enabled_modalities=(self.mode,),
            capability_options={"scene": {"sample_fps": 1.0, "batch_size": 8}}
            if self.mode == "scene"
            else {"action": {"sample_fps": 2.0, "batch_size": 1}},
            device="cpu",
            output_root=self.root,
            generation_id=benchmark_generation_id("lens", "validation", name),
        )
        self.config = config
        self.storage = self.stack.enter_context(IndexStorage(config))
        manifest = run_index(
            [VideoSource(video_id=self.vid, path=path.resolve(), source_name=path.name)],
            config,
            reset=False,
            storage=self.storage,
            manifest_store=ManifestStore(config, registry=self.registry, runtime=self.runtime),
            registry=self.registry,
            runtime=self.runtime,
        )
        if self.mode == "action":
            self.count = int(manifest["videos"][self.vid]["summary"]["videoprism_clips"])
            return dict(videoprism_clips=self.count)
        self.count = int(manifest["videos"][self.vid]["summary"]["scene_frames"])
        return dict(scene_frames=self.count)

    def variants(self, item):
        return ["vidxp_scene"]

    def search(self, item, variant):
        from vidxp.capabilities.scene.operations import search_scene

        results = search_scene(
            item["query"],
            config=self.config,
            runtime=self.runtime,
            top_k=self.count,
            video_id=self.vid,
            query_id=item["name"],
            storage=self.storage,
        )
        rows = [(int(round(hit.start * 1000)), float(hit.score)) for hit in results.hits]
        return cited(rows, item["duration"])


class Action(VidXP):
    mode = "action"

    def variants(self, item):
        return ["vidxp_action"]

    def search(self, item, variant):
        from vidxp.capabilities.action.operations import search_videoprism

        results = search_videoprism(
            item["query"],
            config=self.config,
            runtime=self.runtime,
            top_k=min(self.count, 5),
            video_id=self.vid,
            query_id=item["name"],
            storage=self.storage,
        )
        intervals = []
        for hit in results.hits:
            a, b = round(hit.start * 1000), min(item["duration"], round(hit.end * 1000))
            if a < b:
                intervals.append([a, b])
        return intervals, None


def parse_native(text, duration):
    matches = re.findall(r"\[\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\]", text)
    spans = []
    for a, b in matches:
        start, end = round(float(a) * 1000), min(duration, round(float(b) * 1000))
        if 0 <= start < end:
            spans.append([start, end])
    return spans[:5]


class Native:
    """Direct video inference with the model's own processor, one request per query."""

    model_id = "HuggingFaceTB/SmolVLM2-256M-Video-Instruct"
    revision = "9cda5c165b28c68a52e9bb542d2b89f0f6963709"
    variant = "smolvlm2_neutral"
    numeric_example = False
    dtype = "float32"

    def __init__(self, root):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        torch.set_num_threads(2)
        torch.manual_seed(0)
        model_id, revision = self.model_id, self.revision
        self.proc = AutoProcessor.from_pretrained(model_id, revision=revision)
        self.net = AutoModelForImageTextToText.from_pretrained(
            model_id,
            revision=revision,
            torch_dtype=getattr(torch, self.dtype),
            attn_implementation="sdpa",
        ).eval()
        self.root = Path(root)

    def index(self, path):
        return None

    def variants(self, item):
        return [self.variant]

    def search(self, item, variant):
        import torch

        prompt = (
            f'The video lasts {item["duration"] / 1000:g} seconds. Locate "{item["query"]}". '
            "Return only a JSON list of up to five [start, end] pairs in seconds, most relevant first. "
            + ("For example [[2, 4], [8, 11]]. " if self.numeric_example else "")
            + "If absent return []."
        )
        messages = [
            dict(
                role="user",
                content=[
                    dict(type="video", path=str(item["path"].resolve())),
                    dict(type="text", text=prompt),
                ],
            )
        ]
        inputs = self.proc.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            num_frames=32,
            do_sample_frames=True,
            video_load_backend="pyav",
        )
        if not any(k.startswith("pixel_values") and inputs[k].numel() for k in inputs):
            raise ValueError("Video processor returned no pixels")
        if self.dtype == "bfloat16":
            for key, value in inputs.items():
                if value.is_floating_point():
                    inputs[key] = value.to(torch.bfloat16)
        with torch.inference_mode():
            generated = self.net.generate(**inputs, max_new_tokens=96, do_sample=False)
        text = self.proc.batch_decode(
            generated[:, inputs["input_ids"].shape[1] :], skip_special_tokens=True
        )[0]
        self.diagnostic = dict(
            response=text[:240],
            pixels={k: list(inputs[k].shape) for k in inputs if k.startswith("pixel_values")},
        )
        (self.root / (item["name"] + ".json")).write_text(
            json.dumps(
                dict(
                    response=text,
                    pixels={k: list(inputs[k].shape) for k in inputs if k.startswith("pixel_values")},
                )
            )
        )
        return parse_native(text, item["duration"]), None


class PromptControl(Native):
    variant = "native_video"
    numeric_example = True


class Qwen(Native):
    model_id = "Qwen/Qwen3-VL-2B-Instruct"
    revision = "89644892e4d85e24eaac8bacfd4f463576704203"
    variant = "qwen3_vl_neutral"
    dtype = "bfloat16"

    def __init__(self, root):
        super().__init__(root)
        # The processor otherwise adds a default fps that conflicts with
        # the requested sample count. Bound the total video pixel budget.
        self.proc.video_processor.fps = None
        self.proc.video_processor.size = {
            "shortest_edge": 32 * 128 * 128,
            "longest_edge": 32 * 320 * 320,
        }
