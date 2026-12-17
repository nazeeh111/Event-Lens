# Event Lens measurements

Rebuild these tables with `python -m bench.report` from the checked-in [numeric evidence](results). Read the [protocol](../bench/PROTOCOL.md) for inputs, model revisions, timing boundaries, failed attempts and label provenance. These are separate experiments. Do not pool their queries.

## What changed the result

On 150 externally labeled description queries, the original Event Lens visual ranker hit **27** reference intervals, the one-frame-per-second control hit **28**, direct Qwen hit **45**, VidXP scene hit **50** and VidXP action hit **105**. The last system returned almost the entire recording on average. Check the [first result and duration](#how-much-footage-did-each-system-return) before interpreting those counts. The desktop now opens a [centered review interval](#the-first-suggested-moment) for a visual suggestion. A suggestion is never a confirmed event.

On the generated signal sequences, enforcing order removed **12 false positives**. Indexing preserved all the same intervals as a fresh decode. The gain from persistence was avoiding repeat analysis when changing the rule.

## How to read the tables

A hit is a one-to-one assignment with temporal intersection over union (IoU) of at least 0.50. Extra results, including duplicates, count against precision. Missing results count against recall. Hit IoU averages matched pairs. IoU per reference assigns zero to misses. Top 1 IoU uses the first return, even below the threshold. A dash is undefined or unavailable.

Public citation support requires a hit with an actual returned evidence timestamp inside its **assigned** reference. We show that count over all results. This tests temporal support only. It does not verify the content of a frame, the words in a transcript or human judgments of explanation quality. Methods without citation points receive no fabricated evidence score.

The query median includes empty returns. First-frame latency includes search plus decoding the first proposed position as JPEG, among nonempty returns only. It is a proxy for access to a frame. The [desktop test](#desktop-playback) separately measures when a real player is ready. p50 and p95 denote the median and 95th percentile.

## Held-out description test

All 150 queries from a [published Charades-STA test subset](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33) cover 138 recordings and 4,165.01 seconds of unique video. The systems never receive the target times. The subset was held out from application development. Training exposure for pretrained models is unknown. Only the annotated target video is searched for each query. The Event Lens results in this table use the initial scene peaks method. It remains available under **Show all peaks**.

Eleven recordings have multiple queries. Rows 12 and 31 share a video and reference interval. The visual ranker and frame control returned identical lists on 147 of 150 queries. Only row 38 changed hit status. These observations are correlated. Transcript-only scores use one-second bins, so point citation quality is unavailable for that method.

| Method | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Top 1 IoU | Cited hits / results |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Event Lens · original scene peaks | 27/610 | 0.044 | 0.180 | 0.677 | 0.122 | 0.174 | 26/610 |
| CLIP · one frame/s | 28/610 | 0.046 | 0.187 | 0.671 | 0.125 | 0.174 | 27/610 |
| Whisper · word overlap | 1/34 | 0.029 | 0.007 | 0.753 | 0.005 | 0.024 | — |
| Frame + transcript | 28/607 | 0.046 | 0.187 | 0.660 | 0.123 | 0.175 | 27/607 |
| VidXP · scene | 50/500 | 0.100 | 0.333 | 0.703 | 0.234 | 0.309 | 49/500 |
| VidXP · action | 105/611 | 0.172 | 0.700 | 0.690 | 0.483 | 0.420 | — |
| Qwen3-VL-2B · direct | 45/119 | 0.378 | 0.300 | 0.699 | 0.210 | 0.311 | — |
| SmolVLM2-256M · direct | 0/0 | — | 0.000 | — | 0.000 | 0.000 | — |

| Method | Queries with results | Query p50 ms | First frame p50 ms | First frame p95 ms |
| --- | --- | --- | --- | --- |
| Event Lens · original scene peaks | 150/150 | 5.8 | 89.2 | 287.1 |
| CLIP · one frame/s | 150/150 | 5.7 | 90.7 | 290.0 |
| Whisper · word overlap | 27/150 | 0.8 | 64.4 | 334.5 |
| Frame + transcript | 150/150 | 5.8 | 90.4 | 298.3 |
| VidXP · scene | 150/150 | 123.3 | 215.9 | 490.7 |
| VidXP · action | 150/150 | 123.5 | 199.5 | 481.1 |
| Qwen3-VL-2B · direct | 119/150 | 42,001.3 | 42,422.2 | 45,809.7 |
| SmolVLM2-256M · direct | 0/150 | 69,057.6 | — | — |

### How much footage did each system return?

We added this diagnostic after seeing the VidXP action results. Mean time shown averages the union of returned intervals divided by each video's duration, clipped to the recording. The hit columns count queries out of 150. Random first is the expected hit count from uniformly choosing one interval among that method's returns for each query, with empty responses counted as misses.

| System | Returned | Mean time shown | All hits | First hits | Random first | Top 1 IoU |
| --- | --- | --- | --- | --- | --- | --- |
| Event Lens · original scene peaks | 610 | 27.8% | 27 | 21 | 10.1 | 0.174 |
| CLIP · one frame/s | 610 | 27.8% | 28 | 21 | 10.3 | 0.174 |
| Whisper · word overlap | 34 | 3.5% | 1 | 1 | 1.0 | 0.024 |
| Frame + transcript | 607 | 28.5% | 28 | 21 | 10.3 | 0.175 |
| VidXP · scene | 500 | 30.0% | 50 | 45 | 26.5 | 0.309 |
| VidXP · action | 611 | 98.6% | 105 | 63 | 27.5 | 0.420 |
| Qwen3-VL-2B · direct | 119 | 22.2% | 45 | 45 | 45.0 | 0.311 |
| SmolVLM2-256M · direct | 0 | 0.0% | 0 | 0 | 0.0 | 0.000 |
| First five 8 s blocks · no query | 612 | 99.1% | 106 | 49 | 27.8 | 0.279 |

A control returning up to five consecutive eight-second blocks from time zero gets 106 hits without language or pixels. VidXP action gets 105 with its native proposals. The order matters. VidXP action places a correct interval first on 63 queries, compared with 49 for the chronological control and about 28 expected from its own proposals in random order. Qwen returns at most one usable interval on this test. SmolVLM2 produced no valid intervals under the fixed parser. A failed output format cannot establish whether the model understood the recording.

### Resource cost on the description set

| System and raw measurements | Setup s | Index s | Media / time | App MiB | Process tree MiB |
| --- | --- | --- | --- | --- | --- |
| [Event Lens + frame and speech controls](results/charades-lens.json) | 12.1 | 403.19 | 10.33× | 545.5 | 688.3 |
| [VidXP scene](results/charades-vidxp.json) | 22.1 | 2393.60 | 1.74× | 1,984.7 | 2,260.4 |
| [VidXP action](results/charades-vidxp-action.json) | 18.9 | 9599.91 | 0.43× | 3,636.9 | 3,636.9 |
| [Qwen3-VL-2B](results/charades-qwen.json) | 27.6 | — | — | 15,117.0 | 15,117.0 |
| [SmolVLM2-256M](results/charades-smolvlm2.json) | 16.1 | — | — | 15,187.6 | 15,187.6 |

Event Lens reported 387 ms of uncovered time in 4,165.01 seconds. Decode coverage describes availability to the detector. It is not recall. Other systems do not expose a comparable gap ledger. [First pass and timestamp repair](../bench/PROTOCOL.md#held-out-descriptions).

All public adapters ran on separate hosted Linux CPU jobs. Hardware, models, throughput and sampling differ. App memory is the sampled peak Python process RSS. Process-tree RSS sums the parent and children every 200 ms and may count shared pages twice. Both include evaluation code. Model setup includes initialization and fetching where needed. The Event Lens benchmark enables signals, speech and scene indexing. The frame, word-overlap and late-fusion controls share that index. Their separate indexing times are unknown. VidXP runs its CPU [scene and action implementations](https://github.com/grayhatdevelopers/vidxp/tree/3acd301a75dd5e17da4c8b1fd83a945a6f78f649) independently. These timings cannot isolate an algorithmic speed advantage.

## Follow-up on 128 other recordings

The first comparison prompted a [separate CPU experiment](https://github.com/nazeeh111/Event-Lens/actions/runs/49815887397) on one query per new recording. We fixed frame selection, indexing, search, clustering, scoring and the choice of videos before scoring either model. Only the visual encoder and its preprocessing changed. Both ran without network access on the same host. CLIP ran first, so disk cache conditions can differ. These 3,755.5 seconds were indexed without speech.

| Encoder | Hits / results | Precision | Recall | Top 1 IoU | Hit IoU | Support | Frame p50 ms | Index s | Tree MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [CLIP](results/paired-clip.json) | 19/515 | 0.037 | 0.148 | 0.165 | 0.618 | 0.035 | 89.0 | 224.5 | 453.5 |
| [SigLIP2 INT8](results/paired-siglip2.json) | 12/533 | 0.023 | 0.094 | 0.130 | 0.671 | 0.021 | 111.5 | 262.2 | 804.5 |

We kept CLIP. The tested quantized SigLIP2 variant missed the [selection criteria](../bench/PROTOCOL.md#follow-up-visual-encoder-test) on hits, precision and top-one overlap. This result applies to the tested export and preprocessing. VidXP uses a different implementation and pipeline.

## The first suggested moment

We tested whether the first visual suggestion can show a more useful part of a recording. We used 192 new recordings for selection and a further 192 to [check the selection unchanged](../bench/PROTOCOL.md#independent-confirmation). Each query has one external label on its own recording. All methods share indexed CLIP observations. Only the interval choice differs.

| Set | Choice | Hits / results | Precision | Recall | Hit IoU | Top 1 IoU | Cited hits | Shown s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Selection | First original peak | 21/192 | 0.109 | 0.109 | 0.694 | 0.152 | 20 | 672.4 |
| Selection | Same duration from zero | 56/192 | 0.292 | 0.292 | 0.743 | 0.267 | — | 1,376.0 |
| Selection | Highest mean | 55/192 | 0.286 | 0.286 | 0.671 | 0.281 | 50 | 1,376.0 |
| Selection | Centered on strong frame | 60/192 | 0.312 | 0.312 | 0.691 | 0.285 | 57 | 1,376.0 |
| Confirmation | First original peak | 22/192 | 0.115 | 0.115 | 0.675 | 0.167 | 22 | 586.1 |
| Confirmation | Same duration from zero | 56/192 | 0.292 | 0.292 | 0.729 | 0.267 | — | 1,367.0 |
| Confirmation | Highest mean | 57/192 | 0.297 | 0.297 | 0.684 | 0.305 | 51 | 1,367.0 |
| Confirmation | Centered on strong frame | 62/192 | 0.323 | 0.323 | 0.696 | 0.302 | 58 | 1,367.0 |

The centered window was the only method to pass all selection criteria, and it passed again on the confirmation set. The app offers it as the first review suggestion. It keeps the original clusters under **Show all peaks**. Neither method changes event counts or live rules.

The centered first interval is longer than the original first result. It uses no more time than the original list combined and is capped at eight seconds. Much of the increase in hit count also occurs with a window of the same length always placed at zero. The paired counts below compare the two equal-duration methods, one query at a time.

| Set | Both hit | Centered only | From zero only | Both miss |
| --- | --- | --- | --- | --- |
| Selection | 24 | 36 | 32 | 100 |
| Confirmation | 27 | 35 | 29 | 101 |

The small net increase over the start control is specific to these sets. Predictions often disagree on individual queries. These observations do not establish superiority on other footage.

| Set · data | Media s | Index s | Rate | Query p50 ms | Frame p50 ms | Tree MiB | All original peaks s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Selection](results/review.json) | 5,871.0 | 330.1 | 17.78× | 6.5 | 81.6 | 452.4 | 1,644.3 |
| [Confirmation](results/review-confirmation.json) | 5,603.4 | 322.3 | 17.38× | 6.5 | 84.8 | 445.8 | 1,585.0 |

Time to query includes the text encoder, loading the stored observations, and computing all four interval choices together. Frame latency adds the decode of the centered interval's first frame. The procedures share the index and do not compare indexing speed.

## Search across 138 recordings

After selecting and confirming the centered method, the [actual candidates API](results/collection.json) searched the entire original collection for each of the 150 descriptions. The label identifies one source and one interval. Other files can also contain a relevant event. We cannot use those incomplete labels to calculate precision across the library. This is an exploratory reuse of previously scored footage.

| Known source position | Queries | Fraction |
| --- | --- | --- |
| First | 7/150 | 0.047 |
| First five | 28/150 | 0.187 |
| First ten | 45/150 | 0.300 |
| Anywhere in the list | 150/150 | 1.000 |

Within the annotated file, the default method matched **40 of 150** intervals with 150 returns. Precision was 0.267, recall 0.267, matched IoU 0.700 and mean first-result IoU 0.259. The cited frame was inside the reference on 39 matched queries. These figures condition on finding the assigned file.

Across the entire collection, median search was 110.2 ms. Median and p95 through decoding the first returned frame were 175.3 and 495.0 ms for 150 nonempty queries. Signal and scene indexing alone took 268.68 s (15.50×). Peak process-tree RSS was 386.7 MiB. The initial comparison also enabled speech and ran on a different host. The difference in indexing cost is not evidence of an optimization.

## Exact speech against independent transcripts

The [speech test](results/speech.json) uses 120 [LibriSpeech test-clean recordings](https://www.openslr.org/12/) by 40 speakers, each paired with a solid video track. We issued one [exact middle phrase](../bench/PROTOCOL.md#exact-phrases-from-independent-speech) from every external transcript against all 120 files. A reference is a query/file pair where the transcript contains those contiguous words. A file counts at most once per query. The labels provide no word-level reference times, so we cannot measure interval overlap here.

| Search on the same transcript index | Hits | Returned | References | Precision | Recall |
| --- | --- | --- | --- | --- | --- |
| Single recognition window | 81 | 81 | 120 | 1.000 | 0.675 |
| Adjacent windows allowed | 88 | 88 | 120 | 1.000 | 0.733 |

Allowing the phrase to span two recognition windows recovered 7 additional source files. It lost 0 earlier matches. The saved search and unpaced replay returned identical ordered event IDs on 120/120 originating files, including empty lists. They agreed on 88/88 files with saved hits. The normalized token edit rate was 12.2% (282 edits over 2,308 reference tokens). Recognition errors can still hide exact words.

The CPU indexed 864.23 s of generated video in 64.42 s (13.42×) with 230 ms uncovered. The median whole-collection phrase query took 20.6 ms. Peak sampled process-tree RSS was 645.2 MiB across indexing, queries and replays. These are English audiobook utterances. No conclusion about noisy rooms or pretraining exposure follows.

## Two-action rules on held-out video

Each set uses 64 new recordings, disjoint from each other and both earlier tests. The [selection procedure](../bench/PROTOCOL.md#held-out-event-rules-and-example-clips) pairs two externally labeled actions per recording. The interval between their onsets is a derived target. Each rule orders the two descriptions within 20 seconds. It searches the target video, then processes the same bytes in order without seeing the index. The action match threshold was 0.24 in both tests, fixed before scoring.

| Set · path | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Both cues / results | Identical IDs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [A · stored](results/events.json) | 8/46 | 0.174 | 0.125 | 0.662 | 0.083 | 3/46 | 64/64 |
| [A · replay](results/events.json) | 8/46 | 0.174 | 0.125 | 0.662 | 0.083 | 3/46 | 64/64 |
| [B · stored](results/events-paired.json) | 9/49 | 0.184 | 0.141 | 0.714 | 0.100 | 3/49 | 64/64 |
| [B · replay](results/events-paired.json) | 9/49 | 0.184 | 0.141 | 0.714 | 0.100 | 3/49 | 64/64 |

The evidence column counts one-to-one interval hits with each cited observation inside its corresponding annotated action. Repeated but unannotated actions may count as false positives. The last column counts videos with identical ordered event lists, including empty lists. Agreement alone says little about accuracy.

| Set | Media s | Index s | Rate | Query p50 ms | Frame p50 ms | Replay s | Index gap ms | Replay gap ms | Tree MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 1,872.8 | 142.2 | 13.17× | 20.7 | 81.4 | 138.7 | 555 | 448 | 621.7 |
| B | 1,881.0 | 147.7 | 12.73× | 20.4 | 70.4 | 145.0 | 701 | 601 | 620.6 |

Index and replay use the CPU scene encoder and built-in signal path. Replay time is for unpaced inference with no evidence writer. The medians are warm queries on a single recording. The process tree includes the clip tests.

## Example clips across the collection

Each MP4 query is a four-second excerpt exported at 30% of its source's duration. Search all 64 recordings. Score source identity once per returned file per query. The separate localization column requires at least one match on the correct source with **all** its observed landmarks inside the original excerpt. A single frame can identify a source even if it fails to locate the excerpt.

| Set · builder | Correct / files | File precision | File recall | Localized | Single cue queries | Search p50 ms |
| --- | --- | --- | --- | --- | --- | --- |
| [A · original](results/events.json) | 48/50 | 0.960 | 0.750 | 2/64 | 24 | 577.8 |
| [B · original](results/events-paired.json) | 44/54 | 0.815 | 0.688 | 2/64 | 28 | 519.0 |
| [B · centered](results/events-paired.json) | 44/44 | 1.000 | 0.688 | 20/64 | 11 | 589.6 |

In set A, the app often identified the right recording at an unrelated time. In the [paired follow-up](../bench/PROTOCOL.md#paired-clip-follow-up), both builders query the same bytes and the same index. Search time includes constructing the example, excluding export and playback. The original builder runs first. In set B the centered landmarks met the selection criteria. The same number of correct files were found, localization improved from 2 to 20 of 64, and ten wrong-file returns were eliminated. These results concern excerpts of indexed recordings. They cannot establish recognition across unrelated camera views.

## Initial public pilot

Do not use this small pilot to select a winner. The first comparison used one QVHighlights description and six motion queries from a different source. The visual-only native video models receive the full video through their processors with a 32-frame sampling request, without a transcript or stored index.

### One QVHighlights description

The [Moment-DETR example](https://github.com/jayleicn/moment_detr/tree/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/run_on_video/example) has one external reference spanning seconds 106–122. The frame control's top interval was closer than the Event Lens candidate. Direct Qwen returned one interval and met the overlap threshold.

| Method | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Top 1 IoU | Cited hits / results |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Event Lens · original scene peaks | 1/5 | 0.200 | 1.000 | 0.882 | 0.882 | 0.882 | 1/5 |
| CLIP · one frame/s | 1/5 | 0.200 | 1.000 | 0.938 | 0.938 | 0.938 | 1/5 |
| Whisper · word overlap | 0/5 | 0.000 | 0.000 | — | 0.000 | 0.067 | — |
| Frame + transcript | 0/5 | 0.000 | 0.000 | — | 0.000 | 0.400 | 0/5 |
| VidXP · scene | 1/5 | 0.200 | 1.000 | 0.889 | 0.889 | 0.889 | 1/5 |
| VidXP · action | 1/5 | 0.200 | 1.000 | 0.500 | 0.500 | 0.500 | — |
| Qwen3-VL-2B · direct | 1/1 | 1.000 | 1.000 | 0.653 | 0.653 | 0.653 | — |
| SmolVLM2-256M · direct | 0/0 | — | 0.000 | — | 0.000 | 0.000 | — |

| Method | Queries with results | Query p50 ms | First frame p50 ms | First frame p95 ms |
| --- | --- | --- | --- | --- |
| Event Lens · original scene peaks | 1/1 | 12.8 | 56.1 | 56.1 |
| CLIP · one frame/s | 1/1 | 9.9 | 35.2 | 35.2 |
| Whisper · word overlap | 1/1 | 1.4 | 68.9 | 68.9 |
| Frame + transcript | 1/1 | 8.1 | 34.6 | 34.6 |
| VidXP · scene | 1/1 | 74.7 | 97.4 | 97.4 |
| VidXP · action | 1/1 | 101.1 | 123.0 | 123.0 |
| Qwen3-VL-2B · direct | 1/1 | 40,007.5 | 40,040.5 | 40,040.5 |
| SmolVLM2-256M · direct | 0/1 | 65,651.0 | — | — |

### Six image-plane motion queries

Three [OpenCV sequences](https://github.com/opencv/opencv_extra/tree/8044e5099303044e14312b13557c0da98a379bee/testdata/cv/tracking) have external box annotations. Movement of the annotated center by at least 5% of the frame width in a second defines a positive cell. The 25 merged intervals are derived labels. They do not establish human judgments of deliberate actions.

| Method | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Top 1 IoU | Cited hits / results |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Event Lens · motion rule | 7/19 | 0.368 | 0.280 | 0.738 | 0.207 | 0.167 | 7/19 |
| CLIP · one frame/s | 4/27 | 0.148 | 0.160 | 0.625 | 0.100 | 0.139 | 3/27 |
| VidXP · scene | 2/22 | 0.091 | 0.080 | 0.750 | 0.060 | 0.147 | 2/22 |
| VidXP · action | 0/24 | 0.000 | 0.000 | — | 0.000 | 0.104 | — |
| Qwen3-VL-2B · direct | 1/4 | 0.250 | 0.040 | 1.000 | 0.040 | 0.244 | — |
| SmolVLM2-256M · direct | 0/0 | — | 0.000 | — | 0.000 | 0.000 | — |

| Method | Queries with results | Query p50 ms | First frame p50 ms | First frame p95 ms |
| --- | --- | --- | --- | --- |
| Event Lens · motion rule | 4/6 | 3.1 | 38.7 | 62.0 |
| CLIP · one frame/s | 6/6 | 5.0 | 54.5 | 61.5 |
| VidXP · scene | 6/6 | 64.9 | 102.1 | 120.7 |
| VidXP · action | 6/6 | 105.1 | 141.4 | 149.5 |
| Qwen3-VL-2B · direct | 4/6 | 29,929.4 | 34,253.4 | 38,642.0 |
| SmolVLM2-256M · direct | 0/6 | 65,378.7 | — | — |

### Pilot resource cost

| System and raw measurements | Setup s | Index s | Media / time | App MiB | Process tree MiB |
| --- | --- | --- | --- | --- | --- |
| [Event Lens + frame and speech controls](results/public-lens.json) | 14.0 | 22.97 | 10.76× | 540.7 | 652.6 |
| [VidXP scene](results/public-vidxp.json) | 15.1 | 50.94 | 4.85× | 1,686.3 | 2,081.5 |
| [VidXP action](results/public-vidxp-action.json) | 16.2 | 440.73 | 0.56× | 3,297.7 | 3,297.7 |
| [Qwen3-VL-2B](results/public-qwen.json) | 26.7 | — | — | 8,372.3 | 8,422.9 |
| [SmolVLM2-256M](results/public-smolvlm2.json) | 15.2 | — | — | 6,843.8 | 6,843.8 |

An initial prompt caused SmolVLM2 to repeat sample numbers. The [invalid control](results/public-prompt-control.json) remains available. The two later direct-video runs used a neutral prompt. The pilot labels were known before adding those follow-ups. The subsequent Charades experiment used the frozen neutral prompt.

## Sequence rules and indexing

Six generated sources test the same two timing limits at 0.77×, 1×, 1.17×, 1.33×, 1.81× and 2.37×. The speeds vary the physical delay, so the expected set also changes. The 12 query groups share recordings. The fixture generator supplies the labels. [Cases](results/temporal-cases.json) · [Totals](results/temporal-macos.json).

| Condition | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Supported fraction |
| --- | --- | --- | --- | --- | --- | --- |
| Indexed rule | 18/18 | 1.000 | 1.000 | 0.977 | 0.977 | 1.000 |
| Uncached rule | 18/18 | 1.000 | 1.000 | 0.977 | 0.977 | 1.000 |
| Simulated stream | 18/18 | 1.000 | 1.000 | 0.977 | 0.977 | 1.000 |
| Order removed | 18/30 | 0.600 | 1.000 | 0.977 | 0.977 | — |

The nominal boundary grid splits 14 generated pairs and 12 detected pairs. In a [second pass on the same bytes](results/transactions.json), a separate SQLite reader observed the two cues in distinct commits for **12 of 18 pairs**. Indexed retrieval, uncached analysis and replay returned identical interval endpoints. The unordered control pairs a tone with the closest eligible flash on either side. Generated evidence support requires both specific modalities, each onset within 100 ms and each observation ready by the alert decision.

On macOS arm64, 119.84 seconds of unique video took 146.20 seconds to index. The 12 warm searches together took 1.706 seconds, excluding playback. Two full uncached queries per recording took 248.98 seconds. Median warm search through first-frame decode was 1,282.3 ms. Peak sampled application RSS was 47.4 MiB. These wall times include unrelated host load.

### Native audio and video

A separate [paired control](results/av.json) uses the two acceptance trials and four further speed changes. The native model receives the soundtrack and video together. Its processor samples 32 frames, which can omit a brief flash. The signal methods see the full decoded stream. The difference between these model families cannot be attributed to indexing.

| Condition | Hits / results | Precision | Recall | Hit IoU | IoU / ref | Supported fraction |
| --- | --- | --- | --- | --- | --- | --- |
| Indexed rule | 19/19 | 1.000 | 1.000 | 0.984 | 0.984 | 1.000 |
| Uncached rule | 19/19 | 1.000 | 1.000 | 0.984 | 0.984 | 1.000 |
| Simulated stream | 19/19 | 1.000 | 1.000 | 0.984 | 0.984 | 1.000 |
| Order removed | 19/31 | 0.613 | 1.000 | 0.984 | 0.984 | — |
| Gemma 4 E2B · direct | 0/4 | 0.000 | 0.000 | — | 0.000 | — |

The four direct intervals were all 0–10 ms, before the first tone. The four new speeds are 0.87×, 1.19×, 1.77× and 2.49×. Signal scores concern known generated cues and cannot be extended to arbitrary audio or scene understanding.

The [interrupted attempt](results/av-interrupted.json) completed 8 of 12 calls in the 130-minute job. Its median query time was 928,125.1 ms. The full rerun started from scratch on another CPU runner. All eight shared input hashes agreed. Only 6 raw responses were identical despite greedy decoding. The table uses only the full run. Runner differences prevent a general latency claim.

The direct model's median query took 50,185.1 ms. First-frame p50 among nonempty responses was 50,175.1 ms. Peak process-tree RSS was 7,901.7 MiB. Each prompt starts with a fresh decode.

## Alignment at changing speeds

A [controlled edit of a public recording](../bench/PROTOCOL.md#alignment-on-a-public-recording) used three playback rates across a 60-second source. We compared the reference with a retimed control, then with a retimed copy containing a different 12-second source scene. The replacement starts at 24 seconds on the original timeline and 30 seconds on the new one. The times below are original / retimed, in seconds.

| Run | Control p50 error ms | p95 ms | Control divergence | Last shared point | First difference | Supported through |
| --- | --- | --- | --- | --- | --- | --- |
| [MacBook Air](results/alignment-macos.json) | 250 | 500 | None | 23.75 / 29.917 | 24 / 30 | 25 / 31 |
| [Linux CPU](results/alignment-linux.json) | 250 | 493.75 | None | 23.75 / 29.917 | 24 / 30 | 25 / 31 |

Both runs reopened all six cited frames. A sustained change required evidence at three distinct times on each side. The error columns use the entire unchanged path against the known time mapping. The identical edit onset in these runs is one example. It does not establish sub-frame accuracy, identity tracking or the cause of a change.

## Desktop playback

The [installer measurements](results/desktop.json) come from fresh source installations. The first click generates and indexes the 24-second signal sample. The first timer stops on the player's `canplay` event. The second starts on the second result click and stops on `seeked` in the already-open recording. Both are single observations. They exclude the one-time software and model downloads.

| Window and job | Sample to playable ms | Second match seek ms | Playback |
| --- | --- | --- | --- |
| [macOS](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186816) | 4505 | 117 | MP4 |
| [Linux](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186744) | 2546 | 15 | WebM |
| [Windows](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186037) | 2132 | 37 | MP4 |

The jobs also exercised five models, backward seeking, four linked observations, preview, a paced replay and two playable clips. Scripted file selections drove the native windows through import and export. Linux inference ran without networking and the Linux desktop ran with only loopback. macOS inference ran with outbound connections denied. The [Windows isolation run](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186037) denied outbound connections for the private Python and FFmpeg executables. It confirmed denial against a previously reachable address before checking inference. The [Mac bundle check](https://github.com/nazeeh111/Event-Lens/actions/runs/49871248336) also denied outbound connections for the second launch. These Windows and Mac restrictions cover tested processes. No OS-wide network trace was collected.

## Two-hour indexing

| Index · raw data | fps | Frames | Seconds | Rate | Coverage | Gap ms | App MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Mac · first](results/long-macos.json) | 3.99 | 28,726 | 2865.7 | 2.51× | 99.9911% | 640 | 45.0 |
| [Mac · revised](results/long-revised-macos.json) | 3.99 | 28,726 | 1262.1 | 5.71× | 99.9911% | 640 | 45.8 |
| [Linux · five models](results/long-linux.json) | 29.97 | 215,777 | 4971.5 | 1.45× | 100.0000% | 0 | 808.1 |
| [Linux · five models, repeat](results/long-repeat-linux.json) | 29.97 | 215,777 | 3956.4 | 1.82× | 100.0000% | 0 | 791.2 |
| [Linux · audio gap correction](results/long-final-linux.json) | 29.97 | 215,777 | 6265.1 | 1.15× | 99.9990% | 70 | 810.7 |

Both Mac runs decoded the same repeated 4 fps signal fixture from scratch. Each found 300 short pairs and reported the 640 ms uncovered tail. The revised run overlapped simulated capture. The results are sensitive to machine load. Mac memory excludes FFmpeg and the webview because the process-tree sampler lacked access.

The first Linux run used all five models with network access removed. It looped one public video to exercise decoding and storage, paused at 3,600.0 seconds, recreated model and project objects, and resumed without duplicate frame, speech or scene rows. The index occupied 66.2 MiB. Process-tree RSS peaked at 975.6 MiB. The workload measures duration with a repeated scene.

The [repeat](https://github.com/nazeeh111/Event-Lens/actions/runs/49855939823) after the recognition-boundary corrections paused at 3,600.0 s. It completed 241 commits and found 0 duplicate frame, speech or scene rows. It retained 1,800 recognition boundaries. The index used 66.7 MiB and sampled process-tree RSS peaked at 960.2 MiB. The frame check after resume took 76.3 ms. Host CPUs may differ.

The [corrected run](https://github.com/nazeeh111/Event-Lens/actions/runs/49874998915/job/153695117136) used the identical file. Audio ended at 7,200.000 s and the container ended at 7,200.070 s. The earlier 100 ms tolerance concealed the shortfall. The current index reports 70 ms of missing audio and withholds any result that depends on its absence. A purely visual rule can still use observable frames. The corrected run resumed at one hour, completed 241 commits, and found 0 duplicate frame, speech or scene rows. The index used 66.7 MiB. The post-resume seek took 64.3 ms and peak sampled process-tree RSS was 983.1 MiB. Runner load and CPU differences prevent a speed comparison across these three jobs.

## Sustained simulated capture

Each complete Mac run used an Apple M4 MacBook Air with 32 GiB of memory and built-in graphics. It offered one hour of 10 fps JPEG and 16 kHz PCM from a repeating 24.2-second file to the in-process capture API. CPU signal detection, 100 ms batches, a 1.5-second overflow threshold and five retained clips were used. This exercises the application without physical sensors. The benchmark is synthetic. Zero false alerts here says little about field reliability.

| Run · summary | Hits / expected | Precision | Recall | False / h | Dropped | Lost % | App MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Initial, concurrent index](results/capture-first-loaded.json) | 13/149 | 1.000 | 0.087 | 0.000 | 2,329.7 s | 64.714% | 55.1 |
| [Revised, capture alone](results/capture-revised.json) | 148/149 | 1.000 | 0.993 | 0.000 | 12.1 s | 0.336% | 54.0 |
| [Revised, concurrent index](results/capture-revised-loaded.json) | 145/149 | 1.000 | 0.973 | 0.000 | 46.6 s | 1.294% | 34.5 |
| [Revised clip writer](results/capture-encoder.json) | 149/149 | 1.000 | 1.000 | 0.000 | 0.0 s | 0.000% | 64.4 |
| [Release check](results/capture-release.json) | 149/149 | 1.000 | 1.000 | 0.000 | 0.0 s | 0.000% | 64.4 |

| Run · event records | Alert p50 ms | Alert p95 ms | Files / alerts | File p50 s | File p95 s | Lost packets | Peak backlog ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Initial, concurrent index](results/alerts/first-loaded.json) | 838 | 1391 | 13/13 | 3.00 | 4.58 | 69891 | 2464 |
| [Revised, capture alone](results/alerts/revised.json) | 161 | 527 | 148/148 | 4.01 | 7.99 | 363 | 4127 |
| [Revised, concurrent index](results/alerts/revised-loaded.json) | 118 | 919 | 145/145 | 2.25 | 67.96 | 1398 | 3910 |
| [Revised clip writer](results/alerts/encoder.json) | 108 | 112 | 149/149 | 0.21 | 0.31 | 0 | 155 |
| [Release check](results/alerts/release.json) | 106 | 147 | 149/149 | 0.71 | 1.90 | 0 | 611 |

Alert delay starts at the scheduled flash that makes the rule decidable and ends at the event callback. It includes delivery and processing time. File latency starts at the same instant and ends at the first poll that finds an MP4. It does not measure first paint. A clip can be delayed even when the alert is timely. Dropped time is the union of reported gaps. False alerts per hour use offered source time, including drops.

The first overloaded run exposed severe losses. The revised engine avoids sorting its full gap history for every packet and skips irrelevant features. Under concurrent indexing, the later run still missed four events and some MP4s took over a minute. In the first hour with the revised writer all 149 MP4 files appeared. The writer never needed to coalesce a queued prefix on that run. Differences in host load and overlapping work prevent attributing the latency change to the writer alone.

One [interrupted repeat](results/capture-interrupted.json) reached a final logged checkpoint at 55 minutes with 133 alerts and 2,790 dropped packets. It never wrote a complete event log. These counters cannot support a precision, recall or delay estimate, so the attempt is excluded from the hour-long tables.

The final Mac measurement used a [clean checkout](https://github.com/nazeeh111/Event-Lens/commit/43747b6b04b654f7b52ffa04b5e464acfbe8bfe2) of the revised engine. The one-minute system load average was 54.9 at start and 143.6 at the end. The app reported 0 evidence errors. After the hour, we decoded all 5 retained clips. Each contained a tone at 1.5 seconds and a flash at 2.5 seconds, with context on both sides. Host load was uncontrolled.

### Generated camera through the Linux window

The [first test](https://github.com/nazeeh111/Event-Lens/actions/runs/49807907454) and [release check](https://github.com/nazeeh111/Event-Lens/actions/runs/49855916755) each offer one hour on an isolated loopback-only CPU runner. A generated MediaStream drives the real camera controls, canvas, AudioWorklet, local transport and evidence writer. There is a tone at 3 s and a flash at 4 s in each 20 s cycle.

| Numeric log | Hits / trials | Precision | Recall | Hit IoU | False / h | Gap ms | Gaps | End shortfall ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [First hour](results/generated-stream.json) | 180/180 | 1.000 | 1.000 | 0.916 | 0.000 | 0 | 0 | 0 |
| [Release check](results/generated-repeat.json) | 180/180 | 1.000 | 1.000 | 0.915 | 0.000 | 0 | 0 | 100 |

| Run | Frames | Delay p50 ms | Delay p95 ms | Peak backlog ms | Decoded / retained | Write errors | Tree MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| First hour | 45,000 | 63.0 | 110.8 | 92 | 5/5 | 0 | 1,251.3 |
| Release check | 44,999 | 73.4 | 117.8 | 121 | 5/5 | 0 | 1,227.6 |

The tables use one-to-one interval matching against the scheduled signal times. Gap time comes from the engine. End shortfall compares the last received timestamp with the scheduled hour. The second input stopped at 3,599.9 seconds, 100 ms before the scheduled end. This extra time is outside the reported gap total. The diagnostic driver also uses a tolerance-based count. Delay runs from the observed flash timestamp to the engine callback. It excludes actual device latency and permission prompts. File checks cover only the five most recent retained events.

## Reproduce

Follow the [evaluation protocol](../bench/PROTOCOL.md) and the [verification notes](EVIDENCE.md). Use `python -m pytest tests/test_comparisons.py tests/test_measurements.py` to rescore without media or model downloads. All timings are observations of the recorded jobs. They are not service guarantees.
