import itertools
import random

import pytest

from bench.scoring import assignment, iou, match, summary
from eventlens.ranking import clusters


def test_duplicate_not_a_second_hit():
    result = summary(
        [{"truth": [[100, 500]], "predictions": [[100, 500], [120, 480]], "evidence": [True, True]}]
    )
    assert result["precision"] == 0.5
    assert result["recall"] == 1
    assert result["supported_fraction"] == 0.5
    assert result["matched_iou"] == 1
    assert iou([1, 4], [2, 5]) == 0.5


def test_assignment_matches_exhaustive():
    rng = random.Random(4444)
    for n in (1, 2, 3, 4):
        m = n + 2
        for _ in range(6):
            matrix = [[rng.random() for _ in range(m)] for _ in range(n)]
            optimum = max(
                sum(matrix[i][j] for i, j in enumerate(cols))
                for cols in itertools.permutations(range(m), n)
            )
            assert sum(matrix[i][j] for i, j in assignment(matrix)) == pytest.approx(optimum)
    # Greedy would take the first exact match and lose the second reference.
    assert len(match([[0, 10], [3, 13]], [[0, 10], [0, 6]])) == 2


def test_disjoint_cases_and_no_support():
    r = summary([dict(truth=[[0, 10]], predictions=[]), dict(truth=[], predictions=[[0, 10]])])
    assert r["tp"] == 0 and r["fp"] == r["fn"] == 1
    assert r["supported_fraction"] is None and r["matched_iou"] is None
    assert clusters([(0, 0.3), (1000, 0.3)], 2000) == []
    assert clusters([(0, 1), (1000, 1), (2000, 0), (3000, 0)], 4000) == [[0, 2000]]
