"""Visual alignment with a monotone path, an abstention policy and evidence."""

import numpy as np

from .project import relevant_gap, require_current
from .rules import unpack_vector


def align(a, b, threshold=0.19, support=3):
    if len(a) < support * 2 or len(b) < support * 2:
        return dict(divergence=None, reason="Insufficient visual evidence", path=[])
    # Per-row costs stay bounded even for multi-hour sources. The step is
    # returned to the user, because short differences can disappear at this scale.
    strides = [max(1, (len(s) + 1099) // 1100) for s in (a, b)]
    a, b = a[:: strides[0]], b[:: strides[1]]
    x, y = [np.stack([unpack_vector(f.vector) for f in z]) for z in (a, b)]
    n, m = len(x), len(y)
    distances = np.sqrt(
        np.maximum(0, (np.sum(x * x, 1)[:, None] + np.sum(y * y, 1)[None, :] - 2 * x @ y.T) / x.shape[1])
    )
    # Above the mismatch threshold, a larger colour difference carries no
    # evidence for an earlier onset. Clip the alignment loss and reward
    # simultaneous state changes. Report the original distances below.
    changes_a = np.r_[False, np.sqrt(np.mean(np.diff(x, axis=0) ** 2, axis=1)) >= threshold]
    changes_b = np.r_[False, np.sqrt(np.mean(np.diff(y, axis=0) ** 2, axis=1)) >= threshold]
    loss = np.minimum(distances, threshold) + (changes_a[:, None] != changes_b[None, :]) * (
        threshold * 0.8
    )
    prior = np.full(m + 1, np.inf)
    prior[0] = 0.0
    steps = np.zeros((n, m), np.uint8)
    for i in range(n):
        cost = np.full(m + 1, np.inf)
        for j in range(m):
            opts = prior[j], prior[j + 1] + 0.012, cost[j] + 0.012
            best = min(opts)
            steps[i, j] = opts.index(best)
            cost[j + 1] = best + loss[i, j]
        prior = cost
    i, j = n - 1, m - 1
    trace = []
    while i >= 0 and j >= 0:
        trace.append((i, j, float(distances[i, j])))
        step = steps[i, j]
        if step != 2:
            i -= 1
        if step != 1:
            j -= 1
    trace.reverse()

    def cite(pt):
        i, j, d = pt
        return {"a": a[i].start, "b": b[j].start, "distance": round(d, 5)}

    witness = None
    # Warping may pair one frame with several slower frames. Count distinct
    # source times on *each* side for both agreement and disagreement.
    shared = None
    prefix_a, prefix_b = set(), set()
    run = []
    change_a, change_b = set(), set()
    for pt in trace:
        ta, tb = a[pt[0]].start, b[pt[1]].start
        if pt[2] <= threshold * 0.6:
            prefix_a.add(ta)
            prefix_b.add(tb)
            if min(len(prefix_a), len(prefix_b)) >= support:
                shared = cite(pt)
        else:
            prefix_a.clear()
            prefix_b.clear()
        if pt[2] >= threshold and shared is not None:
            run.append(pt)
            change_a.add(ta)
            change_b.add(tb)
            confirmations = min(len(change_a), len(change_b))
            if confirmations >= support:
                witness = dict(
                    shared=shared, first=cite(run[0]), through=cite(run[-1]), support=confirmations
                )
                break
        else:
            run = []
            change_a.clear()
            change_b.clear()
    reason = (
        "Sustained visual change after aligned evidence"
        if witness
        else (
            "No shared prefix established"
            if shared is None
            else "No sustained visual difference at this resolution"
        )
    )
    return dict(
        divergence=witness,
        reason=reason,
        strides=strides,
        threshold=threshold,
        path=[cite(p) for p in trace],
        mean_distance=round(float(np.mean([p[2] for p in trace])), 5),
    )


def compare(project, left, right):
    spans = []
    for sid in (left, right):
        row = project.row(sid)
        require_current(row)
        if not row["complete"] or any(
            relevant_gap(f, row["duration"]) for f in project.facts(sid, ["gap"])
        ):
            return dict(a=left, b=right, divergence=None, reason="Coverage is incomplete", path=[])
        spans.append(list(project.facts(sid, ["frame"])))
    return dict(a=left, b=right, **align(*spans))
