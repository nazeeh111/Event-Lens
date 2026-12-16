// Exercise the app's capture module with injected fake streams only.
import {strict as assert} from 'node:assert'
import {readFile} from 'node:fs/promises'
import {test} from 'node:test'

const file = await readFile(new URL('../eventlens/ui/capture.js', import.meta.url))
const {capture} = await import('data:text/javascript;base64,'+file.toString('base64'))
const plan = {mode:'camera', audio:false, preview:'test'}

function input(){
  const track = {ended:false, stop(){this.ended=true}, addEventListener(){}}
  return {track, getTracks:()=>[track], getAudioTracks:()=>[]}
}
function platforms(devices){
  Object.defineProperty(globalThis,'navigator',{value:{mediaDevices:devices},configurable:true})
  globalThis.document = {createElement:kind=>kind==='video'?{play:async()=>{}}:{getContext:()=>({})}}
}
function gate(){
  let release
  const promise = new Promise(done=>{release=done})
  return {promise,release}
}

test('Stop during permission never starts a session, even after a late grant',async()=>{
  const permission = gate(), stream=input(), ctl=new AbortController(), calls=[]
  platforms({getUserMedia:()=>permission.promise})
  const start=capture(plan,async op=>calls.push(op),assert.fail,assert.fail,ctl.signal)
  ctl.abort()
  permission.release(stream)
  await assert.rejects(start,{name:'AbortError'})
  assert.equal(stream.track.ended,true)
  assert.deepEqual(calls,[])
})

test('Stop during a microphone prompt immediately releases the screen',async()=>{
  const asking=gate(), permission=gate(), screen=input(), mic=input(), ctl=new AbortController()
  platforms({
    getDisplayMedia:async()=>screen,
    getUserMedia:()=>{asking.release();return permission.promise}
  })
  const start=capture({...plan,mode:'screen',audio:true},assert.fail,assert.fail,assert.fail,ctl.signal)
  await asking.promise
  ctl.abort()
  assert.equal(screen.track.ended,true)
  permission.release(mic)
  await assert.rejects(start,{name:'AbortError'})
  assert.equal(mic.track.ended,true)
})

test('Stop while the engine is starting closes the new session once',async()=>{
  const started=gate(), permission=gate(), stream=input(), ctl=new AbortController(), calls=[]
  platforms({getUserMedia:async()=>stream})
  const call=async (op,data)=>{
    calls.push(op)
    if(op==='start'){
      assert.deepEqual(data,{preview:'test',confirmed:true})
      started.release()
      return permission.promise
    }
  }
  const start=capture(plan,call,assert.fail,assert.fail,ctl.signal)
  await started.promise
  ctl.abort()
  assert.equal(stream.track.ended,true)
  permission.release({source:'generated'})
  await assert.rejects(start,{name:'AbortError'})
  assert.deepEqual(calls,['start','stop'])
})

test('A normal stop is idempotent and releases the track',async()=>{
  const stream=input(), ctl=new AbortController(), calls=[]
  platforms({getUserMedia:async()=>stream})
  const finish=await capture(plan,async op=>{calls.push(op);return {source:'generated'}},assert.fail,assert.fail,ctl.signal)
  await finish()
  await finish()
  assert.deepEqual(calls,['start','stop'])
  assert.equal(stream.track.ended,true)
})
