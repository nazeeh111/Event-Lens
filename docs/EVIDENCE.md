# What has been checked

This is an early desktop release. No evidence in this repository establishes general event-detection accuracy, a speed advantage over other software or suitability for safety-critical monitoring.

## The contract

A rule orders distinct cue onsets. The first and last must be within the inclusive time limits. Exclusions veto chains from the first through the final onset. A completion consumes its contributing onsets. The same matcher is used for saved and streamed evidence. `ready` records when each observation is available. A delayed channel holds the stream until its window is complete. Clips are written after the decision. Appending evidence does not send another notification.

The fast detector tests spectral concentration in trailing 50 ms audio blocks and an abrupt rise to a bright frame. A flash is a brightness onset. A sustained switch to bright lighting can also qualify. Speech is an independent channel. Typed signal rules do not use words as sensory evidence.

Coverage measures decoded time, with observed timestamp gaps, unavailable channels, paused jobs and missing files reported separately. Sampling at a finite rate and recognition mistakes can miss short events even at full decode coverage. Scene and text observations are sampled, transcript timing is coarse, and action retrieval combines motion cues and visual candidates. Automatic chapter titles quote detected cues. Answers give counts and evidence links. They do not infer why something happened.

## Reproduce

- [Acceptance script](../scripts/accept.py) and [tests](../tests/test_live.py) cover two generated recordings, four cases per recording, two timing limits and exported evidence. Both saved and simulated-live paths passed on an Apple Silicon Mac using the built-in CPU profile. Generated labels test behavior rather than generalization.
- [Transfer test](../tests/test_project.py) exercises interruption, checkpoint continuation, renamed files, stale file rejection and deletion. [The CI workflow](../.github/workflows/checks.yml) sends the same synthetic bytes from Linux to two other operating systems. Check the individual run before claiming OS support.
- [Alignment checks](../tests/test_service.py) compare different dwell times and an altered visual state. Repeated imagery, camera motion, edits and missing landmarks can make fine timing ambiguous. The path uses up to about 1,100 sampled positions per run and reports its stride.
- `python -m bench.endurance new-output` with test dependencies encodes and indexes a two-hour repeated synthetic file at four frames per second. A reused index is marked.

Hardware capture, disconnected full-model operation, clean installs, independently annotated evaluation, VidXP and native-video comparisons require separate evidence. Check published measurements before treating these as verified.

## NVIDIA workflow assessment

The [NVIDIA VSS blueprint at a pinned revision](https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization/tree/a2d7067ac8314eadb417348e456d6c7d757c8335) includes an [alert service](https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization/tree/a2d7067ac8314eadb417348e456d6c7d757c8335/services/alert) and [summarization workflow](https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization/tree/a2d7067ac8314eadb417348e456d6c7d757c8335/services/video-summarization). Its division between timestamped retrieval, candidate incidents, verification and reports is useful. A verifier that receives later frames must be a later annotation when measuring first alert time. Event Lens commits the match from the available prefix and appends context to that record.

The documented deployment targets NVIDIA accelerators, container orchestration and model services with additional prerequisites. Event Lens uses SQLite, local FFmpeg, CPU features and optional local models. VSS was evaluated from architecture and source, with no runtime or throughput comparison.
