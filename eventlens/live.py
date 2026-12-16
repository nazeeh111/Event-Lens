"""Prefix-only streaming processor and bounded evidence recorder."""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from .analyze import Analyzer
from .media import jpeg, packets, probe, render_ring
from .project import merge_ranges, missing_channels, partial_channels
from .rules import Matcher, SpeechJoins, Timeline, number


def preview(rule, models=None, audio=True):
    profile = models.profile if models else "signal"
    missing = missing_channels(rule, dict(profile=profile, audio=audio))
    return dict(
        rule=rule.json(),
        rule_id=rule.key,
        profile=profile,
        missing=missing,
        partial=partial_channels(rule, dict(profile=profile, audio=audio)),
        ready=not missing,
        channels=sorted({step.lane for step in rule.steps + rule.exclude}),
        # A two-window positive can still await an exclusion beginning in
        # its second window. Hold all three windows plus delivery slack.
        buffer_ms=rule.pre_ms + rule.within_ms + (14000 if SpeechJoins(rule).phrases else 6000),
        post_ms=rule.post_ms,
        summary=" → ".join(f"{step.lane} · {step.text or 'example'}" for step in rule.steps),
    )


class Monitor:
    """No file paths or future stream are available to the decision code.

    Supply packets in delivery order. end times for audio include all samples
    already received. An evidence writer may lag the matcher, never the reverse.
    """

    def __init__(
        self,
        rule,
        *,
        audio=True,
        models=None,
        source=None,
        evidence=None,
        retain=25,
        notify=None,
        fps=0,
        previous=(),
    ):
        check = preview(rule, models, audio)
        if not check["ready"]:
            raise ValueError("Missing inputs: " + ", ".join(check["missing"]))
        self.rule = rule
        self.source = source or secrets.token_hex(16)
        self.audio = audio
        self.engine = Analyzer(models, fps=fps, terms=rule.steps + rule.exclude)
        self.jpeg_cache = None
        self.timeline = Timeline(Matcher(rule, self.source))
        self.notify = notify
        self.keep_ms = check["buffer_ms"]
        self.retain = number(retain, 1, 500, "retain")
        self.folder = Path(evidence) if evidence else None
        self.writer = None
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="evidence")
        self.ring = deque()
        self.alerts = []
        self.notices = deque(maxlen=128)
        self.previous = deque(previous)
        if self.previous and (
            not self.folder or any(not re.fullmatch("[a-f0-9]{24}", key) for key in self.previous)
        ):
            raise ValueError("Invalid retained event")
        self.alert_count = 0
        self.last_jpeg = -10000
        self.jobs = {}
        self.now = 0
        self.done = False
        self.gaps = deque(maxlen=100)
        self.gap_count = 0
        self._holes = []
        self.missing_ms = 0
        self.dropped = 0
        self.lag = 0
        self.peak_lag = 0
        self.queue_depth = 0
        self.lock = threading.RLock()
        self.pending_writes = 0
        self.waiting = {}
        self.coalesced = 0
        self.failed = 0
        self._prune()
        self.written = 0
        self.wall_start = None
        self._last_packet = {}
        self._coverage_start = 0
        self.video_required = any(t.lane not in ("speech", "sound") for t in rule.steps + rule.exclude)
        self.audio_required = audio and any(
            t.lane in ("sound", "speech", "any") for t in rule.steps + rule.exclude
        )

    def status(self):
        with self.lock:
            missed = self.missing_ms
            return dict(
                source=self.source,
                done=self.done,
                through_ms=self.now,
                alerts=self.alert_count,
                retained=len(self.alerts) + len(self.previous),
                notices=list(self.notices),
                retention=self.retain,
                ring_ms=self.keep_ms,
                gaps=list(self.gaps),
                gap_count=self.gap_count,
                dropped_packets=self.dropped,
                dropped_ms=missed,
                covered_ms=max(0, self.now - missed),
                backlog_ms=self.lag,
                peak_backlog_ms=self.peak_lag,
                queue=self.queue_depth,
                writing=self.pending_writes,
                coalesced_writes=self.coalesced,
                evidence_errors=self.failed,
                frames=self.engine.frames,
                samples=self.engine.samples,
                events=[dict(a) for a in self.alerts],
            )

    def _prune(self):
        """Keep one oldest-first budget across previous and current sessions."""
        while len(self.previous) + len(self.alerts) > self.retain:
            if self.previous:
                key = self.previous.popleft()
            else:
                key = self.alerts.pop(0)["id"]
                self.jobs.pop(key, None)
            if self.folder:
                # A queued encoder may not have started yet. Release its
                # retained pixels immediately and never recreate evicted files.
                if self.waiting.pop(key, None):
                    self.pending_writes -= 1
                for ext in (".mp4", ".json", ".partial"):
                    (self.folder / (key + ext)).unlink(missing_ok=True)

    def _record_gap(self, problem):
        # Usually append one monotone range. Overlapping gaps in different
        # channels count once, including a late report at stop.
        self.gap_count += 1
        self.gaps.append(problem)
        a, b = problem["start"], problem["end"]
        if b <= a:
            return
        if not self._holes or a > self._holes[-1][1]:
            self._holes.append([a, b])
            self.missing_ms += b - a
        elif a >= self._holes[-1][0]:
            self.missing_ms += max(0, b - self._holes[-1][1])
            self._holes[-1][1] = max(b, self._holes[-1][1])
        else:
            self._holes = merge_ranges(self._holes + [[a, b]])
            self.missing_ms = sum(end - start for start, end in self._holes)

    def gap(self, start, end, reason, dropped=0):
        with self.lock:
            if end < start:
                raise ValueError("Invalid gap")
            self.dropped += dropped
            if self.audio_required:
                self._lost_recognition(start)
            self._record_gap(dict(start=max(0, start), end=end, reason=reason))
            self._finish_jobs(start, interrupted=True)
            self.ring.clear()
            self.jpeg_cache = None
            self.engine.reset()
            self.engine.last.clear()
            self._last_packet.clear()
            self.timeline = Timeline(Matcher(self.rule, self.source))
            self._coverage_start = end
            self.last_jpeg = -10000

    def _write(self, key):
        with self.lock:
            task = self.waiting.pop(key, None)
        if not task:
            return
        item, prefix, start, end, final, interrupted = task
        output = self.folder / (item["id"] + ".mp4")
        temp = self.folder / (item["id"] + "-" + secrets.token_hex(6) + ".mp4")
        try:
            triggers = {f["start"] for f in item["evidence"] if f["lane"] not in ("speech", "sound")}
            render_ring(prefix, start, end, temp, fps=20, triggers=triggers)
            with self.lock:
                if item in self.alerts:
                    os.replace(temp, output)
                    item.update(
                        playable=True,
                        play_from=start,
                        play_to=end,
                        state=("partial" if interrupted else "complete")
                        if final
                        else ("partial" if item.get("error") else "appending"),
                    )
                    self.written += 1
                    self._save(item)
                else:
                    temp.unlink(missing_ok=True)
        except Exception as exc:
            with self.lock:
                if item in self.alerts:
                    self.failed += 1
                    item.update(
                        state="partial" if item["playable"] else "evidence error", error=str(exc)
                    )
                    with contextlib.suppress(OSError):
                        self._save(item)
        finally:
            with self.lock:
                self.pending_writes -= 1
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)

    def _save(self, item):
        if self.folder:
            info = self.folder / (item["id"] + ".json")
            temp = info.with_suffix(".partial")
            temp.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf8")
            os.replace(temp, info)

    def _schedule(self, item, stop, final=False, interrupted=False):
        if not self.writer:
            item.update(
                state=("partial" if interrupted else "complete") if final else "appending", play_to=stop
            )
            return
        start = item["play_from"]
        key = item["id"]
        if stop < start or (key not in self.waiting and self.pending_writes >= 6):
            self.failed += 1
            item.update(
                state="partial" if item["playable"] else "evidence unavailable",
                error="Empty interval or evidence queue full",
            )
            self._save(item)
            return
        snapshot = tuple(p for p in self.ring if p.ready >= start - 150 and p.ready <= stop)
        queued = key in self.waiting
        self.waiting[key] = (item, snapshot, start, stop, final, interrupted)
        if queued:
            # A complete context can replace a prefix which hasn't begun
            # encoding yet. Keep its queue position and its single alert ID.
            self.coalesced += 1
            return
        self.pending_writes += 1
        self.writer.submit(self._write, key)

    def _finish_jobs(self, now, interrupted=False):
        for key, (item, stop) in list(self.jobs.items()):
            if stop <= now or interrupted:
                self._schedule(item, min(stop, now), True, interrupted and now < stop)
                del self.jobs[key]

    def _publish(self, hits, wall_now):
        issued = []
        for h in hits:
            if h.decision > self.now or any(f.ready > h.decision for f in h.evidence):
                raise RuntimeError("Unobserved evidence at decision time")
            self.alert_count += 1
            item = h.public()
            item.update(
                source=self.source,
                sequence=self.alert_count,
                issued_at_ms=time.time_ns() // 1_000_000,
                rule=self.rule.name,
                rule_id=self.rule.key,
                play_from=max(self._coverage_start, h.start - self.rule.pre_ms),
                play_to=self.now,
                playable=False,
                state="appending",
                observed_through=self.now,
                delay_ms=self.now - max(f.ready for f in h.evidence),
            )
            if self.wall_start is not None:
                item["wall_delay_ms"] = round(
                    (wall_now - self.wall_start) * 1000 - max(f.ready for f in h.evidence), 3
                )
            self.alerts.append(item)
            # Polling clients may receive multiple occurrences in one update.
            # Keep only recent sequence numbers and times separate from clips.
            self.notices.append(dict(sequence=self.alert_count, start=h.start))
            self._prune()
            # The only alert path. Later writes mutate the original record.
            issued.append(dict(item))
            if self.notify:
                self.notify(dict(item))
            self._save(item)
            stop = max(h.end, h.decision) + self.rule.post_ms
            if stop > self.now:
                self.jobs[h.id] = (item, stop)
            self._schedule(item, self.now, stop <= self.now)
        return issued

    def push(self, p, backlog_ms=0, queue=0, *, compressed=None):
        with self.lock:
            if self.done:
                raise ValueError("Capture has ended")
            if p.ready < self.now:
                raise ValueError("Stream delivery went backwards")
            self.now = p.ready
            self.queue_depth = queue
            self.lag = max(0, round(backlog_ms))
            self.peak_lag = max(self.peak_lag, self.lag)
            last = self._last_packet.get(p.kind, self._coverage_start)
            threshold = self.engine.limit if p.kind == "video" else 5
            if p.kind == "audio" and self.audio_required and last == 0:
                threshold = 0
            if p.start - last > threshold:
                self.gap(last, p.start, p.kind + " timestamp gap")
            self._last_packet[p.kind] = p.ready
            facts = self.engine.process(p)
            if self.folder:
                if p.kind == "audio":
                    self.ring.append(p)
                elif p.start - self.last_jpeg >= 50 or facts:
                    self.ring.append(
                        replace(p, data=compressed if compressed is not None else jpeg(p.data))
                    )
                    self.last_jpeg = p.start
                earliest = min(
                    [self.now - self.keep_ms] + [v[0]["play_from"] for v in self.jobs.values()]
                )
                while self.ring and self.ring[0].ready < earliest - 150:
                    self.ring.popleft()
            through = self.now
            if self.video_required:
                through = min(through, self._last_packet.get("video", -1))
            if self.audio_required:
                through = min(through, self._last_packet.get("audio", 0) - 1)
            if self.engine.models and self.audio_required:
                through = min(through, self.engine.models.watermark())
            relevant = [
                f
                for f in facts
                if f.lane != "gap"
                and (
                    (self.audio_required and f.lane in ("sound", "speech"))
                    or (self.video_required and f.lane not in ("sound", "speech"))
                )
            ]
            # Frames at a repeated PTS can never be new physical occurrences.
            relevant = [f for f in relevant if f.start > self.timeline.watermark]
            hits = self.timeline.advance(relevant, self.now, max(self.timeline.watermark, through))
            issued = self._publish(hits, time.monotonic())
            self._finish_jobs(self.now)
            return issued

    def _lost_recognition(self, end):
        left = self.timeline.speech.left
        starts = [t for t in (self.engine.open_audio, left.start if left else None) if t is not None]
        if starts and min(starts) < end:
            self._record_gap(dict(start=min(starts), end=end, reason="unfinished audio recognition"))

    def close(self, *, interrupted=False):
        with self.lock:
            if self.done:
                return self.status()
            audio_end = self._last_packet.get("audio", self._coverage_start)
            video_end = self._last_packet.get("video", self._coverage_start)
            through = self.now
            if self.audio_required:
                through = min(through, audio_end - 1)
            if self.video_required and (
                interrupted
                or "video" not in self._last_packet
                or self.now - video_end > self.engine.limit
            ):
                through = min(through, video_end)
            if self.audio and self.now > audio_end:
                self._record_gap(dict(start=audio_end, end=self.now, reason="audio missing at stop"))
            if self.now - video_end > self.engine.limit:
                self._record_gap(dict(start=video_end, end=self.now, reason="video missing at stop"))
            if interrupted:
                # A cancelled replay cannot certify the absence of a phrase
                # whose continuation has yet to arrive.
                self._lost_recognition(self.now)
            else:
                fs = [f for f in self.engine.finish(audio_end) if f.start > self.timeline.watermark]
                settled = max(self.timeline.watermark, through)
                tail_missing = self.audio_required and self.now > audio_end
                hits = self.timeline.advance(fs, self.now, settled, final=not tail_missing)
                if tail_missing:
                    self._lost_recognition(audio_end)
                self._publish(hits, time.monotonic())
            self.timeline.pending.clear()
            self._finish_jobs(self.now, True)
            self.done = True
            self.jpeg_cache = None
            self.ring.clear()
        if self.writer:
            self.writer.shutdown(wait=True)
        return self.status()


def replay(path, rule, *, pace=False, stop=None, progress=None, **options):
    info = probe(path)
    m = Monitor(rule, audio=info["audio"], fps=info["fps"], **options)
    completed = False
    try:
        with contextlib.closing(packets(path, info=info)) as stream:
            last = -1000
            for p in stream:
                if stop and stop():
                    break
                if pace:
                    if m.wall_start is None:
                        m.wall_start = time.monotonic()
                    due = m.wall_start + p.ready / 1000
                    if due > time.monotonic():
                        time.sleep(max(0, due - time.monotonic()))
                    lag = (time.monotonic() - due) * 1000
                else:
                    lag = 0
                hits = m.push(p, lag)
                if progress and (hits or m.now - last >= 250):
                    progress(m.status())
                    last = m.now
            else:
                completed = True
    finally:
        m.close(interrupted=not completed)
    return m.status()
