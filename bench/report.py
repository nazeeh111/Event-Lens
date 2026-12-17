"""Publish deterministic tables from the retained numeric evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .collect import validate
from .scoring import iou, match, summary
from .temporal import aggregate
from .transactions import verify as verify_commits

ROOT = Path(__file__).resolve().parents[1] / "docs"
REPO = "https://github.com/nazeeh111/Event-Lens"
LABEL = {
    "lens_rank": "Event Lens · original scene peaks",
    "lens_motion": "Event Lens · motion rule",
    "frame": "CLIP · one frame/s",
    "transcript": "Whisper · word overlap",
    "frame_transcript": "Frame + transcript",
    "vidxp_scene": "VidXP · scene",
    "vidxp_action": "VidXP · action",
    "qwen3_vl_neutral": "Qwen3-VL-2B · direct",
    "smolvlm2_neutral": "SmolVLM2-256M · direct",
}
SYSTEM = {
    "lens": "Event Lens + frame and speech controls",
    "vidxp": "VidXP scene",
    "action": "VidXP action",
    "native": "SmolVLM2-256M",
    "qwen": "Qwen3-VL-2B",
}
CAPTURE = {
    "first-loaded": "Initial, concurrent index",
    "revised": "Revised, capture alone",
    "revised-loaded": "Revised, concurrent index",
    "encoder": "Revised clip writer",
    "release": "Release check",
}


def read(name):
    return json.loads((ROOT / "results" / (name + ".json")).read_text(encoding="utf8"))


def fmt(n, scale=1.0):
    return "—" if n is None else f"{n * scale:.3f}"


def ms(values, p=50):
    return f"{np.percentile(values, p) * 1000:,.1f}" if values else "—"


def mib(n):
    return f"{n / 1024**2:,.1f}" if n else "—"


def raw(key, label):
    return f"[{label}](results/{key}.json)"


def table(header, rows):
    def line(row):
        assert len(row) == len(header)
        return "| " + " | ".join(map(str, row)) + " |"

    return "\n".join([line(header), line(["---"] * len(header))] + [line(r) for r in rows])


def resultsets(prefix):
    rows = []
    for suffix in ("lens", "vidxp", "vidxp-action", "qwen", "smolvlm2"):
        key = f"{prefix}-{suffix}"
        if not (ROOT / "results" / (key + ".json")).is_file():
            continue
        report = read(key)
        validate(report)
        rows.append((key, report))
    return rows


def timing(proofs):
    items = []
    for name, data in proofs:
        duration = sum(f["duration_ms"] for f in data["indexes"]) / 1000
        seconds = sum(f["seconds"] or 0 for f in data["indexes"])
        usage = data["resources"]
        items.append(
            [
                raw(name, SYSTEM[data["system"]]),
                f"{data['setup_s']:.1f}",
                f"{seconds:.2f}" if seconds else "—",
                f"{duration / seconds:.2f}×" if seconds else "—",
                mib(usage["peak_process_rss"]),
                mib(usage["sampled_tree_rss"]),
            ]
        )
    return table(
        [
            "System and raw measurements",
            "Setup s",
            "Index s",
            "Media / time",
            "App MiB",
            "Process tree MiB",
        ],
        items,
    )


def score_tables(proofs, task):
    scored, latencies = [], []
    for method, label in LABEL.items():
        candidates = [
            c for _, r in proofs for c in r["cases"] if c["task"] == task and c["method"] == method
        ]
        if not candidates:
            continue
        s = summary(candidates)
        hits = s["tp"]
        verified = 0
        for case in candidates:
            citations = case.get("citation_ms")
            if citations is None:
                continue
            for i, j, _ in match(case["truth"], case["predictions"]):
                a, b = case["truth"][i]
                verified += int(a <= citations[j] < b)
        evidence = (
            f"{verified}/{s['reported']}"
            if s["reported"] and candidates[0].get("citation_ms") is not None
            else "—"
        )
        scored.append(
            [
                label,
                f"{hits}/{s['reported']}",
                fmt(s["precision"]),
                fmt(s["recall"]),
                fmt(s["matched_iou"]),
                fmt(s["iou_per_reference"]),
                fmt(s["mean_best_iou_at_1"]),
                evidence,
            ]
        )
        ready = [c["first_frame_s"] for c in candidates if c["first_frame_s"] is not None]
        latencies.append(
            [
                label,
                f"{len(ready)}/{len(candidates)}",
                ms([c["query_s"] for c in candidates]),
                ms(ready),
                ms(ready, 95),
            ]
        )
    return "\n\n".join(
        [
            table(
                [
                    "Method",
                    "Hits / results",
                    "Precision",
                    "Recall",
                    "Hit IoU",
                    "IoU / ref",
                    "Top 1 IoU",
                    "Cited hits / results",
                ],
                scored,
            ),
            table(
                [
                    "Method",
                    "Queries with results",
                    "Query p50 ms",
                    "First frame p50 ms",
                    "First frame p95 ms",
                ],
                latencies,
            ),
        ]
    )


def temporal_table(data, native=None):
    methods = [
        ("stored", "Indexed rule"),
        ("direct", "Uncached rule"),
        ("replay", "Simulated stream"),
        ("unordered", "Order removed"),
    ]
    rows = []
    for k, label in methods:
        r = data[k]
        rows.append(
            [
                label,
                f"{r['tp']}/{r['reported']}",
                fmt(r["precision"]),
                fmt(r["recall"]),
                fmt(r["matched_iou"]),
                fmt(r["iou_per_reference"]),
                fmt(r["supported_fraction"]),
            ]
        )
    if native:
        rows.append(
            [
                "Gemma 4 E2B · direct",
                f"{native['tp']}/{native['reported']}",
                fmt(native["precision"]),
                fmt(native["recall"]),
                fmt(native["matched_iou"]),
                fmt(native["iou_per_reference"]),
                "—",
            ]
        )
    return table(
        [
            "Condition",
            "Hits / results",
            "Precision",
            "Recall",
            "Hit IoU",
            "IoU / ref",
            "Supported fraction",
        ],
        rows,
    )


def capture_rows():
    rows, counts = [], []
    for suffix, label in CAPTURE.items():
        key = "capture-" + suffix
        if not (ROOT / "results" / (key + ".json")).is_file():
            continue
        m = read(key)
        delay = m["alert_delay_from_decidable_ms"]
        clip = m["first_mp4_file_ms"]
        observed = read("alerts/" + suffix)
        assert len(observed) == m["matched"] + m["false_alerts"]
        files = sum("first_file_ms" in o for o in observed)
        assert files == m.get("first_files_observed", files)
        targets = set(range(2700, m["source_ms"], m["period_ms"]))
        assert len(targets) == m["matched"] + m["missed"]
        matched = 0
        for o in observed:
            if o["trigger"] in targets:
                matched += 1
                targets.remove(o["trigger"])
        assert matched == m["matched"]
        for p, name in [(50, "p50"), (95, "p95")]:
            assert (
                abs(np.percentile([o["issued"] - o["trigger"] for o in observed], p) - delay[name])
                < 0.0011
            )
            assert (
                abs(
                    np.percentile([o["first_file_ms"] for o in observed if "first_file_ms" in o], p)
                    - clip[name]
                )
                < 0.0011
            )
        rows.append(
            [
                raw(key, label),
                f"{m['matched']}/{m['matched'] + m['missed']}",
                fmt(m["precision"]),
                fmt(m["recall"]),
                fmt(m["false_alerts_per_source_hour"]),
                f"{m['dropped_ms'] / 1000:,.1f} s",
                f"{m['dropped_fraction']:.3%}",
                mib(m["resources"]["peak_process_rss"]),
            ]
        )
        counts.append(
            [
                raw("alerts/" + suffix, label),
                f"{delay['p50']:.0f}",
                f"{delay['p95']:.0f}",
                f"{files}/{len(observed)}",
                f"{clip['p50'] / 1000:.2f}",
                f"{clip['p95'] / 1000:.2f}",
                m["dropped_packets"],
                m["peak_backlog_ms"],
            ]
        )
    return "\n\n".join(
        [
            table(
                [
                    "Run · summary",
                    "Hits / expected",
                    "Precision",
                    "Recall",
                    "False / h",
                    "Dropped",
                    "Lost %",
                    "App MiB",
                ],
                rows,
            ),
            table(
                [
                    "Run · event records",
                    "Alert p50 ms",
                    "Alert p95 ms",
                    "Files / alerts",
                    "File p50 s",
                    "File p95 s",
                    "Lost packets",
                    "Peak backlog ms",
                ],
                counts,
            ),
        ]
    )


def desktop_table():
    rows = []
    for m in read("desktop"):
        link = f"{REPO}/actions/runs/{m['run']}/job/{m['job']}"
        os = m["os"]
        rows.append(
            [
                f"[{('macOS' if os == 'Darwin' else os)}]({link})",
                m["sample_to_canplay_ms"],
                m["second_to_seeked_ms"],
                "WebM" if m["webm"] else "MP4",
            ]
        )
    return table(["Window and job", "Sample to playable ms", "Second match seek ms", "Playback"], rows)


def index_table():
    rows = []
    for key, label in [
        ("long-macos", "Mac · first"),
        ("long-revised-macos", "Mac · revised"),
        ("long-linux", "Linux · five models"),
        ("long-repeat-linux", "Linux · five models, repeat"),
        ("long-final-linux", "Linux · audio gap correction"),
    ]:
        if not (ROOT / "results" / (key + ".json")).is_file():
            continue
        r = read(key)
        c = r["coverage"]
        rows.append(
            [
                raw(key, label),
                f"{r['media']['fps']:.2f}",
                f"{c['frames']:,}",
                f"{r['index_s']:.1f}",
                f"{r['speed_x']:.2f}×",
                f"{c['fraction']:.4%}",
                f"{c['gap_ms']:,}",
                mib(r.get("resources", r)["peak_process_rss"]),
            ]
        )
    return table(
        ["Index · raw data", "fps", "Frames", "Seconds", "Rate", "Coverage", "Gap ms", "App MiB"], rows
    )


def paired_table(earlier):
    from .visual_encoder import ARCHIVE, LABELS, N

    rows, inputs = [], None
    prior = set(earlier["corpus"]["videos"].values())
    for kind, title in (("clip", "CLIP"), ("siglip2", "SigLIP2 INT8")):
        name = "paired-" + kind
        data = read(name)
        cases = data["cases"]
        assert (
            data["encoder"] == kind
            and len(cases) == N
            and data["labels_sha256"] == LABELS
            and data["archive_sha256"] == ARCHIVE
        )
        files = {item["file"] for item in cases}
        assert len(files) == N and files.isdisjoint(prior)
        current = [(r["source"], r["annotation_row"], r["truth"]) for r in cases]
        if inputs is not None:
            assert inputs == current
        inputs = current
        metric = summary(cases)
        assert metric == data["metrics"]
        assert abs(sum(r["index_s"] for r in cases) - data["index_s"]) < 0.001
        rows.append(
            [
                raw(name, title),
                f"{metric['tp']}/{metric['reported']}",
                fmt(metric["precision"]),
                fmt(metric["recall"]),
                fmt(metric["mean_best_iou_at_1"]),
                fmt(metric["matched_iou"]),
                fmt(metric["supported_fraction"]),
                ms([r["first_frame_s"] for r in cases if r["first_frame_s"] is not None]),
                f"{data['index_s']:.1f}",
                mib(data["resources"]["sampled_tree_rss"]),
            ]
        )
    return table(
        [
            "Encoder",
            "Hits / results",
            "Precision",
            "Recall",
            "Top 1 IoU",
            "Hit IoU",
            "Support",
            "Frame p50 ms",
            "Index s",
            "Tree MiB",
        ],
        rows,
    )


def inspection_footprint(cases, durations):
    """How much time was returned? Would selecting an interval at random also succeed?"""
    covered = 0
    best_first = 0
    random_first = 0
    for case in cases:
        spans = case["predictions"]
        duration = durations[case["name"]]
        last, length = 0, 0
        for start, end in sorted(spans):
            end = min(end, duration)
            length += max(0, end - max(last, start))
            last = max(last, end)
        covered += length / duration
        supported = [max(iou(span, g) for g in case["truth"]) >= 0.5 for span in spans]
        if supported:
            best_first += int(supported[0])
            random_first += sum(supported) / len(supported)
    s = summary(cases)
    return [
        s["reported"],
        f"{covered / len(cases):.1%}",
        s["tp"],
        best_first,
        f"{random_first:.1f}",
        fmt(s["mean_best_iou_at_1"]),
    ]


def retrieval_diagnostic(results):
    first = results[0][1]
    by_file = {r["file"]: r["duration_ms"] for r in first["indexes"]}
    lengths = {k: by_file[f] for k, f in first["corpus"]["videos"].items()}
    table_rows = []
    for method, label in LABEL.items():
        cases = [c for _, d in results for c in d["cases"] if c["method"] == method]
        if cases:
            table_rows.append([label, *inspection_footprint(cases, lengths)])
    grid = []
    for case in first["cases"]:
        if case["method"] != "lens_rank":
            continue
        duration = lengths[case["name"]]
        intervals = [[t, min(duration, t + 8000)] for t in range(0, min(40000, duration), 8000)]
        grid.append(dict(name=case["name"], truth=case["truth"], predictions=intervals))
    table_rows.append(["First five 8 s blocks · no query", *inspection_footprint(grid, lengths)])
    return table(
        ["System", "Returned", "Mean time shown", "All hits", "First hits", "Random first", "Top 1 IoU"],
        table_rows,
    )


def rule_tables():
    from .rule_eval import verify

    actions, costs, clips, seen = [], [], [], set()
    for name, title, offset in (
        ("events", "A", 0),
        ("events-paired", "B", 64),
        ("events-third", "C", 128),
    ):
        if not (ROOT / "results" / (name + ".json")).exists():
            continue
        data = read(name)
        verify(data)
        assert data["offset"] == offset
        rows, score = data["rows"], data["scores"]
        files = {r["file"] for r in rows}
        assert files.isdisjoint(seen)
        seen.update(files)
        for key, label in (("saved", "stored"), ("replay", "replay")):
            a = score[key]
            supported = round((a["supported_fraction"] or 0) * a["reported"])
            actions.append(
                [
                    raw(name, title + " · " + label),
                    f"{a['tp']}/{a['reported']}",
                    fmt(a["precision"]),
                    fmt(a["recall"]),
                    fmt(a["matched_iou"]),
                    fmt(a["iou_per_reference"]),
                    f"{supported}/{a['reported']}",
                    f"{score['identical_ids']}/{len(rows)}",
                ]
            )
        duration = sum(r["duration_ms"] for r in rows) / 1000
        elapsed = sum(r["index_s"] for r in rows)
        calls = [r["action"] for r in rows]
        costs.append(
            [
                title,
                f"{duration:,.1f}",
                f"{elapsed:,.1f}",
                f"{duration / elapsed:.2f}×",
                ms([a["query_s"] for a in calls]),
                ms([a["first_frame_s"] for a in calls if a["first_frame_s"] is not None]),
                f"{sum(a['stream_s'] for a in calls):.1f}",
                sum(a["gap_ms"] for a in calls),
                sum(a["stream_gap_ms"] for a in calls),
                mib(data["resources"]["sampled_tree_rss"]),
            ]
        )
        for key in ("original_clip", "clip"):
            if key not in score:
                continue
            c = score[key]
            style = "original" if key == "original_clip" or not offset else "centered"
            clips.append(
                [
                    raw(name, title + " · " + style),
                    f"{c['correct_file']}/{c['files_returned']}",
                    fmt(c["precision"]),
                    fmt(c["recall"]),
                    f"{c['inside_excerpt']}/{len(rows)}",
                    sum(r[key]["landmarks"] == 1 for r in rows),
                    ms([r[key]["example_s"] + r[key]["query_s"] for r in rows]),
                ]
            )
    return [
        "## Two-action rules on held-out video",
        "Each set uses 64 new recordings, disjoint from each other and both earlier tests. The [selection procedure](../bench/PROTOCOL.md#held-out-event-rules-and-example-clips) pairs two externally labeled actions per recording. The interval between their onsets is a derived target. Each rule orders the two descriptions within 20 seconds. It searches the target video, then processes the same bytes in order without seeing the index. The action match threshold was 0.24 in both tests, fixed before scoring.",
        table(
            [
                "Set · path",
                "Hits / results",
                "Precision",
                "Recall",
                "Hit IoU",
                "IoU / ref",
                "Both cues / results",
                "Identical IDs",
            ],
            actions,
        ),
        "The evidence column counts one-to-one interval hits with each cited observation inside its corresponding annotated action. Repeated but unannotated actions may count as false positives. The last column counts videos with identical ordered event lists, including empty lists. Agreement alone says little about accuracy.",
        table(
            [
                "Set",
                "Media s",
                "Index s",
                "Rate",
                "Query p50 ms",
                "Frame p50 ms",
                "Replay s",
                "Index gap ms",
                "Replay gap ms",
                "Tree MiB",
            ],
            costs,
        ),
        "Index and replay use the CPU scene encoder and built-in signal path. Replay time is for unpaced inference with no evidence writer. The medians are warm queries on a single recording. The process tree includes the clip tests.",
        "## Example clips across the collection",
        "Each MP4 query is a four-second excerpt exported at 30% of its source's duration. Search all 64 recordings. Score source identity once per returned file per query. The separate localization column requires at least one match on the correct source with **all** its observed landmarks inside the original excerpt. A single frame can identify a source even if it fails to locate the excerpt.",
        table(
            [
                "Set · builder",
                "Correct / files",
                "File precision",
                "File recall",
                "Localized",
                "Single cue queries",
                "Search p50 ms",
            ],
            clips,
        ),
        "In set A, the app often identified the right recording at an unrelated time. In the [paired follow-up](../bench/PROTOCOL.md#paired-clip-follow-up), both builders query the same bytes and the same index. Search time includes constructing the example, excluding export and playback. The original builder runs first. In set B the centered landmarks met the selection criteria. The same number of correct files were found, localization improved from 2 to 20 of 64, and ten wrong-file returns were eliminated. These results concern excerpts of indexed recordings. They cannot establish recognition across unrelated camera views.",
    ]


def window_tables():
    from .review_windows import verify, windows

    methods = (
        ("cluster", "First original peak"),
        ("start", "Same duration from zero"),
        ("mean", "Highest mean"),
        ("peak", "Centered on strong frame"),
    )
    scores, timings, paired = [], [], []
    for source, title in (("review", "Selection"), ("review-confirmation", "Confirmation")):
        d = read(source)
        verify(d)
        cases = d["cases"]
        totals = d["results"]
        counts = {}
        for method, label in methods:
            row = totals["methods"][method]
            item = row["metrics"]
            count = item["reported"]
            cited = (
                "—"
                if item["supported_fraction"] is None
                else str(round(count * item["supported_fraction"]))
            )
            scores.append(
                [
                    title,
                    label,
                    f"{item['tp']}/{count}",
                    fmt(item["precision"]),
                    fmt(item["recall"]),
                    fmt(item["matched_iou"]),
                    fmt(item["mean_best_iou_at_1"]),
                    cited,
                    f"{row['seconds']:,.1f}",
                ]
            )
            counts[method] = item
        chosen = counts["peak"]
        for baseline in ("cluster", "start"):
            assert all(chosen[k] > counts[baseline][k] for k in ("tp", "mean_best_iou_at_1"))
        assert (
            chosen["supported_fraction"] * chosen["reported"]
            >= counts["cluster"]["supported_fraction"] * counts["cluster"]["reported"]
        )
        seconds = sum(r["duration_ms"] for r in cases) / 1000
        cost = sum(r["index_s"] for r in cases)
        timings.append(
            [
                raw(source, title),
                f"{seconds:,.1f}",
                f"{cost:.1f}",
                f"{seconds / cost:.2f}×",
                ms([r["query_s"] for r in cases]),
                ms([r["query_s"] + r["frame_s"]["peak"] for r in cases if "peak" in r["frame_s"]]),
                mib(d["resources"]["sampled_tree_rss"]),
                f"{totals['full_list_seconds']:,.1f}",
            ]
        )
        pairs = []
        for r in cases:
            spans, _ = windows(r["samples"], r["duration_ms"])
            pairs.append(tuple(bool(match(r["truth"], spans[k])) for k in ("peak", "start")))
        paired.append(
            [
                title,
                pairs.count((True, True)),
                pairs.count((True, False)),
                pairs.count((False, True)),
                pairs.count((False, False)),
            ]
        )
    return [
        "## The first suggested moment",
        "We tested whether the first visual suggestion can show a more useful part of a recording. We used 192 new recordings for selection and a further 192 to [check the selection unchanged](../bench/PROTOCOL.md#independent-confirmation). Each query has one external label on its own recording. All methods share indexed CLIP observations. Only the interval choice differs.",
        table(
            [
                "Set",
                "Choice",
                "Hits / results",
                "Precision",
                "Recall",
                "Hit IoU",
                "Top 1 IoU",
                "Cited hits",
                "Shown s",
            ],
            scores,
        ),
        "The centered window was the only method to pass all selection criteria, and it passed again on the confirmation set. The app offers it as the first review suggestion. It keeps the original clusters under **Show all peaks**. Neither method changes event counts or live rules.",
        "The centered first interval is longer than the original first result. It uses no more time than the original list combined and is capped at eight seconds. Much of the increase in hit count also occurs with a window of the same length always placed at zero. The paired counts below compare the two equal-duration methods, one query at a time.",
        table(["Set", "Both hit", "Centered only", "From zero only", "Both miss"], paired),
        "The small net increase over the start control is specific to these sets. Predictions often disagree on individual queries. These observations do not establish superiority on other footage.",
        table(
            [
                "Set · data",
                "Media s",
                "Index s",
                "Rate",
                "Query p50 ms",
                "Frame p50 ms",
                "Tree MiB",
                "All original peaks s",
            ],
            timings,
        ),
        "Time to query includes the text encoder, loading the stored observations, and computing all four interval choices together. Frame latency adds the decode of the centered interval's first frame. The procedures share the index and do not compare indexing speed.",
    ]


def alignment_tables():
    from .run_alignment import SEED, score

    rows = []
    for key, title in [("alignment-macos", "MacBook Air"), ("alignment-linux", "Linux CPU")]:
        result = read(key)
        assert result["seed"] == SEED
        stats = score(result["control"], result["changed"])
        assert stats == result["results"]
        point = result["changed"]["divergence"]
        assert point and not stats["unchanged_alert"] and stats["within_one_second"]
        assert result["readable"] == [
            [name, point[cue][side]]
            for cue in ("shared", "first", "through")
            for side, name in (("a", "reference"), ("b", "different"))
        ]

        def stamps(witness):
            return f"{witness['a'] / 1000:g} / {witness['b'] / 1000:g}"

        rows.append(
            [
                raw(key, title),
                f"{stats['median_path_error_ms']:g}",
                f"{stats['p95_path_error_ms']:g}",
                "None",
                stamps(point["shared"]),
                stamps(point["first"]),
                stamps(point["through"]),
            ]
        )
    return [
        "## Alignment at changing speeds",
        "A [controlled edit of a public recording](../bench/PROTOCOL.md#alignment-on-a-public-recording) used three playback rates across a 60-second source. We compared the reference with a retimed control, then with a retimed copy containing a different 12-second source scene. The replacement starts at 24 seconds on the original timeline and 30 seconds on the new one. The times below are original / retimed, in seconds.",
        table(
            [
                "Run",
                "Control p50 error ms",
                "p95 ms",
                "Control divergence",
                "Last shared point",
                "First difference",
                "Supported through",
            ],
            rows,
        ),
        "Both runs reopened all six cited frames. A sustained change required evidence at three distinct times on each side. The error columns use the entire unchanged path against the known time mapping. The identical edit onset in these runs is one example. It does not establish sub-frame accuracy, identity tracking or the cause of a change.",
    ]


def collection_review():
    from .collection import score

    data = read("collection")
    results = score(data)
    assert data["results"] == results
    rows = data["cases"]
    ranks = results["known_source"]
    target = results["within_source"]
    frames = [r["first_frame_s"] for r in rows if r["first_frame_s"] is not None]
    cited = round(target["supported_fraction"] * target["reported"])
    covered = sum(r["index_s"] for r in data["index"])
    return [
        "## Search across 138 recordings",
        "After selecting and confirming the centered method, the [actual candidates API](results/collection.json) searched the entire original collection for each of the 150 descriptions. The label identifies one source and one interval. Other files can also contain a relevant event. We cannot use those incomplete labels to calculate precision across the library. This is an exploratory reuse of previously scored footage.",
        table(
            ["Known source position", "Queries", "Fraction"],
            [
                [title, f"{ranks[str(k)]}/{len(rows)}", fmt(ranks[str(k)] / len(rows))]
                for k, title in (
                    (1, "First"),
                    (5, "First five"),
                    (10, "First ten"),
                    (138, "Anywhere in the list"),
                )
            ],
        ),
        f"Within the annotated file, the default method matched **{target['tp']} of {target['gold']}** intervals with {target['reported']} returns. Precision was {fmt(target['precision'])}, recall {fmt(target['recall'])}, matched IoU {fmt(target['matched_iou'])} and mean first-result IoU {fmt(target['mean_best_iou_at_1'])}. The cited frame was inside the reference on {cited} matched queries. These figures condition on finding the assigned file.",
        f"Across the entire collection, median search was {ms([r['query_s'] for r in rows])} ms. Median and p95 through decoding the first returned frame were {ms(frames)} and {ms(frames, 95)} ms for {len(frames)} nonempty queries. Signal and scene indexing alone took {covered:,.2f} s ({4165.01 / covered:.2f}×). Peak process-tree RSS was {mib(data['resources']['sampled_tree_rss'])} MiB. The initial comparison also enabled speech and ran on a different host. The difference in indexing cost is not evidence of an optimization.",
    ]


def interrupted_av(complete):
    from .systems import parse_native

    trial = read("av-interrupted")
    rows = trial["rows"]
    assert len(rows) == 8 < trial["requested"] == len(complete["rows"])
    same = 0
    for a, b in zip(rows, complete["rows"]):
        assert all(a[k] == b["signal"][k] for k in ("seed", "source", "window_ms"))
        assert parse_native(a["response"], b["signal"]["duration_ms"]) == a["predictions"]
        same += a["response"] == b["direct"]["response"]
    return f"The [interrupted attempt](results/av-interrupted.json) completed {len(rows)} of 12 calls in the 130-minute job. Its median query time was {ms([r['query_s'] for r in rows])} ms. The full rerun started from scratch on another CPU runner. All eight shared input hashes agreed. Only {same} raw responses were identical despite greedy decoding. The table uses only the full run. Runner differences prevent a general latency claim."


def speech_table():
    from .spoken import verify

    data = read("speech")
    verify(data)
    counts = data["scores"]
    rows = data["rows"]
    measurements = []
    for method, title in (
        ("single", "Single recognition window"),
        ("joined", "Adjacent windows allowed"),
    ):
        stats = counts[method]
        measurements.append(
            [
                title,
                stats["hits"],
                stats["returned"],
                stats["references"],
                fmt(stats["precision"]),
                fmt(stats["recall"]),
            ]
        )
    same_positive = sum(bool(r["intervals"]) and r["same_ids"] for r in rows)
    positives = sum(bool(r["intervals"]) for r in rows)
    n = len(rows)
    duration = sum(r["duration_ms"] for r in rows) / 1000
    elapsed = sum(r["index_s"] for r in rows)
    gaps = sum(r["gap_ms"] for r in rows)
    newly_found = sum(i in r["joined"] and i not in r["single"] for i, r in enumerate(rows))
    lost = sum(i in r["single"] and i not in r["joined"] for i, r in enumerate(rows))
    return [
        "## Exact speech against independent transcripts",
        f"The [speech test](results/speech.json) uses {n} [LibriSpeech test-clean recordings](https://www.openslr.org/12/) by {counts['speakers']} speakers, each paired with a solid video track. We issued one [exact middle phrase](../bench/PROTOCOL.md#exact-phrases-from-independent-speech) from every external transcript against all {n} files. A reference is a query/file pair where the transcript contains those contiguous words. A file counts at most once per query. The labels provide no word-level reference times, so we cannot measure interval overlap here.",
        table(
            [
                "Search on the same transcript index",
                "Hits",
                "Returned",
                "References",
                "Precision",
                "Recall",
            ],
            measurements,
        ),
        f"Allowing the phrase to span two recognition windows recovered {newly_found} additional source files. It lost {lost} earlier matches. The saved search and unpaced replay returned identical ordered event IDs on {counts['identical_replay']}/{n} originating files, including empty lists. They agreed on {same_positive}/{positives} files with saved hits. The normalized token edit rate was {counts['token_error_rate']:.1%} ({counts['edits']:,} edits over {counts['reference_tokens']:,} reference tokens). Recognition errors can still hide exact words.",
        f"The CPU indexed {duration:,.2f} s of generated video in {elapsed:,.2f} s ({duration / elapsed:.2f}×) with {gaps:,} ms uncovered. The median whole-collection phrase query took {ms([r['query_s'] for r in rows])} ms. Peak sampled process-tree RSS was {mib(data['resources']['sampled_tree_rss'])} MiB across indexing, queries and replays. These are English audiobook utterances. No conclusion about noisy rooms or pretraining exposure follows.",
    ]


def generated_tables():
    quality, cost = [], []
    for name, label in [("generated-stream", "First hour"), ("generated-repeat", "Release check")]:
        if not (ROOT / "results" / (name + ".json")).is_file():
            continue
        d = read(name)
        signals = d["occurrences"]
        assert d["generated"] and d["trials"] * 20 == d["seconds"] == 3600
        assert len(signals) == d["matched"] + d["false_alerts"]
        assert all(0 <= start <= end <= decision for start, end, decision, _ in signals)
        assert d["matched"] + d["missed"] == d["trials"]
        times = [event[3] for event in signals]
        assert all(
            abs(np.percentile(times, q) - d["alert_delay_ms"][i]) < 0.0011
            for i, q in enumerate((50, 95))
        )
        actual = summary(
            [
                {
                    "truth": [(i * 20000 + 3000, i * 20000 + 4000) for i in range(d["trials"])],
                    "predictions": [p[:2] for p in signals],
                }
            ]
        )
        quality.append(
            [
                raw(name, label),
                f"{actual['tp']}/{d['trials']}",
                fmt(actual["precision"]),
                fmt(actual["recall"]),
                fmt(actual["matched_iou"]),
                fmt(actual["fp"] * 3600 / d["seconds"]),
                d["dropped_ms"],
                d["gap_count"],
                max(0, d["seconds"] * 1000 - d["through_ms"]),
            ]
        )
        cost.append(
            [
                label,
                f"{d['frames']:,}",
                f"{d['alert_delay_ms'][0]:.1f}",
                f"{d['alert_delay_ms'][1]:.1f}",
                d["peak_backlog_ms"],
                f"{d['decoded']}/{d['retained']}",
                d["evidence_errors"],
                mib(d["resources"]["sampled_tree_rss"]),
            ]
        )
    return [
        "### Generated camera through the Linux window",
        "The [first test](https://github.com/nazeeh111/Event-Lens/actions/runs/49807907454) and [release check](https://github.com/nazeeh111/Event-Lens/actions/runs/49855916755) each offer one hour on an isolated loopback-only CPU runner. A generated MediaStream drives the real camera controls, canvas, AudioWorklet, local transport and evidence writer. There is a tone at 3 s and a flash at 4 s in each 20 s cycle.",
        table(
            [
                "Numeric log",
                "Hits / trials",
                "Precision",
                "Recall",
                "Hit IoU",
                "False / h",
                "Gap ms",
                "Gaps",
                "End shortfall ms",
            ],
            quality,
        ),
        table(
            [
                "Run",
                "Frames",
                "Delay p50 ms",
                "Delay p95 ms",
                "Peak backlog ms",
                "Decoded / retained",
                "Write errors",
                "Tree MiB",
            ],
            cost,
        ),
        "The tables use one-to-one interval matching against the scheduled signal times. Gap time comes from the engine. End shortfall compares the last received timestamp with the scheduled hour. The second input stopped at 3,599.9 seconds, 100 ms before the scheduled end. This extra time is outside the reported gap total. The diagnostic driver also uses a tolerance-based count. Delay runs from the observed flash timestamp to the engine callback. It excludes actual device latency and permission prompts. File checks cover only the five most recent retained events.",
    ]


def make_report():
    pilot = resultsets("public")
    results = resultsets("charades")
    series = read("temporal-cases")
    scores = aggregate(series)
    assert scores == read("temporal-macos")
    index = results[0][1]["indexes"]
    sec = sum(x["duration_ms"] for x in index) / 1000
    gaps = sum(x["details"]["gap_ms"] for x in index)
    transactions = read("transactions")
    verify_commits(transactions, series)
    separate = transactions["summary"]["separate_commits"]
    detected = sum(
        a // row["chunk_ms"] != b // row["chunk_ms"] for row in series for a, b in row["stored"]
    )
    frame = {c["name"]: c["predictions"] for c in results[0][1]["cases"] if c["method"] == "frame"}
    identical = sum(
        c["predictions"] == frame[c["name"]]
        for c in results[0][1]["cases"]
        if c["method"] == "lens_rank"
    )
    text = [
        "# Event Lens measurements",
        "Rebuild these tables with `python -m bench.report` from the checked-in [numeric evidence](results). Read the [protocol](../bench/PROTOCOL.md) for inputs, model revisions, timing boundaries, failed attempts and label provenance. These are separate experiments. Do not pool their queries.",
        "## What changed the result",
        "On 150 externally labeled description queries, the original Event Lens visual ranker hit **27** reference intervals, the one-frame-per-second control hit **28**, direct Qwen hit **45**, VidXP scene hit **50** and VidXP action hit **105**. The last system returned almost the entire recording on average. Check the [first result and duration](#how-much-footage-did-each-system-return) before interpreting those counts. The desktop now opens a [centered review interval](#the-first-suggested-moment) for a visual suggestion. A suggestion is never a confirmed event.",
        "On the generated signal sequences, enforcing order removed **12 false positives**. Indexing preserved all the same intervals as a fresh decode. The gain from persistence was avoiding repeat analysis when changing the rule.",
        "## How to read the tables",
        "A hit is a one-to-one assignment with temporal intersection over union (IoU) of at least 0.50. Extra results, including duplicates, count against precision. Missing results count against recall. Hit IoU averages matched pairs. IoU per reference assigns zero to misses. Top 1 IoU uses the first return, even below the threshold. A dash is undefined or unavailable.",
        "Public citation support requires a hit with an actual returned evidence timestamp inside its **assigned** reference. We show that count over all results. This tests temporal support only. It does not verify the content of a frame, the words in a transcript or human judgments of explanation quality. Methods without citation points receive no fabricated evidence score.",
        "The query median includes empty returns. First-frame latency includes search plus decoding the first proposed position as JPEG, among nonempty returns only. It is a proxy for access to a frame. The [desktop test](#desktop-playback) separately measures when a real player is ready. p50 and p95 denote the median and 95th percentile.",
        "## Held-out description test",
        f"All 150 queries from a [published Charades-STA test subset](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33) cover 138 recordings and {sec:,.2f} seconds of unique video. The systems never receive the target times. The subset was held out from application development. Training exposure for pretrained models is unknown. Only the annotated target video is searched for each query. The Event Lens results in this table use the initial scene peaks method. It remains available under **Show all peaks**.",
        f"Eleven recordings have multiple queries. Rows 12 and 31 share a video and reference interval. The visual ranker and frame control returned identical lists on {identical} of 150 queries. Only row 38 changed hit status. These observations are correlated. Transcript-only scores use one-second bins, so point citation quality is unavailable for that method.",
        score_tables(results, "description"),
        "### How much footage did each system return?",
        "We added this diagnostic after seeing the VidXP action results. Mean time shown averages the union of returned intervals divided by each video's duration, clipped to the recording. The hit columns count queries out of 150. Random first is the expected hit count from uniformly choosing one interval among that method's returns for each query, with empty responses counted as misses.",
        retrieval_diagnostic(results),
        "A control returning up to five consecutive eight-second blocks from time zero gets 106 hits without language or pixels. VidXP action gets 105 with its native proposals. The order matters. VidXP action places a correct interval first on 63 queries, compared with 49 for the chronological control and about 28 expected from its own proposals in random order. Qwen returns at most one usable interval on this test. SmolVLM2 produced no valid intervals under the fixed parser. A failed output format cannot establish whether the model understood the recording.",
        "### Resource cost on the description set",
        timing(results),
        f"Event Lens reported {gaps} ms of uncovered time in {sec:,.2f} seconds. Decode coverage describes availability to the detector. It is not recall. Other systems do not expose a comparable gap ledger. [First pass and timestamp repair](../bench/PROTOCOL.md#held-out-descriptions).",
        "All public adapters ran on separate hosted Linux CPU jobs. Hardware, models, throughput and sampling differ. App memory is the sampled peak Python process RSS. Process-tree RSS sums the parent and children every 200 ms and may count shared pages twice. Both include evaluation code. Model setup includes initialization and fetching where needed. The Event Lens benchmark enables signals, speech and scene indexing. The frame, word-overlap and late-fusion controls share that index. Their separate indexing times are unknown. VidXP runs its CPU [scene and action implementations](https://github.com/grayhatdevelopers/vidxp/tree/3acd301a75dd5e17da4c8b1fd83a945a6f78f649) independently. These timings cannot isolate an algorithmic speed advantage.",
        "## Follow-up on 128 other recordings",
        "The first comparison prompted a [separate CPU experiment](https://github.com/nazeeh111/Event-Lens/actions/runs/49815887397) on one query per new recording. We fixed frame selection, indexing, search, clustering, scoring and the choice of videos before scoring either model. Only the visual encoder and its preprocessing changed. Both ran without network access on the same host. CLIP ran first, so disk cache conditions can differ. These 3,755.5 seconds were indexed without speech.",
        paired_table(results[0][1]),
        "We kept CLIP. The tested quantized SigLIP2 variant missed the [selection criteria](../bench/PROTOCOL.md#follow-up-visual-encoder-test) on hits, precision and top-one overlap. This result applies to the tested export and preprocessing. VidXP uses a different implementation and pipeline.",
        *window_tables(),
        *collection_review(),
        *speech_table(),
        *rule_tables(),
        "## Initial public pilot",
        "Do not use this small pilot to select a winner. The first comparison used one QVHighlights description and six motion queries from a different source. The visual-only native video models receive the full video through their processors with a 32-frame sampling request, without a transcript or stored index.",
        "### One QVHighlights description",
        "The [Moment-DETR example](https://github.com/jayleicn/moment_detr/tree/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/run_on_video/example) has one external reference spanning seconds 106–122. The frame control's top interval was closer than the Event Lens candidate. Direct Qwen returned one interval and met the overlap threshold.",
        score_tables(pilot, "description"),
        "### Six image-plane motion queries",
        "Three [OpenCV sequences](https://github.com/opencv/opencv_extra/tree/8044e5099303044e14312b13557c0da98a379bee/testdata/cv/tracking) have external box annotations. Movement of the annotated center by at least 5% of the frame width in a second defines a positive cell. The 25 merged intervals are derived labels. They do not establish human judgments of deliberate actions.",
        score_tables(pilot, "motion"),
        "### Pilot resource cost",
        timing(pilot),
        "An initial prompt caused SmolVLM2 to repeat sample numbers. The [invalid control](results/public-prompt-control.json) remains available. The two later direct-video runs used a neutral prompt. The pilot labels were known before adding those follow-ups. The subsequent Charades experiment used the frozen neutral prompt.",
        "## Sequence rules and indexing",
        "Six generated sources test the same two timing limits at 0.77×, 1×, 1.17×, 1.33×, 1.81× and 2.37×. The speeds vary the physical delay, so the expected set also changes. The 12 query groups share recordings. The fixture generator supplies the labels. [Cases](results/temporal-cases.json) · [Totals](results/temporal-macos.json).",
        temporal_table(scores),
        f"The nominal boundary grid splits {scores['across_chunks']} generated pairs and {detected} detected pairs. In a [second pass on the same bytes](results/transactions.json), a separate SQLite reader observed the two cues in distinct commits for **{separate} of {scores['stored']['gold']} pairs**. Indexed retrieval, uncached analysis and replay returned identical interval endpoints. The unordered control pairs a tone with the closest eligible flash on either side. Generated evidence support requires both specific modalities, each onset within 100 ms and each observation ready by the alert decision.",
        f"On macOS arm64, {scores['unique_source_s']:.2f} seconds of unique video took {scores['index_s']:.2f} seconds to index. The 12 warm searches together took {scores['warm_search_s']:.3f} seconds, excluding playback. Two full uncached queries per recording took {scores['raw_two_rules_s']:.2f} seconds. Median warm search through first-frame decode was {ms([r['warm_first_frame_s'] for r in series])} ms. Peak sampled application RSS was {mib(max(x['memory']['peak_process_rss'] for x in series))} MiB. These wall times include unrelated host load.",
    ]
    if (ROOT / "results/av.json").exists():
        from .av_direct import verify

        paired = read("av")
        verify(paired)
        direct = [r["direct"] for r in paired["rows"]]
        text += [
            "### Native audio and video",
            "A separate [paired control](results/av.json) uses the two acceptance trials and four further speed changes. The native model receives the soundtrack and video together. Its processor samples 32 frames, which can omit a brief flash. The signal methods see the full decoded stream. The difference between these model families cannot be attributed to indexing.",
            temporal_table(paired["signal"], paired["native"]),
            "The four direct intervals were all 0–10 ms, before the first tone. The four new speeds are 0.87×, 1.19×, 1.77× and 2.49×. Signal scores concern known generated cues and cannot be extended to arbitrary audio or scene understanding.",
            interrupted_av(paired),
            f"The direct model's median query took {ms([r['query_s'] for r in direct])} ms. First-frame p50 among nonempty responses was {ms([r['first_frame_s'] for r in direct if r['first_frame_s'] is not None])} ms. Peak process-tree RSS was {mib(paired['resources']['sampled_tree_rss'])} MiB. Each prompt starts with a fresh decode.",
        ]
    text += [
        *alignment_tables(),
        "## Desktop playback",
        "The [installer measurements](results/desktop.json) come from fresh source installations. The first click generates and indexes the 24-second signal sample. The first timer stops on the player's `canplay` event. The second starts on the second result click and stops on `seeked` in the already-open recording. Both are single observations. They exclude the one-time software and model downloads.",
        desktop_table(),
        "The jobs also exercised five models, backward seeking, four linked observations, preview, a paced replay and two playable clips. Scripted file selections drove the native windows through import and export. Linux inference ran without networking and the Linux desktop ran with only loopback. macOS inference ran with outbound connections denied. The [Windows isolation run](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186037) denied outbound connections for the private Python and FFmpeg executables. It confirmed denial against a previously reachable address before checking inference. The [Mac bundle check](https://github.com/nazeeh111/Event-Lens/actions/runs/49871248336) also denied outbound connections for the second launch. These Windows and Mac restrictions cover tested processes. No OS-wide network trace was collected.",
        "## Two-hour indexing",
        index_table(),
        "Both Mac runs decoded the same repeated 4 fps signal fixture from scratch. Each found 300 short pairs and reported the 640 ms uncovered tail. The revised run overlapped simulated capture. The results are sensitive to machine load. Mac memory excludes FFmpeg and the webview because the process-tree sampler lacked access.",
    ]
    if (ROOT / "results/long-linux.json").exists():
        d = read("long-linux")
        text.append(
            f"The first Linux run used all five models with network access removed. It looped one public video to exercise decoding and storage, paused at {d['paused_ms'] / 1000:,.1f} seconds, recreated model and project objects, and resumed without duplicate frame, speech or scene rows. The index occupied {mib(d['db_bytes'])} MiB. Process-tree RSS peaked at {mib(d['resources']['sampled_tree_rss'])} MiB. The workload measures duration with a repeated scene."
        )
    if (ROOT / "results/long-repeat-linux.json").is_file():
        d = read("long-repeat-linux")
        assert d["seed"] == read("long-linux")["seed"]
        text.append(
            f"The [repeat](https://github.com/nazeeh111/Event-Lens/actions/runs/49855939823) after the recognition-boundary corrections paused at {d['paused_ms'] / 1000:,.1f} s. It completed {d['commits']} commits and found {d['duplicate_rows']} duplicate frame, speech or scene rows. It retained {d['counts'].get('window', 0):,} recognition boundaries. The index used {mib(d['db_bytes'])} MiB and sampled process-tree RSS peaked at {mib(d['resources']['sampled_tree_rss'])} MiB. The frame check after resume took {d['frame_seek_s'] * 1000:.1f} ms. Host CPUs may differ."
        )
    corrected = read("long-final-linux")
    assert corrected["source"] == read("long-linux")["source"] == read("long-repeat-linux")["source"]
    coverage = corrected["coverage"]
    text.append(
        f"The [corrected run]({REPO}/actions/runs/49874998915/job/153695117136) used the identical file. Audio ended at {coverage['audio_ms'] / 1000:,.3f} s and the container ended at {coverage['total_ms'] / 1000:,.3f} s. The earlier 100 ms tolerance concealed the shortfall. The current index reports {coverage['gap_ms']} ms of missing audio and withholds any result that depends on its absence. A purely visual rule can still use observable frames. The corrected run resumed at one hour, completed {corrected['commits']} commits, and found {corrected['duplicate_rows']} duplicate frame, speech or scene rows. The index used {mib(corrected['db_bytes'])} MiB. The post-resume seek took {corrected['frame_seek_s'] * 1000:.1f} ms and peak sampled process-tree RSS was {mib(corrected['resources']['sampled_tree_rss'])} MiB. Runner load and CPU differences prevent a speed comparison across these three jobs."
    )
    text += [
        "## Sustained simulated capture",
        "Each complete Mac run used an Apple M4 MacBook Air with 32 GiB of memory and built-in graphics. It offered one hour of 10 fps JPEG and 16 kHz PCM from a repeating 24.2-second file to the in-process capture API. CPU signal detection, 100 ms batches, a 1.5-second overflow threshold and five retained clips were used. This exercises the application without physical sensors. The benchmark is synthetic. Zero false alerts here says little about field reliability.",
        capture_rows(),
        "Alert delay starts at the scheduled flash that makes the rule decidable and ends at the event callback. It includes delivery and processing time. File latency starts at the same instant and ends at the first poll that finds an MP4. It does not measure first paint. A clip can be delayed even when the alert is timely. Dropped time is the union of reported gaps. False alerts per hour use offered source time, including drops.",
        "The first overloaded run exposed severe losses. The revised engine avoids sorting its full gap history for every packet and skips irrelevant features. Under concurrent indexing, the later run still missed four events and some MP4s took over a minute. In the first hour with the revised writer all 149 MP4 files appeared. The writer never needed to coalesce a queued prefix on that run. Differences in host load and overlapping work prevent attributing the latency change to the writer alone.",
    ]
    partial = read("capture-interrupted")
    last = partial["checkpoints"][-1]
    assert not partial["completed"] and last["through_ms"] < partial["planned_seconds"] * 1000
    text.append(
        f"One [interrupted repeat](results/capture-interrupted.json) reached a final logged checkpoint at {last['through_ms'] / 60000:g} minutes with {last['alerts']} alerts and {last['dropped_packets']:,} dropped packets. It never wrote a complete event log. These counters cannot support a precision, recall or delay estimate, so the attempt is excluded from the hour-long tables."
    )
    if (ROOT / "results/capture-release.json").is_file():
        d = read("capture-release")
        c = d["conditions"]
        assert d["source_ms"] == 3600000 and len(c["revision"]) == 40
        text.append(
            f"The final Mac measurement used a [clean checkout]({REPO}/commit/{c['revision']}) of the revised engine. The one-minute system load average was {c['load_before'][0]:.1f} at start and {c['load_after'][0]:.1f} at the end. The app reported {d['evidence_errors']} evidence errors. After the hour, we decoded all {d['retained']} retained clips. Each contained a tone at 1.5 seconds and a flash at 2.5 seconds, with context on both sides. Host load was uncontrolled."
        )
    text += generated_tables()
    text += [
        "## Reproduce",
        "Follow the [evaluation protocol](../bench/PROTOCOL.md) and the [verification notes](EVIDENCE.md). Use `python -m pytest tests/test_comparisons.py tests/test_measurements.py` to rescore without media or model downloads. All timings are observations of the recorded jobs. They are not service guarantees.",
    ]
    return "\n\n".join(text) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "MEASUREMENTS.md"
    report = make_report()
    if args.check:
        if report != output.read_text(encoding="utf8"):
            raise SystemExit("Refresh docs/MEASUREMENTS.md with python -m bench.report")
    else:
        output.write_text(report, encoding="utf8")
