from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, media, models
from .alignment import compare
from .fixture import trial
from .live import preview, replay
from .project import Project, require_current
from .rules import Rule
from .service import compiled, example, relevant


def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), flush=True)


def load_rule(query, db):
    if query.startswith("@"):
        return Rule.parse(json.loads(Path(query[1:]).read_text(encoding="utf8")))
    if query.startswith("#"):
        for definition in db.rules():
            if definition["name"] == query[1:]:
                return Rule.parse(definition)
        raise ValueError("No saved rule named " + query[1:])
    return Rule.parse(query)


def parser():
    p = argparse.ArgumentParser(
        prog="event-lens", description="Offline video search and evidence-backed alerts"
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--project", type=Path, default=models.data_dir() / "project")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("desktop")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=0)
    setup = sub.add_parser("setup")
    setup.add_argument("--only", choices=list(models.ARTIFACTS), nargs="+")
    setup.add_argument("--cache", type=Path, help="Folder containing pinned upstream model archives")
    sub.add_parser("doctor")
    create = sub.add_parser("fixture")
    create.add_argument("path", type=Path)
    create.add_argument("--seed", type=int, default=1)
    create.add_argument("--speed", type=float, default=1)
    index = sub.add_parser("index")
    index.add_argument("paths", nargs="+", type=Path)
    index.add_argument(
        "--signal", action="store_true", help="Use only the built-in signal and visual features"
    )
    index.add_argument("--chunk-ms", type=int, default=15000)
    sub.add_parser("sources").add_argument("--deep", action="store_true")
    for name in ("search", "ask", "candidates", "preview", "save", "replay"):
        cmd = sub.add_parser(name)
        if name == "replay":
            cmd.add_argument("path", type=Path)
            cmd.add_argument("--pace", action="store_true")
            cmd.add_argument("--evidence", type=Path)
            cmd.add_argument("--retain", type=int, default=25)
        cmd.add_argument("rule", help="Description, @path/to/rule.json or #saved-name")
        if name in ("ask", "candidates"):
            cmd.add_argument("--source")
        if name == "candidates":
            cmd.add_argument("--mode", choices=("moment", "peaks"), default="moment")
        if name == "ask":
            cmd.add_argument("question")
        if name == "search":
            cmd.add_argument("--source")
            cmd.add_argument("--limit", type=int, default=500)
    sub.add_parser("rules")
    for name in ("chapters", "relink", "delete", "export", "example"):
        cmd = sub.add_parser(name)
        cmd.add_argument("source")
        if name in ("example", "export"):
            cmd.add_argument("start", type=int)
            cmd.add_argument("end", type=int)
        if name in ("export", "relink"):
            cmd.add_argument("path", type=Path)
    diff = sub.add_parser("compare")
    diff.add_argument("left")
    diff.add_argument("right")
    for name in ("transfer", "restore"):
        sub.add_parser(name).add_argument("path", type=Path)
    return p


def run(a):
    op = a.command
    if op in (None, "desktop"):
        from .desktop import main

        return main(a.project)
    if op == "serve":
        from .server import Server

        with Server(a.project, a.port) as server:
            emit(dict(url=server.url, base=server.origin, token=server.token))
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return
    if op == "setup":
        errors = models.install(
            a.only, cache=a.cache, progress=lambda c: print("Setting up " + c, file=sys.stderr)
        )
        emit(dict(available=models.available(), errors=errors, folder=str(models.model_dir())))
        return int(bool(errors))
    if op == "doctor":
        return emit(
            dict(
                version=__version__,
                cpu=True,
                ffmpeg=media.ffmpeg(),
                available=models.available(),
                expected=list(models.ARTIFACTS),
                project=str(a.project),
                models=str(models.model_dir()),
            )
        )
    if op == "fixture":
        return emit(trial(a.path, a.seed, speed=a.speed))
    db = Project(a.project)
    if op == "index":
        channels = [] if a.signal else models.available()
        runtime = models.Models(channels) if channels else None
        ids = [
            db.index(
                path,
                models=runtime,
                chunk_ms=a.chunk_ms,
                progress=lambda p: print(json.dumps(p), file=sys.stderr, flush=True),
            )
            for path in a.paths
        ]
        return emit(dict(sources=ids))
    if op == "sources":
        return emit(db.sources(a.deep))
    if op in ("search", "ask", "candidates", "preview", "save", "replay"):
        rule = load_rule(a.rule, db)
        if op == "save":
            return emit(db.save_rule(rule))
        channels = models.available()
        rule = compiled(rule, channels)
        if op in ("ask", "candidates"):
            from .answers import answer, candidates

            if op == "ask":
                return emit(answer(db, rule, a.question, a.source))
            return emit(candidates(db, rule, a.source, a.mode))
        if op == "search":
            return emit(db.search(rule, a.source, a.limit))
        inference = relevant(rule, channels)
        if op == "preview":
            return emit(preview(rule, inference))
        return emit(
            replay(a.path, rule, pace=a.pace, models=inference, evidence=a.evidence, retain=a.retain)
        )
    if op == "rules":
        return emit(db.rules())
    if op == "chapters":
        return emit(db.chapters(a.source))
    if op == "example":
        row = db.row(a.source)
        return emit(example(require_current(row), row["duration"], a.start, a.end).json())
    if op == "relink":
        return emit(db.relink(a.source, a.path))
    if op == "delete":
        db.delete(a.source)
        return emit(dict(removed=a.source))
    if op == "export":
        return emit(str(media.export(require_current(db.row(a.source)), a.start, a.end, a.path)))
    if op == "compare":
        return emit(compare(db, a.left, a.right))
    if op == "transfer":
        return emit(db.transfer(a.path))
    if op == "restore":
        db.restore(a.path)
        return emit(db.sources())


def main():
    try:
        return run(parser().parse_args())
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(f"Event Lens · {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Paused. Run the same command to resume from the last checkpoint.", file=sys.stderr)
        return 130
