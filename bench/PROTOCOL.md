# Evaluation plan

The acceptance fixture and the real public videos answer different questions. Source code and resource identifiers pin the choices below. Human labels are never supplied to any model. These are engineering pilots, with no claim that the models never encountered the public media during pretraining.

## Public media

Use the video file distributed in the [official Moment-DETR example](https://github.com/jayleicn/moment_detr/tree/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/run_on_video/example) and its one [QVHighlights validation annotation](https://github.com/jayleicn/moment_detr/blob/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/data/highlight_val_release.jsonl). No training, tuning, hidden selection by score or sample-size inference. Report this as a single query. A public example may be easier than a random validation video.

A separate diagnostic uses the three [OpenCV tracking sequences with external boxes](https://github.com/opencv/opencv_extra/tree/8044e5099303044e14312b13557c0da98a379bee/testdata/cv/tracking). Each has two queries, one per horizontal direction. Use the annotated span only. In each complete one-second cell, count net movement of the tracked center by at least 5% of frame width. Merge adjacent positive cells. This is a derived label for image-plane motion. A camera pan can qualify. Do not call the derived intervals human judgments of action. The original boxes are independent of the predictions. One query group may have no positives.

Select footage by public availability of both media and annotations. Never put the source media or model files in version control. Only content hashes, numeric results, small observations and procedures are published.

## Methods

- Event Lens uses its persisted visual embeddings and the actual motion rules. For the single description, rank clusters of one-second cells. For motion, union the one-second cells containing matched directional onsets. Keep up to five intervals.
- Frame retrieval uses the first sampled CLIP image in each second. Compare transcript-only and late fusion on the video with sound. The lexical component uses normalized word overlap of each recognized window with the query. Fusion gives standardized image scores and standardized speech scores equal weight. These diagnostic baselines share the Event Lens index. Their query latency excludes index construction.
- VidXP uses its pinned scene indexing and search API on CPU at one frame per second. No other VidXP capabilities are implied. The same clustering function converts its ranked frame scores to up to five intervals. This compares retrieval systems, not a controlled same-model ablation.
- Direct native video uses a separate SmolVLM2 video processor and model with a single video and text prompt per query. No transcript, stored index, tool calls or Event Lens rule is supplied. Request up to five intervals in seconds. Malformed or empty output counts as an abstention. There is no acoustic input to this vision-language baseline. It is not a measure of all native models.

Use the strongest score per one-second cell for clustering. The cutoff is the recording mean plus half a population standard deviation. Merge adjacent cells and rank by peak. Flat scores abstain. Do not give a system the number of reference spans. Measurements of index time, query execution, first decoded frame after search, summed process RSS and coverage are independent of interval quality. Report system, sample count and any failure. Model fetching is setup, timed separately when applicable.

## Controlled temporal tests

Generate new combinations of speed, frame rate, shift and transaction boundary from the fixed list in temporal.py. Each file includes a positive, a reversed event, speech alone, and a long delay. Scale ground-truth onsets with speed. Count both widths independently within each file. This experiment uses generated labels. The speed variations of a single composition are correlated.

Apply the ordered rule to a persistent index, a new uncached decode per query and a simulated stream. The first two share detectors and logic. Their localization should agree. Measure a change in cost separately from a change in accuracy. An order-free comparator uses the nearest flash to each tone, in either direction, with exactly the same sensory detections.

## Scoring

Score each source-query group independently. A match needs temporal intersection over union of at least 0.5. Hungarian assignment first maximizes the number of one-to-one pairs, then total overlap. Duplicate predictions are false positives. Report precision, recall, mean overlap of matching pairs and total matched overlap divided by all references, counting misses as zero. A zero denominator is undefined. Report first-ranked best IoU with a missing first result counted as zero.

For generated trials, supporting evidence requires both modalities, the correct labels, timestamps within 100 ms of the generated onsets, and no evidence delivered after the decision. For public retrieval, temporal support is weaker. It requires an actual returned citation frame lying inside the matching reference. A time citation is not a human quality rating. Native outputs without an independently supplied citation do not get an invented citation. The first playable measurement ends after decoding the first referenced frame, not a GUI paint.

One-hour capture uses a wall-clock, in-process JSON transport of JPEG frames and PCM from a decoded fixture, with queue overflow counted, and measures delay from the first frame that makes the positive rule decidable. CPU execution is forced by the signal profile. This does not exercise device drivers. Interpreting a run with zero false alarms requires its duration, dropped coverage and recall.

## Additional comparisons after the first public run

The first SmolVLM2 prompt included two sample intervals. All seven generations repeated those numbers, sometimes several times. The original control remains in public-prompt-control.json and can be rerun as the control method. Its numbers should not be read as evidence of video understanding.

The follow-up compares the same SmolVLM2 model and Qwen3-VL-2B-Instruct with the same neutral prompt, with no numeric answer examples. Both consume video directly, with the processor asked to sample up to 32 frames. Return no more than five bracketed numeric pairs. Use deterministic greedy decoding, preserve duplicates as false positives and retain invalid answers as abstentions. Preserve the raw response excerpt and the processor tensor shapes. The public answers were known when adding these follow-ups. Do not pool them with new held-out queries.

Also run VidXP's action index and VideoPrism search at its default two frames per second and one clip per batch. Score its native top five intervals directly. It returns intervals spanning multiple frames, so there is no single citation frame. The action and scene indexes have different temporal resolution.

Run the public workflow manually with the desired method, or run the corresponding Python environment from [.github/workflows/public.yml](../.github/workflows/public.yml) and execute `python -m bench.score_public METHOD OUTPUT_DIR`. Jobs write the raw result plus the installed package list. `python -m bench.collect CHECK_RUN_ID OUTPUT.json` reconstructs scorecards from the public job record while retained. `python -m pytest tests/test_comparisons.py` checks the published JSON offline.

## Held-out descriptions

Before scoring the next set, freeze the existing five adapters, their prompts, the ranking cutoff and the scoring method. Use every row of the [150-query Charades-STA test subset](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33), in CSV order, over 138 unique recordings. [TALL](https://github.com/jiyanggao/TALL) describes the temporal localization task. This is the publisher's smaller selection from the test set. It is independent of the app and was not used in app development or method selection. Exposure during model pretraining is unknown.

Use milliseconds from the original annotations, including any reference overhang beyond a file's reported duration. The evaluator separates reference times before calling the same adapters used in the pilot. Keep the same limit of five predicted intervals, 0.5 minimum temporal IoU, and count malformed predictions as abstentions. Do not reselect or tune on this split. Use exact CSV row numbers to retrieve public queries for reproduction. The scorecards include interval predictions, times, citation timestamps where applicable, CPU memory samples and file IDs. Do not redistribute the footage.

Choose the charades dataset in the public workflow or add `--dataset charades` to the local evaluation command. For each job retain the output of `python -m bench.collect CHECK_RUN_ID OUTPUT.json`. Report methods and metrics separately from the initial seven-query pilot. A missing job is a failed measurement. No imputation.

The [first Event Lens pass](https://github.com/nazeeh111/Event-Lens/actions/runs/49801020709) stopped after 56 files when an audio timestamp moved backwards. A [decoder-only audit](https://github.com/nazeeh111/Event-Lens/actions/runs/49802184179) of all 138 inputs found a 12.1875 ms overlap in the fourth decoded audio buffer of URK3G. The adapter now keeps the first samples for an overlapping range and preserves real gaps. Large backwards jumps still fail. No scores or reference answers were used for this fix. Rerun the entire set with the same models, thresholds and query adapters.

## Direct joint audio and video

The visual-only models cannot evaluate a tone. For a separate paired comparison use [Gemma 4 E2B IT](https://huggingface.co/google/gemma-4-E2B-it/tree/4adf15748de9e1a0097b6274cee9c15836c41c37) on the two public synthetic trials and four new speeds in [av_direct.py](av_direct.py). These generated trials use known construction labels. Fully decode the original MP4 and supply all RGB frames and the mono soundtrack at 16 kHz to the native processor. Ask it to sample 32 frames. A flash shorter than that sampling period can disappear. No indexing, signal detectors or transcripts feed the model. The fixed prompt specifies the time limit and answer format without examples. Keep raw answers, tensor dimensions and deterministic greedy predictions. Each model call starts over, even for a second query about the same file. Run both time limits, and compare against the shared signal detector on the exact same bytes with and without persistence, the stream and the order-free control. Score one-to-one with the usual threshold. This is a comparison of complete systems. Attribute localization effects of ordering only to the shared-detector control.

Run the direct audio and video workflow or install its pinned environment and run `python -m bench.av_direct new-folder`. The application does not install this evaluation model. The [initial run with working audio](https://github.com/nazeeh111/Event-Lens/actions/runs/49809384930) hit its 130-minute limit after eight of 12 prompts. Only complete runs count. A full restart uses the same inputs, model, sampling policy and prompt with a 320-minute allowance and an incremental response log.

## Audit details

The transcript-only adapter scores one-second bins of recognized windows. An earlier job emitted those bin starts as citation times. The collector now retains them as `score_bins_ms` and removes transcript-only citation credit. One-to-one localization, ordering and timing are unchanged. For methods returning actual observation positions, the citation must be inside the assigned reference. Query rows that share source videos count as different search tasks but are statistically dependent.

Run `python -m bench.transactions commit-trace --inputs timing` on the six video files from the temporal run. A second database connection reads the committed observations after each transaction and labels each cue with the first transaction where it was visible. The [publication](../docs/results/transactions.json) includes the resulting transaction numbers, raw supporting cues and decision times. The separate `boundary_crossing` fields in the original speed run refer to the nominal time grid and generated labels. For sustained tests, report how many alerts had a first MP4 observed by the last polling cycle. File percentiles are conditional on that observation.

Use `python -m bench.desktop INSTALLER_RUN_ID desktop.json` to collect first-playable and seek times from a retained installer job. The public job log is also the fallback for truncated score annotations. A fresh `result.json` from the comparison workflow contains the same per-query structure. No source videos or downloaded weights are required to check the retained interval scores.

## Follow-up visual encoder test

The first 150-query test motivated this additional experiment. Keep those numbers fixed. The alternative is a CPU [SigLIP2 base 224 ONNX export](https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/tree/dedd1e35000301332db9d8d769b3c0f9d5af72ad). Test it against the installed CLIP model on the **same** frame selection, storage, ranking algorithm, query strings and scoring code. Each runs in its own process on one CPU runner without a network after staging. CLIP runs first. Disk cache and order can affect throughput. These are signals-plus-vision runs, without speech.

Use the full pinned Charades-STA test archive. Exclude all 138 previously used IDs. For each remaining video take the first query in the annotation file. Use the first 128 files by SHA-256 of the UTF-8 string `Event Lens v1 ` followed by its five-character video ID. The [procedure](visual_encoder.py) fixes the split before evaluating either method. The outcome may guide an optional ranking feature only if the alternative yields more one-to-one hits with no loss in precision and better mean top-one IoU. The ordinary five-channel installer and published primary benchmark stay available. A recall improvement alone cannot validate event alerts or justify changing detection thresholds.

Run the paired encoder workflow or use `python -m bench.visual_encoder prepare DIR`, then `clip DIR` and `siglip2 DIR` under the same module. Preparation downloads the full public archive. It uses only the selected MP4s and publishes no source media.

## Held-out event rules and example clips

This additional test measures the actual event matcher. The first 150 queries measured ranked visual suggestions. Keep both results. Use 64 further recordings from the [pinned Charades-STA archive](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33). Exclude the 138 original files and 128 in the paired encoder evaluation. For each remaining file take the first pair by annotation row IDs with two distinct normalized descriptions, disjoint action intervals and 2–20 seconds between their onsets. Order eligible files by SHA-256 of the UTF-8 string `Event Lens sequence v1 ` plus the file ID and start at offset zero. The action intervals come from independent annotators. Pair selection and the target from the first onset to the second are derived here. Repeated actions outside the reference may lack annotations.

Build one ordered definition per file using the two descriptions in action channels, the standard 0.24 threshold and a 20-second limit. Give the model neither reference times nor example frames. Search the labeled video with the persisted rule, then run the same compiled rule through an uncached unpaced replay. Include all predicted intervals. Score temporal overlap between the two onsets. To count as supported, a hit must also place **each** of its two actual cited times inside the corresponding labeled action. Compare ordered event IDs per video, including cases with no hits. This tests the change between storage and replay. It cannot establish that a human observer agrees with a proposed match.

Independently of those labels, export four seconds beginning 30% into each file and use that new MP4 as a query across all 64 indexed videos. The target is the identity of the source, including when an unrelated file may look similar. Count a returned file only once per query. Also check for at least one target match with every landmark in the unpadded source excerpt. Single-frame matches can identify the source, so these are file precision and recall, separate from action interval scores. Each query includes its own recording in the collection.

Run the [event workflow](../.github/workflows/rules.yml) or use `python -m bench.rule_eval prepare DIR` followed by `python -m bench.rule_eval run DIR` without network access. Preparation needs the full archive and CPU scene model. Only numerical results and public source identifiers leave the evaluation directory.

### Paired clip follow-up

The first [64-file trial](https://github.com/nazeeh111/Event-Lens/actions/runs/49824975086) identified 48 correct source files. Only two queries placed a complete set of cues inside the excerpt. The next experiment uses positions 64–127 in the same fixed ordering, with no overlap. Index once and export each excerpt once. Run both builders on exactly those bytes with the same matcher, first the original, then the candidate. The original used the beginning of each part, collapsed adjacent similarities of 0.93 or higher, and used a fixed 0.89 matching threshold. The candidate centers the landmarks, collapses only at 0.975, and requires closer matches for visually similar neighboring states. Both queries are available as ordinary, editable frame rules.

The primary criterion is more queries localized inside the excerpt. Check the file-level precision and recall separately, including cases where a method returned the right recording at an unrelated time. The proposed change must keep at least 90% file precision and find at least half the source recordings. Empty results receive no localization credit. Do not attribute any change here to faster indexing. The second set also repeats the two-action check with the previous settings. Keep the results for each set separate.


## Returned duration and first-result control

We noticed that VidXP action returned nearly all short recordings. This follow-up is post hoc. Leave every original score unchanged. For each method and query take the union of all its returned intervals, clipped to the media timeline. Average percentages across all 150 queries, including empty output. Score the first interval by itself at 0.50 IoU. Also report the expected number of hits if one returned interval per query were drawn uniformly at random. As a model-free comparison, return consecutive eight-second blocks from time zero until the recording ends or five blocks have been returned. The first block is always first. This tests how much of a hit count can follow just from returning long proposals on short videos.

## First-result localization at a bounded review duration

The main evaluation motivated a separate comparison of visual suggestions. Keep the original scores. Use the [same pinned archive](https://huggingface.co/datasets/jwnt4/charades-sta-test/tree/64f4545c5c6d15e0983ca50d7af0ec3282b79e33) and exclude all 394 previous recordings. Take the first annotation per remaining file and select 192 by ascending SHA-256 of the UTF-8 string `Event Lens review v1 ` followed by its ID. Pretraining exposure remains unknown.

Build a single CPU CLIP index. Reuse each query's exact timestamped scores. Compare only the first interval of each method. Keep the first original cluster as a baseline. For the other three methods, use at most the total time of the original list rounded down to whole seconds, capped at eight seconds. Shorter fragments retain their available time. Require consecutive scored one-second cells for each visual window. One candidate maximizes mean similarity. Another centers the strongest frame when possible. Break ties as in [the implementation](../eventlens/ranking.py). A duration-matched control always starts at zero. The earliest control inherits the chosen duration but sees no frame locations.

Offer a candidate for review only if it beats both the original first result and the earliest control in one-to-one hits and mean first-result IoU, without reducing the original count of hits with a citation in the labeled interval. If both qualify, prefer the higher mean IoU. It remains a suggestion, separate from counted or live events. Measure the time covered by each method and disclose any trade-off in the number of clips or total seconds shown. This test cannot establish performance for ranking across different source files.

Run the [review workflow](../.github/workflows/review.yml) or `python -m bench.review_windows prepare DIR`, then `python -m bench.review_windows run DIR`. Keep per-sample numerical similarities so that any reader can recompute intervals and scores without downloading media or models.

### Independent confirmation

Only the peak-centered option met the criteria on the [first 192](https://github.com/nazeeh111/Event-Lens/actions/runs/49841003397). It localized 60 queries, versus 21 for the leading cluster and 56 for the duration-matched start. Freeze that option and compare it unchanged on the next 192 recordings in the precomputed order. Keep the same metrics and gates. Choose it as the first desktop suggestion only if it again beats both controls in hits and mean IoU without losing supported hits relative to the first cluster. Otherwise retain the existing default and offer it only as an explicit way to play context. Do not select a different method from the confirmation results. Use the confirmation input in the workflow or add `--confirm` at preparation time.

## Search across a collection

After choosing the peak-centered interval and confirming it on the second 192 recordings, rerun the 150 original description queries as explicit scene cues. This is an exploratory follow-up on previously scored inputs. Preserve the initial comparison. Use a fresh signal-plus-scene index and the same CPU CLIP encoder as before. Call the application's default candidates operation without a source filter. For each query return up to one moment per recording, sorted by the strongest cited frame's cosine score. Measure latency across the entire collection, including text encoding. The first-frame timer decodes the leading suggestion's start as a JPEG.

Store the ordering as zero-based indexes into the sorted file list. Report the number of queries for which the annotated source was in the first 1, 5 and 10 files. These are known-source lookups. Another recording might contain the requested event and have no label for this query. No other file is scored as an irrelevant result. Independently rescore the returned interval for the prescribed target recording using the original reference and one-to-one threshold, counting missing returns as misses. Do not describe that score as precision over the collection.

Use the [workflow](../.github/workflows/collection.yml) or run `python -m bench.collection prepare DIR`, then `python -m bench.collection run DIR`. The comparison needs the original numeric references under docs/results. No camera, microphone or user recording is used.

## Alignment on a public recording

Use the [public Moment-DETR example](https://github.com/jayleicn/moment_detr/tree/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/run_on_video/example) from the original pilot. Re-encode the first 60 seconds at 12 fps. Make a second version with the first 18 seconds stretched to 27 seconds, the next 18 compressed to 9, and the final 24 stretched to 30. Make a third version with one substitution. Replace the source portion at 24–36 seconds with the same length from 90–102 seconds before applying the second version's time mapping. These are generated edit times, separate from the human description labels.

Use the regular comparison command on the two pairs. Before scoring, fix a tolerance of one second on **both** timelines for the edit at 24 and 30 seconds. Check for a false divergence on the unchanged speed control. Report absolute deviation from the known mapping across that control's entire path, then inspect the first supported change and reopen all cited images. A visually similar replacement can delay or prevent detection. Run the [alignment workflow](../.github/workflows/alignment.yml) or `python -m bench.run_alignment new-folder`. Supply `--input clip.mp4` to use a local copy with the same SHA-256 instead of downloading it.

## Exact phrases from independent speech

The synthetic trial revealed recognition errors. Use [LibriSpeech test-clean](https://www.openslr.org/12/) by Panayotov, Chen, Povey and Khudanpur, distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [archive SHA-256](https://github.com/pytorch/audio/blob/main/src/torchaudio/datasets/librispeech.py) pins the input. For each of 40 speakers take three recordings by ascending SHA-256 of the string `Event Lens speech v1 ` followed by the recording ID. Mux the original FLAC bytes with a solid video track. This is read English speech on generated video, separate from naturally occurring audiovisual sequences. Prior model exposure is unknown.

Index all 120 files using the default speech recognizer. For each external transcript choose the middle three normalized tokens, starting at the floor of half the excess length. Use all tokens for shorter references. Issue one exact query over all recordings. Any file with this contiguous phrase in its independent transcript is a valid source. Count each query/file pair once. Compare a match confined to a single four-second recognition window to normal search, which can also join adjacent windows. Use the identical transcript index. For each originating file compare ordered saved IDs with unpaced replay. Report total token edit distance divided by reference tokens using the application's case and punctuation normalization.

The transcripts provide no reference word times. Score precision and recall at file level. Interval overlap would require independent word times. Raw audio, reference text and recognized text are excluded. Reproduce with the [speech workflow](../.github/workflows/spoken.yml) or install its dependencies, run `python -m bench.spoken prepare DIR`, then disconnect and run `python -m bench.spoken run DIR`.
