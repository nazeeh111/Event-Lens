# Local control

Run `event-lens --project review serve` in a terminal. The first JSON object contains a loopback base URL, per-launch bearer token and desktop link with a fragment. Treat the link and token as local credentials. A client holding the token can read indexed videos, use local paths and modify this project. Never publish them. The token expires when this process ends.

In the desktop app, **Project & models → Show private link** gives you the same connection details. In the macOS app this action opens the loopback listener for the current session. **Live alerts → Use in a browser** carries your unsaved rule, source mode, audio choice and retention limit to a local browser. Only that one-use rule transfer expires in two minutes. The link still contains the project token until the app closes. Always preview again in the receiving window. Device access requires a separate start.

Send JSON objects via POST to `/api/<operation>` with `Authorization: Bearer <token>` and `Content-Type: application/json`. Times are integer milliseconds.

```python
import json
from urllib.request import Request, urlopen

session = json.loads(input("Paste the private launch JSON here > "))
def call(operation, **fields):
    req = Request(session["base"] + "/api/" + operation, json.dumps(fields).encode(),
                  {"Authorization": "Bearer " + session["token"], "Content-Type": "application/json"})
    with urlopen(req) as response:
        return json.load(response)

rule = call("parse", description="flash after tone within 2 seconds")
print(call("search", rule=rule))
```

| Operation | Fields and effect |
| --- | --- |
| `status`, `verify` | Current job, coverage and rules, or full content verification |
| `index`, `upgrade`, `resume`, `stop` | Local `paths` array and optional `models` list, add installed channels to a `source`, resume a paused `source`, or stop the operation |
| `parse`, `rules`, `forget` | Expand `description`, save `rule` by name, or remove a saved `name` |
| `search`, `chapters` | `rule`, optional `source` and `limit` for search. Provide `source` for chapters |
| `example` | Give `source`, `start`, optional `end`, a local video `path`, or base64 `image` |
| `compare` | Two source IDs in `left` and `right` |
| `export` | `source`, `start`, `end` and a new MP4 `path` |
| `transfer`, `restore` | New or existing local `path` for the index bundle. Restore into an empty project to avoid name collisions |
| `relink`, `delete` | `source` plus a replacement `path` of identical content, or remove just the source index |
| `preview` | `rule`, `mode` of replay, screen or camera, `audio`, `retain`, and `source` for replay |
| `start` | One-use `preview` ID and `confirmed` true. A camera or screen client must supply packets. The server never opens a device |
| `push` | `source` session ID, elapsed `sent` and array of `packets` in delivery order. Each has `kind`, `start` and base64 `data`. Video is 320 × 180 JPEG. Audio is 800 mono signed 16-bit little-endian samples at 16 kHz |
| `recordings`, `purge` | List the retained evidence or delete all alert clips and records |

With a bearer token, request `GET /media/<source-id>/0` for byte-range playback. The UI requests resource-specific URLs via `ticket`. Close the process to invalidate them. Server logs omit requests.

Changing a video's model profile builds a replacement in the same project. Status reports a `rebuild` checkpoint until the replacement is ready. The old index stays searchable through interruptions. The final transaction installs the new channel data together. A transfer carries the active index and its settled search boundary, including for a paused first pass. Unfinished replacement work stays on the original computer. Deleting the index clears both copies. Browser exports without an explicit output path use temporary files until the server shuts down. Files saved to a chosen path stay in place.

The clip limit applies to the entire project's alert history. Check `existing` and `removed_on_start` in the preview before confirming. Starting with a lower limit deletes excess evidence, oldest first. New alerts evict old records as they arrive. The `live` report contains the latest 128 in-memory notices, each with a session-local `sequence` and onset `start`. Display each sequence once per source session. A change from appending to complete on the same event ID is an evidence update. Compare the sequence against the cumulative `alerts` count to detect gaps between polls.

## Answers and visual review

`ask` accepts a `rule`, a `question`, an optional `source` and optional `padding` from 0 to 30,000 ms. It reports observed counts and extracts matched cues or nearby speech, on-screen text, objects, sounds or actions. It links evidence to the recording and interval. A first or last match is selected per recording. There is no cross-camera wall clock. Try `event-lens --project review ask @examples/tone-flash.json "Why did it match?"`.

`candidates` accepts one scene or description step and an optional source. The default `mode` of `moment` returns one review interval per source at most. Choose `peaks` for up to five local clusters per source. Both are sorted across videos by the cosine `score` of the cited frame. Each item has a global `rank` and `source_rank`. Use the same mode names with the CLI’s `--mode` option. Suggestions never become counted events or live alerts without a matching rule. Example use is `event-lens --project review candidates "a yellow bus"`. This requires an index built with the scene channel.

If a webview lacks the original codec, `alternate` accepts `kind` of media or clip, its `key`, a starting time and optional `format` of webm or mp4. The player converts at most 45 seconds at a time to a local VP8/Opus WebM or H.264/AAC MP4 preview. The macOS pipe uses these bounded previews for files over 12 MiB. Original-time citations and MP4 exports still use the source.
