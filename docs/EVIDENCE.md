# Verification and limits

Event Lens is an early desktop release. The [measurement tables](MEASUREMENTS.md) include failures, raw numeric records and collection instructions. Read [the NVIDIA workflow assessment](NVIDIA.md) for the source-level design evaluation.

## What the event rule means

A rule orders distinct onsets. The time range from the first to last step is inclusive. A threshold is a detector or similarity score. It is not calibrated as a probability. A completion consumes its contributing starts. Continuous observations of an object or state are grouped using the sampling cadence. Close separate occurrences can merge, and interrupted detections can split a long event.

Exclusions apply from the first step through the last possible onset. A coarse audio label spans a window. If that uncertainty makes the order ambiguous, the chain cannot establish a match. The stream waits for relevant channels to report through the decision boundary. `ready` records the time an observation was available. Evidence writing is asynchronous. Neither appending later video nor replaying a status update creates a second alert.

The signal detector looks for a concentrated frequency peak in trailing 50 ms audio blocks and a sudden rise in frame brightness. A sustained change in lighting can also start with a flash. A speaker saying “flash” supplies no visual evidence. The two acceptance recordings separately test a one-second pair, reverse order, speech alone and a four-second pair. The [acceptance script](../scripts/accept.py) verifies the same saved and streamed IDs, full sample coverage and the contents of every decoded evidence file.

## What has been exercised

| Area | Check and boundary |
| --- | --- |
| Install and launch | [Source installers and native windows](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337) on hosted macOS, Windows and Linux. Tests use a clean runner and an explicit click on a generated video. Scripted selections exercise video import and export in a real window. All three installers matched a phrase across the 12-second recognition boundary in saved and replayed video. The universal Mac launcher was built, opened and reopened on [Apple Silicon](https://github.com/nazeeh111/Event-Lens/actions/runs/49864589625) and [Intel](https://github.com/nazeeh111/Event-Lens/actions/runs/49871248336). The [Windows and Linux archive checks](https://github.com/nazeeh111/Event-Lens/actions/runs/49864569260) extract to a directory with spaces and replay outside the checkout. The app is not notarized. Other distributions and permission configurations can behave differently. |
| After setup | Five CPU models, a saved index, two timing limits, replay and MP4 export. Linux inference used an isolated network namespace. Its desktop had loopback only. macOS denied outbound connections to the inference process. The [Windows job](https://github.com/nazeeh111/Event-Lens/actions/runs/49875018337/job/153695186037) also blocked the project Python and FFmpeg executables with temporary per-program firewall rules, confirmed denial, then exercised the models. The [Intel Mac app](https://github.com/nazeeh111/Event-Lens/actions/runs/49871248336) reopened with outbound network access denied. These checks cover the selected processes. |
| Live | [Capture lifecycle tests](../tests/capture.test.mjs) cover cancellation around permission prompts. A [disconnected Linux window](https://github.com/nazeeh111/Event-Lens/actions/runs/49807907454) received programmatic video and audio through the actual capture code. A [second generated hour](https://github.com/nazeeh111/Event-Lens/actions/runs/49855916755) reached 3,599.9 seconds of input. The Mac [sustained runs](MEASUREMENTS.md#sustained-simulated-capture) use paced generated packets. No real webcam, microphone, display, OS prompt or power-management cycle was exercised. |
| Transfer | [All six directions](https://github.com/nazeeh111/Event-Lens/actions/runs/49874985347) among Linux, macOS and Windows passed. Each destination restored a saved rule and two unlinked indexes, renamed both recordings, relinked by content, opened the cited frames and compared saved and replayed event IDs. [Project tests](../tests/test_project.py) also replace a source and check deletion. [Upgrade tests](../tests/test_upgrade.py) interrupt a rebuild and transfer a paused index. |
| Long recording | The [two-hour Linux test](https://github.com/nazeeh111/Event-Lens/actions/runs/49874998915/job/153695117136) used a repeated public clip at 29.97 fps. A pause after an hour and a restart with new project and model objects left no duplicate speech, scene or frame rows. All five model channels produced observations. The corrected index identified the 70 ms missing soundtrack at the end. This checks a controlled restart. It does not simulate power failure. |
| Alignment | [Encoded comparisons](../tests/test_alignment_media.py) separate dwell time from content and reopen the cited frames. A slower recording kept the same states. A changed recording diverged at 3 s versus 5 s. [A retimed public scene](MEASUREMENTS.md#alignment-at-changing-speeds) first differed at 24 s versus 30 s on both Linux and macOS. The matcher requires distinct times in both runs, abstains with insufficient support, and refuses gaps affecting the comparison. |
| Retrieval | The [experiment plan](../bench/PROTOCOL.md) separates external test labels, proxy motion labels, generated trial labels and the original pilot. The initial 150-query test searches the prescribed video. A [later API run](MEASUREMENTS.md#search-across-138-recordings) uses the whole collection. The [separate action and clip tests](MEASUREMENTS.md#two-action-rules-on-held-out-video) check 128 additional videos and include searching for each example across a collection of 64. |

## Decisions near a recognition boundary

[Recovery and replay tests](../tests/test_decisions.py) use controlled transcripts to isolate the matcher from recognition accuracy. A seeded comparison exercises 32 packet timelines with ten definitions each, varying offsets, silences, missing audio, cooldowns and commit boundaries. Every run compares the ordered event IDs and checks the readiness of each cited cue. The saved decision must never lead replay by more than one video sample.

A cancelled replay cannot turn a possible spoken veto into a confirmed absence. At a natural end, recognition stops at the last actual audio sample. Discarding an unfinished recognition window during a gap also marks its undecoded prefix as unavailable to rules needing that model. A vetoed tentative occurrence cannot consume cooldown. A search reads the profile, coverage and observations in the same SQLite snapshot, even if a replacement index is installed concurrently. Newly indexed recordings store audio window boundaries, including silent windows. Older indexes without those records use the nominal four-second grid for estimated timing.

A delayed or truncated soundtrack cannot establish the absence of a sound. The index records uncovered time at both edges. The video can still support image-only rules there. Earlier local indexes can recover an unrecorded audio tail on opening when they retain the final sample time. An old transfer without that metadata may need reindexing for exact boundary checks.

## Coverage and interpretation

Coverage measures analyzed media time. A count is the number of observed matches under the current rule and enabled detectors. Missing channels, interruptions, timestamp gaps, changed bytes and unlinked sources can make it incomplete. Full decode coverage does not establish that all words, objects or actions were recognized. A missing channel needed for an exclusion prevents confirmation. A description can still match through known channels. Its coverage stays partial if one of the searchable channels or the query encoder is absent. A source's duration is recorded separately from its analyzed time. Check the coverage tab for each source.

Speech recognition is English and uses independent four-second windows. Exact search checks whole recognized tokens, ignoring case and punctuation. Search can join two consecutive recognized windows. In the [Intel Mac check](https://github.com/nazeeh111/Event-Lens/actions/runs/49820988179/job/153503006967), Whisper transcribed the isolated spoken decoy as “First at home, then a right flash.” A search for “tone” cannot recover that missed word. The acoustic and visual rule checks the signals separately. The [independent speech test](MEASUREMENTS.md#exact-speech-against-independent-transcripts) reports exact phrase retrieval across 120 recordings by 40 speakers. Sampled OCR, limited object classes and coarse visual similarity can miss short or subtle events. Actions use image-plane motion and visual candidates. They do not establish identity, intention or cause. Chapters summarize observed cues. Cited answers have a limited vocabulary and cannot answer arbitrary questions.

Alignment uses a monotone path over compact frame descriptors. It can thin long inputs to about 1,100 samples per run. The API reports both strides. Repeated scenes, cuts, camera motion and lighting changes can create ambiguous alignments. The first sustained supported difference is a review point, with no inference about its cause.

## Reproduce locally

Run in a fresh Python 3.12 environment from the project root. Use new output directories. Experiments needing public downloads are independent of normal application startup.

```sh
python -m pip install ".[test]"
python -m pytest -q
node --test tests/capture.test.mjs
python scripts/accept.py trials --pace
python -m bench.temporal timing
python -m bench.endurance two-hours --seconds 7200 --fps 4
python -m bench.capture capture-hour --seconds 3600
python -m bench.report --check
```

The original concurrent stress checks ran the capture and index commands at the same time as separate processes, with separate stores. Indexing and capture in the desktop itself are serialized. The [long-video workflow](../.github/workflows/endurance.yml) tests all models on a repeated public clip. The [stream workflow](../.github/workflows/stream.yml) can run a short or one-hour generated input through the native Linux interface. No webcam is involved.
