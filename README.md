# <img src="eventlens/ui/mark.svg" width="34" alt=""> Event Lens

Find a sequence across local videos. Open the exact interval, inspect the evidence, then reuse the same editable rule for live alerts.

**Desktop preview · MIT · macOS, Windows and Linux**

Setup downloads the software and CPU models once. After that, videos, indexes, searches and alerts stay on the computer. No account, Docker, discrete GPU or analytics service is required. Formerly Video Intelligence.

[Downloads](https://github.com/nazeeh111/Event-Lens/releases) · [Install](#install) · [Rule guide](docs/RULES.md) · [Local API](docs/API.md) · [Measured results](docs/MEASUREMENTS.md) · [Verification limits](docs/EVIDENCE.md)

![The Event Lens desktop shows a tone at 1.55 seconds, a flash one second later and an editable two-step rule.](docs/images/workbench.png)

## Install

Get the matching archive from [Releases](https://github.com/nazeeh111/Event-Lens/releases). Extract it before opening. Setup needs an internet connection and a writable location. Keep the extracted Windows or Linux folder in place.

| Platform | First use | Later |
| --- | --- | --- |
| [macOS 13 or later](https://github.com/nazeeh111/Event-Lens/releases/download/v0.1.0/Event-Lens-macOS.zip) | Extract `Event-Lens-macOS.zip` and open **Event Lens.app**. Wait for first-run setup. | Open the app. The universal launcher is signed ad hoc and has no Apple notarization. If macOS blocks it, use the source installation below. |
| [Windows](https://github.com/nazeeh111/Event-Lens/releases/download/v0.1.0/Event-Lens-Windows.zip) | Extract `Event-Lens-Windows.zip` and run **Install.cmd**. | Open **Event Lens.cmd**. |
| [Linux](https://github.com/nazeeh111/Event-Lens/releases/download/v0.1.0/Event-Lens-Linux.tar.gz) | Extract `Event-Lens-Linux.tar.gz`. In its folder run `sh install.sh`. | Run `sh "Event Lens.command"`. |

**From source** — [download the source](https://github.com/nazeeh111/Event-Lens/archive/refs/heads/main.zip) or clone this repository. On macOS or Linux run `sh install.sh`, then `sh "Event Lens.command"`. On Windows run `Install.cmd`, then `Event Lens.cmd`. For signal, motion, color and frame matching without model downloads, use `sh install.sh --signal` or `Install.cmd -Signal`.

The installers use a local Python 3.12 environment with FFmpeg, the desktop view and [five recognition channels](docs/MODELS.md). A failed model download leaves that channel unavailable. Check **Project & models** before trusting a negative result. [Troubleshooting](docs/SETUP.md) covers manual setup, webview support, models, storage and removal.

## Try a rule in a minute

1. Choose **Try the sample**. The rule `tone then flash within 2 seconds` finds one event. The timeline marks the sound and the light separately.
2. Change **Within** to **5** and click **Search videos**. A four-second pair joins the results. The reversed pair and the spoken description stay out.
3. Choose a match and **Replay**. Click either citation to seek, or choose **Export clip**. **Ask** explains the match using observations with times.
4. Save the rule. Choose **Use for live alerts**, then **Preview rule**. Starting a recorded replay uses no camera or microphone. You can also select a camera or screen and explicitly start after reviewing audio and retention.
5. Inspect the alert, backlog and any gaps. The initial clip includes available pre-event evidence. Later context extends the same record.

![Two observed matches after widening the rule, with video playback, the event timeline and two clickable citations.](docs/images/matches.png)

## Use your own recordings

- **Find events** searches all linked videos or a chosen source. Enter a description, `"open the door"` for recognized speech, `text:ready` for on-screen words, or `object:dog`. Try a frame or clip as a visual example. Adjust timing, order, negative examples and exclusions in the [rule editor](docs/RULES.md).
- **Coverage** shows analyzed time, gaps and missing channels. **Similar** ranks one suggested moment per video by the closest frame. Choose **Show all peaks** to see more. Neither view changes counted matches. **Chapters** groups observed cues. Review recognition results against the video.
- **Compare runs** [aligns visual sequences](docs/MEASUREMENTS.md#alignment-at-changing-speeds) at different speeds. Scrub both recordings together and inspect the shared point, first supported change and confirming interval. The comparison can abstain.
- **Project & models** resumes indexing, adds channels without discarding a working index, checks file identity, exports a path-free project and relinks identical copies. Removing an index keeps the original. Delete retained alert clips and saved rules separately.
- **Use in a browser** moves the current rule to a local browser when a webview lacks device support. The private link grants project access. A fresh preview and Start are required.

## What the tests show

The [full measurements](docs/MEASUREMENTS.md) separate generated signals, real retrieval, indexing cost and time to playback.

- **Tone and flash.** Indexed search, uncached analysis and simulated live replay found the same 18 labeled pairs across six speeds. Twelve crossed actual transaction boundaries. Ignoring order introduced 12 false positives.
- **Exact speech.** On [120 independently transcribed English recordings](docs/MEASUREMENTS.md#exact-speech-against-independent-transcripts), quoted phrases found 88 of the 120 target files. Every returned file contained the reference phrase. Adjacent recognition windows accounted for seven additional matches.
- **General descriptions.** On [150 queries across 138 videos](docs/MEASUREMENTS.md#search-across-138-recordings), the labeled recording appeared in the first ten for 45 queries. Within the labeled video, the current first suggestion matched 40 intervals at temporal IoU ≥ 0.50. The original method placed 21 correct intervals first. The frame control placed 21, direct Qwen 45, VidXP scene 45 and VidXP action 63. The current method was a follow-up on the same footage. [Time shown affects these scores](docs/MEASUREMENTS.md#how-much-footage-did-each-system-return).
- **Localization.** On [192 independent confirmation videos](docs/MEASUREMENTS.md#the-first-suggested-moment), centered suggestions localized 62 first results. The original first result matched 22. An equally long interval at the start matched 56. In [example clip search](docs/MEASUREMENTS.md#example-clips-across-the-collection), centering visual landmarks improved localization from 2 to 20 of 64 excerpts on one unchanged index. Review real action matches against their citations.
- **Sustained use.** In separate one-hour simulations, the CPU engine on a MacBook Air caught all 149 scheduled events and the Linux desktop caught all 180. Neither run reported a false alert or lost coverage. The [latest laptop run](docs/results/capture-release.json) had a median alert delay of 106 ms and a 95th percentile of 147 ms. An additional Linux run ended 100 ms short, and some Mac runs missed events under load. Physical devices remain unverified.

[Evaluation protocol](bench/PROTOCOL.md) · [CPU load and alert delay](docs/MEASUREMENTS.md#sustained-simulated-capture) · [NVIDIA workflow assessment](docs/NVIDIA.md) · [Model and data handling](docs/MODELS.md)

## Reproduce both trials

From a fresh checkout with Python 3.12 and a new virtual environment, run the following commands.

```sh
python -m pip install ".[test]"
python scripts/accept.py trial-output --pace
python -m pytest -q
node --test tests/capture.test.mjs
```

The [acceptance script](scripts/accept.py) generates two distinct videos, indexes them, delivers decoded packets in time order and checks the [same JSON rule](examples/tone-flash.json) at both limits. It checks event IDs, timestamps, pre-event and later context, notifications and the contents of all six MP4s. See `trial-output/acceptance.json`. Omit `--pace` for a faster replay.

To replay the exact [published trials](https://github.com/nazeeh111/Event-Lens/releases/download/v0.1.0/Event-Lens-trials.zip), extract the ZIP to a folder named `examples-video` and run `python scripts/accept.py downloaded-output --fixtures examples-video --pace`.

The CLI can run the steps individually.

```sh
event-lens fixture sample.mp4
event-lens --project review index --signal sample.mp4
event-lens --project review search @examples/tone-flash.json
event-lens --project review preview @examples/tone-flash.json
event-lens --project review replay sample.mp4 @examples/tone-flash.json --evidence clips
```

To report a problem, open a [GitHub issue](https://github.com/nazeeh111/Event-Lens/issues) with the operating system, version, rule and smallest safe reproduction. Keep private footage, transcripts, projects, file paths, tokens and model downloads out of issues and commits.
