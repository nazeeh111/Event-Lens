# Build a reusable event rule

Start with the evidence you expect a person to check. A rule can have up to eight ordered steps and eight exclusions. A video file is one timeline. Results from different files can appear together, but a sequence cannot start in one file and finish in another.

| Description | What it asks for |
| --- | --- |
| `flash after tone within 2 seconds` | A narrow-band tone followed by a sudden rise to a bright frame |
| `a flash between 800 ms and two seconds after a tone` | A delay of 0.8–2 seconds, including the endpoints |
| `a flash one second after a tone` | Exactly 1,000 ms between measured onsets. Use a range to allow for sampling differences. |
| `"ready then go"` | Whole words in one or two adjacent speech windows. Quoted connectors stay literal. |
| `text:"gate open"` | Words in recognized on-screen text |
| `object:dog then moves right within 5 seconds` | A dog detection followed by rightward image motion. The motion is not assigned to that dog. |
| `tone then flash without speech:stop` | The ordered signal pair with a spoken-word veto |
| `a bus passing a shop` | Description search across the available channels, with visual suggestions when indexed |
| `action:running` | A visual action candidate from sampled frames. Review it before relying on the label. |

**Search and edit.** Type a description and press **Find**. The editor shows how it was parsed. Move a step up, remove a step or choose a channel for a new one. Edit the first-to-last time limits, pre-event and post-event evidence, or cooldown. Choose **Search videos** to apply changes. **Find** also keeps your edits until you change the description. Connectors such as `then`, `before`, `followed by` and `after` express order. Use `without` or `excluding` for vetoes. For mixed directions, edit the displayed order directly.

**Use examples.** Choose **Frame or clip** to pick an image or a video. A reference clip contributes up to four visual landmarks from its first two minutes. The app samples near the center of each part, collapses near-duplicate landmarks and adjusts similarity to separate neighboring states. **Use current frame** replaces the rule with a visual example. To keep earlier steps, add a step or exclusion and choose **Use current frame** as its channel. **Add positive** broadens a frame cue. **Exclude similar** rejects examples visually close to a counterexample. If several cues use examples, choose which one to update. Undo the last example or tune minimum similarity in the editor. Frame comparisons use a coarse color-and-layout descriptor, so viewpoint, position and lighting matter.

**Decide what counts.** A second occurrence needs fresh evidence. An exclusion vetoes the interval from the first cue through the last possible onset. A positive cooldown can suppress a closely following occurrence. A missing channel needed to disprove an exclusion leaves the result unconfirmed. Speech and sound classification use windows. A recognized phrase somewhere in the same four seconds as a flash may not establish which happened first.

**Check quoted words.** Quoted speech matches normalized whole words in one recognition window or across two adjacent windows. A gap or silent window breaks the phrase. When the last words of a window could begin a requested phrase, the app waits for the next result. This can add about four seconds, including for an exclusion. A citation spanning two windows describes the entire uncertain interval. It cannot recover a word the recognizer missed.

**Read the result.** Select a hit to play context. Follow the cue buttons, scrub the timeline, or use the arrow keys for one-second steps and Shift for ten seconds. The Ask tab retrieves matched cues and nearby recognized words, objects or sounds. Try “Why did it match?”, “When was the first match?” or “What words were on screen?” The Similar tab offers one moment per recording, up to eight seconds around a strong frame when coverage permits. **Show all peaks** switches to the original shorter clusters. Both views rank suggestions across selected recordings by the cited frame’s similarity score. Neither affects alert counts.

**Tune a description.** If a description returns no counted matches, the workbench can open its closest visual suggestion. The player labels it as a suggestion. **Match threshold** changes how much evidence a rule accepts on disk and live. A higher threshold can trade fewer false matches for more missed events. Check the observed source intervals before saving. Relative ranks remain a separate review tool.

**Go live.** Save the rule and select **Use for live alerts**. Preview the inputs and retention before pressing Start. Lowering the retention limit can delete older clips when capture begins. The preview warns about that change. A zero post-event delay still retains an observed trigger frame. An alert can appear before its file is playable. The same clip can grow as the rest of the observation arrives. An input gap resets partial matches. Check the count, backlog, gap list and pending writes before interpreting a quiet period.

**Compare runs.** Choose two complete linked videos with common visual landmarks. Use the aligned position slider to check both recordings. If sufficient evidence exists, the shared point, first supported change and confirming position are available separately. An initial mismatch, an isolated frame or an invalid timeline can leave the comparison without a supported divergence.
