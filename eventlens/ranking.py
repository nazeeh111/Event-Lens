"""Relative visual ranking is separate from event counts."""

import math


def clusters(rows, duration, *, top_k=5):
    """Rank contiguous above-average visual evidence. All quantities in ms.

    Each one-second cell keeps its highest score. Runs start at one half
    standard deviation above the recording mean. Silent or flat scores abstain.
    """
    import statistics

    cells = {}
    for t, score in rows:
        if 0 <= t < duration and math.isfinite(score):
            cell = int(t // 1000)
            cells[cell] = max(score, cells.get(cell, -math.inf))
    if not cells:
        return []
    sd = statistics.pstdev(cells.values())
    if sd < 1e-7:
        return []
    cutoff = statistics.mean(cells.values()) + sd * 0.5
    spans = []
    for i, score in sorted(cells.items()):
        if score < cutoff:
            continue
        start = i * 1000
        end = min(duration, start + 1000)
        if spans and spans[-1][1] == start:
            spans[-1][1] = end
            spans[-1][2] = max(spans[-1][2], score)
        else:
            spans.append([start, end, score])
    spans.sort(key=lambda x: (-x[2], x[0]))
    return [s[:2] for s in spans[:top_k]]
