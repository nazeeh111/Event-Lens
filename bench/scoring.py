"""One-to-one event scoring, without a SciPy or model dependency."""

from __future__ import annotations

import math


def iou(a, b):
    if len(a) != 2 or len(b) != 2 or any(not math.isfinite(float(x)) for x in (*a, *b)):
        raise ValueError("Expected finite intervals")
    if a[1] <= a[0] or b[1] <= b[0]:
        raise ValueError("Interval ends must follow their starts")
    intersection = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    return intersection / (a[1] - a[0] + b[1] - b[0] - intersection)


def assignment(weights):
    """Rectangular Hungarian assignment. Row count must not exceed column count."""
    n = len(weights)
    if n == 0:
        return []
    m = len(weights[0])
    if m < n:
        raise ValueError("Not enough columns")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    path = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j = 0
        best = [math.inf] * (m + 1)
        used = [False] * (m + 1)
        while p[j]:
            used[j] = True
            row = p[j]
            cost = math.inf
            next_j = 0
            for k in range(1, m + 1):
                if used[k]:
                    continue
                d = -weights[row - 1][k - 1] - u[row] - v[k]
                if d < best[k]:
                    best[k] = d
                    path[k] = j
                if best[k] < cost:
                    cost = best[k]
                    next_j = k
            for k in range(m + 1):
                if used[k]:
                    u[p[k]] += cost
                    v[k] -= cost
                else:
                    best[k] -= cost
            j = next_j
        while j:
            k = path[j]
            p[j] = p[k]
            j = k
    return sorted((i - 1, j - 1) for j, i in enumerate(p) if j and i)


def match(truth, predictions, threshold=0.5):
    """Maximize the number of eligible pairs, then the sum of their IoUs."""
    if not 0 < threshold <= 1:
        raise ValueError("Invalid overlap threshold")
    if not truth or not predictions:
        return []
    n = len(truth)
    overlaps = [[iou(g, p) for p in predictions] for g in truth]
    weights = [[n + 1 + x if x >= threshold else 0 for x in row] + [0] * n for row in overlaps]
    return [
        (i, j, overlaps[i][j])
        for i, j in assignment(weights)
        if j < len(predictions) and overlaps[i][j] >= threshold
    ]


def division(a, b):
    return round(a / b, 6) if b else None


def summary(cases, threshold=0.5):
    """Cases are independent (video, query) groups. No cross-query matching."""
    tp = ng = npred = 0
    overlap = 0.0
    top1 = 0.0
    supported = support_den = 0
    for case in cases:
        gold, pred = case["truth"], case["predictions"]
        pairs = match(gold, pred, threshold)
        ng += len(gold)
        npred += len(pred)
        tp += len(pairs)
        overlap += sum(s for _, _, s in pairs)
        if pred and gold:
            top1 += max(iou(g, pred[0]) for g in gold)
        if "evidence" in case:
            # A matching time without the required, observed cues is unsupported.
            support_den += len(pred)
            if case.get("citation_ms") is not None:
                supported += sum(gold[i][0] <= case["citation_ms"][j] < gold[i][1] for i, j, _ in pairs)
            else:
                supported += sum(bool(case["evidence"][j]) for _, j, _ in pairs)
    return dict(
        groups=len(cases),
        gold=ng,
        reported=npred,
        tp=tp,
        fp=npred - tp,
        fn=ng - tp,
        precision=division(tp, npred),
        recall=division(tp, ng),
        matched_iou=division(overlap, tp),
        iou_per_reference=division(overlap, ng),
        mean_best_iou_at_1=division(top1, len(cases)),
        supported_fraction=division(supported, support_den),
    )
