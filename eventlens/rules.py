"""Time-ordered, evidence-bearing event rules shared by search and monitoring."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import unicodedata
from collections import deque
from dataclasses import asdict, dataclass
from functools import lru_cache

import numpy as np

LANES = ("any", "sound", "visual", "speech", "text", "object", "action", "frame", "scene")
FAST = {
    "tone": "sound",
    "beep": "sound",
    "chime": "sound",
    "clap": "sound",
    "flash": "visual",
    "bright flash": "visual",
    "motion": "action",
    "movement": "action",
    "moves left": "action",
    "moves right": "action",
    "moves up": "action",
    "moves down": "action",
    "cut": "visual",
    "red": "visual",
    "green": "visual",
    "blue": "visual",
    "yellow": "visual",
    "orange": "visual",
    "purple": "visual",
}
ALIASES = {"beep": "tone", "chime": "tone", "bright flash": "flash", "movement": "motion"}


def canonical(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def number(value, lo, hi, field):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{field} must be an integer from {lo} to {hi}")
    return value


def pack_vector(arr):
    return base64.b64encode(np.asarray(arr, dtype="<f2").tobytes()).decode("ascii")


@lru_cache(maxsize=512)
def unpack_vector(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 8192:
        raise ValueError("Invalid example")
    a = np.frombuffer(base64.b64decode(value, validate=True), dtype="<f2").astype(np.float32)
    if not a.size or not np.isfinite(a).all():
        raise ValueError("Invalid descriptor")
    return a


def similarity(a, b, lane):
    x = unpack_vector(a)
    y = unpack_vector(b)
    if x.shape != y.shape:
        return -1.0
    if lane == "frame":
        return 1.0 - float(np.sqrt(np.mean(np.square(x - y))))
    return float(np.dot(x, y) / max(np.linalg.norm(x) * np.linalg.norm(y), 1e-9))


@dataclass(frozen=True)
class Fact:
    lane: str
    text: str
    start: int
    end: int
    ready: int
    score: float = 1.0
    vector: str = ""

    def __post_init__(self):
        if (
            self.lane not in (*LANES[1:], "gap", "window")
            or not isinstance(self.text, str)
            or len(self.text) > 4096
        ):
            raise ValueError("Invalid evidence")
        number(self.start, 0, 10**12, "start")
        number(self.end, self.start, 10**12, "end")
        number(self.ready, self.end, 10**12, "ready")
        if not 0 <= self.score <= 1:
            raise ValueError("Invalid evidence score")
        if self.vector:
            unpack_vector(self.vector)

    @property
    def latest_onset(self):
        # An ASR phrase or audio class is evidence somewhere in a window.
        # Only a signal detector identifies a specific block onset.
        if self.lane == "speech" or (self.lane == "sound" and self.text not in ("tone", "clap")):
            return max(self.start, self.end - 1)
        return self.start

    def public(self):
        return dict(
            {k: v for k, v in asdict(self).items() if k != "vector"}, latest_onset=self.latest_onset
        )


@dataclass(frozen=True)
class JoinedSpeech(Fact):
    """An exact phrase spanning two adjacent recognition windows."""

    boundary: int = 0


@dataclass(frozen=True)
class Term:
    lane: str
    text: str = ""
    positive: tuple[str, ...] = ()
    negative: tuple[str, ...] = ()
    threshold: float | None = None

    def __post_init__(self):
        if self.lane not in LANES or not isinstance(self.text, str) or len(self.text) > 500:
            raise ValueError("Unknown channel or invalid text")
        if not canonical(self.text) and not self.positive:
            raise ValueError("Enter words or attach an example")
        if self.threshold is not None and not 0 <= self.threshold <= 1:
            raise ValueError("Similarity must be between 0 and 1")
        if self.positive or self.negative:
            if (
                self.lane not in ("scene", "frame", "action", "any")
                or len(self.positive) + len(self.negative) > 24
            ):
                raise ValueError("Use up to 24 visual examples")
            for value in self.positive + self.negative:
                unpack_vector(value)
        if self.lane == "frame" and not self.positive:
            raise ValueError("Attach a frame example")

    @classmethod
    def parse(cls, obj):
        if isinstance(obj, str):
            return describe(obj)
        if not isinstance(obj, dict):
            raise ValueError("A step needs a channel and words or examples")
        return cls(
            obj["lane"],
            obj.get("text", "").strip(),
            tuple(obj.get("positive", [])),
            tuple(obj.get("negative", [])),
            obj.get("threshold"),
        )

    def match(self, fact):
        if fact.lane in ("window", "gap"):
            return None
        if self.lane != "any" and fact.lane != self.lane:
            return None
        if fact.lane in ("scene", "frame") or (fact.lane == "action" and fact.vector):
            if not fact.vector or not self.positive or (self.lane == "any" and fact.lane != "scene"):
                return None
            best = max(similarity(fact.vector, v, fact.lane) for v in self.positive)
            limit = (
                self.threshold
                if self.threshold is not None
                else (0.91 if self.lane == "frame" else 0.24)
            )
            if best < limit or any(
                similarity(fact.vector, v, fact.lane) >= best - 0.01 for v in self.negative
            ):
                return None
            return max(0.0, min(1.0, best))
        if self.threshold is not None and fact.score < self.threshold:
            return None
        # Phrase matching is case and punctuation insensitive, but respects whole tokens.
        needle = canonical(self.text)
        if isinstance(fact, JoinedSpeech) and needle != fact.text:
            # Do not use the stitched text as a second copy of its component words.
            return None
        # Specialized signal terms cannot be supplied by an audio model
        # class whose name merely contains the same word.
        if self.lane == "sound" and needle in ("tone", "clap") and fact.text != needle:
            return None
        if not needle or (" " + needle + " ") not in (" " + canonical(fact.text) + " "):
            return None
        return fact.score


def describe(text):
    text = text.strip()
    if ":" in text and text.split(":", 1)[0].casefold() in LANES:
        lane, value = text.split(":", 1)
        return Term(lane.casefold(), value.strip().strip('"'))
    if text.startswith('"') and text.endswith('"'):
        return Term("speech", text[1:-1])
    key = re.sub(r"^(?:a|the|an) ", "", canonical(text))
    if key in FAST:
        return Term(FAST[key], ALIASES.get(key, key))
    return Term("any", text)


@dataclass(frozen=True)
class Rule:
    name: str
    steps: tuple[Term, ...]
    min_ms: int = 1
    within_ms: int = 2000
    exclude: tuple[Term, ...] = ()
    pre_ms: int = 1500
    post_ms: int = 2000
    cooldown_ms: int = 0

    def __post_init__(self):
        if not isinstance(self.name, str) or not 0 < len(self.name.strip()) <= 500:
            raise ValueError("Give the rule a name")
        if not 1 <= len(self.steps) <= 8 or len(self.exclude) > 8:
            raise ValueError("Use 1–8 ordered steps and up to 8 exclusions")
        number(self.within_ms, 1, 300000, "within_ms")
        number(self.min_ms, 0, self.within_ms, "min_ms")
        for key in ("pre_ms", "post_ms", "cooldown_ms"):
            number(getattr(self, key), 0, 60000, key)

    @classmethod
    def parse(cls, obj):
        if isinstance(obj, str):
            return parse_description(obj)
        if not isinstance(obj, dict):
            raise ValueError("Expected a rule")
        unknown = obj.keys() - cls.__dataclass_fields__.keys()
        if unknown:
            raise ValueError("Unknown rule fields " + ", ".join(sorted(unknown)))
        return cls(
            obj.get("name", "New event"),
            tuple(map(Term.parse, obj["steps"])),
            obj.get("min_ms", 1),
            obj.get("within_ms", 2000),
            tuple(map(Term.parse, obj.get("exclude", []))),
            obj.get("pre_ms", 1500),
            obj.get("post_ms", 2000),
            obj.get("cooldown_ms", 0),
        )

    def json(self):
        return json.loads(json.dumps(asdict(self)))

    @property
    def key(self):
        d = self.json()
        for k in ["name", "pre_ms", "post_ms"]:
            d.pop(k)
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


_DURATIONS = {
    word: i for i, word in enumerate("zero one two three four five six seven eight nine ten".split())
}
_VALUE = r"([0-9]+(?:\.[0-9]+)?|" + "|".join(_DURATIONS) + ")"
_UNIT = r"(ms|milliseconds?|s|secs?|seconds?)\b"
_TIMING = re.compile(
    rf"\s+within\s+{_VALUE}\s*{_UNIT}"
    rf"|\s+between\s+{_VALUE}(?:\s*{_UNIT})?\s+and\s+{_VALUE}\s*{_UNIT}"
    rf"|\s+{_VALUE}\s*{_UNIT}(?=\s+(?:after|before)\b)",
    re.I,
)


def _milliseconds(value, unit):
    value = value.lower()
    amount = _DURATIONS[value] if value in _DURATIONS else float(value)
    milliseconds = amount * (1 if unit.lower().startswith("m") else 1000)
    if milliseconds > 300000:
        raise ValueError("Use a time limit up to 300 seconds")
    return round(milliseconds)


def parse_description(value):
    """Parse connectors outside quoted speech or OCR phrases."""
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("Enter a description up to 500 characters")
    title = value.strip()
    quoted = []
    # Delimiters use non-whitespace private-use characters, so splitting
    # connectors never consumes a neighboring quoted phrase.
    if "\ue000" in title or "\ue001" in title:
        raise ValueError("Unsupported character in rule")

    def token(match):
        quoted.append(match.group(0))
        return f"\ue000{len(quoted) - 1}\ue001"

    def term(fragment):
        fragment = re.sub(r"\ue000([0-9]+)\ue001", lambda m: quoted[int(m[1])], fragment)
        return describe(fragment.strip(" ,"))

    masked = re.sub(r'"[^"]*"', token, title)
    if '"' in masked:
        raise ValueError("Close the quoted phrase")
    limit = 2000
    lower = 1
    moments = list(_TIMING.finditer(masked))
    if len(moments) > 1:
        raise ValueError("Use one first-to-last time limit")
    if moments:
        m = moments[0]
        if m[1]:
            limit = _milliseconds(m[1], m[2])
        elif m[3]:
            lower = _milliseconds(m[3], m[4] or m[6])
            limit = _milliseconds(m[5], m[6])
        else:
            lower = limit = _milliseconds(m[7], m[8])
        masked = masked[: m.start()] + masked[m.end() :]
    forbidden = re.split(r"\s+(?:without|except|excluding)\s+", masked, flags=re.I)
    head = forbidden.pop(0)
    order = re.split(r"\s+(?:then|followed by|before|→)\s+", head, flags=re.I)
    if len(order) == 1:
        order = list(reversed(re.split(r"\s+after\s+", head, flags=re.I)))
    return Rule(
        title,
        tuple(map(term, order)),
        min_ms=lower,
        within_ms=limit,
        exclude=tuple(map(term, forbidden)),
    )


@dataclass(frozen=True)
class Occurrence:
    id: str
    start: int
    end: int
    decision: int
    evidence: tuple[Fact, ...]
    scores: tuple[float, ...]

    def public(self):
        return dict(
            id=self.id,
            start=self.start,
            end=self.end,
            decision=self.decision,
            evidence=[dict(f.public(), match=round(s, 5)) for f, s in zip(self.evidence, self.scores)],
        )


class Matcher:
    """Feed groups in onset order after their channels have reported through that onset.

    Exclusions apply from the first through the final onset, inclusively.
    A completed chain consumes its starts. The next occurrence needs fresh evidence.
    """

    def __init__(self, rule, source="stream"):
        self.rule = rule
        self.source = source
        self.key = rule.key
        self.last = -1
        self.clock = -1
        self.reset()

    def reset(self):
        self.partial = [deque() for _ in self.rule.steps]
        self.active = {}
        self.blocked_until = -1
        self.last = -1
        self.consumed = -1
        self.tentative = None

    def settle(self, through, now):
        """A window-valued last step needs absence through its latest onset."""
        if through > now or now < self.clock:
            raise ValueError("Unobserved exclusion boundary")
        self.clock = now
        if self.tentative is None or self.tentative.evidence[-1].latest_onset > through:
            return []
        hit = self.tentative
        self.tentative = None
        self.consumed = hit.evidence[-1].latest_onset + self.rule.cooldown_ms
        return [Occurrence(hit.id, hit.start, hit.end, now, hit.evidence, hit.scores)]

    def feed(self, facts, now):
        if now < self.clock or any(f.ready > now for f in facts):
            raise ValueError("Decisions require an observed prefix in time order")
        self.clock = now
        if not facts:
            return []
        t = facts[0].start
        if any(f.start != t for f in facts) or t < self.last:
            raise ValueError("Group observations by ascending onset")
        self.last = t
        result = self.settle(t - 1, now)
        if any(f.lane == "gap" for f in facts):
            self.reset()
            return result
        rule = self.rule
        for q in self.partial:
            while q and q[0][0][0].start < t - rule.within_ms:
                q.popleft()
        for exc in rule.exclude:
            for f in facts:
                if exc.match(f) is not None:
                    self.blocked_until = max(self.blocked_until, f.start, f.end - 1)
        if t <= self.blocked_until:
            self.tentative = None
            for q in self.partial:
                q.clear()
            return result

        if self.tentative is not None:
            # Its last cue is still uncertain. Only a confirmed occurrence
            # consumes the cooldown, and a veto above cancels it.
            return result
        # Visit the last step first. A single observation cannot satisfy two slots.
        for i in reversed(range(len(rule.steps))):
            term = rule.steps[i]
            choices = [(s, f) for f in facts if (s := term.match(f)) is not None]
            if not choices:
                continue
            # At the same start, a tighter onset supports every ordering the
            # broader observation can support, regardless of model score.
            score, f = max(choices, key=lambda x: (-x[1].latest_onset, x[0]))
            # Contiguous observations of a state constitute one rising edge.
            if f.lane == "sound" and f.latest_onset > f.start:
                until = self.active.get(i, -1)
                self.active[i] = f.end
                if t <= until:
                    continue
            elif f.lane in ("frame", "scene", "object", "action", "text") or (
                f.lane == "visual" and f.text not in ("flash", "cut")
            ):
                until = self.active.get(i, -1)
                slow = f.lane in ("scene", "object", "text") or (f.lane == "action" and f.vector)
                self.active[i] = f.start + (1500 if slow else 650)
                if t <= until:
                    continue
            if i == 0:
                paths = [((f,), (score,))]
            else:
                paths = [
                    (fs + (f,), ss + (score,))
                    for fs, ss in self.partial[i - 1]
                    if fs[-1].latest_onset < t
                    and fs[0].start > self.consumed
                    and f.latest_onset - fs[0].start <= rule.within_ms
                    and (i < len(rule.steps) - 1 or t - fs[0].latest_onset >= rule.min_ms)
                ]
            if not paths:
                continue
            if i != len(rule.steps) - 1:
                # Keep one witness per initial onset. Its earliest extension dominates later ones.
                existing = {path[0][0].start for path in self.partial[i]}
                self.partial[i].extend(p for p in paths if p[0][0].start not in existing)
                continue
            fs, scores = paths[-1]
            if t <= self.consumed:
                continue
            digest = hashlib.sha256(f"{self.source}/{self.key}/{fs[0].start}/{t}".encode()).hexdigest()[
                :24
            ]
            hit = Occurrence(digest, fs[0].start, max(x.end for x in fs), now, fs, scores)
            if rule.exclude and f.latest_onset > f.start:
                self.tentative = hit
            else:
                result.append(hit)
                self.consumed = f.latest_onset + rule.cooldown_ms
            for q in self.partial:
                q.clear()
            break
        return result


class SpeechJoins:
    """Only a suffix that can start a requested phrase needs another ASR result."""

    def __init__(self, rule):
        self.phrases = {
            tuple(canonical(t.text).split())
            for t in rule.steps + rule.exclude
            if t.lane in ("speech", "any") and " " in canonical(t.text)
        }
        self.left = None
        self.tails = {}

    def advance(self, facts, through, final=False):
        """Return joined facts and the last onset safe for a positive or a veto."""
        if not self.phrases:
            return [], through
        joined = []
        for fact in facts:
            if fact.lane == "gap":
                self.left = None
            if fact.lane != "speech":
                continue
            tokens = tuple(canonical(fact.text).split())
            if self.left and self.left.end == fact.start:
                for phrase, tails in self.tails.items():
                    if any(tokens[: len(t)] == t for t in tails):
                        joined.append(
                            JoinedSpeech(
                                "speech",
                                " ".join(phrase),
                                self.left.start,
                                fact.end,
                                max(self.left.ready, fact.ready),
                                min(self.left.score, fact.score),
                                boundary=fact.start,
                            )
                        )
            self.tails = {}
            for phrase in sorted(self.phrases):
                tails = [
                    phrase[i:]
                    for i in range(1, min(len(phrase) - 1, len(tokens)) + 1)
                    if tokens[-i:] == phrase[:i]
                ]
                if tails:
                    self.tails[phrase] = tails
            self.left = fact if self.tails else None
        if self.left and (final or through >= self.left.end):
            # The adjacent window has settled with no usable continuation.
            self.left = None
        if self.left:
            through = min(through, self.left.start - 1)
        return joined, through


class Timeline:
    """Buffer *only* already observed facts pending slower channels' watermarks."""

    def __init__(self, matcher):
        self.matcher = matcher
        self.pending = {}
        self.watermark = -1
        self.speech = SpeechJoins(matcher.rule)

    def advance(self, facts, now, through, *, final=False):
        if through > now or through < self.watermark or now < self.matcher.clock:
            raise ValueError("Invalid observation watermark")
        facts = list(facts)
        for f in facts:
            if f.ready > now or f.start <= self.watermark:
                raise ValueError("Late or unobserved evidence")
        joins, through = self.speech.advance(facts, through, final)
        facts.extend(joins)
        for f in facts:
            self.pending.setdefault(f.start, []).append(f)
        self.watermark = through
        results = []
        for t in sorted(x for x in self.pending if x <= through):
            results.extend(self.matcher.feed(self.pending.pop(t), now))
        results.extend(self.matcher.settle(through, now))
        return results
