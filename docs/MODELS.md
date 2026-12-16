# Inputs, models and storage

Setup can download CPU model files from public upstream releases. [The installer](../eventlens/models.py) checks pinned digests for the model archives and ONNX networks, uses a pinned revision for the tokenizer, and records the installed file hashes. The OCR models are supplied by the RapidOCR package. No remote inference, model hub calls or account tokens are used during analysis.

Event Lens has no analytics or update service. It sets `ORT_DISABLE_TELEMETRY=1`, `HF_HUB_DISABLE_TELEMETRY=1` and `DO_NOT_TRACK=1` before loading inference libraries. It also calls the [ONNX Runtime telemetry control](https://onnxruntime.ai/docs/api/python/api_summary.html#telemetry-events) for Python sessions. See [the runtime's privacy notes](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md#disabling-telemetry). OS diagnostics, browsers and package managers have separate settings.

| Channel | Upstream | Role |
| --- | --- | --- |
| Speech | [Whisper Tiny English via Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) | English recognition on completed four-second windows |
| Sound | [CED Tiny via Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx/releases/tag/audio-tagging-models) | Candidate environmental sound labels |
| Text | [RapidOCR](https://github.com/RapidAI/RapidOCR) | Text on sampled video frames |
| Objects | [YOLOX-S](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) | Presence scores on 80 object labels |
| Scene | [Quantized CLIP ViT-B/32](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/d15189d7028b43f1d3e65039190477f6af591c2a/onnx) | Description and visual action candidates |

The built-in signal path uses NumPy, Pillow and FFmpeg via imageio-ffmpeg. No weights are included in Git. Third-party packages and models have their own terms. The MIT license covers this project's source. [The speech decoy](../eventlens/decoy.wav) is original synthesized test audio saying “First a tone, then a bright flash.” [Rebuild its PCM](../bench/make_speech.mjs) with the referenced eSpeak NG port, then resample 22,050 Hz mono signed PCM to 16,000 Hz WAV.

Run `event-lens doctor` for local paths and channels. Defaults use the per-user application data directory. Set `EVENT_LENS_HOME` before launch to put models and the default project in another directory. The `--project` option selects a particular folder without moving weights.

A project contains a SQLite index with local file paths, recognized text, frame descriptors, timing and saved examples. A transfer includes derived data and source names, which may be sensitive. It omits absolute source paths and original media. Keep bundles private. Deleting a source index preserves originals, named rules, retained evidence and user exports. Remove saved rules and purge live evidence separately. Backups, bundles and exported files are independent copies.
