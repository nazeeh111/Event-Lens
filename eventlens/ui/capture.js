// Capture is reachable only from the explicit start button after rule preview.
export async function capture(plan, call, show, fail, signal) {
  if (!navigator.mediaDevices) throw Error('This view does not provide device capture. Open the local app in a current browser.')
  const streams = []
  let video, ctx, reader, timer, busy, stopped=false, started=false
  const pending=[]
  let incomplete=0, first=0, audioMs=0, lastFrame=-1, next=0
  let session
  const check=()=>{if(signal?.aborted)throw new DOMException('Capture cancelled','AbortError')}
  const stopMedia = () => {
    stopped = true
    clearInterval(timer)
    for (const stream of streams) for (const track of stream.getTracks()) track.stop()
    if (reader) reader.disconnect()
    if (ctx) ctx.close().catch(()=>{})
    if (video) video.srcObject=null
  }
  check()
  signal?.addEventListener('abort',stopMedia,{once:true})
  const finish = async () => {
    if (stopped) return
    stopMedia()
    try {
      await busy
      if (pending.length) await flush(true)
    } finally {
      if (started) await call('stop',{})
    }
  }
  async function flush(force=false) {
    const sent=Math.round(performance.now()-first)
    const horizon=force?Infinity:Math.min(sent-70,plan.audio?audioMs:Infinity)
    pending.sort((a,b)=>a.ready-b.ready)
    const n=pending.findIndex(p=>p.ready>horizon)
    const packets=pending.splice(0,n<0?pending.length:n)
    if(!packets.length)return
    const dropped=incomplete
    incomplete=0
    const report=await call('push',{source:session.source,packets,sent,dropped,resume:packets[0].start})
    show(report)
  }
  function append(p) {
    if (pending.length>=72) {
      incomplete+=pending.length
      pending.length=0
    }
    pending.push(p)
  }
  try {
    // Invoke the platform selection sheet while user activation is still present.
    const source = plan.mode==='camera'
      ? await navigator.mediaDevices.getUserMedia({video:true,audio:plan.audio})
      : await navigator.mediaDevices.getDisplayMedia({video:true,audio:false})
    streams.push(source)
    check()
    if (plan.audio && !source.getAudioTracks().length) {
      streams.push(await navigator.mediaDevices.getUserMedia({audio:true}))
      check()
    }
    video=document.createElement('video')
    video.muted=true
    video.playsInline=true
    video.srcObject=source
    await video.play()
    check()
    const canvas=document.createElement('canvas')
    canvas.width=320
    canvas.height=180
    const draw=canvas.getContext('2d',{alpha:false})
    if (plan.audio) {
      ctx = new AudioContext()
      await ctx.audioWorklet.addModule('/audio.js')
      check()
      await ctx.resume()
      check()
      reader = new AudioWorkletNode(ctx,'event-lens-audio',{numberOfOutputs:0})
    }
    session=await call('start',{preview:plan.preview,confirmed:true})
    started=true
    check()
    first=performance.now()
    if (reader) {
      reader.port.onmessage=e=>{
        if(stopped)return
        const data=btoa(String.fromCharCode(...new Uint8Array(e.data)))
        append({kind:'audio',data,start:audioMs,ready:audioMs+50})
        audioMs+=50
      }
      ctx.createMediaStreamSource(streams[streams.length-1]).connect(reader)
    }
    for (const stream of streams) for (const tr of stream.getTracks()) {
      tr.addEventListener('ended',()=>finish().finally(()=>fail(Error('The selected input ended'))),{once:true})
    }
    timer=setInterval(()=>{
      const stamp=Math.round(performance.now()-first)
      if(stamp>=next && video.readyState>=2 && video.currentTime!==lastFrame) {
        lastFrame=video.currentTime
        next=stamp+70
        draw.drawImage(video,0,0,320,180)
        append({kind:'video',start:stamp,ready:stamp,data:canvas.toDataURL('image/jpeg',.86).split(',')[1]})
      }
      if(plan.audio && stamp-audioMs>1800) {
        finish().finally(()=>fail(Error('Microphone stalled. Check input permissions.')))
        return
      }
      if(!busy && pending.length) {
        busy=flush().catch(e=>{
          stopMedia()
          call('stop',{}).catch(()=>{})
          fail(e)
        }).finally(()=>{busy=null})
      }
    },40)
    return finish
  } catch(err) {
    stopMedia()
    if(started) await call('stop',{}).catch(()=>{})
    check()
    throw err
  } finally {
    signal?.removeEventListener('abort',stopMedia)
  }
}
