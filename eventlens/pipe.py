"""Port-free desktop worker. One bounded JSON request per line on stdin."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from .bridge import Native, page
from .models import data_dir
from .service import Service


def run(folder, source, sink):
    service = Service(folder)
    bridge = Native(service)

    def send(item):
        sink.write(json.dumps(item, ensure_ascii=True, separators=(",", ":")) + "\n")
        sink.flush()

    try:
        send({"page": page()})
        while line := source.readline(14 * 1024 * 1024):
            sequence = None
            try:
                if not line.endswith("\n"):
                    raise ValueError("Oversized or interrupted desktop request")
                obj = json.loads(line)
                sequence = int(obj["id"])
                reply = bridge.invoke(obj["op"], obj["payload"])
            except (ValueError, TypeError, KeyError) as exc:
                reply = json.dumps(dict(error=str(exc)))
            send({"id": sequence, "reply": reply})
    finally:
        bridge._close_link()
        service.shutdown()


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else data_dir() / "project"
    # Keep any messages from CPU libraries out of the line protocol.
    stream = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        run(folder, sys.stdin, stream)


if __name__ == "__main__":
    main()
