import json
from pathlib import Path

from bench.collect import validate
from bench.systems import parse_native
from bench.temporal import aggregate


def test_direct_parser_preserves_duplicates_and_abstentions():
    assert parse_native("not sure", 10000) == []
    assert parse_native("[[3, 7], [3, 7], [1,2.5], [30,31]]", 10000) == [
        [3000, 7000],
        [3000, 7000],
        [1000, 2500],
    ]
    assert parse_native("[[5,4]]", 8000) == []


def test_reproduce_published_measurements():
    root = Path(__file__).resolve().parents[1] / "docs" / "results"
    targets = {}
    for f in [*root.glob("public-*.json"), *root.glob("charades-*.json")]:
        data = json.loads(f.read_text(encoding="utf8"))
        validate(data)
        for case in data["cases"]:
            if case["method"] == "transcript":
                assert case["citation_ms"] is None and "evidence" not in case
        if data.get("corpus"):
            for row in data["cases"]:
                key = row["name"]
                target = data["corpus"]["videos"][key], row["truth"]
                assert targets.setdefault(key, target) == target
    cases = json.loads((root / "temporal-cases.json").read_text())
    assert aggregate(cases) == json.loads((root / "temporal-macos.json").read_text())
