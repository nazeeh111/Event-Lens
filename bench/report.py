"""Publish deterministic tables from the retained numeric evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .collect import validate
from .scoring import match, summary
from .temporal import aggregate
from .transactions import verify as verify_commits

ROOT = Path(__file__).resolve().parents[1] / "docs"
REPO = "https://github.com/nazeeh111/Event-Lens"
LABEL = {
    "lens_rank": "Event Lens · visual ranking",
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
        "On 150 externally labeled description queries, the Event Lens visual ranker hit **27** reference intervals, the one-frame-per-second control hit **28** and VidXP scene hit **50**. General visual descriptions need review. Open a candidate and check its evidence before treating it as a confirmed event.",
        "On the generated signal sequences, enforcing order removed **12 false positives**. Indexing preserved all the same intervals as a fresh decode. The gain from persistence was avoiding repeat analysis when changing the rule.",
        "## How to read the tables",
        "A hit is a one-to-one assignment with temporal intersection over union (IoU) of at least 0.50. Extra results, including duplicates, count against precision. Missing results count against recall. Hit IoU averages matched pairs. IoU per reference assigns zero to misses. Top 1 IoU uses the first return, even below the threshold. A dash is undefined or unavailable.",
        "Public citation support requires a hit with an actual returned evidence timestamp inside its **assigned** reference. We show that count over all results. This tests temporal support only. It does not verify the content of a frame, the words in a transcript or human judgments of explanation quality. Methods without citation points receive no fabricated evidence score.",
        "The query median includes empty returns. First-frame latency includes search plus decoding the first proposed position as JPEG, among nonempty returns only. It is a proxy for access to a frame. The [desktop test](#desktop-playback) separately measures when a real player is ready. p50 and p95 denote the median and 95th percentile.",
        "## Held-out description test",
        f"All 150 queries from a [published Charades-STA test subset](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33) cover 138 recordings and {sec:,.2f} seconds of unique video. The systems never receive the target times. The subset was held out from application development. Training exposure for pretrained models is unknown. Only the annotated target video is searched for each query.",
        f"Eleven recordings have multiple queries. Rows 12 and 31 share a video and reference interval. The visual ranker and frame control returned identical lists on {identical} of 150 queries. Only row 38 changed hit status. These observations are correlated. Transcript-only scores use one-second bins, so point citation quality is unavailable for that method.",
        score_tables(results, "description"),
        "### Resource cost on the description set",
        timing(results),
        f"Event Lens reported {gaps} ms of uncovered time in {sec:,.2f} seconds. Decode coverage describes availability to the detector. It is not recall. Other systems do not expose a comparable gap ledger. [First pass and timestamp repair](../bench/PROTOCOL.md#held-out-descriptions).",
        "All public adapters ran on separate hosted Linux CPU jobs. Hardware, models, throughput and sampling differ. App memory is the sampled peak Python process RSS. Process-tree RSS sums the parent and children every 200 ms and may count shared pages twice. Both include evaluation code. Model setup includes initialization and fetching where needed. The Event Lens benchmark enables signals, speech and scene indexing. The frame, word-overlap and late-fusion controls share that index. Their separate indexing times are unknown. VidXP runs its CPU [scene and action implementations](https://github.com/grayhatdevelopers/vidxp/tree/3acd301a75dd5e17da4c8b1fd83a945a6f78f649) independently. These timings cannot isolate an algorithmic speed advantage.",
        "## Follow-up on 128 other recordings",
        "The first comparison prompted a [separate CPU experiment](https://github.com/nazeeh111/Event-Lens/actions/runs/49815887397) on one query per new recording. We fixed frame selection, indexing, search, clustering, scoring and the choice of videos before scoring either model. Only the visual encoder and its preprocessing changed. Both ran without network access on the same host. CLIP ran first, so disk cache conditions can differ. These 3,755.5 seconds were indexed without speech.",
        paired_table(results[0][1]),
        "We kept CLIP. The tested quantized SigLIP2 variant missed the [selection criteria](../bench/PROTOCOL.md#follow-up-visual-encoder-test) on hits, precision and top-one overlap. This result applies to the tested export and preprocessing. VidXP uses a different implementation and pipeline.",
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
            f"The direct model's median query took {ms([r['query_s'] for r in direct])} ms. First-frame p50 among nonempty responses was {ms([r['first_frame_s'] for r in direct if r['first_frame_s'] is not None])} ms. Peak process-tree RSS was {mib(paired['resources']['sampled_tree_rss'])} MiB. Each prompt starts with a fresh decode.",
        ]
    text += [
        "## Desktop playback",
        "The [installer measurements](results/desktop.json) come from fresh source installations. The first click generates and indexes the 24-second signal sample. The first timer stops on the player's `canplay` event. The second starts on the second result click and stops on `seeked` in the already-open recording. Both are single observations. They exclude the one-time software and model downloads.",
        desktop_table(),
        "The jobs also exercised the five models, backward seeking, four linked observations, preview, a paced replay and two playable clips. Linux inference ran without networking and the Linux desktop ran with only loopback. macOS inference ran with outbound connections denied. The [Windows isolation run](https://github.com/nazeeh111/Event-Lens/actions/runs/49817992100/job/153492375525) denied outbound connections for the private Python and FFmpeg executables. It confirmed denial against a previously reachable address before checking inference. The [Mac bundle check](https://github.com/nazeeh111/Event-Lens/actions/runs/49817997014) also denied outbound connections for the second launch. These Windows and Mac restrictions cover tested processes. No OS-wide network trace was collected.",
        "## Two-hour indexing",
        index_table(),
        "Both Mac runs decoded the same repeated 4 fps signal fixture from scratch. Each found 300 short pairs and reported the 640 ms uncovered tail. The revised run overlapped simulated capture. The results are sensitive to machine load. Mac memory excludes FFmpeg and the webview because the process-tree sampler lacked access.",
    ]
    if (ROOT / "results/long-linux.json").exists():
        d = read("long-linux")
        text.append(
            f"The Linux run used all five models with network access removed. It looped one public video to exercise decoding and storage, paused at {d['paused_ms'] / 1000:,.1f} seconds, recreated model and project objects, and resumed without duplicate frame, speech or scene rows. The index occupied {mib(d['db_bytes'])} MiB. Process-tree RSS peaked at {mib(d['resources']['sampled_tree_rss'])} MiB. The workload measures duration with a repeated scene."
        )
    text += [
        "## Sustained simulated capture",
        "Each Mac run used an Apple M4 MacBook Air with 32 GiB of memory and built-in graphics. It offered one hour of 10 fps JPEG and 16 kHz PCM from a repeating 24.2-second file to the in-process capture API. CPU signal detection, 100 ms batches, a 1.5-second overflow threshold and five retained clips were used. This exercises the application without physical sensors. The benchmark is synthetic. Zero false alerts here says little about field reliability.",
        capture_rows(),
        "Alert delay starts at the scheduled flash that makes the rule decidable and ends at the event callback. It includes delivery and processing time. File latency starts at the same instant and ends at the first poll that finds an MP4. It does not measure first paint. A clip can be delayed even when the alert is timely. Dropped time is the union of reported gaps. False alerts per hour use offered source time, including drops.",
        "The first overloaded run exposed severe losses. The revised engine avoids sorting its full gap history for every packet and skips irrelevant features. Under concurrent indexing, the later run still missed four events and some MP4s took over a minute. In the final solo hour all 149 MP4 files appeared. The writer never needed to coalesce a queued prefix on that run. Differences in host load and overlapping work prevent attributing the latency change to the writer alone.",
    ]
    if (ROOT / "results/generated-stream.json").exists():
        d = read("generated-stream")
        signals = d["occurrences"]
        times = [event[3] for event in signals]
        assert len(signals) == d["matched"] + d["false_alerts"]
        assert all(0 <= start <= end <= decision for start, end, decision, _ in signals)
        for i, q in enumerate((50, 95)):
            assert abs(np.percentile(times, q) - d["alert_delay_ms"][i]) < 0.0011
        actual = summary(
            [
                {
                    "truth": [(i * 20000 + 3000, i * 20000 + 4000) for i in range(d["trials"])],
                    "predictions": [s[:2] for s in signals],
                }
            ]
        )
        assert actual["tp"] == d["matched"] and actual["fp"] == d["false_alerts"]
        text += [
            "### Generated camera through the Linux window",
            f"The [window test](https://github.com/nazeeh111/Event-Lens/actions/runs/49807907454) and its [numeric log](results/generated-stream.json) cover {d['seconds']:,} seconds on an isolated loopback-only CPU runner. A generated MediaStream replaces the hardware input and drives the real capture controls, canvas, AudioWorklet, local transport and evidence writer. It matched {d['matched']} of {d['trials']} scheduled pairs with {d['false_alerts']} false alerts and {d['dropped_ms']:,} ms of reported gaps. One-to-one precision and recall were {fmt(actual['precision'])} and {fmt(actual['recall'])} with mean matched IoU {fmt(actual['matched_iou'])} against the scheduled tone and flash times. The decoder reopened {d['decoded']} of {d['retained']} retained clips. Median and p95 engine delay from the observed flash timestamp were {d['alert_delay_ms'][0]:.1f} and {d['alert_delay_ms'][1]:.1f} ms. Peak sampled process-tree RSS was {mib(d['resources']['sampled_tree_rss'])} MiB. These are separate from device-driver latency and system permission prompts.",
        ]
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
