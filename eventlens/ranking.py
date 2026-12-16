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


def review_window(rows, duration, spans, *, centered=False):
    """Select one contiguous review interval using at most the clustered results' time."""
    if not spans:
        return []
    total = sum(b - a for a, b in spans)
    width = max(1, min(8, total // 1000))
    length = min(width * 1000, total)
    cells = {}
    for t, score in rows:
        if 0 <= t < duration and math.isfinite(score):
            i = int(t // 1000)
            cells[i] = max(cells.get(i, -math.inf), score)
    best = None
    for step in sorted(cells):
        end = step * 1000 + length
        if end > duration or any(i not in cells for i in range(step, step + width)):
            continue
        values = [cells[i] for i in range(step, step + width)]
        score = sum(values) / width
        peak = max(values)
        if centered:
            distance = abs(values.index(peak) + 0.5 - width / 2)
            key = (peak, -distance, score, -step)
        else:
            key = (score, peak, -step)
        if best is None or key > best[0]:
            best = key, [step * 1000, end]
    if best is not None:
        return [best[1]]
    # A gap or the final partial second can leave too few complete cells.
    # Keep the original leading interval only if it fits the same review budget.
    return spans[:1] if spans[0][1] - spans[0][0] <= length else []
