"""Project persistence, checkpointed indexing and portable derived data."""

from __future__ import annotations

import contextlib
import heapq
import json
import re
import sqlite3
from bisect import bisect_right
from dataclasses import asdict
from itertools import groupby
from pathlib import Path

from . import media
from .analyze import Analyzer
from .rules import FAST, Fact, Matcher, Rule, SpeechJoins, canonical, number

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
    id TEXT PRIMARY KEY, name TEXT, path TEXT, size INTEGER, modified INTEGER, changed INTEGER,
    duration INTEGER, audio INTEGER, fps REAL, profile TEXT, checkpoint INTEGER DEFAULT -1,
    complete INTEGER DEFAULT 0, frames INTEGER DEFAULT 0, samples INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS facts(
    source TEXT REFERENCES sources(id) ON DELETE CASCADE,
    lane TEXT, text TEXT, start INTEGER, end INTEGER, ready INTEGER, score REAL, vector TEXT
);
CREATE INDEX IF NOT EXISTS time_idx ON facts(source,start);
CREATE INDEX IF NOT EXISTS lane_idx ON facts(source,lane,start);
CREATE TABLE IF NOT EXISTS rules(name TEXT PRIMARY KEY, definition TEXT);
CREATE TABLE IF NOT EXISTS frontiers(
    source TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
    audio INTEGER,video INTEGER,settled INTEGER
);
CREATE TABLE IF NOT EXISTS rebuilds(
    source TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
    profile TEXT, checkpoint INTEGER DEFAULT -1, frames INTEGER DEFAULT 0, samples INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rebuild_facts(
    source TEXT REFERENCES rebuilds(source) ON DELETE CASCADE,
    lane TEXT, text TEXT, start INTEGER, end INTEGER, ready INTEGER, score REAL, vector TEXT
);
CREATE INDEX IF NOT EXISTS rebuild_source ON rebuild_facts(source);
-- Historic builds allowed 100 ms at the tail. Use persisted audio
-- frontiers to recover only demonstrably missing time, once per recording.
INSERT INTO facts(source,lane,text,start,end,ready,score,vector)
SELECT s.id,'gap','audio',f.audio,s.duration,s.duration,1,''
FROM sources s JOIN frontiers f ON f.source=s.id
WHERE s.complete=1 AND s.audio=1 AND f.audio>=0 AND f.audio<s.duration
AND NOT EXISTS (SELECT 1 FROM facts g WHERE g.source=s.id AND g.lane='gap'
    AND g.text='audio' AND g.start<=f.audio AND g.end>=s.duration);
PRAGMA user_version=1;
"""


def stamp(path):
    st = Path(path).stat()
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns


def verified_stamp(path, sid, before):
    """An extended attribute can change ctime without changing a byte."""
    after = stamp(path)
    if before[:2] != after[:2]:
        raise ValueError("Source changed during verification")
    if before != after and (media.digest(path) != sid or stamp(path) != after):
        raise ValueError("Source changed during verification")
    return after


def state(row, deep=False):
    path = row["path"]
    if not path:
        return "unlinked"
    try:
        observed = stamp(path)
        if observed[:2] != (row["size"], row["modified"]):
            return "stale"
        if deep or observed[2] != row["changed"]:
            if media.digest(path) != row["id"] or stamp(path) != observed:
                return "stale"
    except OSError:
        return "missing"
    return "ready" if row["complete"] else "paused"


def require_current(row):
    status = state(row)
    if status not in ("ready", "paused"):
        raise ValueError(f"Source {status}. Relink the original or index the changed file.")
    return Path(row["path"])


def merge_ranges(ranges):
    merged = []
    for start, end in sorted(ranges):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def coverage(row, gaps, status=None):
    status = status or state(row)
    valid = status in ("ready", "paused")
    stop = max(0, min(row["duration"], row["checkpoint"])) if valid else 0
    holes = merge_ranges((max(0, a), min(b, stop)) for a, b in gaps)
    duration = row["duration"]
    good = stop - sum(b - a for a, b in holes)
    return dict(
        status=status,
        analyzed_ms=good,
        total_ms=duration,
        through_ms=stop,
        gap_ms=stop - good,
        gaps=holes,
        fraction=round(good / max(1, duration), 6),
        frames=row["frames"],
        audio_ms=round(row["samples"] / 16),
        profile=row["profile"],
        has_audio=bool(row["audio"]),
    )


def relevant_gap(fact, duration, *, audio=False, video=True, recognition=False):
    """A short or delayed soundtrack cannot invalidate independent visual evidence."""
    if fact.text == "recognition":
        return recognition
    if fact.start == 0 or fact.end >= duration:
        if fact.text == "audio":
            return audio
        if fact.text == "video":
            return video
    # Internal breaks reset the shared state of the feature extractors.
    return True


def partial_channels(rule, row):
    """A positive description can still match through other available lanes."""
    available = set(row["profile"].split("+"))
    missing = set()
    for term in rule.steps:
        if term.lane != "any":
            continue
        expected = {"scene", "object", "text"}
        if row["audio"]:
            expected.update(("sound", "speech"))
        if "scene" in available and not term.positive:
            missing.add("description encoder")
        missing.update(expected - available)
    return sorted(missing)


def missing_channels(rule, row):
    """Absent inputs cannot be used to establish an exclusion."""
    profile = row["profile"].split("+")
    missing = set()
    for step in rule.steps + rule.exclude:
        if step.lane in ("speech", "sound") and not row["audio"]:
            missing.add("audio track")
        if step.lane in ("speech", "text", "scene", "object") and step.lane not in profile:
            missing.add(step.lane)
        if (
            step.lane == "sound"
            and step.text.casefold() not in ("tone", "clap")
            and "sound" not in profile
        ):
            missing.add("sound labels")
        if (
            step.lane == "action"
            and step.text.casefold()
            not in ("motion", "moves left", "moves right", "moves up", "moves down")
            and ("scene" not in profile or not step.positive)
        ):
            missing.add("action description")
        if step.lane == "scene" and not step.positive:
            missing.add("description encoder")
        if step.lane == "any" and step in rule.steps:
            lexical = bool(set(profile).intersection(("object", "text"))) or (
                row["audio"] and bool(set(profile).intersection(("speech", "sound")))
            )
            semantic = bool(step.positive) and "scene" in profile
            if not (lexical or semantic or canonical(step.text) in FAST):
                missing.add("description search")
        if step.lane == "any" and step in rule.exclude:
            # An unrestricted exclusion requires every searchable channel.
            missing.update(set(("object", "scene", "sound", "speech", "text")) - set(profile))
            if not step.positive:
                missing.add("description encoder")
            if not row["audio"]:
                missing.add("audio track")
    return sorted(missing)


def needs_windows(rule, row):
    profile = set(row["profile"].split("+"))
    return bool(
        row["audio"]
        and any(
            t.lane == "speech"
            or (t.lane == "sound" and t.text.casefold() not in ("tone", "clap"))
            or (t.lane == "any" and profile.intersection(("speech", "sound")))
            for t in rule.steps + rule.exclude
        )
    )


class Project:
    def __init__(self, folder):
        self.root = Path(folder).expanduser().resolve()
        self.root.mkdir(exist_ok=True, parents=True, mode=0o700)
        self.db = self.root / "index.sqlite3"
        with self.connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                raise ValueError("Unsupported project version. Open a matching Event Lens version.")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def row(self, sid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("Unknown source")
            return dict(row)

    def sources(self, deep=False):
        with self.connect() as db:
            result = []
            for row in db.execute("SELECT * FROM sources ORDER BY rowid"):
                staged = db.execute(
                    "SELECT profile,checkpoint FROM rebuilds WHERE source=?", (row["id"],)
                ).fetchone()
                gaps = db.execute(
                    "SELECT start,end FROM facts WHERE source=? AND lane='gap'", (row["id"],)
                )
                result.append(
                    dict(
                        id=row["id"],
                        name=row["name"],
                        duration=row["duration"],
                        rebuild=dict(staged) if staged else None,
                        coverage=coverage(row, gaps, state(row, deep)),
                    )
                )
            return result

    def relink(self, sid, replacement):
        self.row(sid)
        path = Path(replacement).expanduser().resolve(strict=True)
        media.local(path)
        before = stamp(path)
        if media.digest(path) != sid:
            raise ValueError("Content differs. Reindex this video or select an identical copy.")
        before = verified_stamp(path, sid, before)
        with self.connect() as db:
            db.execute(
                "UPDATE sources SET path=?,name=?,size=?,modified=?,changed=? WHERE id=?",
                (str(path), path.name, *before, sid),
            )
        return sid

    def delete(self, sid):
        # No original or user-selected output is ever unlinked.
        with self.connect() as db:
            if db.execute("DELETE FROM sources WHERE id=?", (sid,)).rowcount != 1:
                raise ValueError("Unknown source")
        with self.connect() as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def save_rule(self, rule):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO rules VALUES (?,?)", (rule.name, json.dumps(rule.json())))
        return rule.json()

    def rules(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT definition FROM rules ORDER BY name")]

    def forget_rule(self, name):
        with self.connect() as db:
            db.execute("DELETE FROM rules WHERE name=?", (name,))

    def _prepare(self, path, profile):
        path = Path(path).expanduser().resolve(strict=True)
        media.local(path)
        before = stamp(path)
        sid = media.digest(path)
        info = media.probe(path)
        if not info["duration"]:
            raise ValueError("Empty video")
        before = verified_stamp(path, sid, before)
        staged = None
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
            if old and old["profile"] != profile:
                # The working index remains searchable during an upgrade.
                db.execute("DELETE FROM rebuilds WHERE source=? AND profile<>?", (sid, profile))
                db.execute("INSERT OR IGNORE INTO rebuilds(source,profile) VALUES (?,?)", (sid, profile))
                staged = db.execute(
                    "SELECT profile,checkpoint,frames,samples FROM rebuilds WHERE source=?", (sid,)
                ).fetchone()
            if old:
                db.execute(
                    "UPDATE sources SET path=?,name=?,size=?,modified=?,changed=? WHERE id=?",
                    (str(path), path.name, *before, sid),
                )
            else:
                db.execute(
                    """INSERT INTO sources(id,name,path,size,modified,changed,duration,audio,fps,profile)
                             VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        sid,
                        path.name,
                        str(path),
                        *before,
                        info["duration"],
                        info["audio"],
                        info["fps"],
                        profile,
                    ),
                )
        current = self.row(sid)
        if staged:
            current.update(dict(staged), rebuilding=True, complete=0)
        return current

    def resume_profile(self, sid):
        with self.connect() as db:
            row = db.execute(
                """SELECT coalesce(r.profile,s.profile) FROM sources s
                   LEFT JOIN rebuilds r ON r.source=s.id WHERE s.id=?""",
                (sid,),
            ).fetchone()
        if not row:
            raise ValueError("Unknown source")
        return row[0].split("+")[1:]

    def index(self, path, *, models=None, progress=None, cancel=None, chunk_ms=15000):
        number(chunk_ms, 200, 600000, "chunk_ms")
        row = self._prepare(path, models.profile if models else "signal")
        sid = row["id"]
        if row["complete"]:
            if progress:
                progress(dict(id=sid, through=row["duration"], duration=row["duration"], reused=True))
            return sid
        # Replay a bounded prefix on resume, preserving the signal state across
        # transaction boundaries. Only unseen delivery times will be inserted.
        prior = row["checkpoint"]
        rewind = max(0, (prior // 4000 - 2) * 4000)
        path = Path(row["path"])
        engine = Analyzer(models, fps=row["fps"])
        pending = []
        frames, samples = row["frames"], row["samples"]
        now = prior
        end_by_kind = {}
        last_commit = prior
        stopped = False

        def commit(through, done=False):
            nonlocal last_commit
            require_current(row)
            with self.connect() as db:
                replacing = row.get("rebuilding", False)
                if replacing:
                    updated = db.execute(
                        """UPDATE rebuilds SET checkpoint=?,frames=?,samples=?
                              WHERE source=? AND checkpoint=? AND profile=?""",
                        (through, frames, samples, sid, last_commit, row["profile"]),
                    ).rowcount
                else:
                    updated = db.execute(
                        """UPDATE sources SET checkpoint=?,complete=?,frames=?,samples=?
                              WHERE id=? AND checkpoint=? AND profile=?""",
                        (through, int(done), frames, samples, sid, last_commit, row["profile"]),
                    ).rowcount
                if updated != 1:
                    raise ValueError("Another job changed this index")
                db.executemany(
                    "INSERT INTO rebuild_facts VALUES(?,?,?,?,?,?,?,?)"
                    if replacing
                    else "INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
                    ((sid, f.lane, f.text, f.start, f.end, f.ready, f.score, f.vector) for f in pending),
                )
                if replacing and done:
                    # Replace observations, metadata and channel frontiers in
                    # one transaction. A failure rolls the entire swap back.
                    db.execute("DELETE FROM facts WHERE source=?", (sid,))
                    db.execute(
                        "INSERT INTO facts SELECT * FROM rebuild_facts WHERE source=? ORDER BY rowid",
                        (sid,),
                    )
                    db.execute(
                        """UPDATE sources SET profile=?,checkpoint=?,frames=?,samples=?,complete=1
                            WHERE id=?""",
                        (row["profile"], through, frames, samples, sid),
                    )
                    db.execute("DELETE FROM rebuilds WHERE source=?", (sid,))
                if not replacing or done:
                    db.execute(
                        "INSERT OR REPLACE INTO frontiers VALUES(?,?,?,?)",
                        (
                            sid,
                            end_by_kind.get("audio", 0),
                            end_by_kind.get("video", -1),
                            min(through, engine.models.watermark() + 1) if engine.models else through,
                        ),
                    )
            pending.clear()
            last_commit = through
            if progress:
                progress(
                    dict(
                        id=sid,
                        through=through,
                        duration=row["duration"],
                        complete=done,
                        frames=frames,
                        rebuilding=row.get("rebuilding", False),
                    )
                )

        with contextlib.closing(media.packets(path, rewind, row)) as stream:
            for p in stream:
                if (
                    p.ready > now
                    and now > prior
                    and (now - last_commit >= chunk_ms or (cancel and cancel()))
                ):
                    commit(now)
                    if cancel and cancel():
                        stopped = True
                        break
                first = p.kind not in end_by_kind
                end_by_kind[p.kind] = p.ready
                facts = engine.process(p)
                if p.ready <= prior:
                    continue
                if first and prior < 0 and p.start > (0 if p.kind == "audio" else 100):
                    facts.append(Fact("gap", p.kind, 0, p.start, p.ready))
                pending.extend(facts)
                now = max(now, p.ready)
                if p.kind == "video":
                    frames += 1
                else:
                    samples += len(p.data) // 2
        if not stopped:
            if not frames:
                raise ValueError("No frames decoded")
            duration = row["duration"]
            for kind in ["video", "audio"] if row["audio"] else ["video"]:
                end = end_by_kind.get(kind, 0)
                if duration - end > (engine.limit if kind == "video" else 0):
                    pending.append(Fact("gap", kind, end, duration, duration))
            # The final frame and the last received audio sample can differ.
            # Never enlarge an ASR result to cover missing audio at the tail.
            pending.extend(engine.finish(end_by_kind.get("audio", 0)))
            commit(duration, True)
        return sid

    def facts(self, sid, lanes=None):
        with self.connect() as db:
            yield from self._facts(db, sid, lanes)

    def _facts(self, db, sid, lanes=None):
        args = [sid]
        sql = "SELECT lane,text,start,end,ready,score,vector FROM facts WHERE source=?"
        if lanes:
            sql += " AND lane IN (" + ",".join("?" for _ in lanes) + ")"
            args.extend(lanes)
        for row in db.execute(sql + " ORDER BY start,rowid", args):
            yield Fact(*row)

    def search(self, rule, sid=None, limit=500):
        # A model upgrade can swap all observations during a long search.
        # Source profiles, frontiers, gaps and cues must share one WAL snapshot.
        with self.connect() as db:
            db.execute("BEGIN")
            return self._search(db, rule, sid, limit)

    def _search(self, db, rule, sid, limit):
        number(limit, 1, 10000, "limit")
        matches, reports = [], []
        count = 0
        selection = (
            db.execute("SELECT * FROM sources WHERE id=?", (sid,))
            if sid
            else db.execute("SELECT * FROM sources ORDER BY rowid")
        )
        selected = [dict(row) for row in selection]
        if sid and not selected:
            raise ValueError("Unknown source")
        lanes = {t.lane for t in rule.steps + rule.exclude}
        if "any" in lanes:
            lanes |= {"action", "object", "visual", "text", "speech", "sound", "scene"}
        lanes.add("gap")
        for row in selected:
            ident = row["id"]
            slow = needs_windows(rule, row)
            needs_audio = bool(row["audio"] and lanes.intersection({"speech", "sound"}))
            needs_video = bool(lanes - {"speech", "sound", "gap"})

            def applies(fact):
                return relevant_gap(
                    fact, row["duration"], audio=needs_audio, video=needs_video, recognition=slow
                )

            gaps = [(f.start, f.end) for f in self._facts(db, ident, ["gap"]) if applies(f)]
            closed = [f.end for f in self._facts(db, ident, ["window"])] if slow else []
            available = row["checkpoint"]
            settled_audio = row["checkpoint"]
            if not row["complete"]:
                # An open recording may have speculative facts ahead of a slow
                # channel. Expose only the prefix all required channels cover.
                frontier = db.execute("SELECT * FROM frontiers WHERE source=?", (ident,)).fetchone()
                if frontier is None:
                    row["checkpoint"] = settled_audio = 0
                else:
                    settled_audio = min(settled_audio, frontier["settled"])
                    stops = [row["checkpoint"]]
                    if needs_video:
                        stops.append(frontier["video"] + 1)
                    if needs_audio:
                        stops.append(frontier["audio"])
                    if slow:
                        stops.append(frontier["settled"])
                    row["checkpoint"] = max(0, min(stops))
            joined = []
            waits = set()
            speech = SpeechJoins(rule)
            if speech.phrases and slow and "speech" in row["profile"].split("+"):
                for f in self._facts(db, ident, ["speech"]):
                    if not row["complete"] and f.ready > settled_audio:
                        break
                    additional, _ = speech.advance([f], f.end - 1)
                    joined.extend(
                        item
                        for item in additional
                        if not any(a < item.end and item.start < b for a, b in gaps)
                    )
                    if speech.left:
                        waits.add(f.start)
                        if any(a <= f.end < b for a, b in gaps):
                            # The gap interrupted a possible phrase continuation.
                            gaps.append((f.start, f.end))
                if not row["complete"]:
                    _, safe = speech.advance([], settled_audio - 1)
                    row["checkpoint"] = min(row["checkpoint"], safe + 1)
            report = coverage(row, gaps)
            report.update(
                id=ident,
                name=row["name"],
                missing=missing_channels(rule, row),
                partial=partial_channels(rule, row),
                matches=0,
            )
            reports.append(report)
            if report["status"] not in ("ready", "paused") or report["missing"]:
                continue
            matcher = Matcher(rule, ident)
            start_count = count
            start_hits = len(matches)

            def append_events(events):
                nonlocal count
                for event in events:
                    count += 1
                    if len(matches) < limit:
                        hit = event.public()
                        hit.update(
                            source=ident,
                            name=row["name"],
                            play_from=max(0, event.start - rule.pre_ms),
                            play_to=min(
                                report["through_ms"], max(event.start + 1, event.end) + rule.post_ms
                            ),
                        )
                        matches.append(hit)

            facts = (f for f in self._facts(db, ident, lanes) if f.lane != "gap" or applies(f))
            if joined:
                facts = heapq.merge(facts, joined, key=lambda f: f.start)
            for t, group in groupby(facts, key=lambda f: f.start):
                if t >= report["through_ms"]:
                    break
                fs = list(group)
                if any(a <= t < b for a, b in report["gaps"]):
                    if matcher.tentative:
                        append_events(matcher.settle(t - 1, max(matcher.clock, t)))
                    matcher.reset()
                    continue
                # A four-second environmental label cannot delay a precise
                # signal-only filter just because both share the sound lane.
                if not slow:
                    fs = [f for f in fs if f.latest_onset == f.start]
                    if not fs:
                        continue
                now = max(matcher.clock, max(f.ready for f in fs))
                if slow:
                    # Empty ASR windows matter as much as positive words for
                    # exclusions. Older projects lack the per-window timestamps.
                    if closed:
                        pos = bisect_right(closed, t) + int(t in waits)
                        decision = closed[pos] if pos < len(closed) else row["duration"]
                    else:
                        decision = min(row["duration"], (t // 4000 + 1 + int(t in waits)) * 4000)
                    now = max(now, decision)
                # A video watermark limits eligible onsets, not when an audio
                # result was delivered. Both must be inside the recorded prefix.
                if not row["complete"] and now > available:
                    break
                if matcher.tentative:
                    # All groups before t have been inspected. No later
                    # image is needed to establish the earlier window.
                    limit_onset = matcher.tentative.evidence[-1].latest_onset
                    append_events(
                        matcher.settle(min(t - 1, limit_onset), max(matcher.clock, limit_onset))
                    )
                append_events(matcher.feed(fs, now))
            if matcher.tentative:
                last = matcher.tentative.evidence[-1].latest_onset
                append_events(
                    matcher.settle(min(report["through_ms"] - 1, last), max(matcher.clock, last))
                )
            if state(row) not in ("ready", "paused"):
                del matches[start_hits:]
                count = start_count
                report["status"] = "stale"
                report["analyzed_ms"] = 0
            report["matches"] = count - start_count
        used = sum(r["analyzed_ms"] for r in reports if not r["missing"])
        total = sum(r["total_ms"] for r in reports)
        qualified = bool(
            total and used == total and all(r["status"] == "ready" and not r["partial"] for r in reports)
        )
        return dict(
            rule=rule.json(),
            matches=matches,
            count=count,
            truncated=count > len(matches),
            analyzed_ms=used,
            total_ms=total,
            complete=qualified,
            sources=reports,
            answer=f"{count} observed match{'es' if count != 1 else ''} across {used / 1000:.2f} of {total / 1000:.2f} s."
            + (" Remaining footage or channels are unknown." if not qualified else ""),
            citations=[
                dict(source=h["source"], start=h["start"], end=h["end"], id=h["id"])
                for h in matches[:12]
            ],
        )

    def _visual_choices(self, db, row, vector, mode, duration=None):
        from .ranking import clusters, review_window
        from .rules import similarity

        limit = min(row["checkpoint"], duration or row["duration"])
        samples = [
            (f.start, similarity(f.vector, vector, "scene"))
            for f in self._facts(db, row["id"], ["scene"])
            if f.start < limit
        ]
        spans = clusters(samples, limit)
        if mode == "moment":
            spans = review_window(samples, limit, spans, centered=True)
        for a, b in spans:
            t, score = max((p for p in samples if a <= p[0] < b), key=lambda p: p[1])
            yield a, b, t, score

    def rank_visual(self, sid, vector, duration=None):
        """Original per-recording clusters used by the public comparison."""
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("Unknown source")
            require_current(row)
            if "scene" not in row["profile"].split("+"):
                raise ValueError("Index this video with the scene model first")
            items = list(self._visual_choices(db, row, vector, "peaks", duration))
            return [[a, b] for a, b, _, _ in items], [t for _, _, t, _ in items]

    def review_scenes(self, vector, sid=None, *, mode="moment"):
        """Rank by the cited frame's cosine score across all selected recordings."""
        if mode not in ("moment", "peaks"):
            raise ValueError("Choose moment or peaks for visual review")
        results = []
        with self.connect() as db:
            db.execute("BEGIN")
            selection = (
                db.execute("SELECT * FROM sources WHERE id=?", (sid,))
                if sid
                else db.execute("SELECT * FROM sources ORDER BY rowid")
            )
            for row in selection:
                if "scene" not in row["profile"].split("+") or state(row) not in ("paused", "ready"):
                    continue
                gaps = [
                    (f.start, f.end)
                    for f in self._facts(db, row["id"], ["gap"])
                    if relevant_gap(f, row["duration"])
                ]
                suggestions = []
                for i, (a, b, t, score) in enumerate(self._visual_choices(db, row, vector, mode), 1):
                    if any(left < b and a < right for left, right in gaps):
                        continue
                    suggestions.append(
                        dict(
                            name=row["name"],
                            source=row["id"],
                            start=a,
                            end=b,
                            source_rank=i,
                            score=score,
                            citation=t,
                            mode=mode,
                        )
                    )
                if state(row) in ("paused", "ready"):
                    results.extend(suggestions)
        results.sort(key=lambda r: (-r["score"], r["source"], r["start"]))
        return results

    def chapters(self, sid, minimum=3000):
        row = self.row(sid)
        require_current(row)
        out = []
        for f in self.facts(sid, ["speech", "text", "visual", "sound", "action", "object", "gap"]):
            if (
                not out
                or f.lane == "gap"
                or (
                    f.start - out[-1]["start"] >= minimum
                    and (f.text == "cut" or f.start - out[-1]["start"] >= 30000 or out[-1]["gap"])
                )
            ):
                out.append(dict(start=f.start if out else 0, gap=f.lane == "gap", evidence=[]))
            items = out[-1]["evidence"]
            if len(items) < 12 and f.text not in [i["text"] for i in items]:
                items.append(f.public())
        if not out:
            out.append(dict(start=0, gap=False, evidence=[]))
        for i, ch in enumerate(out):
            ch["source"] = sid
            ch["end"] = out[i + 1]["start"] if i + 1 < len(out) else max(0, row["checkpoint"])
            ch["title"] = (
                "Coverage gap"
                if ch["gap"]
                else " · ".join(e["text"] for e in ch["evidence"][:3])[:130] or "No indexed cues"
            )
        return out

    def transfer(self, path):
        """Stream a path-free JSONL bundle. Never export source pixels, cookies or settings."""
        path = Path(path)
        with path.open("x", encoding="utf8") as out:

            def put(kind, data):
                out.write(json.dumps([kind, data], separators=(",", ":"), allow_nan=False) + "\n")

            put("event-lens", 1)
            for rule in self.rules():
                put("rule", rule)
            with self.connect() as db:
                db.execute("BEGIN")
                for row in db.execute("SELECT * FROM sources ORDER BY id"):
                    meta = {k: row[k] for k in row.keys() if k not in ("path", "modified", "changed")}
                    if not row["complete"]:
                        point = db.execute(
                            "SELECT audio,video,settled FROM frontiers WHERE source=?", (row["id"],)
                        ).fetchone()
                        if point:
                            meta["frontier"] = {
                                k: min(point[k], row["checkpoint"]) for k in point.keys()
                            }
                    put("source", meta)
                    for f in db.execute(
                        "SELECT lane,text,start,end,ready,score,vector FROM facts WHERE source=? ORDER BY rowid",
                        (row["id"],),
                    ):
                        put("fact", dict(f))
            put("end", 1)
        return str(path)

    def restore(self, path):
        with self.connect() as db, Path(path).open(encoding="utf8") as fp:
            if json.loads(fp.readline(1024)) != ["event-lens", 1]:
                raise ValueError("Unsupported transfer format")
            sid = None
            while line := fp.readline(262144):
                if not line.endswith("\n"):
                    raise ValueError("Incomplete or oversized record")
                kind, obj = json.loads(line)
                if kind == "source":
                    sid = obj["id"]
                    name = obj["name"]
                    if (
                        not re.fullmatch("[0-9a-f]{64}", sid)
                        or not name
                        or any(c in name for c in "/\\\0")
                    ):
                        raise ValueError("Invalid source identity")
                    for key in (
                        "duration",
                        "size",
                        "frames",
                        "samples",
                        "checkpoint",
                        "audio",
                        "complete",
                    ):
                        number(
                            obj[key],
                            -1 if key == "checkpoint" else 0,
                            1 if key in ("audio", "complete") else 10**16,
                            key,
                        )
                    if not 0 <= obj["fps"] <= 100000 or not re.fullmatch(
                        r"[A-Za-z0-9+_.-]{1,160}", obj["profile"]
                    ):
                        raise ValueError("Invalid source profile")
                    duration = obj["duration"]
                    if obj["checkpoint"] > duration or (
                        obj["complete"] and obj["checkpoint"] != duration
                    ):
                        raise ValueError("Invalid checkpoint")
                    db.execute(
                        "INSERT INTO sources VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            sid,
                            name,
                            "",
                            obj["size"],
                            0,
                            0,
                            duration,
                            obj["audio"],
                            obj["fps"],
                            obj["profile"],
                            obj["checkpoint"],
                            obj["complete"],
                            obj["frames"],
                            obj["samples"],
                        ),
                    )
                    if "frontier" in obj:
                        f = obj["frontier"]
                        if (
                            obj["complete"]
                            or not isinstance(f, dict)
                            or set(f) != {"audio", "video", "settled"}
                        ):
                            raise ValueError("Invalid transfer frontier")
                        point = [
                            number(f[k], -1, obj["checkpoint"], k) for k in ("audio", "video", "settled")
                        ]
                        db.execute("INSERT INTO frontiers VALUES(?,?,?,?)", (sid, *point))
                elif kind == "rule":
                    r = Rule.parse(obj)
                    db.execute("INSERT INTO rules VALUES(?,?)", (r.name, json.dumps(r.json())))
                elif kind == "fact" and sid:
                    f = Fact(**obj)
                    if f.ready > duration + 500:
                        raise ValueError("Evidence extends past the source")
                    db.execute("INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)", (sid, *asdict(f).values()))
                elif kind == "end" and obj == 1 and not fp.read(1):
                    return
                else:
                    raise ValueError("Unexpected transfer entry")
            raise ValueError("Truncated project")
