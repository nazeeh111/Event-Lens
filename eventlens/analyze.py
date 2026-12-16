"""Incremental CPU feature extraction. No centered temporal windows."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
from PIL import Image

from .media import HEIGHT, RATE, WIDTH
from .rules import Fact, pack_vector


def descriptor(image):
    small = image.convert("RGB").resize((12, 8), Image.Resampling.BILINEAR)
    return pack_vector(np.asarray(small, dtype=np.float32).ravel() / 255)


def hue(rgb):
    r, g, b = map(float, rgb)
    high, low = max(r, g, b), min(r, g, b)
    if high - low < 42 or high < 70:
        return None
    if high == r:
        if b > g * 1.35:
            return "purple"
        if g > 0.76 * r:
            return "yellow"
        return "orange" if g > 0.4 * r else "red"
    if high == g:
        return "yellow" if r > 0.8 * g else "green"
    return "purple" if r > b * 0.55 else "blue"


class Analyzer:
    def __init__(self, models=None, width=WIDTH, height=HEIGHT, fps=0, terms=None):
        self.models = models
        self.record_boundaries = terms is None
        self.lanes = {t.lane for t in terms} if terms else {"any"}
        self.all_features = "any" in self.lanes
        self.needs_motion = self.all_features or "action" in self.lanes
        self.needs_color = (
            self.all_features
            or terms is None
            or any(t.lane == "visual" and t.text not in ("flash", "cut") for t in terms)
        )
        self.need_keyframes = (
            self.all_features or "frame" in self.lanes or self.needs_color or bool(models)
        )
        self.needs_change = (
            self.need_keyframes
            or self.needs_motion
            or any(t.lane == "visual" and t.text == "cut" for t in (terms or ()))
        )
        self.needs_audio = self.all_features or bool(self.lanes & {"sound", "speech"})
        self.needs_video = self.all_features or bool(self.lanes - {"sound", "speech"})
        self.width, self.height = width, height
        self.limit = max(350, round(1800 / fps)) if fps else 500
        self.last = {}
        self.frames = 0
        self.samples = 0
        self.reset()

    def reset(self):
        self.prev = self.light = self.centroid = None
        self.cooldown = defaultdict(lambda: -100000)
        self.bucket = self.semantic_bucket = -1
        self.tone_active = False
        self.last_pixels = None
        self.quiet_ms = 0
        self.last_power = 0.0
        self.open_audio = None
        if self.models:
            self.models.reset()

    def process(self, p):
        if p.kind not in ("audio", "video") or p.start < 0 or p.ready < p.start:
            raise ValueError("Invalid media packet")
        out = []
        last = self.last.get(p.kind)
        if last is not None and p.start - last > (self.limit if p.kind == "video" else 5):
            if self.open_audio is not None and self.open_audio < last:
                # Resetting an unfinished audio model loses the preceding
                # samples too. Signal-only searches need no such qualification.
                out.append(Fact("gap", "recognition", self.open_audio, last, p.ready))
            out.append(Fact("gap", p.kind, last, p.start, p.ready))
            self.reset()
        if last is not None and p.start + 2 < last:
            raise ValueError("Non-monotonic source timestamps")
        self.last[p.kind] = p.ready
        out.extend(self.audio(p) if p.kind == "audio" else self.video(p))
        return out

    def audio(self, p):
        self.samples += len(p.data) // 2
        if not self.needs_audio:
            return
        samples = np.frombuffer(p.data, "<i2").astype(np.float32) / 32768
        if self.models:
            yield from self.models.audio(samples, p.start, p.ready)
            through = self.models.watermark()
            if through < p.ready - 1:
                if self.open_audio is None:
                    self.open_audio = p.start
            elif self.open_audio is not None:
                if self.record_boundaries:
                    yield Fact("window", "audio", self.open_audio, p.ready, p.ready)
                self.open_audio = None
        if len(samples) < 240:
            return
        power = float(np.sqrt(np.mean(samples * samples)))
        tonal = False
        if power >= 0.017:
            # A narrow spectral peak, not a recognized word. Hann sidelobes
            # around the dominant frequency count toward that peak.
            spec = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
            k = int(np.argmax(spec))
            hz = k * RATE / len(samples)
            purity = float(spec[max(0, k - 2) : k + 3].sum() / (spec.sum() + 1e-12))
            tonal = 280 <= hz <= 3700 and purity >= 0.86
            if tonal and not self.tone_active:
                yield Fact("sound", "tone", p.start, p.ready, p.ready, min(1.0, purity))
            if (
                not tonal
                and power > 0.1
                and power > 6 * self.last_power
                and spec[int(len(spec) * 0.3) :].sum() > 0.20 * spec.sum()
                and p.start - self.cooldown["clap"] > 220
            ):
                self.cooldown["clap"] = p.start
                yield Fact("sound", "clap", p.start, p.ready, p.ready, 0.6)
        if tonal:
            self.quiet_ms = 0
            self.tone_active = True
        else:
            self.quiet_ms += p.ready - p.start
            if self.quiet_ms >= 100:
                self.tone_active = False
        self.last_power = power

    def video(self, p):
        t = p.start
        self.frames += 1
        if not self.needs_video:
            return
        # A repeated frame has no brightness or motion onset. Continue
        # emitting the regular visual samples required by the active rule.
        if p.data == self.last_pixels and (not self.need_keyframes or t // 500 == self.bucket):
            return
        self.last_pixels = p.data
        frame = np.frombuffer(p.data, dtype=np.uint8).reshape((self.height, self.width, 3))
        sample = frame[:: max(1, self.height // 30), :: max(1, self.width // 48)].astype(np.float32)
        luma = sample.mean(axis=2)
        light = float(luma.mean())
        change = (
            float(np.abs(self.prev - sample).mean())
            if self.needs_change and self.prev is not None
            else 0
        )
        if (
            self.light is not None
            and light >= 176
            and light - self.light >= 72
            and t - self.cooldown["flash"] >= 140
        ):
            self.cooldown["flash"] = t
            yield Fact("visual", "flash", t, t, p.ready, min(1.0, (light - self.light) / 155))
        if change >= 46 and t - self.cooldown["cut"] >= 250:
            self.cooldown["cut"] = t
            yield Fact("visual", "cut", t, t, p.ready, min(1.0, change / 100))
        self.light = light
        self.prev = sample
        if self.need_keyframes and (t // 500 != self.bucket or change >= 46):
            self.bucket = t // 500
            image = Image.frombytes("RGB", (self.width, self.height), p.data)
            if self.all_features or "frame" in self.lanes:
                yield Fact("frame", "keyframe", t, t, p.ready, vector=descriptor(image))
            if self.needs_color and (color := hue(sample.mean(axis=(0, 1)))):
                yield Fact("visual", color, t, t, p.ready)
            if self.models and (t // 1000 != self.semantic_bucket or change >= 46):
                self.semantic_bucket = t // 1000
                yield from self.models.video(image, t, p.ready)
        if not self.needs_motion:
            return
        if 2.0 < change < 46 and t - self.cooldown["motion"] >= 250:
            self.cooldown["motion"] = t
            yield Fact("action", "motion", t, t, p.ready, min(1.0, change / 15))
        # Motion of the high-contrast foreground, expressed in image coordinates.
        points = np.where(np.abs(luma - np.median(luma)) > 64)
        if 2 < points[0].size < luma.size * 0.40:
            pos = np.array([points[i].mean() / luma.shape[i] for i in (0, 1)])
            if self.centroid is not None and change < 46:
                dy, dx = pos - self.centroid
                if max(abs(dx), abs(dy)) > 0.015:
                    direction = (
                        ("right" if dx > 0 else "left")
                        if abs(dx) > abs(dy)
                        else ("down" if dy > 0 else "up")
                    )
                    if t - self.cooldown[direction] >= 250:
                        self.cooldown[direction] = t
                        yield Fact("action", "moves " + direction, t, t, p.ready, 0.65)
            self.centroid = pos
        else:
            self.centroid = None

    def finish(self, now):
        facts = list(self.models.finish(now)) if self.models else []
        if self.record_boundaries and self.open_audio is not None and now > self.open_audio:
            facts.append(Fact("window", "audio", self.open_audio, now, now))
        self.open_audio = None
        return facts
