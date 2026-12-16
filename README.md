# <img src="eventlens/ui/mark.svg" width="34" alt=""> Event Lens

Search local videos for a sequence of events, open the evidence, then use the same rule for a live alert. Formerly Video Intelligence. Free, MIT-licensed desktop preview.

**Try a tone followed by a flash.** The sample has four cases. The two-second rule should find one. Change **Within** to five seconds and it should find two. The reversed pair and spoken description should never alert.

[Install](#install) · [Replay both trials](#replay-both-trials) · [Local API](docs/API.md) · [Scope and evidence](docs/EVIDENCE.md) · [Model sources](docs/MODELS.md)

## Install

Download the [source archive](https://github.com/nazeeh111/Event-Lens/archive/refs/heads/main.zip) and extract it into a writable folder. Keep that folder in place after setup.

| Platform | First setup | Next launch |
| --- | --- | --- |
| macOS | From Terminal in the extracted folder, run `sh install.sh` | Open `Event Lens.command` or run `sh "Event Lens.command"` |
| Windows | Run `Install.cmd` from the extracted folder | Open `Event Lens.cmd` |
| Linux | From a terminal in the folder, run `sh install.sh` | Run `sh "Event Lens.command"` |

The scripts install a local Python 3.12 environment, FFmpeg, the webview and CPU models. Internet access is needed for initial setup. No account, telemetry service, GPU or Docker is required. The runtime has no update check. Model repair is an explicit action. A failed download leaves its channel unavailable. See **Project & models** before relying on a negative search. These are source installers. OS-specific validation is tracked in [the evidence notes](docs/EVIDENCE.md).

For a minimal installation, run `sh install.sh --signal` or `Install.cmd -Signal`. You can also use a Python 3.12 virtual environment and run `python -m pip install ".[desktop,models]"`, `python -m eventlens setup`, then `python -m eventlens`. On Linux install a WebKitGTK or Qt backend. If the native view cannot access a device, run `python -m eventlens serve` and open the printed local URL in your browser. Keep this URL private.

## Use the workbench

1. Choose **Try the sample** or **Add videos**. Select a source to limit the search. Importing keeps the original in place. A paused index resumes on the next import of the same bytes.
2. Type `tone then flash within 2 seconds`, `flash after tone`, `"open the door"`, `text:ready` or `object:dog`. The editor shows the steps, channels and timing. Use **Frame or clip** to supply a reference, then add positive or negative frames.
3. Select a match to play its interval. Select a citation to seek to the supporting observation. **Chapters** groups the current video's cues. **Coverage** lists gaps, missing channels and stale sources. Counts describe observed matches in the requested scope.
4. Save the rule. Choose **Use for live alerts**, select a recorded replay, camera or screen and **Preview rule**. Check the microphone setting and clip retention. Start explicitly, then stop when finished. Camera and screen availability depend on the webview, browser and OS permissions.
5. Use **Compare runs** for two complete indexes. A paired scrubber follows visual landmarks. The comparison can abstain when it lacks support. **Project & models** includes transfer, relinking and index deletion.

## Replay both trials

With Python 3.12 in a fresh environment, from the repository root:

```sh
python -m pip install .
python scripts/accept.py trial-output
```

The command creates two MP4s from pixels, tones and a synthesized sentence, indexes them, then presents decoded packets to the live engine in time order. It reopens the evidence clips and writes `trial-output/acceptance.json`. Use a new output folder each run. Add `--pace` for a wall-clock replay.

For one recording and the same [JSON rule](examples/tone-flash.json):

```sh
event-lens fixture sample.mp4
event-lens --project review index --signal sample.mp4
event-lens --project review search @examples/tone-flash.json
event-lens --project review preview @examples/tone-flash.json
event-lens --project review replay sample.mp4 @examples/tone-flash.json --evidence clips
```

Contributors can run `python -m pip install ".[test]"` and `python -m pytest -q`. Report reproducible failures through [GitHub issues](https://github.com/nazeeh111/Event-Lens/issues). Exclude private footage, paths, transcripts, model files and access tokens.
