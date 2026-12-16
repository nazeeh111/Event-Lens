import json
import zipfile

import pytest

from bench import charades
from bench.collect import log_blocks
from bench.visual_encoder import split


def test_paired_holdout_keeps_only_first_query_per_unseen_file():
    source = ["BBBBB 3 4##first", "AAAAA 2 4##exclude", "CCCCC 1 8##other", "BBBBB 4 5##later"]
    rows = split({"AAAAA"}, source, count=2)
    assert {r[0] for r in rows} == {"BBBBB", "CCCCC"}
    assert {r[-1] for r in rows} == {"first", "other"}


def test_held_out_times_do_not_go_to_models(tmp_path, monkeypatch):
    labels = tmp_path / "labels.csv"
    labels.write_text(",video,start,end,query\n0,AAAAA,1.1,3.7,raising a glass\n1,AAAAA,4,6,sitting\n")
    bundle = tmp_path / "inputs.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("nested/AAAAA.mp4", b"movie")
        z.writestr("../unrequested.txt", b"ignored")
    monkeypatch.setattr(charades.media, "probe", lambda path: {"duration": 10223})
    items, truth = charades.inputs(labels, bundle, tmp_path)
    assert items[0].keys() == {"name", "path", "query", "task", "duration"}
    assert items[0]["path"].read_bytes() == b"movie"
    assert items[0]["duration"] == 10223
    assert truth == {"sta-000": [[1100, 3700]], "sta-001": [[4000, 6000]]}


def test_score_roundtrip():
    import random

    payload = {"cases": [random.Random(123).randbytes(40000).hex()]}
    parts = list(charades.chunks(payload))
    assert 1 < len(parts) <= 7
    assert charades.unpack(json.loads(json.dumps(parts[::-1]))) == payload
    with pytest.raises(ValueError):
        charades.unpack(parts[1:])
    recorded = "\n".join(
        "2026-12-16T12:57:00.4869600Z " + json.dumps(p, separators=(",", ":")) for p in parts
    )
    assert charades.unpack(log_blocks(recorded)) == payload
