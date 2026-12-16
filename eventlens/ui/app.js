import {capture} from './capture.js'

const $=id=>document.getElementById(id)
const el=(tag,cls='',text='')=>{
  const node=document.createElement(tag)
  node.className=cls
  node.textContent=text
  return node
}
function icon(name) {
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  const use=document.createElementNS(svg.namespaceURI,'use')
  use.setAttribute('href','#i-'+name)
  svg.append(use)
  return svg
}
const [launchToken,linkCode]=window.eventLensBridge?[]:location.hash.slice(1).split('&rule=')
const token=window.eventLensBridge ? null : launchToken||sessionStorage.getItem('event-lens-api')
if(token){
  sessionStorage.setItem('event-lens-api',token)
  history.replaceState({},'',location.pathname)
}
const native=!!window.eventLensBridge
const nativeReady = native ? new Promise(resolve=>{
  if(window.pywebview?.api)resolve()
  else window.addEventListener('pywebviewready',resolve,{once:true})
}) : Promise.resolve()
async function api(op,body={}) {
  let result
  if(native) {
    await nativeReady
    result=JSON.parse(await window.pywebview.api.invoke(op,JSON.stringify(body)))
  } else {
    if(!token)throw Error('Open Event Lens with its launch link to access this project.')
    const response=await fetch('/api/'+op,{method:'POST',headers:{
      Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(body)})
    result=await response.json()
  }
  if(result.error) throw Error(result.error)
  return result
}
async function url(kind,key,ms=0) {
  return (await api('ticket',{kind,key,ms})).url
}

const clock=ms=>{
  const n=Math.max(0,Math.round(ms||0))
  const sec=Math.floor(n/1000), min=Math.floor(sec/60)
  const fmt=v=>String(v).padStart(2,'0')
  return (min>=60?fmt(Math.floor(min/60))+':':'')+fmt(min%60)+':'+fmt(sec%60)+'.'+String(n%1000).padStart(3,'0').slice(0,2)
}
const secs=ms=>((ms||0)/1000).toFixed(2)+' s'
const lanes={any:'Description',sound:'Sound',visual:'Visual cue',speech:'Exact speech',text:'On-screen words',
  object:'Object',action:'Action',scene:'Visual description',frame:'Frame example'}
const initial={name:'Tone then flash',steps:[{lane:'sound',text:'tone'},{lane:'visual',text:'flash'}],
  min_ms:1,within_ms:2000,pre_ms:1500,post_ms:2000,cooldown_ms:0,exclude:[]}
let info={sources:[],rules:[],models:[]}, filter='', view='search', current=null, matched=null, plan, stopCapture, timer, polling=false
let rule=structuredClone(initial), latestJob, busy=false, session, playEnd, position=0, lastAlerts=0
let activeQuery=false, searchVersion=0, previewVersion=0, openingCapture, watchBrowser=false, remote=false
let parsedDescription=''
const $player=$('player')
function toast(text,error=false) {
  $('toast').textContent=text
  $('toast').className=error?'error':''
  $('toast').hidden=false
  clearTimeout(timer)
  timer=setTimeout(()=>$('toast').hidden=true,error?9000:4200)
}
function fail(error){toast(error.message||String(error),true)}
window.addEventListener('unhandledrejection',e=>fail(e.reason))
function button(text,run,cls='') {
  const b=el('button',cls,text)
  b.type='button'
  b.onclick=run
  return b
}
function option(value,label){const o=el('option','',label);o.value=value;return o}
function row(title,description) {
  const span=el('span')
  span.append(el('b','',title),el('small','',description))
  return span
}
function dialog(title,copy,value=null,label='Continue',actions=[]) {
  $('dialogTitle').textContent=title
  $('dialogCopy').textContent=copy
  $('value').hidden=value===null
  $('value').value=value||''
  $('confirm').hidden=!label
  $('confirm').textContent=label
  $('extra').replaceChildren()
  return new Promise(resolve=>{
    const close=answer=>{$('dialog').close();resolve(answer)}
    for(const [id,caption] of actions)$('extra').append(button(caption,()=>close(id)))
    $('dialogForm').onsubmit=e=>{e.preventDefault();close(value===null?true:$('value').value.trim())}
    $('dialog').oncancel=()=>resolve(null)
    $('cancel').onclick=()=>close(null)
    $('dialog').showModal()
    if(value!==null){$('value').focus();$('value').select()}
  })
}
async function choose(purpose) {
  if(info.file_picker)return await api('choose',{purpose})
  if(native&&window.pywebview?.api?.choose)return (await window.pywebview.api.choose(purpose))||[]
  const target=purpose==='restore'?'an .eventlens project':'a video'
  const value=await dialog('Open '+target,'Enter the full local path. The file will stay in place.', '', 'Open')
  return value?[value.replace(/^["']|["']$/g,'')]:[]
}
function invalidate(){
  ++previewVersion
  if(plan){plan=null;$('plan').hidden=$('go').hidden=true}
}
function edit(part,group,idx) {
  const root=el('div','step')
  const title=el('div','step-title')
  const number=group==='steps'?idx+1:'−'
  title.append(el('span','badge',String(number)),document.createTextNode(group==='exclude'?'Exclude':idx?'Then':'First'),el('div','space'))
  function tool(name,label,run){
    const b=button('',run,'square')
    b.title=label
    b.setAttribute('aria-label',label)
    b.append(icon(name))
    title.append(b)
  }
  if(idx>0 && group==='steps')tool('move','Move step up',()=>{
    const prev=rule.steps[idx-1]
    rule.steps[idx-1]=part
    rule.steps[idx]=prev
    drawRule()
  })
  if(rule[group].length>1||group==='exclude')tool('close','Remove cue',()=>{
    rule[group].splice(idx,1)
    drawRule()
  })
  const type=el('select')
  type.setAttribute('aria-label','Channel '+number)
  for(const [key,label] of Object.entries(lanes)){
    type.append(option(key,key==='frame'&&!part.positive?.length?'Use current frame':label))
  }
  type.value=part.lane
  type.onchange=async()=>{
    if(type.value==='frame'&&part.lane!=='frame'){
      type.value=part.lane
      if(!current)return toast('First choose a video frame, or use Frame or clip.',true)
      const start=displayedMs($player)
      const sample=await api('example',{source:current.source,start,end:start})
      if(rule[group][idx]!==part)return
      rule[group][idx]=sample.steps[0]
      drawRule()
      return
    }
    part.lane=type.value
    part.text=''
    delete part.positive;delete part.negative;delete part.threshold
    drawRule()
  }
  root.append(title,type)
  if(part.lane==='frame'){
    const label=el('label','',part.positive.length+' positive · '+(part.negative?.length||0)+' negative')
    const threshold=el('input')
    Object.assign(threshold,{type:'number',step:'.0001',min:'0',max:'1',value:part.threshold??.91})
    threshold.setAttribute('aria-label','Minimum similarity')
    threshold.oninput=()=>{part.threshold=Number(threshold.value);invalidate()}
    label.append(el('div','hint','Minimum similarity'),threshold)
    root.append(label)
    if(part.positive.length>1)root.append(button('Undo last positive',()=>{part.positive.pop();drawRule()},'quiet'))
    if(part.negative?.length)root.append(button('Undo last negative',()=>{part.negative.pop();drawRule()},'quiet'))
  }else{
    const input=el('input')
    input.value=part.text||''
    input.maxLength=500
    input.placeholder={any:'A person enters the room',visual:'flash, cut, red…',sound:'tone, clap, dog…',speech:'Exact words',action:'moves right, running…',scene:'A yellow car'}[part.lane]||'What to find'
    input.setAttribute('aria-label','Cue '+number)
    input.oninput=()=>{
      part.text=input.value
      // A vector saved with a previous phrase must not survive a text edit.
      delete part.positive;delete part.negative
      invalidate()
    }
    input.onkeydown=e=>{if(e.key==='Enter')search()}
    root.append(input)
    if(['any','scene'].includes(part.lane)){
      const controls=el('details','score')
      const value=el('input')
      Object.assign(value,{type:'number',min:'0',max:'1',step:'.01',placeholder:'0.24',value:part.threshold??''})
      value.oninput=()=>{
        if(value.value==='')delete part.threshold
        else part.threshold=Number(value.value)
        invalidate()
      }
      const label=el('label','','Minimum score')
      label.append(value)
      controls.append(el('summary','','Match threshold'),label,el('p','hint',
        'Higher values accept fewer matches. Visual similarity defaults to 0.24. Check results before going live.'))
      root.append(controls)
    }
  }
  return root
}
const times={min:'min_ms',max:'within_ms',pre:'pre_ms',post:'post_ms',cooldown:'cooldown_ms'}
for(const [id,key] of Object.entries(times))$(id).oninput=()=>{
  rule[key]=Math.round(Number($(id).value)*1000)
  invalidate()
}
function drawRule(next,keepDescription=false) {
  invalidate()
  if(next){
    rule=structuredClone(next)
    if(!keepDescription)$('query').value=parsedDescription=''
  }
  $('steps').replaceChildren(...rule.steps.map((s,i)=>edit(s,'steps',i)))
  $('exclusions').replaceChildren(...rule.exclude.map((s,i)=>edit(s,'exclude',i)))
  for(const [id,key] of Object.entries(times))$(id).value=rule[key]/1000
  $('step').disabled=rule.steps.length>=8
  $('exclude').disabled=rule.exclude.length>=8
  $('ruleHint').textContent='Edits apply to search and the next preview'
}
function addCue(group) {
  rule[group].push({lane:group==='exclude'?'speech':'any',text:''})
  drawRule()
  $(group==='steps'?'steps':'exclusions').lastChild.querySelector('input')?.focus()
}
$('step').onclick=()=>addCue('steps')
$('exclude').onclick=()=>addCue('exclude')
$('save').onclick=async()=>{
  const name=await dialog('Save event rule','Reuse the same order, examples and timing in search and live alerts.',rule.name,'Save')
  if(!name)return
  if(info.rules.some(r=>r.name===name)&&!await dialog('Replace saved rule?',name,null,'Replace'))return
  rule.name=name
  await api('rules',{rule})
  await refresh()
  toast('Rule saved')
}
function tab(name,load=true) {
  for(const b of document.querySelectorAll('[data-tab]')){
    b.classList.toggle('chosen',b.dataset.tab===name)
    $(b.dataset.tab).hidden=b.dataset.tab!==name
  }
  if(name==='chapters')showChapters()
  if(name==='ranked'&&load)similar()
}
for(const b of document.querySelectorAll('[data-tab]')) b.onclick=()=>tab(b.dataset.tab)
function navigate(next) {
  if(view!==next){
    for(const v of document.querySelectorAll('video'))v.pause()
  }
  view=next
  $('globalStop').hidden=next==='live'||$('stop').hidden
  for(const b of document.querySelectorAll('[data-view]')){
    const yes=b.dataset.view===next
    $(b.dataset.view).hidden=!yes
    b.classList.toggle('current',yes)
    if(yes)$('heading').textContent=b.textContent.trim()
  }
  $('editor').hidden=next==='compare'||next==='settings'
  document.querySelector('.workspace').classList.toggle('full',$('editor').hidden)
  $('toLive').hidden=next==='live'
  $('openExample').hidden=next!=='search'
  if(next==='live')recordings()
}
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>navigate(b.dataset.view)
$('toLive').onclick=()=>navigate('live')
function coverageText(s) {
  const c=s.coverage||s
  const ratio=(c.fraction*100).toFixed(1)+'%'
  return c.status+' · '+ratio+' · '+(c.has_audio?'video + audio':'no audio')+' · '+c.profile.replaceAll('+',' / ')
}
function drawSide(){
  const all=info.sources
  $('source-count').textContent=all.length
  const src=$('sources'), lib=$('library')
  src.replaceChildren()
  if(!all.length)src.append(el('p','','Add a local file or try the sample.'))
  else{
    const item=button('All videos',()=>selectSource(''),'item '+(!filter?'current':''))
    item.prepend(icon('media'))
    src.append(item)
  }
  for(const s of all) {
    const item=button('',()=>selectSource(s.id),'item '+(filter===s.id?'current':''))
    item.title=s.name+' · '+coverageText(s)
    item.append(icon('media'),row(s.name,clock(s.duration)+' · '+s.coverage.status))
    src.append(item)
  }
  lib.replaceChildren()
  if(!info.rules.length)lib.append(el('p','','Save a rule to use it again.'))
  for(const r of info.rules) {
    const item=button('',()=>{drawRule(r);search()},'item')
    item.append(icon('save'),el('span','',r.name))
    item.title=r.name
    const del=button('',async()=>{
      if(await dialog('Remove rule?',r.name,null,'Remove')){
        await api('forget',{name:r.name});await refresh()
      }
    },'square')
    del.setAttribute('aria-label','Remove '+r.name);del.append(icon('close'))
    const group=el('div','row');group.append(item,del);lib.append(group)
  }
  const valid=all.filter(s=>['ready','paused'].includes(s.coverage.status))
  for(const id of ['left','right','replaySource']){
    const input=$(id),old=input.value
    input.replaceChildren(...valid.map(s=>option(s.id,s.name)))
    if(valid.some(s=>s.id===old))input.value=old
    else if(id==='right'&&valid.length>1)input.selectedIndex=1
  }
  $('processor').textContent=info.models.length?info.models.length+' models · CPU':'Signals · CPU'
  $('welcome').hidden=all.length>0
  $('tabs').hidden=all.length===0
}
async function selectSource(id){
  filter=id
  drawSide()
  if(id)$('replaySource').value=id
  await search()
}
async function search(){
  const version=++searchVersion
  navigate('search')
  if(!info.sources.length){
    $('answer').textContent='Add a video to run this rule.'
    return
  }
  $('answer').textContent='Searching indexed evidence…'
  try{
    const result=await api('search',{rule,source:filter||null})
    if(version!==searchVersion)return
    matched=result
    $('reply').replaceChildren()
    $('rankTab').hidden=!(result.rule.steps.length===1 && ['any','scene'].includes(result.rule.steps[0].lane)&&result.rule.steps[0].positive.length&&!result.rule.exclude.length)
    $('answer').textContent=result.answer
    $('coverage').replaceChildren()
    for(const s of result.sources) {
      const r=el('div','file')
      const detail=coverageText(s)+(s.missing.length?' · unavailable '+s.missing.join(', '):'')
        +(!s.missing.length&&s.partial.length?' · limited description search, missing '+s.partial.join(', '):'')
        +(s.gaps.length?' · gaps '+s.gaps.map(([a,b])=>clock(a)+'–'+clock(b)).join(', '):'')
      r.append(row(s.name,detail),el('span','time',secs(s.analyzed_ms)+' / '+secs(s.total_ms)))
      $('coverage').append(r)
    }
    const results=$('results')
    results.replaceChildren()
    tab('results')
    for(const m of result.matches){
      const b=button('',()=>select(m,true),'hit')
      b.dataset.id=m.id
      const image=el('img')
      image.alt=''
      image.loading='lazy'
      const interval=m.start===m.end?clock(m.start):clock(m.start)+' – '+clock(m.end)
      b.append(image,row(m.name,m.evidence.map(e=>e.text).join(' → ')),el('span','time',interval))
      b.title='Playback from '+clock(m.play_from)+' to '+clock(m.play_to)
      results.append(b)
      observeImage(image,m.source,m.evidence[0].start)
    }
    if(result.truncated)results.append(el('p','','Showing the first '+result.matches.length+' matches. Narrow the search to see more.'))
    if(!result.count){
      results.append(el('p','',result.complete?'No matching evidence. Try changing the timing or adding an example.':'Check Coverage for missing channels or unlinked videos.'))
      const s=result.sources.find(s=>s.through_ms>0)
      const suggestions=$('rankTab').hidden?[]:await similar()
      if(version!==searchVersion)return
      if(suggestions.length){
        tab('ranked',false)
        $('answer').append(document.createTextNode(' Showing uncounted visual suggestions.'))
        await select(suggestions[0])
      }else if(s) await select({source:s.id,name:s.name,start:0,end:s.through_ms,play_from:0,play_to:s.through_ms,evidence:[]})
      else {$('review').hidden=true;$player.pause();current=null}
    }else await select(result.matches[0])
    $('ruleHint').textContent=result.count+' matches · '+(filter?'selected video':'all videos')
  }catch(e){$('answer').textContent=e.message;throw e}
}
const queue=[]
let loading=false
const observer=new IntersectionObserver(entries=>{
  for(const item of entries)if(item.isIntersecting){
    observer.unobserve(item.target)
    queue.push(item.target)
  }
  void loadImages()
})
async function loadImages(){
  if(loading)return
  loading=true
  try{
    while(queue.length){
      const img=queue.shift()
      if(!img.isConnected)continue
      try{
        img.src=await url('still',img.dataset.source,Number(img.dataset.ms))
        await img.decode()
      }catch{img.hidden=true}
    }
  }finally{loading=false}
}
function observeImage(img,sid,ms){
  img.dataset.source=sid;img.dataset.ms=ms;observer.observe(img)
}
$('query').oninput=()=>{parsedDescription=''}
$('lookup').onsubmit=async e=>{
  e.preventDefault()
  if(activeQuery)return
  activeQuery=true
  $('lookup').setAttribute('aria-busy','true')
  try{
    const description=$('query').value.trim()
    // The editor is authoritative until the text actually changes.
    if(description&&description!==parsedDescription){
      const next=await api('parse',{description})
      if($('query').value.trim()!==description)return
      parsedDescription=description
      drawRule(next,true)
    }
    await search()
  }finally{
    activeQuery=false
    $('lookup').removeAttribute('aria-busy')
  }
}
$('apply').onclick=search
// Native decoders differ. If an input codec fails, get only a bounded
// playable interval. Timeline positions always remain in source time.
const streams=new WeakMap()
function displayedMs(video) {
  return Math.round(video.currentTime*1000)+(streams.get(video)?.offset||0)
}
function clearVideo(video){
  const old=streams.get(video)
  if(old?.url?.startsWith('blob:')) URL.revokeObjectURL(old.url)
  streams.delete(video)
  video.onerror=null
  video.onloadedmetadata=null
  video.onended=null
  video.onseeked=null
  video.pause()
  video.removeAttribute('src')
  video.load()
}
function positionPlayer(video,data){
  const target=Math.max(0,data.time-data.offset)/1000
  const ready=()=>{
    if(streams.get(video)!==data||video.seeking)return
    video.onseeked=null
    if(data.play)video.play().catch(e=>{
      if(e.name!=='AbortError'&&streams.get(video)===data)fail(e)
    })
  }
  video.onseeked=ready
  if(Math.abs(video.currentTime-target)>.002){
    video.pause()
    video.currentTime=target
  }else ready()
}
async function seek(video,kind,key,time=0,play=false,force=false){
  const last=streams.get(video)
  if(!force && last && last.kind===kind && last.key===key && time>=last.offset &&
       (!last.alt || time<last.offset+44000)){
    last.time=time
    last.play=play
    if(video.readyState>0)positionPlayer(video,last)
    return
  }
  const mp4=!!video.canPlayType('video/mp4; codecs="avc1.42E01E, mp4a.40.2"')
  const alt=force||!mp4
  clearVideo(video)
  const data={kind,key,time,play,alt,offset:alt?Math.max(0,time-1500):0}
  streams.set(video,data)
  try{
    if(alt){
      const format=native&&mp4?'mp4':'webm'
      const proxy=await api('alternate',{kind,key,start:data.offset,format})
      if(streams.get(video)!==data)return
      const binary=atob(proxy[format])
      const bytes=new Uint8Array(binary.length)
      for(let i=0;i<bytes.length;i++)bytes[i]=binary.charCodeAt(i)
      data.url=URL.createObjectURL(new Blob([bytes],{type:'video/'+format}))
    }else data.url=await url(kind,key)
    if(streams.get(video)!==data)return
    video.onloadedmetadata=()=>{
      if(streams.get(video)!==data)return
      positionPlayer(video,data)
    }
    video.onerror=()=>{
      if(streams.get(video)!==data)return
      if(!data.alt)seek(video,kind,key,data.time,data.play,true).catch(fail)
      else toast('No supported video decoder in this window. Export the clip as MP4.',true)
    }
    video.onended=()=>{
      const next=displayedMs(video)
      if(data.alt && video.duration>=44.8 && (video!==$player || next+80<playEnd))
        seek(video,kind,key,next,true,true).catch(fail)
    }
    video.src=data.url
  }catch(e){
    if(!alt && streams.get(video)===data)return seek(video,kind,key,time,play,true)
    throw e
  }
}
function jump(ms,play=false) {
  if(!current)return
  playEnd=Math.max(ms+500,current.play_to)
  return seek($player,'media',current.source,ms,play)
}
async function select(hit,play=false) {
  const revision=++position
  current=hit
  $('review').hidden=false
  $('playerName').textContent=(hit.rank?'Suggestion · ':'')+hit.name
  $player.pause()
  await jump(hit.play_from,play)
  if(revision!==position)return
  for(const b of document.querySelectorAll('#results .hit'))b.classList.toggle('selected',b.dataset.id===hit.id)
  const duration=info.sources.find(s=>s.id===hit.source)?.duration||hit.play_to||1
  const track=$('track')
  track.replaceChildren()
  track.setAttribute('aria-valuemax',duration)
  function updatePosition(ms){
    track.setAttribute('aria-valuenow',Math.max(0,Math.min(duration,Math.round(ms))))
    track.setAttribute('aria-valuetext',clock(ms)+' of '+clock(duration))
  }
  updatePosition(hit.play_from)
  track.onkeydown=e=>{
    const step=e.shiftKey?10000:1000,now=displayedMs($player)
    const next={Home:0,End:duration-1,ArrowLeft:now-step,ArrowRight:now+step,ArrowDown:now-step,ArrowUp:now+step}
    if(Object.hasOwn(next,e.key)){
      e.preventDefault()
      jump(Math.max(0,Math.min(duration-1,next[e.key])))
    }
  }
  function mark(time,cls,width){
    const x=el('span',cls);x.style.left=Math.min(99.95,time/duration*100)+'%'
    if(width)x.style.width=width/duration*100+'%'
    track.append(x)
    return x
  }
  mark(hit.play_from,'range',hit.play_to-hit.play_from)
  $('citations').replaceChildren()
  for(const e of hit.evidence||[]){
    mark(e.start,e.lane)
    const cite=button((hit.rank?'Closest frame':e.text)+' · '+clock(e.start),()=>jump(e.start,true))
    cite.title=(lanes[e.lane]||e.lane)+' · observed through '+clock(e.ready)
    $('citations').append(cite)
  }
  const needle=mark(hit.play_from,'now')
  track.onclick=e=>jump(duration*(e.clientX-track.getBoundingClientRect().left)/track.clientWidth)
  $player.ontimeupdate=()=>{
    const ms=displayedMs($player)
    updatePosition(ms)
    $('clock').textContent=clock(ms)
    needle.style.left=Math.min(99.95,ms/duration*100)+'%'
    if(!$player.seeking&&!$player.paused&&ms>=playEnd){$player.pause();playEnd=Infinity}
  }
  $('clock').textContent=clock(hit.play_from)
  if(play)$('review').scrollIntoView({block:'nearest'})
}
$('playRange').onclick=()=>jump(current.play_from,true)
async function ask(){
  const p=$('reply')
  p.replaceChildren(el('p','','Reading the indexed evidence…'))
  try{
    const result=await api('ask',{rule,source:filter||null,question:$('question').value})
    p.replaceChildren(el('p','',result.answer))
    for(const [idx,c] of result.citations.entries()){
      const line=button('',()=>select({...c,evidence:[c]},true),'hit')
      line.append(el('span','time','['+(idx+1)+']'),row(c.text,c.name+' · '+c.lane+' · '+clock(c.start)+' – '+clock(c.end)))
      p.append(line)
    }
    for(const text of result.lines)if(!text.startsWith('['))p.append(el('p','',text))
  }catch(e){p.replaceChildren(el('p','',e.message))}
}
$('askForm').onsubmit=e=>{e.preventDefault();ask()}
for(const b of $('prompts').children)b.onclick=()=>{$('question').value=b.textContent;ask()}
let suggestionVersion=0
async function similar(mode='moment'){
  const panel=$('ranked')
  const version=searchVersion
  const request=++suggestionVersion
  panel.replaceChildren(el('p','','Ranking visual suggestions…'))
  const rows=await api('candidates',{rule:matched.rule,source:filter||null,mode})
  if(version!==searchVersion||request!==suggestionVersion)return []
  const moments=mode==='moment'
  const message=moments?'One moment per video, ranked by the closest frame.':'Scene peaks ranked across the selected videos.'
  const toggle=button(moments?'Show all peaks':'One moment per video',async()=>{
    const updated=await similar(moments?'peaks':'moment')
    if(updated.length)await select(updated[0])
  },'quiet')
  toggle.id='suggestionMode'
  toggle.dataset.mode=mode
  panel.replaceChildren(el('p','',rows.length?message+' Suggestions do not change counts or alerts.':'No ranked scene evidence. Check scene coverage.'),toggle)
  for(const item of rows){
    const b=button('',()=>select(item,true),'hit')
    const image=el('img');image.alt='';image.loading='lazy'
    b.append(image,row(item.name,clock(item.start)+' – '+clock(item.end)),el('span','time','#'+item.rank))
    panel.append(b)
    observeImage(image,item.source,item.evidence[0].start)
  }
  return rows
}
async function showChapters(){
  $('chapters').replaceChildren()
  const source=current?.source||filter
  if(!source)return
  const name=info.sources.find(s=>s.id===source).name
  for(const c of await api('chapters',{source})){
    const b=button('',()=>select({...c,source,name,play_from:c.start,play_to:c.end},true),'hit')
    b.append(row(c.title,name),el('span','time',clock(c.start)))
    $('chapters').append(b)
  }
}
function downloadLink(href,name) {
  const link=el('a');link.href=href;link.download=name;document.body.append(link);link.click();link.remove()
}
async function output(op,data){
  if(info.file_picker||native){
    const [path]=await choose(op)
    if(!path)return
    data.path=path
  }
  const out=await api(op,data)
  if(out.download) downloadLink(await url('download',out.download),out.name)
  toast('Saved '+out.name)
}
$('export').onclick=()=>output('export',{source:current.source,start:current.play_from,end:current.play_to})
$('transfer').onclick=()=>output('transfer',{})
$('restore').onclick=async()=>{
  const [path]=await choose('restore')
  if(path){await api('restore',{path});await refresh();toast('Project loaded. Relink the source files below.')}
}
$('verify').onclick=async()=>{info.sources=await api('verify');drawSide();settings();toast('File hashes checked')}
async function addVideos(){
  const paths=await choose('index')
  if(paths.length) await startJob('index',{paths})
}
$('add').onclick=$('openAdd').onclick=addVideos
$('demo').onclick=async()=>{drawRule(initial);await startJob('demo')}
$('pause').onclick=async()=>{await api('stop');await refresh()}
$('openExample').onclick=async()=>{
  const kind=await dialog('Find a matching example','Choose an image or a short video. Clip search matches visual landmarks in order.',null,null,[['frame','Frame'],['clip','Video clip']])
  if(kind==='frame')$('imageFile').click()
  if(kind==='clip'){
    const [path]=await choose('clip')
    if(path){drawRule(await api('example',{path}));await search()}
  }
}
$('imageFile').onchange=()=>{
  const file=$('imageFile').files[0]
  if(!file)return
  if(file.size>8000000)return toast('Choose an image under 8 MB.',true)
  const reader=new FileReader()
  reader.onload=async()=>{drawRule(await api('example',{image:reader.result.split(',')[1]}));await search()}
  reader.readAsDataURL(file)
  $('imageFile').value=''
}
async function learn(kind){
  const start=kind==='clip'?current.play_from:displayedMs($player)
  const end=kind==='clip'?current.play_to:start
  const r=await api('example',{source:current.source,start,end})
  if(kind==='positive'||kind==='negative'){
    const choices=[]
    for(const key of ['steps','exclude'])rule[key].forEach((s,i)=>{
      if(s.lane==='frame')choices.push({s,label:(key==='steps'?'Step ':'Exclusion ')+(i+1)})
    })
    if(!choices.length)return toast('Choose Use current frame first, or set a cue to that channel.',true)
    let step=choices[0].s
    if(choices.length>1){
      const idx=await dialog('Refine a frame cue','Choose the example to update.',null,null,
        choices.map((item,i)=>[String(i),item.label]))
      if(idx==null)return
      step=choices[idx].s
    }
    step[kind]=[...(step[kind]||[]),r.steps[0].positive[0]]
    drawRule()
  } else drawRule(r)
  await search()
}
$('like').onclick=()=>learn('frame')
$('likeClip').onclick=()=>learn('clip')
$('more').onclick=()=>learn('positive')
$('less').onclick=()=>learn('negative')
function settings(){
  $('files').replaceChildren()
  for(const s of info.sources) {
    const root=el('div','file')
    root.append(row(s.name,coverageText(s)))
    const linked=['ready','paused'].includes(s.coverage.status)
    if(s.rebuild)root.append(el('span','time','New index · '+clock(s.rebuild.checkpoint)))
    if(linked&&(s.rebuild||s.coverage.status==='paused'))
      root.append(button(s.rebuild?'Resume rebuild':'Resume',()=>startJob('resume',{source:s.id})))
    if(linked&&!s.rebuild&&info.models.some(m=>!s.coverage.profile.split('+').includes(m)))
      root.append(button('Index added channels',()=>startJob('upgrade',{source:s.id})))
    const relink=button('Relink',async()=>{
      const [path]=await choose('relink')
      if(path){await api('relink',{source:s.id,path});await refresh();toast('Identical file linked')}
    })
    const remove=button('Delete index',async()=>{
      if(await dialog('Delete the index for '+s.name+'?','The original file, saved rules and exported clips will stay in place.',null,'Delete index')){
        await api('delete',{source:s.id})
        filter=''
        clearVideo($player)
        current=null;$('review').hidden=true
        for(const id of ['results','answer','coverage','chapters','reply','ranked'])$(id).replaceChildren()
        await refresh()
      }
    },'quiet')
    root.append(relink,remove)
    $('files').append(root)
  }
  if(!info.sources.length)$('files').append(el('p','','No videos in this project.'))
  $('modelList').replaceChildren()
  const names={signal:['Signal analysis','Tone, flash, motion, color and frame examples'],speech:['Whisper Tiny English','Speech in four-second windows'],
    scene:['CLIP ViT-B/32','Visual descriptions and action candidates'],text:['RapidOCR','On-screen text'],object:['YOLOX-S','80 object labels'],sound:['CED Tiny','Environmental sounds']}
  for(const [key,[name,desc]] of Object.entries(names)){
    const part=el('div','model')
    part.append(row(name,desc),el('span','time',key==='signal'||info.models.includes(key)?'Ready':'Unavailable'))
    $('modelList').append(part)
  }
}
$('setup').onclick=async()=>{
  if(await dialog('Install local models?','Download about 340 MB of public weights. Restart indexing for existing videos to include new channels.',null,'Set up models'))await startJob('setup')
}
async function localLink(withRule){
  let url=native?(await api('local_link')).url:location.origin+'/#'+token
  if(withRule){
    const data=await api('handoff',{rule,mode:$('captureMode').value,source:$('replaySource').value,
      audio:$('mic').checked,retain:Number($('retain').value)})
    url+='&rule='+data.key
    invalidate()
  }
  watchBrowser=true
  $('linkHint').textContent=withRule?'Paste this link into a browser on this computer within two minutes. Preview your rule there and start when ready.':
    'Open the link on this computer. For the API, use the address before /# and the bearer token after it.'
  $('linkValue').value=url
  $('localLink').showModal()
  $('linkValue').select()
}
$('handoff').onclick=()=>localLink(true)
$('connect').onclick=()=>localLink(false)
$('linkDone').onclick=()=>$('localLink').close()
$('localLink').onclose=()=>{$('linkValue').value=''}
$('copyLink').onclick=async()=>{
  $('linkValue').select()
  try{
    if(navigator.clipboard?.writeText)await navigator.clipboard.writeText($('linkValue').value)
    else if(!document.execCommand('copy'))throw Error('Copy the selected link')
    $('localLink').close();toast('Private link copied')
  }catch{$('linkHint').textContent='Use the system Copy command on the selected address.';$('linkValue').select()}
}
$('align').onclick=async()=>{
  const left=$('left').value,right=$('right').value
  if(!left||!right||left===right)return toast('Choose two different indexed videos.',true)
  $('finding').textContent='Aligning visual landmarks…'
  const result=await api('compare',{left,right})
  const witness=result.divergence?.first
  $('finding').textContent=result.reason+(witness?' · '+clock(witness.a)+' and '+clock(witness.b)+
    ' · '+result.divergence.support+' distinct times per run':'')
  if(result.strides?.some(step=>step>1))$('finding').append(el('p','hint','Compared every '+result.strides[0]+' and '+result.strides[1]+' keyframes. Short changes may be missed.'))
  $('pair').hidden=$('pathLabel').hidden=!result.path.length
  $('anchors').replaceChildren()
  if(!result.path.length)return
  clearVideo($('a'));clearVideo($('b'))
  const sync=idx=>{
    $('path').value=idx
    for(const key of ['a','b']){
      const t=result.path[idx][key]
      seek($(key),'media',key==='a'?left:right,t).catch(fail)
      $('t'+key).textContent=clock(t)
    }
  }
  $('path').max=result.path.length-1
  $('path').oninput=()=>sync(Number($('path').value))
  const idx=witness?result.path.findIndex(p=>p.a===witness.a&&p.b===witness.b):0
  sync(idx)
  if(witness){
    for(const [key,label] of [['shared','Shared point'],['first','First supported change'],['through','Confirmed through']]){
      const at=result.divergence[key]
      const index=result.path.findIndex(p=>p.a===at.a&&p.b===at.b)
      $('anchors').append(button(label,()=>sync(index)))
    }
  }
}
function liveMode(active) {
  $('live-config').hidden=active
  $('stop').hidden=!active
  $('globalStop').hidden=!active||view==='live'
  if(active)$('globalStop').textContent=plan?.mode==='replay'?'Stop replay':plan?.mode==='screen'?'Stop screen capture':'Stop camera'
  for(const form of $('editor').querySelectorAll('input,select,button'))form.disabled=active
  if(!active)invalidate()
}
function paintLive(r,announceEvents=true){
  if(!r)return
  const stats=$('stats')
  stats.replaceChildren(el('h3','',(r.done?'Stopped':'Monitoring')+' · '+r.alerts+' alerts · '+clock(r.through_ms)),
    el('p','time','Backlog '+r.backlog_ms+' ms · queue '+r.queue+' · '+r.gap_count+' gaps · '+secs(r.dropped_ms)+' missing'),
    el('p','hint','Retaining '+r.retained+' of '+r.retention+' clips · buffer '+secs(r.ring_ms)+' · '+r.writing+' writes pending'))
  if(r.gaps.length)stats.append(el('p','hint',r.gaps.slice(-3).map(g=>clock(g.start)+' '+g.reason).join(' · ')))
  if(r.evidence_errors)stats.append(el('p','',r.evidence_errors+' evidence writes failed. Check individual clip status.'))
  if(session!==r.source){
    session=r.source
    const seen=native?null:sessionStorage.getItem('event-lens-notice')
    lastAlerts=seen?.startsWith(session+'/')?Number(seen.split('/')[1]):0
  }
  if(r.alerts>lastAlerts){
    if(!announceEvents){lastAlerts=r.alerts;return}
    const unseen=r.notices.filter(alert=>alert.sequence>lastAlerts)
    const extra=r.alerts-lastAlerts-unseen.length
    const announce=text=>{
      const note=el('div','notice',text)
      $('notices').append(note)
      setTimeout(()=>note.remove(),5000)
    }
    if(extra>0)announce(extra+' earlier alerts since the last update')
    for(const alert of unseen)announce('Event '+alert.sequence+' · '+clock(alert.start))
    lastAlerts=r.alerts
    if(!native)sessionStorage.setItem('event-lens-notice',session+'/'+lastAlerts)
    recordings()
  }
}
async function recordings(){
  const list=await api('recordings')
  const target=$('events');target.replaceChildren()
  for(const item of list){
    const b=button('',async()=>{
      if(!item.playable)return
      clearVideo($('clipPlayer'))
      $('clipPlayer').hidden=false
      await seek($('clipPlayer'),'clip',item.id,0,true)
    },'record')
    b.append(icon('play'),row(item.rule+' · '+clock(item.start),item.state+' · '+secs(item.play_to-item.play_from)+' retained · decision '+clock(item.decision)))
    b.disabled=!item.playable
    target.append(b)
  }
  if(!list.length)target.append(el('p','','Clips will appear here after the first alert.'))
}
$('captureMode').onchange=()=>{
  invalidate()
  $('replayLabel').hidden=$('captureMode').value!=='replay'
  $('microphone').hidden=!$('replayLabel').hidden
}
for(const id of ['mic','retain','replaySource'])$(id).oninput=invalidate
$('preview').onclick=async()=>{
  invalidate()
  const version=previewVersion, requested=performance.now()
  const mode=$('captureMode').value
  const source=$('replaySource').value
  if(mode==='replay'&&!source)return toast('Add a video or try the sample first.',true)
  const result=await api('preview',{rule,mode,audio:$('mic').checked,source,retain:Number($('retain').value)})
  if(version!==previewVersion)return
  plan={...result,validUntil:requested+600000}
  const summary=$('plan')
  summary.replaceChildren(el('h3','',plan.summary),
    el('p','',secs(rule.min_ms)+' to '+secs(rule.within_ms)+' apart · '+secs(rule.pre_ms)+' before and '+secs(rule.post_ms)+' after'),
    el('p','',rule.exclude.length?'Exclude '+rule.exclude.map(t=>t.lane+' · '+t.text).join(', '):'No exclusions'),
    el('p','hint','Keep the latest '+plan.retain+' clips across sessions · '+secs(plan.buffer_ms)+' buffer · '+(plan.audio?(mode==='replay'?'recorded audio':'microphone'):'video only')))
  if(plan.removed_on_start)summary.append(el('p','','Starting will permanently remove '+plan.removed_on_start+' older clips. Increase the limit to keep them.'))
  if(!plan.ready)summary.append(el('p','','Unavailable inputs · '+plan.missing.join(', ')))
  else if(plan.partial.length)summary.append(el('p','','Limited description search · unavailable '+plan.partial.join(', ')))
  const capability=mode==='camera'?'getUserMedia':'getDisplayMedia'
  if(mode!=='replay'&&!navigator.mediaDevices?.[capability]){
    plan.ready=false
    summary.append(el('p','','Device access is unavailable here. Choose Use in a browser, then preview again in the browser.'))
  }
  summary.hidden=false
  $('go').hidden=!plan.ready
  $('go').textContent=mode==='replay'?'Start replay':mode==='camera'?'Start camera':'Choose screen and start'
}
$('go').onclick=async()=>{
  if(!plan?.ready||openingCapture||stopCapture)return
  if(performance.now()>=plan.validUntil){
    invalidate()
    return toast('Preview the rule again before starting.',true)
  }
  $('go').hidden=true
  liveMode(true)
  try{
    if(plan.mode==='replay')await startJob('start',{preview:plan.preview,confirmed:true})
    else {
      openingCapture=new AbortController()
      stopCapture=await capture(plan,api,paintLive,e=>{
        stopCapture=null;liveMode(false);fail(e);recordings();refresh()
      },openingCapture.signal)
    }
  }catch(e){
    liveMode(false)
    if(e.name!=='AbortError')throw e
    toast('Capture cancelled.')
  }finally{
    openingCapture=null
    $('stop').disabled=false
  }
}
$('globalStop').onclick=()=>$('stop').click()
$('stop').onclick=async()=>{
  if(openingCapture){
    openingCapture.abort()
    $('stop').disabled=true
    return toast('Capture cancelled. Dismiss the device prompt if it is still open.')
  }
  if(stopCapture){await stopCapture();stopCapture=null}
  else await api('stop')
  await refresh()
  liveMode(false)
  recordings()
}
$('purge').onclick=async()=>{
  if(await dialog('Delete retained evidence?','Remove the alert clips and event records from this project.',null,'Delete clips')){
    clearVideo($('clipPlayer'));$('clipPlayer').hidden=true
    await api('purge');await recordings();$('stats').replaceChildren()
  }
}
async function startJob(op,obj={}){
  const result=await api(op,obj)
  latestJob=result.kind
  await refresh()
}
async function refresh(){
  const state=await api('status')
  info=state
  drawSide();settings()
  const job=state.job,p=job.progress||{}
  busy=job.busy
  $('job').hidden=!busy
  if(busy){
    latestJob=job.kind
    $('job').querySelector('span').textContent=job.kind==='setup'?'Setting up '+(p.model||'models'):
      job.kind==='replay'?'Playing saved stream':(p.name||'Indexing')+' · '+clock(p.through||0)
    $('pause').hidden=['setup','replay'].includes(job.kind)
    const progress=$('job').querySelector('progress')
    if(p.duration)progress.value=(p.through||0)/p.duration
    else progress.removeAttribute('value')
    if(job.kind==='replay'&&p.source)paintLive(p)
  }else if(latestJob){
    const done=latestJob;latestJob=null
    if(job.error)fail(Error(job.error))
    if(done==='replay'){liveMode(false);paintLive(state.live);recordings()}
    if(done==='setup'){
      const errs=Object.keys(job.result?.errors||{})
      toast(errs.length?'Unavailable models · '+errs.join(', '):'Model setup complete',!!errs.length)
    }
    if(!job.error&&['demo','index','resume'].includes(done)){
      filter=done==='demo'?job.result:''
      drawSide();await search()
    }
  }else if(state.live)paintLive(state.live,!remote)
}
setInterval(async()=>{
  if(polling)return
  polling=true
  try{
    if(watchBrowser&&!busy&&!openingCapture&&!stopCapture){
      const external=await api('device')
      if(external.source){
        if(!remote){remote=true;liveMode(true);$('globalStop').textContent='Stop browser capture'}
        paintLive(external,false)
      }else if(remote){
        liveMode(false)
        await refresh();await recordings()
        remote=false
      }
    }
    if(busy||latestJob)await refresh()
    if(view==='live'&&(busy||stopCapture||remote))await recordings()
  }catch(e){fail(e)}finally{polling=false}
},900)
window.addEventListener('pagehide',()=>{openingCapture?.abort();stopCapture?.()})
document.addEventListener('keydown',e=>{
  if((e.metaKey||e.ctrlKey)&&e.key==='k'){e.preventDefault();navigate('search');$('query').focus()}
})
drawRule()
await refresh()
if(linkCode){
  const linked=await api('receive',{key:linkCode})
  drawRule(linked.rule)
  $('captureMode').value=linked.mode
  $('captureMode').onchange()
  $('mic').checked=linked.audio
  $('retain').value=linked.retain
  if(linked.source)$('replaySource').value=linked.source
  navigate('live')
  toast('Rule received. Preview before starting.')
}else if(info.sources.length&&!busy)await search()
