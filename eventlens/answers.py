"""Extractive questions about a rule's observed matches. No generative answers."""

from __future__ import annotations

from .project import require_current
from .rules import Fact, canonical, number


def at(ms):
    seconds = ms / 1000
    hour, seconds = divmod(seconds, 3600)
    minute, seconds = divmod(seconds, 60)
    return f"{int(hour):02}:{int(minute):02}:{seconds:05.2f}"


def clue(hit, f):
    return dict(
        source=hit["source"],
        name=hit["name"],
        id=hit["id"],
        start=f["start"],
        end=f["end"],
        lane=f["lane"],
        text=f["text"],
        ready=f["ready"],
        play_from=max(0, f["start"] - 1200),
        play_to=f["end"] + 1800,
    )


def nearby(project, hit, lanes, padding, through):
    start = max(0, hit["start"] - padding)
    end = min(through, hit["end"] + padding)
    require_current(project.row(hit["source"]))
    with project.connect() as db:
        sql = (
            """SELECT lane,text,start,end,ready,score,vector FROM facts
            WHERE source=? AND start<=? AND end>=? AND ready<=?
            AND lane IN ("""
            + ",".join("?" for _ in lanes)
            + ") ORDER BY start LIMIT 40"
        )
        return [Fact(*r).public() for r in db.execute(sql, (hit["source"], end, start, through, *lanes))]


def answer(project, rule, question, source=None, padding=3000):
    """Select evidence with a small documented intent vocabulary."""
    number(padding, 0, 30000, "padding")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Ask about times, counts, words, sounds, actions or objects")
    words = set(canonical(question).split())
    report = project.search(rule, source, limit=10000)
    facts = []
    if words & {"many", "count", "number", "often", "total"}:
        intent = "count"
    elif words & {"said", "say", "spoken", "speech", "transcript", "speaker", "heard", "words"}:
        intent = "speech"
    elif words & {"read", "screen", "text", "written", "sign", "ocr"}:
        intent = "text"
    elif words & {"object", "objects", "items", "visible"}:
        intent = "object"
    elif words & {"sound", "sounds", "noise", "noises"}:
        intent = "sound"
    elif words & {"move", "action", "motion", "actions"}:
        intent = "action"
    elif words & {"why", "reason", "evidence", "matched", "triggered", "support"}:
        intent = "explain"
    elif words & {"when", "time", "times", "where", "which", "first", "last", "timestamp", "timestamps"}:
        intent = "when"
    else:
        raise ValueError("Try “When did it happen?”, “Why did it match?” or “What was said nearby?”")
    by_id = {s["id"]: s for s in report["sources"]}
    if "last" in words and report["truncated"]:
        raise ValueError("Narrow the rule before asking for the last event")
    hits = report["matches"]
    if "first" in words or "last" in words:
        # Unrelated recordings have no common clock. Select per source.
        hitmap = {}
        for h in reversed(hits) if "last" in words else hits:
            hitmap.setdefault(h["source"], h)
        hits = list(hitmap.values())
    missing = set()
    for hit in hits:
        row = by_id[hit["source"]]
        if intent in ("count", "when", "explain"):
            evidence = hit["evidence"] if intent == "explain" else hit["evidence"][:1]
        else:
            if intent in ("speech", "text", "object") and intent not in row["profile"].split("+"):
                missing.add(row["name"])
                continue
            if intent in ("speech", "sound") and not row["has_audio"]:
                missing.add(row["name"])
                continue
            evidence = nearby(project, hit, [intent], padding, row["through_ms"])
        for f in evidence:
            key = (hit["source"], f["lane"], f["text"], f["start"])
            if any((c["source"], c["lane"], c["text"], c["start"]) == key for c in facts):
                continue
            if any(a <= f["start"] < b for a, b in row["gaps"]):
                continue
            c = clue(hit, f)
            c["play_to"] = min(c["play_to"], row["through_ms"])
            if intent in ("count", "when"):
                c.update(
                    start=hit["start"],
                    end=hit["end"],
                    play_from=hit["play_from"],
                    play_to=hit["play_to"],
                )
            facts.append(c)
            if len(facts) >= 12:
                break
        if len(facts) >= 12:
            break
    lines = []
    for i, c in enumerate(facts, 1):
        where = f"{c['name']} at {at(c['start'])}"
        if intent == "count":
            continue
        if intent == "when":
            lines.append(f"[{i}] {where}")
        else:
            lines.append(f"[{i}] {where} · {c['lane']} · {c['text']}")
    if not facts and report["count"] and not missing:
        lines.append("No supporting observations in the requested windows.")
    if missing:
        lines.append("No " + intent + " coverage in " + ", ".join(sorted(missing)) + ".")
    if len(facts) >= 12:
        lines.append("Showing up to 12 citations.")
    return dict(
        question=question,
        intent=intent,
        answer=report["answer"],
        lines=lines,
        citations=facts,
        count=report["count"],
        complete=report["complete"] and not missing,
        missing=sorted(missing),
        analyzed_ms=report["analyzed_ms"],
        total_ms=report["total_ms"],
    )


def candidates(project, rule, source=None):
    """Show relative matches only as review suggestions. They never fire alerts."""
    if len(rule.steps) != 1 or rule.exclude or rule.steps[0].lane not in ("any", "scene"):
        raise ValueError("Use one visual description without exclusions for relative ranking")
    step = rule.steps[0]
    if not step.positive:
        raise ValueError("Set up the scene model to rank visual examples")
    results = []
    for item in project.sources():
        c = item["coverage"]
        if source and item["id"] != source:
            continue
        if c["status"] not in ("paused", "ready") or "scene" not in c["profile"].split("+"):
            continue
        spans, tags = project.rank_visual(item["id"], step.positive[0])
        for i, ((start, end), t) in enumerate(zip(spans, tags), 1):
            if any(a < end and b > start for a, b in c["gaps"]):
                continue
            results.append(
                dict(
                    name=item["name"],
                    source=item["id"],
                    start=start,
                    end=end,
                    rank=i,
                    play_from=start,
                    play_to=end,
                    evidence=[dict(lane="scene", text=step.text, start=t, end=t, ready=t)],
                )
            )
    return results
