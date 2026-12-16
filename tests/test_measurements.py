import math

from bench.report import ROOT, make_report, read


def test_report_matches_source_data():
    assert make_report() == (ROOT / "MEASUREMENTS.md").read_text(encoding="utf8")


def test_disconnected_five_model_restart_measurement():
    data = read("long-linux")
    media, coverage = data["media"], data["coverage"]
    assert data["source"] == coverage["id"]
    assert media["duration"] >= 7_200_000 and media["audio"]
    assert 0 < data["partial_analyzed_ms"] <= data["paused_ms"] < media["duration"]
    assert coverage["total_ms"] == media["duration"] == coverage["through_ms"]
    assert coverage["status"] == "ready" and not coverage["missing"]
    assert coverage["analyzed_ms"] + coverage["gap_ms"] == coverage["total_ms"]
    assert coverage["fraction"] == coverage["analyzed_ms"] / coverage["total_ms"]
    assert coverage["frames"] >= media["duration"] / 1000 * media["fps"] * 0.97
    assert data["commits"] > 2 and data["duplicate_rows"] == 0
    assert all(data["counts"][lane] > 0 for lane in ("speech", "object", "sound", "text", "scene"))
    assert math.isclose(data["first_s"] + data["resumed_s"], data["index_s"], abs_tol=0.0002)
    assert math.isclose(media["duration"] / 1000 / data["index_s"], data["speed_x"], abs_tol=0.0001)
