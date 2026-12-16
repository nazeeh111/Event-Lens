// Rebuild the original synthetic decoy. No third-party synthesizer is bundled.
// Use echogarden-project/espeak-ng-emscripten at 7ab07eba2d966ce45040c88d9be953e1d68640e7.
import fs from 'node:fs'
import {pathToFileURL} from 'node:url'
const {default: create} = await import(pathToFileURL(process.argv[2]))
const runtime = await create()
const speaker = new runtime.eSpeakNGWorker()
const chunks = []
speaker.synthesize("First a tone, then a bright flash.", data => {
  chunks.push(Buffer.from(data.buffer, data.byteOffset, data.byteLength))
  return false
})
if (speaker.get_samplerate() !== 22050) throw new Error('Unexpected sampling rate')
fs.writeFileSync(process.argv[3], Buffer.concat(chunks))
