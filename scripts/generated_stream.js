// Only loaded by the verification runner, with no physical input API.
(() => {
  const probe=window.lensFixture={requests:0,elapsed:0,error:'',tracks:[]}
  const fake=Object.freeze({
    async getUserMedia(request){
      probe.requests++
      if(!request.audio||!request.video)throw Error('Expected the generated camera and audio pair')
      try{
        const canvas=document.createElement('canvas')
        canvas.width=320
        canvas.height=180
        const draw=canvas.getContext('2d')
        const clock=new AudioContext()
        probe.clock=clock
        await clock.resume()
        const mic=clock.createMediaStreamDestination()
        const osc=clock.createOscillator(), gain=clock.createGain()
        osc.frequency.value=880
        osc.connect(gain)
        gain.connect(mic)
        gain.gain.value=0
        osc.start()
        const origin=clock.currentTime
        for(let i=0;i<window.lensCycles;i++){
          for(const onset of [3,7.7,10]){
            const t=origin+i*20+onset
            gain.gain.setValueAtTime(.49,t)
            gain.gain.setValueAtTime(0,t+.3)
          }
        }
        function paint(){
          probe.elapsed=clock.currentTime-origin
          const t=probe.elapsed%20
          const white=[4,6.7,14].some(at=>t>=at&&t<at+.32)
          draw.fillStyle=white?'#fff':'#162a42'
          draw.fillRect(0,0,320,180)
          // A small moving mark also exercises changing compression and pixels.
          draw.fillStyle='#76dbbe'
          draw.fillRect(20+t*12,70,22,22)
        }
        paint()
        const stream=canvas.captureStream(20)
        stream.addTrack(mic.stream.getAudioTracks()[0])
        probe.tracks=stream.getTracks()
        probe.task=setInterval(paint,35)
        probe.stop=()=>{clearInterval(probe.task);osc.stop();clock.close()}
        return stream
      }catch(e){
        probe.error=String(e)
        throw e
      }
    }
  })
  Object.defineProperty(navigator,'mediaDevices',{value:fake,configurable:false,writable:false})
  return navigator.mediaDevices===fake&&Object.isFrozen(fake)&&!navigator.mediaDevices.getDisplayMedia
})()
