from bench.report import ROOT, make_report


def test_report_matches_source_data():
    assert make_report() == (ROOT / "MEASUREMENTS.md").read_text(encoding="utf8")
