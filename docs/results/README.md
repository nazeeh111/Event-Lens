# Where the measurements came from

Start with the [results](../MEASUREMENTS.md) and the [evaluation protocol](../../bench/PROTOCOL.md). Each row below links the numerical output to the hosted job that produced it. A link can lead to a successful individual job inside an earlier workflow where a different adapter failed. GitHub logs and temporary artifacts expire. The numerical records here are sufficient to rebuild the tables without downloading weights or videos.

## Public retrieval, generated audio and video, and endurance

| Experiment | Retained record | Run and job |
| --- | --- | --- |
| Visual, frame and speech pilot | [public-lens.json](public-lens.json) | [153364939050](https://github.com/nazeeh111/Event-Lens/actions/runs/49781293702/job/153364939050) |
| VidXP scene pilot | [public-vidxp.json](public-vidxp.json) | [153364939416](https://github.com/nazeeh111/Event-Lens/actions/runs/49781293702/job/153364939416) |
| VidXP action pilot | [public-vidxp-action.json](public-vidxp-action.json) | [153380653023](https://github.com/nazeeh111/Event-Lens/actions/runs/49785872061/job/153380653023) |
| SmolVLM2 prompt control | [public-prompt-control.json](public-prompt-control.json) | [153370202990](https://github.com/nazeeh111/Event-Lens/actions/runs/49782822732/job/153370202990) |
| SmolVLM2 neutral pilot | [public-smolvlm2.json](public-smolvlm2.json) | [153380653590](https://github.com/nazeeh111/Event-Lens/actions/runs/49785872061/job/153380653590) |
| Qwen neutral pilot | [public-qwen.json](public-qwen.json) | [153386935973](https://github.com/nazeeh111/Event-Lens/actions/runs/49787694521/job/153386935973) |
| 150 queries with Event Lens and controls | [charades-lens.json](charades-lens.json) | [153439209020](https://github.com/nazeeh111/Event-Lens/actions/runs/49802843611/job/153439209020) |
| 150 queries with VidXP scene | [charades-vidxp.json](charades-vidxp.json) | [153435389184](https://github.com/nazeeh111/Event-Lens/actions/runs/49801737766/job/153435389184) |
| 150 queries with VidXP action | [charades-vidxp-action.json](charades-vidxp-action.json) | [153435389054](https://github.com/nazeeh111/Event-Lens/actions/runs/49801737766/job/153435389054) |
| 150 queries with Qwen | [charades-qwen.json](charades-qwen.json) | [153435388582](https://github.com/nazeeh111/Event-Lens/actions/runs/49801737766/job/153435388582) |
| 150 queries with SmolVLM2 | [charades-smolvlm2.json](charades-smolvlm2.json) | [153435389134](https://github.com/nazeeh111/Event-Lens/actions/runs/49801737766/job/153435389134) |
| Encoder comparison, installed CLIP | [paired-clip.json](paired-clip.json) | [153484954424](https://github.com/nazeeh111/Event-Lens/actions/runs/49815887397/job/153484954424) |
| Encoder comparison, alternative SigLIP2 | [paired-siglip2.json](paired-siglip2.json) | [153484954424](https://github.com/nazeeh111/Event-Lens/actions/runs/49815887397/job/153484954424) |
| Joint audio and video | [av.json](av.json) | [153564452386](https://github.com/nazeeh111/Event-Lens/actions/runs/49838242440/job/153564452386) |
| Two-hour loop with CPU models | [long-linux.json](long-linux.json) | [153446335533](https://github.com/nazeeh111/Event-Lens/actions/runs/49804902335/job/153446335533) |
| Two-hour repeat after window timing changes | [long-repeat-linux.json](long-repeat-linux.json) | [153627548201](https://github.com/nazeeh111/Event-Lens/actions/runs/49855939823/job/153627548201) |
| Two-hour repeat with exact audio gaps | [long-final-linux.json](long-final-linux.json) | [153695117136](https://github.com/nazeeh111/Event-Lens/actions/runs/49874998915/job/153695117136) |
| One-hour generated camera and audio | [generated-stream.json](generated-stream.json) | [153456894470](https://github.com/nazeeh111/Event-Lens/actions/runs/49807907454/job/153456894470) |
| Action pairs and clip queries, set A | [events.json](events.json) | [153517358000](https://github.com/nazeeh111/Event-Lens/actions/runs/49824975086/job/153517358000) |
| Action pairs and clip queries, set B | [events-paired.json](events-paired.json) | [153539467404](https://github.com/nazeeh111/Event-Lens/actions/runs/49831228214/job/153539467404) |
| First-result comparison on 192 files | [review.json](review.json) | [153574334208](https://github.com/nazeeh111/Event-Lens/actions/runs/49841003397/job/153574334208) |
| Confirmation on the next 192 files | [review-confirmation.json](review-confirmation.json) | [153587477833](https://github.com/nazeeh111/Event-Lens/actions/runs/49844724684/job/153587477833) |
| Whole collection, original 150 queries | [collection.json](collection.json) | [153621908139](https://github.com/nazeeh111/Event-Lens/actions/runs/49854341092/job/153621908139) |
| Repeat generated camera and audio | [generated-repeat.json](generated-repeat.json) | [153627468926](https://github.com/nazeeh111/Event-Lens/actions/runs/49855916755/job/153627468926) |
| Retimed public clip and scene replacement | [alignment-linux.json](alignment-linux.json) | [153639808153](https://github.com/nazeeh111/Event-Lens/actions/runs/49859398909/job/153639808153) |
| Exact phrase retrieval with 40 speakers | [speech.json](speech.json) | [154010294795](https://github.com/nazeeh111/Event-Lens/actions/runs/49965346939/job/154010294795) |
| Interrupted joint A/V attempt | [av-interrupted.json](av-interrupted.json) | [153462061485](https://github.com/nazeeh111/Event-Lens/actions/runs/49809384930/job/153462061485) |

The records contain predictions, public file or query identifiers, numeric reference times, timing and resource observations. Text prompts for the public description tests come from the pinned annotation rows. The original videos and model files are absent. The columns beginning with *first* distinguish access to a decoded frame, playback in an installed window and the appearance of a newly written evidence file. They measure different events.

For the two-action and review comparisons, use the selection and validation functions in [rule_eval.py](../../bench/rule_eval.py) and [review_windows.py](../../bench/review_windows.py). The latter stores every frame time and similarity score used to choose an interval. The incomplete A/V run is retained as a timing and output diagnostic. It contributes no queries to the complete score.

## Desktop and local CPU runs

[desktop.json](desktop.json) contains the three installation job IDs, source revision, enabled channels, package versions and playback timings. [generated-stream.json](generated-stream.json) contains the hour delivered through the Linux camera and audio interfaces by generated tracks. No devices were opened.

- The [Mac alignment record](alignment-macos.json) comes from the same pinned public example used on Linux. It includes the monotone paths, model-independent time mapping errors and reopened citation positions.
- The [six speed fixtures](temporal-cases.json), [aggregate score](temporal-macos.json) and [second-connection checks](transactions.json) are local measurements on macOS. The latter record when the cues became visible after actual SQLite commits.
- [The first two-hour index](long-macos.json) and [a subsequent run](long-revised-macos.json) used repeated, generated video. They are separate from the public loop with five CPU models.
- The MacBook Air capture summaries and their corresponding [per-event files](alerts) are linked in the [sustained capture table](../MEASUREMENTS.md#sustained-simulated-capture). The first hour with the [revised clip writer](https://github.com/nazeeh111/Event-Lens/commit/0244e5f530b8cf385857da5778364b52410cc03f) completed with 149 matches. The [release measurement](capture-release.json) includes initial and final load averages, the exact revision and decoded cue times for each retained file. An [interrupted repeat](capture-interrupted.json) has only checkpoint counters. It is separate from the completed sessions.

From the repository root, install the test dependencies and use `python -m bench.report --check`. The report validates the retained evidence before comparing the generated Markdown. The [tests](../../tests/test_measurements.py) check the report against the published source files.
