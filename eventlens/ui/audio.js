// Fixed 50 ms blocks. No microphone data is transmitted outside this device.
class Blocks extends AudioWorkletProcessor {
  constructor() {
    super()
    this.out = new Int16Array(800)
    this.n = 0
    this.phase = 0
  }
  process(inputs) {
    const ch = inputs[0]?.[0]
    if (!ch) return true
    for (let i=0; i<ch.length; i++) {
      this.phase += 16000
      if (this.phase >= sampleRate) {
        this.phase -= sampleRate
        this.out[this.n++] = Math.round(Math.max(-1,Math.min(ch[i],1))*32767)
        if (this.n === 800) {
          this.port.postMessage(this.out.buffer,[this.out.buffer])
          this.n = 0
          this.out = new Int16Array(800)
        }
      }
    }
    return true
  }
}
registerProcessor('event-lens-audio',Blocks)
