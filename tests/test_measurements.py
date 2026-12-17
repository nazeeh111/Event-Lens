import json
import math
import re

import pytest

from bench.report import ROOT, inspection_footprint, make_report, read


def test_report_matches_source_data():
    assert make_report() == (ROOT / "MEASUREMENTS.md").read_text(encoding="utf8")


@pytest.mark.parametrize("record", ["long-linux", "long-repeat-linux", "long-final-linux"])
def test_disconnected_five_model_restart_measurement(record):
    data = read(record)
    media, coverage = data["media"], data["coverage"]
    assert data["source"] == coverage["id"]
    assert media["duration"] >= 7_200_000 and media["audio"]
    assert 0 < data["partial_analyzed_ms"] <= data["paused_ms"] < media["duration"]
    assert coverage["total_ms"] == media["duration"] == coverage["through_ms"]
    assert coverage["status"] == "ready" and not coverage["missing"]
    assert coverage["analyzed_ms"] + coverage["gap_ms"] == coverage["total_ms"]
    assert coverage["fraction"] == round(coverage["analyzed_ms"] / coverage["total_ms"], 6)
    assert coverage["frames"] >= media["duration"] / 1000 * media["fps"] * 0.97
    assert data["commits"] > 2 and data["duplicate_rows"] == 0
    assert all(data["counts"][lane] > 0 for lane in ("speech", "object", "sound", "text", "scene"))
    assert math.isclose(data["first_s"] + data["resumed_s"], data["index_s"], abs_tol=0.0002)
    assert math.isclose(media["duration"] / 1000 / data["index_s"], data["speed_x"], abs_tol=0.0001)


def test_retrieval_footprint_merges_overlaps_and_includes_empty_queries():
    repeated = dict(name="one", truth=[[0, 8]], predictions=[[0, 8], [0, 8], [8, 18]])
    empty = dict(name="two", truth=[[10, 20]], predictions=[])
    assert inspection_footprint([repeated, empty], {"one": 12, "two": 20}) == [
        3,
        "50.0%",
        1,
        1,
        "0.7",
        "0.500",
    ]


def test_provenance_points_at_the_job_in_each_record():
    folder = ROOT / "results"
    index = (folder / "README.md").read_text(encoding="utf8")
    entries = re.findall(r"\]\(([-a-z0-9]+)\.json\) \| \[([0-9]+)\]", index)
    assert len(entries) >= 20
    for key, job in entries:
        assert json.loads((folder / (key + ".json")).read_text(encoding="utf8"))["job_id"] == int(job)


def test_recorded_audio_tail_is_an_actual_gap():
    record = read("long-final-linux")
    row = record["coverage"]
    assert row["gaps"] == [[row["audio_ms"], row["total_ms"]]]
    assert row["gap_ms"] == row["total_ms"] - row["audio_ms"] == 70
    assert record["counts"]["window"] == 1800


def test_interrupted_capture_only_has_checkpoints():
    capture = read("capture-interrupted")
    points = capture["checkpoints"]
    assert not capture["completed"]
    assert points[-1]["through_ms"] < capture["planned_seconds"] * 1000
    for key in ("through_ms", "alerts", "dropped_packets", "elapsed_s"):
        values = [row[key] for row in points]
        assert values == sorted(values)


def test_retained_camera_evidence_has_lead_in_trigger_and_context():
    data = read("capture-release")
    checks = data["retained_checks"]
    assert len(checks) == data["max_retained"] == data["retained"] == 5
    assert data["source_ms"] == data["delivered_audio_ms"] == 3_600_000
    assert data["matched"] == data["first_files_observed"] == 149
    assert not any(
        data[x] for x in ("gaps", "dropped_packets", "false_alerts", "missed", "evidence_errors")
    )
    assert [r["sequence"] for r in checks] == list(range(145, 150))
    for record in checks:
        assert record["signals"] == [["tone", 1500], ["flash", 2500]]
        assert record["duration_ms"] >= 4500
