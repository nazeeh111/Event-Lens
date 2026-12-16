from bench.review_windows import evaluate, previous, windows
from eventlens.ranking import review_window


def test_bounded_moments_never_use_unsampled_cells_or_disconnected_runs():
    samples = [(i * 1000, s) for i, s in enumerate([0, 0.90, 0, 0, 0.7, 0.72, 0.75, 0.76, 0, 0])]
    selected = review_window(samples, 10000, [[1000, 2000], [4000, 7000]])
    assert selected == [[4000, 8000]]
    peak = review_window(samples, 10000, [[1000, 2000], [4000, 7000]], centered=True)
    assert peak == [[0, 4000]]
    missing = [(t, s) for t, s in samples if t != 6000]
    assert review_window(missing, 10000, [[4000, 6000], [7000, 9000]]) != [[4000, 8000]]
    assert not review_window(samples, 10000, [])


def test_control_matches_time_and_empty_counts_as_a_miss():
    scores = [[i * 1000, s] for i, s in enumerate([0, 0.1, 0.5, 0, 0.1, 0.6, 0.5, 0.6, 0, 0.02])]
    proposals, budget = windows(scores, 10000)
    a, b = proposals["mean"][0]
    assert b - a <= budget and proposals["start"] == [[0, b - a]]
    data = evaluate(
        [
            dict(duration_ms=10000, samples=scores, truth=[[a, b]]),
            dict(duration_ms=2000, samples=[[0, 0.3]], truth=[[0, 1000]]),
        ]
    )
    assert data["methods"]["mean"]["metrics"]["recall"] == 0.5
    assert len(previous()) == 394
