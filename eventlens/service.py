"""Application operations. The desktop and authenticated loopback client share these paths."""

from __future__ import annotations

import base64
import io
import json
import re
import secrets
import threading
import time
from pathlib import Path

from PIL import Image, ImageOps

from . import media, models
from .alignment import compare
from .analyze import descriptor
from .fixture import trial
from .live import Monitor, preview, replay
from .project import Project, require_current
from .rules import Rule, Term, number, similarity


def describe_image(raw):
    with Image.open(io.BytesIO(raw)) as im:
        if im.width * im.height > 24_000_000:
            raise ValueError("Resize this image below 24 megapixels")
        return descriptor(ImageOps.exif_transpose(im).convert("RGB"))


def example(path, duration, start, end):
    """Sample an ordered sequence. A short clip supplies up to four visual landmarks."""
    number(start, 0, duration - 1, "start")
    end = number(end, start, duration, "end")
    centers = []
    count = max(1, min(4, 1 + (end - start) // 650))
    for i in range(count):
        # Center the landmarks so the nearest half-second keyframe can land
        # inside the excerpt, even when its first frame was between samples.
        t = start + int((i + 0.5) * (end - start) / count)
        v = describe_image(media.thumbnail(path, t))
        if centers and similarity(centers[-1], v, "frame") >= 0.975:
            continue
        centers.append(v)
    steps = []
    for i, v in enumerate(centers):
        # A fixed tolerance can match every frame in a room before the example
        # even begins. Keep neighboring states distinct at extraction time.
        adjacent = [x for j, x in enumerate(centers) if abs(i - j) == 1]
        contrast = min((1 - similarity(v, x, "frame") for x in adjacent), default=0.025)
        threshold = round(max(0.93, 1 - 0.64 * contrast), 4) if count > 1 else 0.89
        steps.append(Term("frame", "Example " + str(i + 1), (v,), threshold=threshold))
    return Rule(
        "Similar clip" if len(steps) > 1 else "Similar frame",
        tuple(steps),
        within_ms=min(300000, max(2000, round((end - start) * 1.7))),
    )


def needs_encoder(rule, channels):
    return "scene" in channels and any(
        t.lane in ("scene", "any", "action") and not t.positive for t in rule.steps + rule.exclude
    )


def compiled(rule, channels):
    if needs_encoder(rule, channels):
        return models.Models(["scene"]).compile(rule)
    return rule


def relevant(rule, channels):
    wanted = set()
    for t in rule.steps + rule.exclude:
        if t.lane == "any":
            wanted.update(channels)
        elif t.lane == "action" and t.positive:
            wanted.add("scene")
        elif t.lane == "sound" and t.text.casefold() in {"tone", "clap"}:
            continue
        elif t.lane in models.ARTIFACTS:
            wanted.add(t.lane)
    subset = wanted.intersection(channels)
    return models.Models(subset) if subset else None


class Service:
    def __init__(self, folder):
        self.project = Project(folder)
        self.root = self.project.root
        self.lock = threading.RLock()
        self.job = dict(busy=False)
        self.thread = None
        self.stop = threading.Event()
        self.monitor = None
        self.previews = {}
        self._handoff = None
        self.chooser = None
        self.captures = self.root / "evidence"
        self.captures.mkdir(exist_ok=True, mode=0o700)
        self.downloads = {}
        self.uploads = {}
        self.models = models.available()
        self._compiler = None
        self.latest = None

    def _compile(self, obj):
        rule = Rule.parse(obj["rule"])
        if not needs_encoder(rule, self.models):
            return rule
        # Reuse the text session across Search, Similar, Ask and Preview.
        # No prompts or query results are kept in this cache.
        with self.lock:
            if self._compiler is None:
                self._compiler = models.Models(["scene"])
            return self._compiler.compile(rule)

    def start(self, kind, task):
        with self.lock:
            if self.job.get("busy") or self.monitor:
                raise ValueError("Finish the current job first")
            self.stop.clear()

            def progress(update):
                with self.lock:
                    self.job["progress"] = update

            def work():
                try:
                    result = task(progress)
                    with self.lock:
                        self.job.update(result=result)
                except Exception as e:
                    with self.lock:
                        self.job.update(error=str(e) or type(e).__name__)
                finally:
                    with self.lock:
                        self.job["busy"] = False

            self.job = dict(kind=kind, busy=True, progress={})
            self.thread = threading.Thread(target=work, daemon=True)
            self.thread.start()
            return self.job.copy()

    def _status(self):
        with self.lock:
            return dict(
                job=self.job.copy(),
                file_picker=callable(self.chooser),
                live=self.monitor.status() if self.monitor else self.latest,
                models=self.models,
                sources=self.project.sources(),
                rules=self.project.rules(),
            )

    def _make_output(self, kind):
        folder = self.root / "exports"
        folder.mkdir(exist_ok=True, mode=0o700)
        key = secrets.token_hex(16)
        path = folder / (key + kind)
        self.downloads[key] = path
        return path, key

    def _recordings(self):
        events = []
        for f in self.captures.glob("*.json"):
            if not re.fullmatch(r"[0-9a-f]{24}", f.stem):
                continue
            try:
                item = json.loads(f.read_text(encoding="utf8"))
                item.setdefault("issued_at_ms", f.stat().st_mtime_ns // 1_000_000)
            except FileNotFoundError:
                # A retention eviction may race a desktop refresh.
                continue
            if item.get("id") == f.stem:
                item["playable"] = bool(item.get("playable") and f.with_suffix(".mp4").is_file())
                events.append(item)
        return sorted(
            events, key=lambda event: (event["issued_at_ms"], event.get("sequence", 0)), reverse=True
        )

    def video(self, kind, key):
        if kind == "media":
            return require_current(self.project.row(key))
        if kind == "clip" and re.fullmatch("[a-f0-9]{24}", key):
            return self.captures / (key + ".mp4")
        if kind == "download" and key in self.downloads:
            return self.downloads[key]
        raise ValueError("Unknown media")

    def control(self, op, obj):
        db = self.project
        if op == "alternate":
            if obj.get("kind") not in ("media", "clip"):
                raise ValueError("Expected an indexed video or an alert clip")
            path = self.video(obj["kind"], obj["key"])
            start = number(obj.get("start", 0), 0, 10**12, "start")
            container = obj.get("format", "webm")
            data = media.web_preview(path, start, container=container)
            return {"start": start, container: base64.b64encode(data).decode("ascii")}
        if op == "status":
            return self._status()
        if op == "choose":
            purpose = obj.get("purpose")
            if not self.chooser or purpose not in (
                "index",
                "clip",
                "export",
                "restore",
                "transfer",
                "relink",
            ):
                raise ValueError("No matching desktop dialog")
            return self.chooser(purpose)
        if op == "device":
            with self.lock:
                return self.monitor.status() if self.monitor else {}
        if op == "handoff":
            rule = Rule.parse(obj["rule"])
            mode = obj["mode"]
            if mode not in ("camera", "screen", "replay"):
                raise ValueError("Unknown input")
            with self.lock:
                if self.job.get("busy") or self.monitor:
                    raise ValueError("Finish the active job first")
                self.previews.clear()
                key = secrets.token_urlsafe(18)
                self._handoff = (
                    key,
                    time.monotonic() + 120,
                    dict(
                        rule=rule.json(),
                        mode=mode,
                        audio=bool(obj.get("audio", True)),
                        retain=number(obj.get("retain", 25), 1, 500, "retain"),
                        source=obj.get("source"),
                    ),
                )
                return dict(key=key)
        if op == "receive":
            with self.lock:
                entry = self._handoff
                if not entry or entry[0] != obj.get("key") or entry[1] < time.monotonic():
                    raise ValueError("Rule link expired. Create a new one in Event Lens.")
                self._handoff = None
                # An editor transfer is never permission to record.
                return entry[2]
        if op == "parse":
            return Rule.parse(obj["description"]).json()
        if op == "rules":
            return db.save_rule(Rule.parse(obj["rule"]))
        if op == "forget":
            db.forget_rule(obj["name"])
            return {}
        if op in ("ask", "candidates"):
            from .answers import answer, candidates

            rule = self._compile(obj)
            if op == "ask":
                return answer(db, rule, obj["question"], obj.get("source"), obj.get("padding", 3000))
            return candidates(db, rule, obj.get("source"), obj.get("mode", "moment"))
        if op == "search":
            rule = self._compile(obj)
            return db.search(rule, obj.get("source"), obj.get("limit", 500))
        if op == "verify":
            return db.sources(deep=True)
        if op == "index":
            paths = obj.get("paths") or [obj["path"]]
            if not isinstance(paths, list) or not 1 <= len(paths) <= 1000:
                raise ValueError("Choose up to 1,000 videos")
            selected = obj.get("models", self.models)

            def process(progress):
                ids = []
                inference = models.Models(selected) if selected else None
                for i, path in enumerate(paths):
                    if self.stop.is_set():
                        break
                    progress(dict(file=i + 1, files=len(paths), name=Path(path).name))
                    ids.append(
                        db.index(
                            path,
                            models=inference,
                            cancel=self.stop.is_set,
                            progress=lambda p: progress(
                                dict(p, file=i + 1, files=len(paths), name=Path(path).name)
                            ),
                        )
                    )
                return ids

            return self.start("index", process)
        if op == "demo":

            def demo(progress):
                path = self.root / "First light.mp4"
                if not path.exists():
                    trial(path, 1)
                sid = db.index(path, cancel=self.stop.is_set, progress=progress)
                return sid

            return self.start("demo", demo)
        if op == "resume":
            row = db.row(obj["source"])
            return self.control(
                "index", dict(path=str(require_current(row)), models=db.resume_profile(row["id"]))
            )
        if op == "upgrade":
            row = db.row(obj["source"])
            channels = set(row["profile"].split("+")[1:]).union(self.models)
            return self.control("index", dict(path=str(require_current(row)), models=sorted(channels)))
        if op == "setup":

            def setup(progress):
                errors = models.install(progress=lambda name: progress(dict(model=name)))
                with self.lock:
                    self.models = models.available()
                    self._compiler = None
                return dict(errors=errors, enabled=self.models)

            return self.start("setup", setup)
        if op == "chapters":
            return db.chapters(obj["source"])
        if op == "compare":
            return compare(db, obj["left"], obj["right"])
        if op == "example":
            if "image" in obj:
                return Rule(
                    "Similar frame",
                    (
                        Term(
                            "frame",
                            "Reference image",
                            (describe_image(base64.b64decode(obj["image"], validate=True)),),
                        ),
                    ),
                ).json()
            if "path" in obj:
                path = Path(obj["path"])
                duration = media.probe(path)["duration"]
                return example(path, duration, 0, min(120000, duration)).json()
            row = db.row(obj["source"])
            return example(
                require_current(row), row["duration"], obj["start"], obj.get("end", obj["start"])
            ).json()
        if op == "export":
            row = db.row(obj["source"])
            path = require_current(row)
            start = number(obj["start"], 0, row["duration"] - 1, "start")
            stop = number(obj["end"], start + 1, row["duration"], "end")
            dst, key = (Path(obj["path"]), None) if obj.get("path") else self._make_output(".mp4")
            media.export(path, start, stop, dst)
            return dict(download=key, name=dst.name)
        if op == "transfer":
            dst, key = (Path(obj["path"]), None) if obj.get("path") else self._make_output(".eventlens")
            db.transfer(dst)
            return dict(download=key, name=dst.name)
        if op in ("restore", "relink", "delete", "purge") and (self.job.get("busy") or self.monitor):
            raise ValueError("Stop indexing and capture first")
        if op == "restore":
            db.restore(obj["path"])
            return {}
        if op == "relink":
            return dict(id=db.relink(obj["source"], obj["path"]))
        if op == "delete":
            db.delete(obj["source"])
            return {}
        if op == "recordings":
            return self._recordings()
        if op == "purge":
            # Only app-owned evidence files, never originals.
            for p in self.captures.iterdir():
                if re.fullmatch(r"[a-f0-9]{24}(-[a-f0-9]{12})?\.(mp4|json|partial)", p.name):
                    p.unlink()
            self.latest = None
            return {}
        if op == "preview":
            rule = self._compile(obj)
            mode = obj["mode"]
            if mode not in ("screen", "camera", "replay"):
                raise ValueError("Choose screen, camera or replay")
            audio = bool(obj.get("audio", True))
            path = None
            if mode == "replay":
                row = db.row(obj["source"])
                path = require_current(row)
                audio = bool(row["audio"])
            retain = number(obj.get("retain", 25), 1, 500, "retain")
            inference = relevant(rule, self.models)
            check = preview(rule, inference, audio)
            key = secrets.token_hex(16)
            existing = len(self._recordings())
            check.update(
                mode=mode,
                audio=audio,
                retain=retain,
                preview=key,
                source=row["id"] if path else None,
                existing=existing,
                removed_on_start=max(0, existing - retain),
            )
            with self.lock:
                self.previews.clear()
                if check["ready"]:
                    self.previews[key] = (time.monotonic() + 600, rule, inference, check, path)
            return check
        if op == "start":
            with self.lock:
                if self.monitor or self.job.get("busy"):
                    raise ValueError("Another job is active")
                params = self.previews.pop(obj.get("preview"), None)
                if not params or params[0] < time.monotonic() or obj.get("confirmed") is not True:
                    raise ValueError("Preview the current rule before starting")
                _, rule, inference, check, path = params
                self.latest = None
                prior = [item["id"] for item in reversed(self._recordings())]
                if max(0, len(prior) - check["retain"]) > check["removed_on_start"]:
                    raise ValueError("Retained evidence changed. Preview the retention limit again.")
                options = dict(
                    models=inference, retain=check["retain"], evidence=self.captures, previous=prior
                )
                if path:
                    identity = check["source"]
                    if path != require_current(db.row(identity)) or media.digest(path) != identity:
                        raise ValueError("Source changed. Preview the current file again.")

                    def play(progress):
                        self.latest = replay(
                            path,
                            rule,
                            pace=True,
                            progress=progress,
                            stop=self.stop.is_set,
                            **options,
                        )
                        return self.latest

                    return self.start("replay", play)
                self.monitor = Monitor(rule, audio=check["audio"], **options)
                self.last_contact = time.monotonic()
                return self.monitor.status()
        if op == "push":
            return self.push(obj)
        if op == "stop":
            self.stop.set()
            with self.lock:
                if self.monitor:
                    self.latest = self.monitor.close(interrupted=True)
                    self.monitor = None
            return self._status()
        raise ValueError("Unknown operation")

    def push(self, obj):
        with self.lock:
            m = self.monitor
            if not m or obj.get("source") != m.source:
                raise ValueError("No such active capture")
            self.last_contact = time.monotonic()
            if obj.get("dropped"):
                m.gap(
                    m.now,
                    number(obj["resume"], m.now, 10**12, "resume"),
                    "input queue overflow",
                    number(obj["dropped"], 1, 10**9, "dropped"),
                )
            if len(obj["packets"]) > 100:
                raise ValueError("Batch too large")
            for offset, item in enumerate(obj["packets"]):
                t = number(item["start"], 0, 10**12, "start")
                raw = base64.b64decode(item["data"], validate=True)
                if item["kind"] == "audio" and m.audio and len(raw) == 1600:
                    packet = media.Packet("audio", t, t + 50, raw)
                elif item["kind"] == "video":
                    if len(raw) > 180000:
                        raise ValueError("Unexpected JPEG size")
                    if m.jpeg_cache is None or raw != m.jpeg_cache[0]:
                        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
                            if image.size != (media.WIDTH, media.HEIGHT):
                                raise ValueError("Unexpected frame size")
                            m.jpeg_cache = (raw, image.convert("RGB").tobytes())
                    packet = media.Packet("video", t, t, m.jpeg_cache[1])
                else:
                    raise ValueError("Invalid capture packet")
                if packet.ready < m.now:
                    m.gap(packet.start, m.now, "late packet", 1)
                    continue
                if m.wall_start is None:
                    m.wall_start = time.monotonic() - obj["sent"] / 1000
                lag = max(0, round((time.monotonic() - m.wall_start) * 1000) - packet.ready)
                m.push(
                    packet,
                    lag,
                    len(obj["packets"]) - offset - 1,
                    compressed=raw if packet.kind == "video" else None,
                )
            return m.status()

    def shutdown(self):
        self.control("stop", {})
        if self.thread:
            self.thread.join(10)
        # These are temporary download tickets for the browser. A path
        # explicitly selected by the user is never inserted into downloads.
        for path in self.downloads.values():
            path.unlink(missing_ok=True)
        self.downloads.clear()
