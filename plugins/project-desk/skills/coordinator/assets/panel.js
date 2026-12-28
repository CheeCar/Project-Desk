'use strict'
const $ = id => document.getElementById(id)
let key = ''
function takeTicket(){
  const value=location.hash.slice(1)
  if(value)history.replaceState(null,'',location.pathname)
  return value
}
let ticket=takeTicket()
const entryPage={origin:location.origin,path:location.pathname,session:document.documentElement?.dataset?.deskSession,
  build:document.documentElement?.dataset?.deskBuild}
window.addEventListener('error',e=>{
  if(e.target instanceof HTMLScriptElement)console.error('Overview script unavailable',e.target.getAttribute('src'))
  else if(e.filename)console.error('Overview script error',e.filename.split('/').at(-1),e.lineno,e.message)
},true)
const names = {
  get waiting(){return deskMessage('panel.awaiting_your_decision')},get review(){return deskMessage('shell.in_review')},
  get working(){return deskMessage('chat.in_progress')},get queued(){return deskMessage('panel.backlog')},get done(){return deskMessage('failure.completed')}
}
const glyphs = {
  plan:'M4 4h16v16H4zM8 9l1.5 1.5L12 7.5M14 9h3M8 15h1M12 15h5',
  bell:'M5 10a7 7 0 1 1 14 0c0 6 2 6 2 7H3c0-1 2-1 2-7M10 20a2.3 2.3 0 0 0 4 0',
  panelLeft:'M4 3h16q2 0 2 2v14q0 2-2 2H4q-2 0-2-2V5q0-2 2-2ZM9 3v18m8-12-3 3 3 3',
  more:'M5 12h.1M12 12h.1M19 12h.1',
  remove:'M4 12h16M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0',
  trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  stop:'M6 6h12v12H6z',steer:'M5 19v-6a5 5 0 0 1 5-5h9m-5-5 5 5-5 5',
  pin:'M14 3l7 7-3 1-4 5v4L4 10h4l5-4 1-3ZM9 15l-6 6',
  send:'M12 20V4M5 11l7-7 7 7',
  idle:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0',
  folder:'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18',
  history:'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2',
  archive:'M3 4h18v4H3zM5 8v11h14V8M10 12h4',
  chain:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
  check:'M5 12l4 4L19 6',
  shield:'M12 3l8 3v5q0 6-8 10-8-4-8-10V6ZM9 12l2 2 4-5',
  refresh:'M20 10a8 8 0 1 0-2 8 M20 4v6h-6',
  search:'M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0',
  close:'M6 6l12 12M18 6 6 18',plus:'M12 5v14M5 12h14',next:'M9 6l6 6-6 6',down:'M6 9l6 6 6-6',
  back:'M19 12H5m6-6-6 6 6 6',out:'M5 19 19 5M6 5h13v13',
  done:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',
  waiting:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v6m0 3v.3',
  working:'M12 3a9 9 0 1 0 9 9M12 7v5l3 2',
  review:'M2 12q10-15 20 0-10 15-20 0M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  queued:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0',
  file:'M6 2h8l5 5v15H5V2h1M14 2v6h5M9 12h6m-6 4h5',
  copy:'M9 8h12v13H9zM15 4V2H3v13h2',
  chat:'M21 5v11a2 2 0 0 1-2 2H9l-6 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2M7 8h10M7 12h6'
}
function icon(k){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  for(const [a,b] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.75,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true',class:k}))svg.setAttribute(a,b)
  const p=document.createElementNS(svg.namespaceURI,'path')
  p.setAttribute('d',glyphs[k]);svg.append(p);return svg
}
function el(tag,cls,...children){
  const x=document.createElement(tag); x.className=cls
  x.append(...children.filter(v=>v!=null));return x
}
function btn(cls,fn,...kids){const b=el('button',cls,...kids);b.type='button';b.onclick=fn;return b}
function link(id,title,cls='link'){
  if(!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id))return el('span','')
  const a=el('a',cls,title,icon('out'));a.href='codex://threads/'+id;return a
}
const when = s => {
  const d=new Date(s.replace(' ','T')+'Z')
  return d.toDateString()===new Date().toDateString()?d.toLocaleTimeString(deskLocale,{hour:'2-digit',minute:'2-digit'}):d.toLocaleDateString(deskLocale,{month:'short',day:'numeric'})
}
const time = s => {
  const t=el('time','',when(s));t.title=new Date(s.replace(' ','T')+'Z').toLocaleString(deskLocale);return t
}
const grow=()=>el('span','grow')
const list=$('list'), detail=$('detail'), dialog=$('dialog')
const tabs=['threads','tasks','context']
const folded=new Set(['resolved','past','archived'])
const foldedKey='folded:'+location.pathname
try{const a=JSON.parse(localStorage.getItem(foldedKey+'-041'));if(Array.isArray(a)){folded.clear();a.forEach(s=>folded.add(s))}}catch{}
function saveFolds(){
  try{localStorage.setItem(foldedKey+'-041',JSON.stringify([...folded]))}catch{}
}
let data, tab='threads', stack=[], signature='', toastTimer, storageKey, refreshing=false, connected=false
let lastFocus=null, turn=0, checkChat=null, snapshotLocale
// Native dialogs normally restore focus. A refresh can remove the opener
// while a nested sheet is visible. Stay in the top sheet if that happens.
const modalOpeners=new Map()
// Browsers can make a second native cancel event noncancelable. Consume
// Escape before that default action. Send one cancelable request through
// the top dialog's own guards, including any in-flight operation locks.
function escapeDialog(e){
  if(e.key!=='Escape'||e.defaultPrevented)return
  const top=[...modalOpeners.keys()].reverse().find(layer=>layer.open)
  const box=e.target.closest?.('dialog[open]')||top
  if(!box||top&&box!==top)return
  e.stopImmediatePropagation()
  if(e.isComposing||e.keyCode===229)return
  e.preventDefault()
  if(e.repeat)return
  if(box.dispatchEvent(new Event('cancel',{cancelable:true}))&&box.open)box.close()
}
document.addEventListener('keydown',escapeDialog,true)
document.addEventListener('beforetoggle',e=>{
  if(e.target===dialog&&e.newState==='closed')clearEntry()
  if(e.target.tagName!=='DIALOG'||e.newState!=='open')return
  modalOpeners.delete(e.target)
  modalOpeners.set(e.target,document.activeElement)
},true)
document.addEventListener('close',e=>{
  const box=e.target
  if(!modalOpeners.has(box)||box.open)return
  const opener=modalOpeners.get(box)
  modalOpeners.delete(box)
  if(retired||box===dialog||document.activeElement!==document.body)return
  const top=[...modalOpeners.keys()].reverse().find(layer=>layer.open)
  if(opener?.isConnected&&opener!==document.body&&!opener.disabled&&(!top||top.contains(opener)))opener.focus()
  if(document.activeElement!==document.body)return
  if(top)top.querySelector('[aria-selected="true"],button:not(:disabled)')?.focus()
  else $(connected?tab:'status').focus()
},true)
function notice(text,action){
  $('toast').hidden=false
  $('toast').textContent=text
  if(typeof action==='function')$('toast').append(btn('da-open',()=>{
    $('toast').hidden=true
    action()
  },deskMessage('panel.view_summary')))
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,action?7000:3200)
}
let retired=false
let guarded=false,serviceTimer,connectionEpoch=0,priorEditor=false
function dispatchOff(){return data?.environment?.enabled===false}
function backgroundNote(text){
  if(text===sourceText('native.panel.backgroundNote'))
    return deskMessage('panel.unverified_threads')
  if(text===sourceText('native.panel.backgroundNote_2'))
    return deskMessage('panel.write_blocked')
  if(text===sourceText('native.panel.backgroundNote_3'))
    return deskMessage('panel.background_incomplete')
  return text
}
function projectLocked(){return !!data?.lifecycle&&data.lifecycle.state!=='active'}
function coordinatorView(board=data){return board?.setup?board.canIntake===true:board?.settings?.canEdit===true}
function roleName(board=data){return coordinatorView(board)?deskMessage('activity.coordinator'):deskMessage('panel.basic_collaboration')}
function coordinatorOnly(){return deskMessage('panel.only_the_current_project_coordinator_can_do')}
async function projectApplied(result){
  window.deskResults?.close()
  window.deskSuggestions?.close()
  const inSettings=deskSettings.isOpen()
  deskEnvironment.close();deskContext.close();deskPulls.close(true);deskSettings.close(true);deskCalendar.close(true);deskActivity.close();window.deskAttention?.close();window.deskFailure?.close()
  if(result.deleted){
    retired=true;turn++;connected=false;key='';data=null;signature='';checkChat=null;stack=[];views.clear()
    try{localStorage.removeItem(storageKey);sessionStorage.removeItem(storageKey)}catch{}
    clearTimeout(toastTimer)
    document.title=deskMessage('panel.deleted')+' · Project Desk'
    document.body.replaceChildren(el('div','blank',icon('folder'),el('strong','',deskMessage('panel.local_project_deleted')),
      el('p','small',result.notice),el('p','small',deskMessage('panel.you_can_close_this_tab_now'))))
    return
  }
  await refresh(false,true,true)
  if(connected){
    notice(result.notice)
    if(inSettings)deskSettings.open(result.state==='archived'?'general':'advanced')
  }
}
async function api(op,more={},token=key,uploads=null){
  if(retired)throw Error(deskMessage('panel.this_panel_is_closed'))
  if(op!=='pair'&&(!token||token!==key))throw Error(deskMessage('panel.session_expired_please_reconnect'))
  if(op!=='pair'&&op!=='snapshot'&&op!=='overview-view'&&!coordinatorView()&&!data?.basicActions?.includes(op))
    throw Error(coordinatorOnly())
  if(projectLocked()&&!['system-events','decision-page','overview-view','keep-read','keep-history','keep-version','backup-list','backup-create','backup-preview','backup-apply','environment-conditions','environment-inspect','environment-compat','environment-export','environment-choices','environment-records','environment-cloud-list','environment-cloud-show','git-stop','pair','snapshot','conversation','watch','preview','settings-read','intake-read',
      'thread-exchanges','library-preview','library-list','library-storage','library-health','result-preview','memory-history','usage-report','context-usage','candidates','interrupt','withdraw','alert-read','context-read',
      'project-preview','project-apply','project-diagnose','service-control','sidechat-watch','sidechat-stop'].includes(op)
      &&!(op==='decide-request'&&more.action==='deny')&&!(['wake','lead-wake','pair-wake','report-wake','thread-lifecycle'].includes(op)&&more.action==='stop')
      &&!(op==='quota-control'&&more.action==='dismiss'))throw Error(deskMessage('panel.resume_the_project_first'))
  const timeout=uploads||op.startsWith('git-')?210000:op.startsWith('lead-')||op.startsWith('takeover-')||op.startsWith('backup-')?99000:
    ['environment-inspect','library-pick','library-reconnect-preview','library-batch','usage-report','context-usage','project-diagnose','project-apply','context-apply','context-save','successor-start','reopen-thread','resolve-thread','sidebar-retry'].includes(op)?99000:
    ['send','new-thread','launch','launch-reviewed','remind','batch-create','intake-apply'].includes(op)?39000:22000
  const request={...more,op}
  const libraryFiles=uploads&&op==='library-batch'
  const body=libraryFiles?deskLibrary.uploadBody(request,uploads):uploads?deskComposer.uploadBody(request,uploads):JSON.stringify(request)
  // A transfer can keep making progress well past the ordinary request timeout.
  // The service limits idle reads and concurrent uploads.
  const transfer=op==='library-batch'||op==='library-save'||op==='library-preview'||op==='library-health'||op.startsWith('backup-')
  const res=await fetch('/api',{method:'POST',headers:{'Content-Type':libraryFiles?'application/x-project-desk-library':uploads?'application/octet-stream':'application/json','X-Desk-Token':token,
    ...deskLocaleHeaders()},
    body,signal:transfer?undefined:AbortSignal.timeout(timeout),redirect:'error'})
  const r=deskPresent(await res.json())
  if(op!=='pair'&&token!==key)throw Error(deskMessage('panel.session_changed_check_the_latest_status'))
  if(!res.ok){
    if(op!=='pair'&&(res.status===403||new RegExp("^("+escapeWords(sourceText('native.panel.api'))+"("+escapeWords(sourceText('chat.changes'))+"|"+escapeWords(sourceText('native.panel.api_2'))+"|"+escapeWords(sourceText('attention.handoff'))+")|"+escapeWords(sourceText('lead-handoff.coordinator_transferred'))+"|Coordinator "+escapeWords(sourceText('native.panel.api_3'))+"|"+escapeWords(sourceText('native.panel.api_4'))+")").test(r.error))){
      const expired=deskMessage('panel.session_expired_reopen_overview_from_the_current')
      try{
        if(sessionStorage.getItem(storageKey)===token)sessionStorage.removeItem(storageKey)
        if(localStorage.getItem(storageKey)===token)localStorage.removeItem(storageKey)
      }catch{}
      key='';needsPair=true;turn++;refreshing=false;$('project').setAttribute('aria-busy','false')
      offline(expired)
      if(res.status===403)window.deskContinuity?.check(connectionEpoch)
      throw Object.assign(Error(expired),{httpStatus:res.status})
    }
    if(r.error===sourceText('native.panel.api_5'))throw Error(coordinatorOnly())
    const msg=deskDisplay(r,'error')||deskMessage('panel.reopen_overview')
    throw Object.assign(Error(['launch','new-thread','launch-reviewed','bind','unbind','batch-control','candidates'].includes(op)?deskContext.systemText(msg):msg),
      {original:r.error,httpStatus:res.status,sendTicket:op==='send'&&res.status===400?r.sendTicket:undefined})
  }
  return r
}
function offline(message,recover=false){
  suspendEntry()
  if(!retired&&data)window.deskContinuity?.retain(data)
  window.deskKeep?.disconnect()
  clearTimeout(serviceTimer)
  const epoch=++connectionEpoch
  const resume=guarded&&!!key&&!!storageKey&&recover
  if(data)priorEditor=coordinatorView()
  if(data&&key)reconnectStack=stack.slice()
  if(!key)reconnectStack=null
  const retained=reconnectStack||[]
  window.deskResults?.close()
  if(retired)return
  window.deskAway?.disconnect()
  window.deskSystemAlerts?.disconnect()
  $('toast').hidden=true
  window.deskSuggestions?.close()
  window.leadHandoff?.close()
  deskSideChat.close()
  $('threadMenu').close()
  deskEnvironment.close();deskContext.close();deskPulls.close(true);deskLifecycle.close();$('projectState').hidden=true
  deskSettings.close(true)
  deskCalendar.close(true)
  deskActivity.close();window.deskAttention?.close();window.deskFailure?.close()
  $('alerts').disabled=$('slots').hidden=true
  $('settings').disabled=true
  deskLibrary.reset()
  list.classList.remove('library-active')
  dialog.close()
  $('start').close()
  $('coordination').close()
  $('toggleList').hidden=true
  list.classList.remove('list-folded')
  connected=false
  checkChat=null
  $('status').className='offline'
  $('status').textContent=deskMessage('panel.disconnected')
  $('error').hidden=false
  $('error').textContent=message
  $('create').disabled=true
  $('lead').replaceChildren()
  data=null;signature='';stack=[]
  detail.hidden=true;detail.replaceChildren()
  const note=el('div','empty',deskMessage(needsPair&&window.deskContinuity?.waiting()?
    'resume.verify_here':'panel.if_the_service_is_unavailable_type_open'))
  if(reconnectStack)$('error').append(' ',deskMessage('panel.recovery_drafts'))
  const retry=btn('action',()=>{
    if(epoch!==connectionEpoch||retired||connected)return
    return resume?probe():connect()
  },needsPair?deskMessage('panel.pair_again'):deskMessage('panel.reconnect'))
  list.replaceChildren(note,retry)
  if(!resume)return
  const session=storageKey,credential=key
  let attempts=0
  const current=()=>connectionEpoch===epoch&&!retired&&!connected&&key===credential&&storageKey===session
  function schedule(){
    if(!current())return
    note.textContent=deskMessage('panel.waiting_for_this_project_s_panel_no')
    clearTimeout(serviceTimer)
    serviceTimer=setTimeout(probe,Math.min(15000,750*2**Math.min(attempts++,5)))
  }
  async function probe(){
    if(!current()||retry.disabled)return
    clearTimeout(serviceTimer)
    retry.disabled=true
    try{
      const response=await fetch('/session',{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(4000)})
      const info=await response.json()
      if(!current())return
      if(!response.ok||!info.guarded||'project-desk-'+info.session!==session){
        if(response.ok&&!info.recovery&&window.deskContinuity?.paired(info)){
          await refresh(false,true,true)
          return
        }
        key='';guarded=false;needsPair=true
        offline(deskMessage('panel.service_or_project_changed_reopen_overview_from'))
        return
      }
      if(info.recovery==='failed'){
        note.textContent=deskMessage('panel.repeated_exits_paused_recovery_check_the_exit')
        if(Number.isInteger(info.exitCode))note.textContent+=deskMessage('panel.last_exit_code')+info.exitCode
        if(priorEditor){
          const restart=btn('action',async()=>{
            if(!current()||restart.disabled)return
            restart.disabled=true
            try{
              const r=await fetch('/api',{method:'POST',redirect:'error',signal:AbortSignal.timeout(5000),
                headers:{'Content-Type':'application/json','X-Desk-Token':credential},
                body:JSON.stringify({op:'service-control',action:'restart'})})
              if(!r.ok)throw Error()
              if(current()){list.replaceChildren(note,retry);schedule()}
            }catch{if(current())note.textContent=deskMessage('panel.restart_unconfirmed_reconnect_to_verify')}
          },deskMessage('lifecycle.restart_panel'))
          list.replaceChildren(note,retry,restart)
        }
        return
      }
      if(info.recovery)return schedule()
      stack=retained
      await refresh(false,true)
    }catch{schedule()}
    finally{retry.disabled=false}
  }
  schedule()
}
// Before pairing, only the read-only session lookup can be retried. A click
// and the timer share one attempt, deadline and page-local copy of the code.
let opening=null,needsPair=false,reconnectStack=null
const lookupLimit=3,lookupWindow=15000
// Do not retain a consumed PIN or fragment. A repeat visit to the same
// fragment in this tab is also a duplicate during the server's ticket TTL.
const attemptedPairs=new Set()
function rememberAttempt(digest){
  attemptedPairs.add(digest)
  setTimeout(()=>attemptedPairs.delete(digest),180000)
}
function clearOpening(){
  if(!opening)return
  clearTimeout(opening.timer)
  clearTimeout(opening.expiry)
  opening.code=''
  opening=null
}
function connect(code=''){
  if(retired)return
  if(opening&&(!code||opening.code===code))return opening.retry?.()
  if(!code&&needsPair){
    if(!dialog.open)pairDialog()
    return
  }
  clearOpening()
  clearTimeout(serviceTimer)
  const previous=key,retained=reconnectStack||stack.slice()
  needsPair=false
  if(code&&(key||data)){
    key='';turn++;refreshing=false
    offline(deskMessage('panel.switching_sessions'))
  }
  let epoch=++connectionEpoch
  const request=opening={code,attempts:0,deadline:Date.now()+lookupWindow}
  code=''
  const current=()=>opening===request&&epoch===connectionEpoch&&!retired
  const samePage=()=>location.origin===entryPage.origin&&location.pathname===entryPage.path&&!location.hash&&
    (!storageKey||storageKey==='project-desk-'+entryPage.session)
  const changed=deskMessage('panel.the_project_or_session_changed_reopen_overview')
  const expired=deskMessage('panel.could_not_verify_the_session_in_time')
  function stop(message){
    if(!current())return
    clearOpening()
    needsPair=true
    key=''
    offline(message)
  }
  function timeout(){
    if(!current())return
    if(request.code)return stop(expired)
    clearOpening()
    offline(deskMessage('panel.connection_failed_reopen_overview_from_the_main'))
  }
  function wait(){
    if(!current())return
    if(!samePage())return stop(changed)
    if(request.attempts>=lookupLimit||Date.now()>=request.deadline)return timeout()
    offline(deskMessage('panel.retrying_the_session_check'))
    epoch=connectionEpoch
    request.retry=lookup
    request.timer=setTimeout(()=>request.retry?.(),750*request.attempts)
  }
  async function lookup(){
    if(!current())return
    request.retry=null
    clearTimeout(request.timer)
    if(!samePage())return stop(changed)
    if(Date.now()>=request.deadline)return timeout()
    request.attempts++
    let res,info
    try{
      res=await fetch('/session',{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(4500)})
      if(!current())return
      if(!res.ok&&res.status<500)return stop(changed)
      info=await res.json()
    }catch{return wait()}
    if(!current())return
    if(!samePage()||!entryPage.session)return stop(changed)
    if(info?.session&&info.session!==entryPage.session){
      // A replacement service needs a fresh, explicit pairing in a tab that
      // already verified this board. Never redirect a first-open ticket.
      if(!request.code||!res.ok||info.recovery||!window.deskContinuity?.waiting()||
          !/^[a-f0-9]{32}$/.test(info.session))return stop(changed)
      entryPage.session=info.session
      storageKey=undefined
    }
    if(!res.ok||!info?.session||(request.code&&info.recovery))return wait()
    if(Date.now()>=request.deadline)return timeout()
    guarded=info.guarded===true
    storageKey='project-desk-'+info.session
    let basic='',returning=false
    if(!request.code&&guarded){
      let value
      try{value=sessionStorage.getItem(storageKey)}catch{}
      if(value?.startsWith('once:')){
        if(info.recovery)return wait()
        if(!/^once:[A-Za-z0-9_-]{43}$/.test(value))return stop(changed)
        request.code=value.slice(5)
        returning=true
      }
    }
    if(request.code){
      const manual=/^\d{9}$/.test(request.code)
      const invalid=deskMessage('panel.this_link_or_code_was_used_or')
      const bytes=new TextEncoder().encode(request.code)
      let digest
      try{digest=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)).join('-')}
      catch{return stop(deskMessage('panel.cannot_verify_pairing_reopen_overview'))}
      finally{bytes.fill(0)}
      if(!current())return
      if(!samePage())return stop(changed)
      if(Date.now()>=request.deadline)return timeout()
      if(attemptedPairs.has(digest))return stop(invalid)
      clearTimeout(request.expiry)
      rememberAttempt(digest)
      try{
        if(returning){
          if(sessionStorage.getItem(storageKey)!=='once:'+request.code)return stop(changed)
          sessionStorage.setItem(storageKey,'once:spent')
        }
        const reply=api('pair',returning?{session:info.session,returnToTab:true}:{session:info.session},request.code)
        request.code=''
        const pair=await reply
        if(!current())return
        if(!samePage())return stop(changed)
        if(typeof pair?.key!=='string'||!pair.key||typeof pair.basicKey!=='string'||!pair.basicKey||
           pair.canEdit!==(!manual)||manual!==(pair.key===pair.basicKey))throw Error()
        key=pair.key;basic=pair.basicKey
        try{
          if(pair.canEdit)sessionStorage.setItem(storageKey,pair.tabReceipt?'once:'+pair.tabReceipt:key)
          else sessionStorage.removeItem(storageKey)
        }catch{}
      }catch(e){
        return stop(e?.httpStatus===403?invalid:
          deskMessage('panel.pairing_was_not_confirmed_no_retry_was'))
      }
    }else{
      let saved=''
      try{basic=localStorage.getItem(storageKey)||''}catch{}
      try{saved=sessionStorage.getItem(storageKey)||''}catch{}
      key=saved||basic
    }
    clearOpening()
    if(!data)priorEditor=!!key&&key!==basic
    if(previous&&key===previous)stack=retained
    if(!key){
      offline(deskMessage('panel.use_the_verification_code_from_this_project'))
      if(!dialog.open)pairDialog()
      return
    }
    try{
      for(const k of Object.keys(localStorage)){
        if(/^project-desk-[a-f0-9]{32}$/.test(k)&&k!==storageKey)localStorage.removeItem(k)
      }
      if(basic)localStorage.setItem(storageKey,basic)
    }catch{}
    await refresh(false,true)

  }
  request.expiry=setTimeout(timeout,lookupWindow)
  return lookup()
}
async function refresh(manual=false,force=false,verify=false){
  if(retired)return
  if(!key)return
  if(refreshing&&!manual&&!force)return
  const current=++turn
  refreshing=true
  $('project').setAttribute('aria-busy','true')
  let rendering=false
  try{
    const prior=data,locale=deskLocale
    const request={verify:manual||verify}
    const known=hasEventHistory(prior)?prior.eventsKey:null
    let next=await api('snapshot',known?{...request,eventsKey:known}:request)
    if(current!==turn||retired)return
    if(next.eventsUnchanged===true||(next.eventsKey||known)&&!Array.isArray(next.events)){
      if(next.eventsUnchanged===true&&known&&known===next.eventsKey&&prior===data&&
          sameSnapshotScope(prior,next)&&prior.away?.scope===next.away?.scope&&!next.setup&&!('events' in next)){
        next.events=prior.events
        delete next.eventsUnchanged
      }else{
        // Never splice a partial reply onto a different tab, identity or board.
        // Recover only this read, once, without a validator.
        next=await api('snapshot',request)
        if(current!==turn||retired)return
        if(!Array.isArray(next.events)||next.eventsUnchanged)throw Error('Incomplete snapshot')
      }
    }
    rendering=true
    const view=await window.deskContinuity?.prepare(next,()=>current===turn&&!retired)
    if(current!==turn||retired)return
    if(data&&data.away?.scope!==next.away?.scope)checkChat?.dismissHistory?.()
    if(data&&(!sameSnapshotScope(data,next)||activeEntry&&data.away?.scope!==next.away?.scope)){
      offline(deskMessage('panel.session_permissions_changed'))
    }
    connected=true
    serviceStatus(next)
    $('settings').disabled=!!next.setup
    $('error').hidden=true
    // The server's scoped digest already covers the entire ordered log.
    // Legacy services without a digest still get a full comparison.
    const s=JSON.stringify(hasEventHistory(next)?{...next,events:undefined}:next)
    const away=window.deskAway&&(s!==signature||window.deskAway.needsSync())?
      await window.deskAway.observe(next,()=>current===turn&&!retired):null
    if(current!==turn||retired)return
    // Display overlays are intentionally absent from the business signature.
    // Adopt the new locale's read even if all board fields are unchanged.
    if(s!==signature||snapshotLocale!==locale){
      reconnectStack=null
      if(!away?.quiet)deskActivity.notify(data,next)
      syncThreadViews(next);signature=s;data=next;snapshotLocale=locale
      view?.apply?.()
      render()
      view?.finish?.()
    }else if(away)deskActivity.sync()
    resumeEntry()
    window.deskAway?.remind(away)
    if(!next.upgradePending)window.deskThreadLifecycle?.sync(manual)
    window.deskSystemAlerts?.sync(manual||verify)
    window.deskServiceHealth?.sync()
    if(manual){
      if(tab==='context')deskLibrary.reload()
      if(checkChat)checkChat()
      notice(next.unverified?deskMessage('panel.thread_links_are_hidden_until_verification_succeeds'):
        deskMessage('panel.board_refreshed_and_project_threads_verified'))
    }
  }catch(e){
    if(current!==turn)return
    if(rendering){
      console.error('Overview render',e.name,e.message,e.stack?.split('\n').slice(1,4).join('\n'))
      offline(deskMessage('panel.connected_to_the_board_but_the_view'))
    }else offline(e.httpStatus&&e.httpStatus!==503?e.message:e.name==='TimeoutError'?deskMessage('panel.thread_verification_timed_out_please_reconnect'):
      deskMessage('panel.lost_connection_to_the_board_please_reconnect'),!e.httpStatus||e.httpStatus===503)
  }finally{
    if(current===turn){refreshing=false;$('project').setAttribute('aria-busy','false')}
  }
}
function hasEventHistory(board){
  return !board?.setup&&Array.isArray(board?.events)&&typeof board.eventsKey==='string'&&/^[a-f0-9]{64}$/.test(board.eventsKey)
}
function sameSnapshotScope(a,b){
  return a.root===b.root&&a.coordinator===b.coordinator&&coordinatorView(a)===coordinatorView(b)
}
const origins=new WeakMap()
const pageScope=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,coordinatorView()])
function serviceStatus(board){
  $('status').className=''
  $('status').replaceChildren(icon('shield'),deskMessage('panel.local_project')+' · v0.50.1')
  $('status').title=roleName(board)
}
function visit(item){
  const here=document.activeElement,from=here?.closest?.('[data-task-row],[data-worker-row],[data-file-row]')
  origins.set(item,{top:list.scrollTop,detail:detail.scrollTop,from:from?{...from.dataset}:null,focus:here})
  stack.push(item)
  render()
  detail.scrollTop=0
}
function back(){
  const last=stack.pop(),origin=origins.get(last)
  if(last?.returnView)return last.returnView()
  render()
  if(!origin)return
  list.scrollTop=origin.top;detail.scrollTop=origin.detail
  if(origin.focus?.isConnected&&origin.focus!==document.body)origin.focus.focus?.({preventScroll:true})
  else if(origin.from){
    const k=['taskRow','workerRow','fileRow'].find(key=>origin.from[key])
    const area=stack.length?detail:list
    const b=k&&[...area.querySelectorAll('button')].find(n=>n.dataset?.[k]===origin.from[k])
    if(b)b.focus({preventScroll:true})
    else {area.tabIndex=-1;area.focus?.({preventScroll:true})}
  }
}
const views = new Map()
// Return to a specific list instance, including nested task and thread visits.
function visitResult(item,resume){
  const before={tab,stack:stack.slice(),query:$('query').value,top:list.scrollTop,detail:detail.scrollTop,
    filter:taskFilter,scope:pageScope(),views:new Map(views)}
  let done=false
  const returnView=()=>{
    if(done||!connected||!data||before.scope!==pageScope())return
    done=true
    if(tab==='context')deskLibrary.leave()
    views.clear()
    for(const [key,value] of before.views)views.set(key,value)
    tab=before.tab;stack=before.stack;taskFilter=before.filter
    $('query').value=before.query;markTaskFilter()
    render()
    list.scrollTop=before.top;detail.scrollTop=before.detail
    resume()
  }
  if(item.file)return deskLibrary.fromTask(item.file,returnView)
  switchTo(item.task?'tasks':'threads',true)
  visit({...item,returnView})
}
function switchTo(name,reset=false){
  if(tab==='context')deskLibrary.leave()
  views.set(tab,{stack,query:$('query').value,top:list.scrollTop,detail:detail.scrollTop})
  const view=reset||tab===name?null:views.get(name)
  tab=name;stack=view?.stack||[]
  $('query').value=view?.query||''
  render();list.scrollTop=view?.top||0;detail.scrollTop=view?.detail||0
}
const byTime=(a,b)=>b.updated.localeCompare(a.updated)||b.id-a.id
function section(key,title,items,draw,glyph){
  const group=el('section','grouping '+key)
  const expanding=tab==='threads'&&($('findThread').value.trim()||$('scope').value!=='all')
  const folds=expanding?filterFolds:folded
  const toggle=btn('group',()=>{
    folds.has(key)?folds.delete(key):folds.add(key)
    if(!expanding)saveFolds()
    render()
  },glyph?icon(glyph):null,title,el('small','',String(items.length)),grow(),icon(folds.has(key)?'next':'down'))
  toggle.setAttribute('aria-expanded',String(!folds.has(key)))
  toggle.dataset.listGroup=key
  group.append(toggle)
  if(!folds.has(key)){
    if(key==='archived'||key==='resolved')group.append(el('div','small group-description',key==='archived'?
      deskMessage('panel.archived_in_codex_restore_a_thread_to'):
      data.sidebarLinked?deskMessage('panel.reading_history_keeps_the_group_unchanged_reopen'):
        deskMessage('panel.collapsed_here_only_the_codex_sidebar_stays')))
    group.append(...items.map(draw))
  }
  return group
}
// Only restore a keyboard position owned by this list. A task or thread
// may have moved to another group while the snapshot was in flight.
function replaceGroups(chunk){
  const focused=document.activeElement,top=list.scrollTop
  const group=focused?.dataset?.listGroup
  const restore=group&&list.dataset.view===tab&&list.contains(focused)&&
    !dialog.open&&!document.querySelector?.('dialog[open]')
  const prior=restore&&focused.getBoundingClientRect(),view=restore&&list.getBoundingClientRect()
  const visible=restore&&prior.bottom>view.top&&prior.top<view.bottom
  list.dataset.view=tab
  list.replaceChildren(chunk)
  if(!restore||document.activeElement!==focused&&document.activeElement!==document.body)return
  const controls=[...list.querySelectorAll('button')].filter(b=>!b.disabled&&b.dataset.listGroup)
  const kind=['workerRow','workerMenu','taskRow'].find(k=>focused.dataset[k])
  const row=kind&&controls.find(b=>b.dataset[kind]===focused.dataset[kind])
  const header=controls.find(b=>b.dataset.listGroup===group&&b.className==='group')
  const target=row||header||controls[0]||$(tab)
  target.focus({preventScroll:true})
  list.scrollTop=top
  // Scrolling away from a focused row is a deliberate reading position.
  if(visible&&target!==$(tab)){
    const bounds=list.getBoundingClientRect(),rect=target.getBoundingClientRect()
    if(rect.top<bounds.top)list.scrollTop+=rect.top-bounds.top
    else if(rect.bottom>bounds.bottom)list.scrollTop+=rect.bottom-bounds.bottom
  }
}
function taskOwner(t){
  if(t.nativeArchived)return deskMessage('panel.original_chat_archived')
  if(t.unavailable)return deskMessage('panel.link_unverified')
  if(!t.thread)return deskMessage('work.unknown')
  return (t.label||data.workers.find(w=>w.id===t.thread)?.label||deskMessage('panel.linked_thread'))+' · '+t.thread.slice(-6)
}
function taskRow(t,groupedState){
  const count=data.files.filter(f=>f.task===t.id).length
  const cap=el('span','caption',icon(t.thread?'chat':'idle'),el('bdi','ellipsis',taskOwner(t)))
  if(count)cap.append('·',icon('file'),String(count))
  cap.append(grow(),t.updated?time(t.updated):'—')
  const state=t.archived?stages.archived:names[t.state]
  const grouped=!t.archived&&groupedState===t.state
  const row=btn('row',()=>visit({task:t.id}),icon(t.state),el('span','body',
    el('span','line',el('small','task-id','#'+t.id),el('bdi','headline',t.title),grow(),
      grouped?null:el('span','task-status',state)),cap),icon('next'))
  if(grouped)row.setAttribute('aria-description',state)
  row.dataset.taskRow=String(t.id)
  if(t.archived||grouped)row.dataset.listGroup=t.archived?'past':groupedState
  row.title=[t.title,taskOwner(t),t.note||t.acceptance].filter(Boolean).join(' · ')
  return row
}
const seenKey=id=>'viewed:'+location.pathname+':'+id
function markSeen(id,turn){
  if(turn&&!document.hidden)try{localStorage.setItem(seenKey(id),turn)}catch{}
}
function unread(w){
  if(!w.live?.turn||w.live.active)return false
  try{return localStorage.getItem(seenKey(w.id))!==w.live.turn}catch{return false}
}
const stages={
  get pinned(){return deskMessage('panel.pinned')},get approval(){return deskMessage('panel.needs_your_attention')},get running(){return deskMessage('environment.running')},
  get waiting(){return names.waiting},get review(){return names.review},get landing(){return deskMessage('shell.awaiting_merge')},
  get working(){return deskMessage('panel.task_in_progress')},get queued(){return names.queued},get idle(){return deskMessage('panel.idle')},
  get resolved(){return deskMessage('shell.resolved')},get archived(){return deskMessage('shell.archived')}
}
function threadsView(chunk,match,matches){
  const scope=$('scope').value
  const byThread=new Map(),byArchive=new Map(),pulls=new Map()
  function collect(index,id,task){
    if(!id)return
    if(!index.has(id))index.set(id,[])
    index.get(id).push(task)
  }
  for(const task of data.tasks){
    collect(byThread,task.thread,task)
    collect(byArchive,task.archiveRef,task)
  }
  for(const [position,item] of (data.github?.items||[]).entries()){
    if(!pulls.has(item.task)&&!['closed','merged'].includes(item.state))pulls.set(item.task,{position,item})
  }
  const workers=[...data.workers,...data.archivedWorkers].map(w=>{
    const tasks=((w.archived?byArchive:byThread).get(w.id)||[]).sort(byTime)
    const current=tasks.filter(t=>!t.archived)
    const first=Object.keys(names).map(s=>current.find(t=>t.state===s)).find(Boolean)||tasks[0]
    let earliest
    for(const t of current){
      const entry=pulls.get(t.id)
      if(t.state!=='done'&&entry&&(!earliest||entry.position<earliest.position))earliest=entry
    }
    const pull=earliest?.item
    const phase=pull?.busy?'running':({'waiting':'waiting','review':'review','landing':'landing'})[pull?.state]
    const state=w.archived?'archived':w.live?.pending?'approval':w.live?.active?'running':w.resolved?'resolved':
      !first?'idle':first.state==='waiting'?'waiting':phase||(first.state==='done'?'idle':first.state)
    const liveTime=w.live?.updated?new Date(w.live.updated*1000).toISOString().slice(0,19).replace('T',' '):''
    const updated=liveTime>(tasks[0]?.updated||'')?liveTime:tasks[0]?.updated||''
    return {...w,tasks,first,updated,state,pull,section:w.pinned&&!w.resolved&&!w.archived?'pinned':state}
  }).filter(w=>scope==='all'||(scope==='active'?!w.resolved&&!w.archived:scope==='unlinked'?!w.tasks.length:scope===w.state))
    .filter(w=>match(w.label,w.tail||w.id,stages[w.state],w.state)||w.tasks.some(matches))
    .sort((a,b)=>b.updated.localeCompare(a.updated)||b.id.localeCompare(a.id))
  for(const [k,title] of Object.entries(stages)){
    const items=workers.filter(w=>w.section===k)
    if(items.length)chunk.append(section(k,title,items,threadRow,({pinned:'pin',archived:'archive',resolved:'done'})[k]))
  }
  return workers
}
function threadRow(w){
  const t=w.tasks[0]
  const active=stack.some(s=>s.thread===w.id)
  const dot=unread(w)?el('span','unread'):null
  if(dot)dot.title=deskMessage('panel.unread_reply')
  const name=el('bdi','headline',w.label)
  const stage=el('span','thread-state '+w.state,stages[w.state])
  const label=el('span','line',name,grow(),dot,stage,w.updated?time(w.updated):el('time','','—'))
  const tail=w.tail||w.id.slice(-6)
  const cap=[tail,w.tasks.length?deskPlural('count.tasks',w.tasks.length):
    deskMessage('shell.no_linked_tasks'),w.archived?deskMessage('panel.archived_in_codex'):'',
    w.archived&&w.resolved?stages.resolved:'',w.pinned&&!w.archived?stages.pinned:'']
  if(w.pull)cap.push(w.pull.number?'PR #'+w.pull.number:deskMessage('panel.isolated_branch'),w.pull.ci)
  const pending=w.live?.pending
  const summary=pending?deskPlural('count.approvals',pending):
    w.live?.active?(chatLabel(w.live.step)||deskMessage('panel.working')):
    w.live?.updated&&w.updated>(t?.updated||'')?deskMessage('panel.thread_update'):
      t?.note||t?.title||t?.acceptance||deskMessage('shell.no_linked_tasks')
  const sync=threadEdits.has(w.id)?deskMessage('panel.updating'):sidebarPending(w)?
    deskMessage(w.sidebar==='conflict'?'panel.sidebar_sync_conflict':desktopPending(w.sidebar)?
      'panel.desktop_pending':'panel.sidebar_sync_pending'):''
  const preview=el('bdi','summary',sync||summary)
  const sub=el('span','thread-preview',preview,el('span','thread-tail',tail))
  name.title=w.label;stage.title=stages[w.state];preview.title=sync||summary
  const row=btn('row thread-row'+(active?' selected':''),()=>{
    if(w.archived)reviewThread(w,'restore')
    else{stack=[];visit({thread:w.id})}
  },icon(w.archived?'archive':w.live?.pending?'waiting':w.live?.active?'working':w.resolved?'done':'chat'),
    el('span','body',label,sub))
  row.title=[w.label,...cap,w.archived?deskMessage('panel.view_restore_options'):
    deskMessage('panel.view_the_original_chat_on_the_right')].filter(Boolean).join(' · ')
  row.dataset.workerRow=w.id
  row.dataset.listGroup=w.section
  row.setAttribute('aria-label',[w.label,stages[w.state],dot?.title,preview.title,...cap.filter(v=>v!==preview.title)].filter(Boolean).join(' · '))
  if(w.archived&&(data.settings.canEdit!==true||projectLocked())){
    row.disabled=true
    row.title=deskMessage('panel.the_coordinator_can_restore_this_chat_while')
  }
  const menu=moreButton(w)
  menu.dataset.workerMenu=w.id
  menu.dataset.listGroup=w.section
  return el('div','worker-entry',row,menu)
}
function fileRow(f){
  const row=btn('row',()=>deskLibrary.fromTask(f),icon('file'),el('span','body',el('span','line',el('span','headline',f.path.split('/').at(-1)),grow(),time(f.utc)),
    el('span','caption',deskMessage('collab.task')+f.task+' · '+deskMessage('panel.file_snapshot'))),icon('next'))
  row.title=f.path;row.dataset.fileRow=String(f.id)
  return row
}
const listPreference='compact-list:'+location.pathname
let compactList=false
try{compactList=localStorage.getItem(listPreference)==='1'}catch{}
function syncListWidth(){
  const toggle=$('toggleList')
  toggle.hidden=!stack.length
  list.classList.toggle('list-folded',!!stack.length&&compactList)
  toggle.setAttribute('aria-expanded',String(!compactList))
  toggle.title=compactList?deskMessage('panel.show_list'):deskMessage('shell.hide_list')
  toggle.setAttribute('aria-label',toggle.title)
}
$('toggleList').append(icon('panelLeft'))
$('toggleList').onclick=()=>{
  compactList=!compactList
  try{localStorage.setItem(listPreference,compactList?'1':'0')}catch{}
  syncListWidth()
}
function creationBlock(){
  if(projectLocked())return deskMessage('panel.resume_this_project_first')
  if(tab!=='threads')return ''
  if(!data?.settings?.canEdit)return deskMessage('panel.open_overview_as_the_current_coordinator_to')
  if(dispatchOff())return deskMessage('panel.enable_project_dispatch_first')
  return ''
}
function render(){
  if(!data)return
  window.deskKeep?.sync()
  window.deskThreadLifecycle?.protect()
  deskLifecycle.sync()
  window.deskResults?.sync()
  if(typeof deskSettings!=='undefined'){
    deskSettings.syncMemory?.()
    deskSettings.syncNotifications?.()
  }
  document.body.classList.toggle('setup-mode',!!data.setup)
  const createTitle=tab==='threads'?deskMessage('thread.new'):deskMessage('panel.new_task')
  const blocked=creationBlock()
  $('create').replaceChildren(icon('plus'),createTitle)
  $('create').disabled=!!data.setup||!!blocked
  $('create').title=blocked||createTitle
  if(data.setup){
    $('name').textContent='Project Desk'
    $('lead').replaceChildren()
    list.replaceChildren(el('div','blank',icon('folder'),el('strong','',deskMessage('panel.get_started_with_project_desk')),
      el('p','small',data.root),coordinatorView()?btn('action',()=>startProject(),deskMessage('panel.create_or_take_over_a_project')):
        el('p','small',roleName()+' · '+coordinatorOnly())))
    if(coordinatorView()&&!$('start').open)startProject()
    return
  }
  syncListWidth()
  window.deskSuggestions?.sync()
  deskActivity.sync();window.deskAttention?.sync();window.deskFailure?.sync()
  deskCalendar.sync()
  deskEnvironment.sync();deskContext.sync();deskPulls.sync()
  refreshCollaboration()
  runControls.sync?.()
  $('name').textContent=data.settings.name
  $('project').querySelector('svg').replaceWith(icon(data.settings.icon))
  const {pending:rules=0,memoryPending:notes=0}=data.settings
  const pending=rules+notes
  $('settings').classList.toggle('pending',pending>0)
  $('settings').title=[deskMessage('shell.project_settings'),
    rules&&deskPlural('count.instructions',rules),
    notes&&deskPlural('count.memory',notes)
  ].filter(Boolean).join(' · ')
  const currentChat=stack.at(-1)?.thread
  const attention=!!data.launchIssues?.length||data.workers.some(w=>w.id!==currentChat&&(w.live?.pending||unread(w)))
  $('threads').classList.toggle('attention',attention&&(tab!=='threads'||!!currentChat))
  const urgent=attention||data.attention?.items.length||data.tasks.filter(t=>['waiting','review'].includes(t.state)).length
  document.title=(urgent||pending||data.operations?.alerts.some(a=>!a.seen)?'● ':'')+deskMessage('shell.overview')+' · '+data.settings.name
  $('lead').replaceChildren(link(data.coordinator,deskMessage('activity.coordinator')))
  if(!coordinatorView())$('lead').append(el('span','small',' · '+roleName()))
  for(const id of tabs)$(id).setAttribute('aria-pressed',String(tab===id))
  $('threadTools').hidden=tab!=='threads'||!!stack.length
  $('filter').hidden=tab!=='tasks'||!!stack.length
  list.classList.toggle('library-active',tab==='context')
  if(tab==='context'){
    checkChat?.dismissHistory?.()
    checkChat=null;detail.hidden=true;detail.replaceChildren()
    deskLibrary.mount()
    return
  }
  const q=$(tab==='threads'?'findThread':'query').value.toLowerCase().trim()
  const match=(...s)=>s.join(' ').toLowerCase().includes(q)
  const chunk=document.createDocumentFragment()
  if(data.backgroundError)chunk.append(el('p','warning',backgroundNote(deskDisplay(data,'backgroundError'))))
  {
    const matches=t=>match('#'+t.id,t.title,t.label,t.note,t.acceptance,names[t.state],taskOwner(t))
    const all=data.tasks.filter(t=>!t.archived).sort(byTime)
    const history=tab==='tasks'&&taskFilter!=='open'?data.tasks.filter(t=>t.archived&&matches(t)).sort(byTime):[]
    const linked=tab==='threads'
    if(linked){
      for(const issue of data.launchIssues||[])chunk.append(launchWarning(issue))
      if(data.missingWorkers||data.unverified)chunk.append(btn('warning',()=>refresh(true),icon('waiting'),
        deskMessage('panel.some_threads_have_not_been_verified_refresh'),grow(),icon('refresh')))
      if(!q)chunk.append(el('div','thread-shortcuts',window.deskAttention?.button(),collaborationSummary()))
    }
    else if(!q)chunk.append(runControls.batches())
    const items=linked?threadsView(chunk,match,matches):all.filter(t=>matches(t)&&
      (taskFilter==='all'||(taskFilter==='done')===(t.state==='done')))
    const missing=data.tasks.filter(t=>t.unavailable&&!t.nativeArchived)
    if(linked&&missing.length){
      const n=missing.length
      const issue=deskPlural(data.unverified?'count.unavailable':'count.missing',n)
      chunk.append(btn('warning',()=>switchTo('tasks'),icon('waiting'),issue,grow(),icon('next')))
    }
    if(linked&&all.some(t=>!t.thread&&!t.unavailable&&t.state!=='done')){
      const n=all.filter(t=>!t.thread&&!t.unavailable&&t.state!=='done').length
      chunk.append(btn('warning',()=>switchTo('tasks'),icon('queued'),deskPlural('count.unlinked',n),grow(),icon('next')))
    }
    if(!items.length&&!history.length&&!(linked&&(data.unverified||data.missingWorkers||data.launchIssues?.length))){
      const filtered=q||(linked?$('scope').value!=='all':taskFilter!=='all')
      const empty=el('div','blank',icon(linked?'chat':'queued'),el('strong','',filtered?deskMessage('panel.no_results'):
        linked?deskMessage('panel.no_threads_yet'):deskMessage('panel.no_tasks_yet')))
      if(!filtered&&!projectLocked()){
        const emptyProject=coordinatorView()&&!dispatchOff()&&!data.unverified&&!data.missingWorkers&&!data.launchIssues?.length&&
          !data.workers.length&&!data.archivedWorkers.length&&!data.tasks.length&&!data.files.length&&
          !data.intake?.files?.length&&!data.library.items.length&&!data.library.pins?.length
        if(emptyProject)empty.append(btn('primary empty-start',()=>startProject(),icon('plan'),deskMessage('shell.get_started')))
        // Creation stays in the fixed header, including when the list is empty.
        const next=linked?blocked||deskMessage('panel.start_with_a_message_you_can_link'):
          coordinatorView()?deskMessage('panel.save_a_task_to_link_an_existing'):
          deskMessage('panel.create_and_organize_tasks_the_coordinator_assigns')
        empty.append(el('p','small',next))
      }
      chunk.append(empty)
    }
    if(!linked)for(const [s,name] of Object.entries(names)){
      const group=items.filter(v=>v.state===s)
      if(group.length)chunk.append(section(s,name,group,t=>taskRow(t,s)))
    }
    if(!linked&&history.length){
      chunk.append(el('hr',''),section('past',deskMessage('panel.past_tasks'),history,taskRow,'history'))
    }
    if(!linked&&!q&&data.decisions.length){
      chunk.append(el('hr',''),el('div','section line',deskMessage('panel.recent_decisions'),grow(),
        btn('link',deskLibrary.decisions,deskMessage('shell.all'),icon('next'))),el('div','decision',data.decisions.at(-1).detail))
    }
  }
  replaceGroups(chunk)
  const current=stack.at(-1)
  const chat=current?.thread&&data.workers.find(w=>w.id===current.thread)
  const chatTasks=chat&&data.tasks.filter(t=>t.thread===chat.id)
  const chatIds=chat&&new Set(chatTasks.map(t=>t.id))
  const chatKey=chat&&JSON.stringify([data.lifecycle?.revision,chat.id,chat.revision,chat.label,chat.pinned,
    chat.transferring,chat.live?.status==='compacting',chat.sidebar,data.sidebarLinked,data.settings.canEdit,
    data.launchIssues?.some(i=>i.thread===chat.id),
    data.successors?.filter(x=>x.source===chat.id||x.target===chat.id).map(x=>[x.serial,x.state]),
    chatTasks,data.files.filter(f=>chatIds.has(f.task))])
  if(chatKey&&checkChat?.key===chatKey){checkChat.sync?.();return}
  checkChat?.dismissHistory?.()
  checkChat=null
  detail.classList.toggle('chat-view',!!current?.thread)
  detail.hidden=!current
  if(!current){detail.replaceChildren();return}
  const parent=stack.at(-2)
  const bar=el('div','line task-bar',btn('link',back,icon('back'),current.returnView?deskMessage('work.back_results'):
    parent?.thread?deskMessage('shell.threads'):parent?.task?deskMessage('shell.tasks'):deskMessage('shell.overview')),grow())
  const priorLog=current.task&&detail.lastElementChild
  detail.replaceChildren(bar)
  if(current.thread){
    if(!chat){back();return}
    renderChat(chat)
    checkChat.key=chatKey
  }else{
    const t=data.tasks.find(t=>t.id===current.task)
    if(t)renderTask(t,bar,priorLog)
    else back()
  }
}
function renderTask(t,bar,priorLog){
  bar.append(el('small','','#'+t.id),icon(t.state),el('span','small',t.archived?stages.archived:names[t.state]))
  for(const issue of data.launchIssues||[])if(issue.task===t.id)detail.append(launchWarning(issue))
  const actions=el('div','actions')
  if(t.takeover&&data.settings.canEdit&&!projectLocked()){
    const origin={summary:deskMessage('panel.manual_summary'),link:deskMessage('panel.original_chat'),fork:deskMessage('panel.chat_copy')}
    actions.append(btn('action',()=>projectStart.history(t.id),icon('history'),origin[t.takeover]+deskMessage('panel.history')))
  }
  if(t.thread)actions.append(btn('primary',()=>visit({thread:t.thread}),icon('chat'),deskMessage('panel.view_chat')))
  if(coordinatorView()&&(t.thread||data.github?.items.some(i=>i.task===t.id)))actions.append(btn('action',()=>deskPulls.open(t.id),icon('prBranch'),deskMessage('panel.branch_and_pr')))
  if(data.settings.canEdit===true&&!projectLocked()&&!dispatchOff()&&t.thread&&!t.archived&&!t.unavailable&&
     ['working','queued','waiting'].includes(t.state)&&data.workers.some(w=>w.id===t.thread&&!w.resolved&&!w.transferring&&w.live?.status!=='compacting')){
    actions.append(btn('action',()=>deskContext.handoff(t.thread,t.id),icon('steer'),deskMessage('panel.hand_off_to_a_new_thread')))
  }
  if(!projectLocked())appendTaskActions(t,actions)
  renderTaskBody(t,actions,priorLog)
}
function appendTaskActions(t,actions){
  const archived=data.archivedWorkers.find(w=>w.id===t.archiveRef)
  if(coordinatorView()&&archived)actions.append(btn('primary',()=>reviewThread(archived,'restore'),icon('history'),deskMessage('panel.restore_original_chat')))
  if(coordinatorView()&&(t.thread||t.unavailable))actions.append(btn('action',()=>confirmChange(t,'unbind'),deskMessage('library.unlink')))
  if(t.archived)actions.append(btn('action',()=>confirmChange(t,'restore'),deskMessage('panel.restore_to_tasks')))
  else{
    if(coordinatorView()&&!t.unavailable&&!t.thread&&!data.launchIssues?.some(i=>i.task===t.id)){
      if(!dispatchOff()&&t.state==='queued')actions.append(btn('primary',()=>launchDialog(t),icon('chat'),deskMessage('panel.new_live_thread')))
      actions.append(btn('action',()=>bindDialog(t),icon('chain'),deskMessage('panel.link_existing_thread')))
    }
    if(coordinatorView()&&!t.unavailable&&t.state!=='done')actions.append(btn('action',()=>copyDraft(t),icon('copy'),t.thread?deskMessage('panel.copy_follow_up_prompt'):deskMessage('panel.copy_assignment_prompt')))
    if(t.state!=='working')actions.append(btn('action',()=>confirmChange(t,t.state==='done'?'reopen':'resolve'),t.state==='done'?deskMessage('panel.reopen'):deskMessage('panel.mark_complete')))
    if(t.state==='done')actions.append(btn('action',()=>confirmChange(t,'archive'),icon('archive'),deskMessage('lifecycle.archive')))
  }
}
function renderTaskBody(t,actions,priorLog){
  const summary=el('div','task-summary',el('span','',deskMessage('work.assignee')),el('bdi','',taskOwner(t)),
    t.updated?time(t.updated):null)
  detail.append(el('h2','task-title',t.title),summary)
  if(t.note)detail.append(el('p','note',t.note))
  detail.append(el('h3','',deskMessage('panel.acceptance_criteria')),el('p','',t.acceptance),actions)
  const files=data.files.filter(f=>f.task===t.id)
  if(files.length)detail.append(el('h3','',deskMessage('panel.related_files')),...files.map(fileRow))
  detail.append(taskCollaboration(t))
  detail.append(el('h3','',deskMessage('panel.coordination_log')))
  // A change to another task or an alert need not rebuild the open log.
  // Keep no detached history when the user leaves this task.
  if(priorLog?.taskId===t.id&&priorLog.historySource===data.events&&priorLog.locale===deskLocale){
    detail.append(priorLog)
    return
  }
  const log=el('div','log')
  log.taskId=t.id
  log.historySource=data.events
  log.locale=deskLocale
  const labels={...names,workflow:deskMessage('collab.task_coordination'),bind:deskMessage('panel.thread_linked'),unbind:deskMessage('panel.thread_unlinked'),
    archive:deskMessage('panel.task_archived'),restore:deskMessage('panel.task_restored'),'archive-thread':deskMessage('panel.chat_archived'),
    'restore-thread':deskMessage('panel.chat_restored'),'remove-thread':deskMessage('panel.removed_from_project'),
    'delete-thread':deskMessage('panel.chat_deleted'),'bind-deleted':deskMessage('panel.original_chat_deleted')}
  for(const e of data.events.filter(e=>e.task===t.id)){
    const [k,...words]=e.detail.split(' ')
    if(k==='attach')continue
    const known=Object.hasOwn(labels,k)
    log.append(el('div','entry',el('div','line',el('strong','',known?labels[k]:deskMessage('panel.update')),grow(),time(e.utc)),
      el('p','',known?words.join(' '):e.detail)))
  }
  detail.append(log)
}
async function change(t,op,params={}){
  if(projectLocked()||!coordinatorView()&&['bind','unbind'].includes(op))return
  const actual=data.tasks.find(v=>v.id===t.id)
  if(!actual||actual.revision!==t.revision||actual.state!==t.state||actual.thread!==t.thread||
      !!actual.archived!==!!t.archived||actual.title!==t.title)throw Error(deskMessage('work.changed'))
  // The shared dialog may have been reused while the write was in flight.
  const owner=pageScope(),credential=key,formHandler=$('form').onsubmit
  const same=()=>connected&&!retired&&key===credential&&owner===pageScope()
  const attached=()=>same()&&$('form').onsubmit===formHandler
  try{
    await api(op,{id:t.id,revision:t.revision,expected:t.state,...params})
    if(!same())return
    const closing=dialog.open&&attached()
    if(closing)dialog.close()
    await refresh(false,true)
    if(!closing||!attached()||dialog.open)return
    if(['archive','restore','unbind','bind'].includes(op)){
      if(op==='archive')folded.delete('past')
      if(op==='restore')folded.delete('done')
      if(op==='bind'||op==='unbind')folded.delete(t.state)
      saveFolds()
      if(op==='bind')openWorker(params.thread)
      else if(op==='unbind'&&stack.at(-2)?.thread===t.thread&&t.thread)back()
      else switchTo('tasks',true)
    }
    notice(({bind:deskMessage('panel.project_thread_linked'),unbind:deskMessage('panel.unlinked_the_original_chat_is_still_available'),
      archive:deskMessage('panel.moved_to_past_tasks'),restore:deskMessage('panel.restored_to_tasks_with_links_intact')})[op]||deskMessage('panel.task_status_updated'))
  }catch(e){
    if(!same())return
    if(dialog.open&&attached())$('hint').textContent=e.message
    else if(!dialog.open)notice(e.message)
    await refresh()
  }
}

let keepEditing=null,hasChanges=()=>false
function dismissForm(){
  if(keepEditing)return keepEditing()
  if(!hasChanges())return dialog.close()
  const focus=document.activeElement,editor=$('form')
  const stay=btn('action',()=>keepEditing(),deskMessage('context-window.keep_editing'))
  const discard=btn('primary danger',()=>{keepEditing();dialog.close()},deskMessage('context-window.discard'))
  const text=deskMessage('context-window.discard_unsaved_changes')
  const prompt=el('div','form-discard',el('strong','',text),el('div','actions',stay,discard))
  prompt.setAttribute('role','alertdialog')
  prompt.setAttribute('aria-label',text)
  keepEditing=()=>{
    prompt.remove();editor.inert=false;keepEditing=null
    if(dialog.open&&focus?.isConnected)focus.focus()
  }
  editor.inert=true;dialog.append(prompt);stay.focus()
}
function form(title,contents,hint,submit,handler,onSettled){
  clearEntry()
  keepEditing?.()
  // Replacing the contents (e.g. a second confirmation) keeps the original opener.
  if(!dialog.open)lastFocus=document.activeElement
  $('submit').classList.remove('danger')
  $('dialogTitle').textContent=title
  // DOM variadic methods stringify optional children, including null.
  $('content').replaceChildren(...contents.filter(node=>node!=null&&typeof node!=='boolean'))
  // Protect authored text, excluding search fields, verification codes,
  // read-only previews and values locked after an uncertain send.
  const originals=new Map()
  if(handler)for(const node of $('content').querySelectorAll('input,textarea')){
    if((node.type==='text'||node.type==='textarea')&&node.inputMode!=='numeric'&&!node.readOnly)
      originals.set(node,node.value)
  }
  hasChanges=()=>[...originals].some(([node,value])=>node.isConnected&&!node.readOnly&&!node.disabled&&node.value!==value)
  $('hint').textContent=hint
  $('submit').formNoValidate=false
  $('submit').textContent=submit
  $('submit').disabled=false
  $('dismiss').hidden=!handler
  const submitForm=async e=>{
    e.preventDefault()
    if(e.isComposing||e.keyCode===229||keepEditing||!dialog.open||$('form').onsubmit!==submitForm||$('submit').disabled)return
    $('submit').disabled=true
    try{
      if(handler)await handler()
      else dialog.close()
    }catch(err){
      if(dialog.open&&$('form').onsubmit===submitForm){
        $('hint').textContent=err.message
        $('hint').scrollIntoView?.({block:'nearest'})
      }
    }
    finally{
      if($('form').onsubmit===submitForm){
        $('submit').disabled=false
        if(dialog.open&&typeof onSettled==='function')onSettled()
      }
    }
  }
  $('form').onsubmit=submitForm
  if(!dialog.open)dialog.showModal()
  dialog.scrollTop=0
  const field=$('content').querySelector('input,textarea,select')
  if(field&&!field.disabled&&!field.hidden&&field.type!=='hidden')field.focus()
  else $('cancel').focus()
}
function input(tag,limit,placeholder){
  const x=el(tag,'')
  x.required=true;x.maxLength=limit;x.placeholder=placeholder;x.autocomplete='off'
  if(tag==='textarea')x.rows=4
  return x
}
function pairDialog(){
  const resume=window.deskContinuity?.waiting()
  const pin=input('input',resume?512:9,deskMessage(resume?'resume.link_or_code':'panel.9_digit_code'))
  pin.autocomplete='off'
  if(resume)pin.type='password'
  else{pin.inputMode='numeric';pin.pattern='[0-9]{9}'}
  form(deskMessage('panel.connect_to_overview'),[el('label','',deskMessage(resume?'resume.link_or_code':'panel.verification_code_from_project_actions'),pin)],
    deskMessage(resume?'resume.verify_here':'panel.to_connect_automatically_type_open_overview_in'),deskMessage('panel.connect'),async()=>{
    if(!dialog.open||!pin.isConnected)return
    const fresh=resume?window.deskContinuity.code(pin.value):pin.value
    if(!fresh||!resume&&!/^\d{9}$/.test(fresh))throw Error(deskMessage('resume.invalid'))
    dialog.close()
    const attempt=connect(fresh)
    pin.value=''
    await attempt
  })
}
// Drafts never enter the reload envelope, browser storage or a request queue.
let activeEntry=null,pausedEntry=null
function clearEntry(){
  if(!activeEntry)return
  activeEntry.clear()
  activeEntry=null
  $('form').onsubmit=null
  $('content').replaceChildren()
}
function suspendEntry(){
  if(activeEntry){
    pausedEntry=dialog.open&&key&&!retired&&activeEntry.capture()
    clearEntry()
  }
  if(!key||retired)pausedEntry=null
}
function resumeEntry(){
  if(!pausedEntry)return
  const {draft}=pausedEntry
  if(!key||key!==draft.credential||draft.owner!==pageScope()||data.setup||
      draft.op!=='add'&&!coordinatorView()||typeof data.settings?.canEdit!=='boolean'){
    pausedEntry=null
    return
  }
  if(data.unverified||projectLocked()||dialog.open||document.querySelector?.('dialog[open]'))return
  const saved=pausedEntry
  pausedEntry=null
  compose(draft.op,saved)
}
function compose(op,saved){
  if(projectLocked()||op!=='add'&&!coordinatorView())return
  const add=op==='add'
  const draft=saved?.draft||{op,owner:pageScope(),credential:key}
  const title=input('input',120,deskMessage('panel.what_needs_to_be_done'))
  const memo=input('textarea',2000,add?deskMessage('panel.how_will_you_verify_completion'):deskMessage('panel.record_the_decision_and_why_it_was'))
  const values=()=>add?{title:title.value,acceptance:memo.value}:{decision:memo.value}
  const same=()=>connected&&draft.owner===pageScope()&&draft.credential===key&&!retired
  const unchanged=request=>JSON.stringify(values())===JSON.stringify(request.body)
  const hint=add?deskMessage('panel.saving_adds_the_task_to_the_backlog'):deskMessage('panel.saved_in_this_project_only')
  const label=add?deskMessage('panel.add_to_board'):deskMessage('shell.save')
  function sync(){
    if(!dialog.open||!memo.isConnected||!same())return
    const last=draft.request
    const check=last?.state==='unknown',done=last?.state==='saved',retry=last?.state==='missing'
    const edited=last&&!unchanged(last)
    $('submit').formNoValidate=check
    $('submit').disabled=!!draft.busy
    const caption=check?deskMessage('entry.check'):done?deskMessage(edited?'entry.new':'shell.close'):
      retry&&!edited?deskMessage('entry.retry'):label
    const status=check?deskMessage('entry.unknown'):done?deskMessage(edited?'entry.saved':'entry.confirmed'):
      retry?deskMessage('entry.missing'):hint
    if($('submit').textContent!==caption)$('submit').textContent=caption
    if($('hint').textContent!==status)$('hint').textContent=status
  }
  let revision=0,composing=false
  for(const field of [title,memo]){
    field.oncompositionstart=()=>{composing=true;revision++}
    field.oncompositionend=()=>{composing=false}
    field.oninput=()=>{revision++;sync()}
  }
  const fields=[el('label','',add?deskMessage('panel.acceptance_criteria'):deskMessage('panel.decision_and_rationale'),memo)]
  if(add)fields.unshift(el('label','',deskMessage('panel.title'),title))
  async function save(){
    if(!same()||composing||!memo.isConnected||draft.busy)return
    if(projectLocked())throw Error(deskMessage('panel.resume_the_project_first'))
    const scope=data.away?.scope
    if(!/^[a-f0-9]{32}$/.test(scope))throw Error(deskMessage('work.changed'))
    const version=revision,view=tab,selection=stack.at(-1)
    const previous=draft.request,check=previous?.state==='unknown'
    if(previous?.state==='saved'&&unchanged(previous))return dialog.close()
    if(!check&&(!previous||!unchanged(previous))){
      const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('')
      draft.request={key:nonce,body:values()}
    }
    const request=draft.request
    draft.busy=true
    let r
    try{
      r=await api(op,{key:request.key,scope,...(check?{check:request.body}:request.body)})
      if(check&&r?.found===false){request.state='missing';return}
      if(r?.found!==true||(add?!Number.isSafeInteger(r.id)||r.id<=0:r.ok!==true))throw Error()
      request.state='saved'
      // Update the list even when the original editor has been dismissed.
      // The refresh itself can outlive a second edit or a new dialog.
      if(same())await refresh(false,true)
    }catch(error){
      if(!check&&error.httpStatus===400){
        request.state='rejected'
        throw error
      }
      request.state='unknown'
      if(check&&error.httpStatus)throw error
      return
    }finally{
      draft.busy=false
      if(activeEntry?.draft===draft)activeEntry.sync()
    }
    if(!same()||!dialog.open||!memo.isConnected||keepEditing||revision!==version||
        !unchanged(request)||tab!==view||selection!==stack.at(-1))return
    dialog.close();switchTo(add?'tasks':'context',true)
    if(add){folded.delete('queued');saveFolds();visit({task:r.id})}
  }
  form(add?deskMessage('panel.new_task'):deskMessage('panel.record_decision'),fields,hint,label,save)
  const dirty=hasChanges
  hasChanges=()=>dirty()&&!(draft.request?.state==='saved'&&unchanged(draft.request))
  activeEntry={draft,sync,clear(){title.value='';memo.value=''},capture(){
    if(!same()||!data.root||!data.coordinator||!/^[a-f0-9]{32}$/.test(data.away?.scope)||
        !title.value&&!memo.value&&!draft.request)return null
    const focus=document.activeElement===title?title:memo
    return {draft,body:values(),inTitle:focus===title,start:focus.selectionStart,end:focus.selectionEnd}
  }}
  if(saved){
    // Assign after form() records its clean baseline so Escape still asks.
    if(add)title.value=saved.body.title
    memo.value=add?saved.body.acceptance:saved.body.decision
    const focus=saved.inTitle?title:memo
    focus.focus()
    focus.setSelectionRange?.(saved.start,saved.end)
    sync()
  }
}
function confirmChange(t,op){
  const titles={archive:'archive_task',unbind:'unlink_thread',resolve:'mark_complete',restore:'restore_to_tasks',reopen:'reopen'}
  const title=deskMessage('panel.'+titles[op]),owner=pageScope()
  const summary=el('div','work-impact',el('strong','',deskMessage('work.impacts')),el('p','',deskMessage('work.'+op)))
  form(title,[el('p','','#'+t.id+' · '+t.title),el('p','small',taskOwner(t)),summary],
    deskMessage('panel.the_task_files_and_coordination_log_are'),
    op==='archive'?deskMessage('panel.confirm_archive'):op==='unbind'?deskMessage('panel.confirm_unlink'):title,()=>{
      if(owner!==pageScope())throw Error(deskMessage('work.changed'))
      return change(t,op)
    })
}
function modelSummary(choice){
  if(!choice)return deskMessage('panel.using_the_codex_model_and_effort_defaults')
  const provider=choice.provider==='openai'?'OpenAI':choice.provider
  const level=choice.effort?deskComposer.effortLabel(choice.effort):
    choice.effort===''?deskMessage('panel.model_default_effort'):''
  return [provider,choice.model,level].filter(Boolean).join(' · ')
}
function openWorker(id){
  if(!data?.workers.some(w=>w.id===id))return false
  if(stack.at(-1)?.thread===id)return true
  $('findThread').value=''
  $('scope').value='all'
  filterFolds.clear()
  switchTo('threads',true)
  visit({thread:id})
  return true
}
// Keep only pending request digests and random IDs in the tab. A server
// session belongs to one board and changes on restart or backup restore.
const launchKeys=new Map()
const launchPrefix=()=>'desk-launch-'+storageKey+':'
async function launchRequest({id,revision,title,text}){
  const scope=[location.pathname,data.coordinator,data.settings.canEdit]
  const bytes=new TextEncoder().encode(JSON.stringify([...scope,id,revision,title,text]))
  const persist=!!(storageKey&&scope[0]&&scope[1]&&!data.unverified)
  const prefix=launchPrefix()
  const digest=prefix+Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).join('-')
  let nonce=launchKeys.get(digest)
  if(persist&&!nonce)try{nonce=sessionStorage.getItem(digest)}catch{}
  if(!/^[a-zA-Z0-9_-]{16,90}$/.test(nonce||''))nonce=crypto.randomUUID()
  launchKeys.set(digest,nonce)
  if(persist)try{sessionStorage.setItem(digest,nonce)}catch{}
  return nonce
}
function clearLaunchKey(nonce){
  if(!nonce)return
  for(const [digest,k] of launchKeys)if(k===nonce)launchKeys.delete(digest)
  try{
    for(const digest of Object.keys(sessionStorage)){
      if(digest.startsWith(launchPrefix())&&sessionStorage.getItem(digest)===nonce)sessionStorage.removeItem(digest)
    }
  }catch{}
}
function launchWarning(issue){
  const source=issue.task?deskMessage('collab.task')+issue.task:deskMessage('thread.new')
  const state=issue.stage==='creating'?deskMessage('panel.check_thread_creation'):
    issue.stage==='created'?deskMessage('panel.created_without_a_message'):deskMessage('panel.check_first_message')
  return btn('warning',()=>reviewLaunch(issue),icon('waiting'),
    el('span','',[source,issue.tail,state].filter(Boolean).join(' · ')),grow(),time(issue.utc),icon('next'))
}
function reviewLaunch(issue){
  const {id,task,thread,tail,stage}=issue
  const current=()=>data?.launchIssues?.some(i=>i.id===id&&i.stage===stage&&i.key===issue.key&&i.thread===thread)
  const changed=deskMessage('panel.this_record_changed_refresh_to_check')
  if(!current())return notice(changed)
  const allowed=data.settings.canEdit&&!projectLocked()
  const fields=[el('div','line',task?deskMessage('collab.task')+task:deskMessage('thread.new'),
    tail?' · '+tail:null,grow(),time(issue.utc)),el('p','',
    stage==='creating'?deskMessage('panel.codex_may_have_created_the_chat_the'):
    stage==='created'?deskMessage('panel.the_chat_was_created_without_a_first'):
    deskMessage('panel.the_first_message_may_have_arrived_check'))]
  if(task&&stage==='sending')fields.push(el('p','small',deskMessage('panel.if_delivery_is_verified_and_the_original')))
  if(thread&&data.workers.some(w=>w.id===thread)){
    const native=link(thread,deskMessage('panel.view_in_codex'),'action')
    native.onclick=e=>{if(!current()){e.preventDefault();$('hint').textContent=changed}}
    fields.push(el('div','actions',native,btn('action',()=>{
      if(current()&&openWorker(thread))dialog.close()
      else $('hint').textContent=changed
    },deskMessage('panel.view_in_overview'))))
  }
  form(deskMessage('panel.check_new_thread'),fields,
    allowed?deskMessage('panel.check_the_record_before_confirming_confirmation_never'):
    deskMessage('panel.the_current_coordinator_can_confirm_when_the'),
    allowed?deskMessage('panel.confirm_review'):deskMessage('shell.close'),allowed?async()=>{
      if(!current()||!data.settings.canEdit)throw Error(changed)
      const result=await api('launch-reviewed',{id})
      clearLaunchKey(issue.key)
      const here=dialog.open&&fields[0].isConnected
      if(here)dialog.close()
      await refresh(false,true,true)
      if(here&&connected&&!dialog.open){
        if(result.thread)openWorker(result.thread)
        notice(deskMessage('panel.review_complete_no_message_was_resent'))
      }
    }:null)
}
function launchDialog(t){
  if(!coordinatorView()||projectLocked()||dispatchOff())return
  if(!t&&creationBlock())return notice(creationBlock())
  const workerDefault=data.workerDefault
  const first=input('textarea',4000,deskMessage('panel.first_message_for_the_new_thread'))
  const title=input('input',120,deskMessage('panel.thread_name'))
  title.required=false
  const fields=[el('label','',deskMessage('panel.first_message'),first)]
  if(t){
    first.value=t.acceptance
    fields.unshift(el('p','','#'+t.id+' '+t.title))
  }else fields.push(el('label','',deskMessage('panel.thread_name_optional'),title))
  fields.push(el('div','line launch-model',el('span','small',modelSummary(workerDefault)),
    btn('link',()=>deskEnvironment.conditions(t?{task:t.id,revision:t.revision}:{}),deskMessage('conditions.title'))))
  const here=()=>first.isConnected&&dialog.open&&coordinatorView()&&!projectLocked()&&!dispatchOff()
  let checkOnly=false,issue
  form(t?deskMessage('panel.new_live_thread'):deskMessage('thread.new'),fields,
    t?deskMessage('panel.send_this_message_in_a_new_codex'):
      deskMessage('panel.start_a_codex_chat_in_this_project'),
    deskMessage('panel.create_and_send'),async()=>{
      if(checkOnly){
        dialog.close()
        if(issue)return reviewLaunch(issue)
        switchTo('threads',true)
        return refresh(false,true,true)
      }
      const text=first.value
      if(!text.trim())throw Error(deskMessage('panel.enter_a_first_message'))
      const payload=t?{id:t.id,revision:t.revision,expected:t.state,text,workerDefault}:{title:title.value.trim(),text,workerDefault}
      const key=await launchRequest(payload)
      if(!here())return
      first.readOnly=title.readOnly=true
      let r
      try{
        r=await api(t?'launch':'new-thread',{...payload,key})
        if(!r.thread)throw Error()
      }catch(e){
        await refresh(false,true,true)
        if(!here())return
        issue=data?.launchIssues?.find(i=>i.key===key||t&&i.task===t.id)
        if(!issue&&e.httpStatus){
          first.readOnly=title.readOnly=false
          throw e
        }
        checkOnly=true
        $('hint').textContent=deskMessage('panel.creation_or_delivery_is_unconfirmed_check_the')
        $('submit').textContent=issue?deskMessage('panel.review_outcome'):deskMessage('panel.refresh_threads')
        return
      }
      clearLaunchKey(key)
      if(!t&&r.key){
        // A retry in a second tab may receive the original operation key.
        if(r.key!==key)clearLaunchKey(r.key)
        api('launch-seen',{thread:r.thread,key:r.key}).catch(()=>{})
      }
      if(!here())return
      // Indexing may lag turn/start. The initial send must never be repeated.
      checkOnly=true
      $('hint').textContent=deskMessage('panel.sent_waiting_for_the_new_thread_to')
      $('submit').textContent=deskMessage('panel.opening')
      for(let n=0;n<18;n++){
        if(!here())return
        await refresh(false,true,true)
        if(data?.workers.some(w=>w.id===r.thread))break
        await new Promise(done=>setTimeout(done,Math.min(1800,450+n*180)))
      }
      if(!here())return
      dialog.close()
      if(!openWorker(r.thread)){
        switchTo('threads',true)
        notice(deskMessage('panel.thread_created_refresh_after_codex_syncs_the'))
      }
    })
}
function linkTaskDialog(worker){
  if(!coordinatorView()||projectLocked()||worker.resolved||worker.transferring)return
  const owner=pageScope()
  const choices=data.tasks.filter(t=>!t.archived&&!t.thread&&!t.unavailable&&!data.launchIssues?.some(i=>i.task===t.id)).sort(byTime)
  const search=input('input',200,deskMessage('panel.search_by_title_or_task_number'))
  search.type='search';search.required=false;search.setAttribute('aria-label',search.placeholder)
  const list=el('div','task-choices')
  list.setAttribute('role','radiogroup');list.setAttribute('aria-label',deskMessage('panel.available_tasks'))
  const count=el('span','task-count')
  count.setAttribute('role','status')
  const current=choices.filter(t=>t.state!=='done'),completed=choices.filter(t=>t.state==='done')
  let selected=null,expanded=false,sending=false
  const history=btn('task-history',()=>{
    expanded=!expanded
    renderChoices()
  },icon('next'),deskMessage('failure.completed'),el('span','task-count',String(completed.length)))
  function renderChoices(){
    if(sending)return
    const query=search.value.trim().toLowerCase()
    const matches=t=>query.startsWith('#')?('#'+t.id).startsWith(query):
      !query||String(t.id)===query||t.title.toLowerCase().includes(query)
    const open=current.filter(matches),past=completed.filter(matches)
    const shown=query||expanded?open.concat(past):open
    history.hidden=!!query||!completed.length
    history.setAttribute('aria-expanded',String(expanded))
    count.textContent=query?String(shown.length):''
    if(!shown.includes(selected)){
      selected=null
      impact.textContent=deskMessage('panel.linking_a_task_sends_no_message')
    }
    $('submit').disabled=!selected
    list.replaceChildren()
    if(!shown.length){
      list.append(el('div','task-empty',query?deskMessage('panel.no_matching_tasks'):
        choices.length?deskMessage('panel.no_open_tasks_to_link'):deskMessage('panel.no_tasks_available_to_link')))
    }
    for(const t of shown){
      const radio=el('input','')
      radio.type='radio';radio.name='link-task';radio.value=String(t.id);radio.checked=t===selected
      radio.onchange=()=>{
        if(!radio.checked||sending||!radio.isConnected)return
        selected=t;$('submit').disabled=false
        impact.textContent=deskMessage('work.link_target',{number:t.id,name:worker.label+' · '+worker.id.slice(-6)})
      }
      const option=el('label','task-choice',radio,el('small','','#'+t.id),el('span','task-name',t.title,el('small','task-owner',taskOwner(t))),
        el('small','task-phase',names[t.state]),icon('check'))
      option.title=t.title
      list.append(option)
    }
    list.scrollTop=0
  }
  search.oninput=renderChoices
  search.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229)return
    if(e.key==='ArrowDown'){e.preventDefault();list.querySelector('input')?.focus()}
    if(e.key==='Enter')e.preventDefault()
  }
  const fields=[el('div','task-destination',worker.label+' · '+worker.id.slice(-6))]
  const impact=el('div','work-impact',deskMessage('panel.linking_a_task_sends_no_message'))
  impact.setAttribute('role','status')
  if(choices.length)fields.push(el('div','task-search',icon('search'),search,count))
  fields.push(list,history,impact)
  if(!choices.length)fields.push(btn('link',()=>{dialog.close();switchTo('tasks')},deskMessage('panel.view_tasks'),icon('next')))
  form(deskMessage('actions.link_existing_task'),fields,
    deskMessage('panel.linking_a_task_sends_no_message'),
    deskMessage('panel.confirm_link'),async()=>{
      if(!selected||sending)return
      const current=data?.workers.find(w=>w.id===worker.id)
      if(!current||owner!==pageScope()||current.revision!==worker.revision||current.resolved||current.transferring||
         current.archived||current.nativeArchived||current.unavailable||data.launchIssues?.some(i=>i.thread===worker.id||i.task===selected.id))
        throw Error(deskMessage('work.changed'))
      sending=search.disabled=history.disabled=list.inert=true
      try{await change(selected,'bind',{thread:worker.id,workerRevision:worker.revision})}
      finally{sending=search.disabled=history.disabled=list.inert=false}
    })
  renderChoices()
}
async function bindDialog(t){
  if(!coordinatorView()||projectLocked())return
  const owner=pageScope(),search=input('input',200,deskMessage('work.link_search'))
  const results=el('div','task-choices',deskMessage('panel.verifying_project_threads'))
  results.setAttribute('role','radiogroup')
  results.setAttribute('aria-label',deskMessage('panel.worker_thread'))
  search.type='search';search.required=false;search.setAttribute('aria-label',search.placeholder)
  const impact=el('p','work-impact',deskMessage('work.link_condition'))
  impact.setAttribute('role','status')
  let selected=null
  const valid=id=>{
    const w=data.workers.find(w=>w.id===id)
    return coordinatorView()&&!projectLocked()&&owner===pageScope()&&id!==data.coordinator&&
      !w?.resolved&&!w?.transferring&&!w?.archived&&!w?.nativeArchived&&!w?.unavailable&&
      !data.launchIssues?.some(i=>i.thread===id)
  }
  form(deskMessage('panel.link_a_worker_thread'),[el('strong','','#'+t.id+' · '+t.title),
    el('div','task-search',icon('search'),search),results,impact],
    deskMessage('panel.only_available_project_chats_are_listed_reopen'),deskMessage('panel.confirm_link'),async()=>{
      if(!selected||!valid(selected.id)||data.workers.find(w=>w.id===selected.id)?.revision!==selected.revision||
         data.launchIssues?.some(i=>i.task===t.id))
        throw Error(deskMessage('work.changed'))
      await change(t,'bind',{thread:selected.id,workerRevision:selected.revision})
    })
  $('submit').disabled=true
  search.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229)return
    if(e.key==='ArrowDown'){e.preventDefault();results.querySelector('input')?.focus()}
    if(e.key==='Enter')e.preventDefault()
  }
  try{
    const available=await api('candidates')
    if(!results.isConnected||!dialog.open||owner!==pageScope())return
    const choices=Object.entries(available).filter(([id])=>valid(id)).map(([id,label])=>({
      id,label:label||deskMessage('panel.untitled_worker_thread'),revision:data.workers.find(w=>w.id===id)?.revision}))
    const counts=new Map()
    for(const {id} of choices)counts.set(id.slice(-6),(counts.get(id.slice(-6))||0)+1)
    function draw(){
      const q=search.value.trim().toLocaleLowerCase()
      const shown=choices.filter(w=>(w.label+' '+w.id).toLocaleLowerCase().includes(q))
      if(!shown.includes(selected)){selected=null;impact.textContent=deskMessage('work.link_condition')}
      $('submit').disabled=!selected
      results.replaceChildren()
      if(!shown.length)results.append(el('div','task-empty',deskMessage(q?'work.no_matches':'panel.no_worker_threads_available')))
      for(const w of shown){
        const choice=el('input','')
        choice.name='worker';choice.type='radio';choice.value=w.id;choice.checked=selected===w
        const suffix=w.id.slice(-6),tag=counts.get(suffix)>1?w.id:suffix
        choice.onchange=()=>{
          if(!choice.isConnected||!choice.checked||!valid(w.id))return
          selected=w
          impact.textContent=deskMessage('work.link_target',{number:t.id,name:w.label+' · '+tag})
          $('submit').disabled=false
        }
        const option=el('label','task-choice',choice,el('bdi','task-name',w.label),el('small','task-worker-id',tag),icon('check'))
        option.title=w.label+' · '+w.id
        results.append(option)
      }
      results.scrollTop=0
    }
    search.oninput=draw;draw()
  }catch(e){if(results.isConnected){results.textContent=deskMessage('panel.unable_to_load_threads');$('hint').textContent=e.message}}
}
async function copyDraft(t){
  const prompt=t.thread?
    ('Verify the thread for task #'+t.id+' in this project, send the following instructions and follow up on the result.'):
    ('Assign task #'+t.id+' to a separate worker thread in this project and follow up.')
  try{
    await navigator.clipboard.writeText(prompt)
    notice(deskMessage('panel.copied_add_details_and_send_it_in'))
  }catch{
    const box=el('textarea','',prompt);box.readOnly=true
    form(deskMessage('panel.copy_prompt'),[box],deskMessage('panel.select_and_copy_the_prompt_to_the'),deskMessage('shell.close'))
    box.select()
  }
}
async function copyEntry(){
  const address=location.origin+location.pathname
  try{
    await navigator.clipboard.writeText(address)
    $('hint').textContent=deskMessage('panel.copied_paste_the_link_into_a_new')
  }catch{
    const box=el('input','')
    box.readOnly=true;box.value=address
    $('hint').replaceChildren(deskMessage('panel.copy_this_link_and_paste_it_into'),box)
    box.select()
  }
}
function projectInfo(){
  if(data?.setup)return coordinatorView()?startProject():notice(coordinatorOnly())
  const manage=coordinatorView()
  const item=(shape,label,open,id)=>{
    const button=btn('',()=>{dialog.close();open()},icon(shape),deskMessage(label))
    if(id)button.id=id
    return button
  }
  const options=el('div','project-tools',
    item('refresh','shell.verify_threads_and_refresh',()=>refresh(true),'refresh'),
    item('calendar','settings.scheduled_tasks',()=>deskCalendar.open(),'scheduleOpen'),
    item('usage','settings.usage',()=>deskSettings.open('usage')),
    item('history','settings.context_window',()=>deskSettings.open('context')))
  if(data.results&&window.deskResults)options.append(item('done','results.recent_results',()=>window.deskResults.open()))
  if(manage){
    if(data.threadLifecycle?.ref&&window.deskThreadLifecycle)options.append(item('done','lifetime.title',()=>window.deskThreadLifecycle.open(),'threadLifetime'))
    if(!projectLocked())options.append(item('plan','shell.get_started',()=>startProject(),'setupProject'))
    options.append(item('prPull','panel.github_repositories_and_prs',()=>deskPulls.open()),
      item('bell','panel.background_wake_ups',()=>runControls.settings()),
      item('lcPulse','lifecycle.diagnostics',()=>deskLifecycle.diagnose()),
      item('cloud','panel.environment_and_handoff',()=>deskSettings.open('environment')))
  }
  options.append(item('gear','shell.project_settings',()=>deskSettings.open()))
  const more=el('div','project-tools',item('tools','settings.advanced',()=>deskSettings.open('advanced')))
  if(manage){
    if(!projectLocked())more.append(item('plus','panel.plan_initial_tasks',()=>startProject('batch')),
      item('chain','lead-handoff.coordinator_handoff',()=>window.leadHandoff.open()))
    more.append(...deskLifecycle.shortcuts())
  }
  form(deskMessage('shell.overview')+' · v0.50.1',[
    data&&el('small','',roleName()),
    data&&!manage?el('p','',deskMessage('panel.browse_the_project_and_its_files_continue')):null,
    data&&options,
    data&&el('details','project-more',el('summary','',deskMessage('prefs.controls')),more),
    el('details','project-more',el('summary','',deskMessage('panel.reopen_overview_2')),
    el('p','note',data?.root||'Project Desk'),
    el('p','',deskMessage('panel.press_b_to_show_or_hide_the')),
    el('p','',deskMessage('panel.paste_the_local_link_into_a_new')),
    btn('action',copyEntry,icon('copy'),deskMessage('panel.copy_local_link'))),
    el('details','project-more',el('summary','',deskMessage('panel.project_scope')),
    el('p','',deskMessage('panel.threads_counts_all_project_threads_including_resolved')),
    ...(manage?[
    el('h3','',deskMessage('panel.manage_files')),
    el('p','',deskMessage('panel.in_context_click_to_link_a_local')),
    el('h3','',deskMessage('panel.manage_threads')),
    el('p','',deskMessage('panel.on_wide_screens_open_a_thread_and')),
    el('p','',data.sidebarLinked?
      deskMessage('panel.resolved_chats_move_to_the_resolved_section'):
      deskMessage('panel.resolved_threads_collapse_here_only')),
    el('p','',deskMessage('panel.click_for_actions_archiving_syncs_with_codex')),
    el('h3','',deskMessage('collab.coordination')),
    el('p','',deskMessage('panel.open_coordination_at_the_top_of_threads')),
    el('h3','',deskMessage('panel.view_chats_in_the_right_panel')),
    el('p','',deskMessage('panel.choose_threads_new_thread_to_send_a'))
    ]:[]),el('p','small',deskMessage('panel.task_status_comes_from_the_local_board')))
  ],'',deskMessage('shell.close'))
}
for(const [id,k] of [['cancel','close'],['create','plus'],['project','folder']])$(id).prepend(icon(k))
$('project').append(icon('down'))
$('project').onclick=projectInfo
$('settings').onclick=()=>deskSettings.open(data?.settings?.memoryPending&&!data.settings.pending?'memory':'general')
$('status').onclick=()=>connected?projectInfo():connect()
$('cancel').onclick=$('dismiss').onclick=dismissForm
dialog.oncancel=e=>{
  if(keepEditing||hasChanges()){
    e.preventDefault()
    if(keepEditing||!$('cancel').disabled)dismissForm()
  }
}
dialog.onclose=()=>{
  // A queued close event must not steal focus from a new form or another modal.
  if(dialog.open||retired)return
  keepEditing?.();hasChanges=()=>false
  const target=lastFocus,active=document.activeElement
  const inside=dialog.contains(active)
  clearEntry()
  lastFocus=null
  if(active&&active!==document.body&&!inside)return
  if(target?.isConnected&&!target.disabled)target.focus()
  // A board refresh can replace the button that opened the form.
  // Some browsers still report the closing input as active during close.
  if(document.activeElement===document.body||inside&&document.activeElement===active||dialog.contains(document.activeElement))
    $(connected?tab:'status').focus()
}
$('create').onclick=()=>tab==='threads'?launchDialog():compose('add')
for(const id of tabs)$(id).onclick=()=>switchTo(id)
$('query').placeholder=deskMessage('panel.search_tasks')
$('query').setAttribute('aria-label',$('query').placeholder)
$('query').oninput=render
let taskFilter='all'
const taskTabs=el('div','task-tabs')
taskTabs.setAttribute('role','group')
taskTabs.setAttribute('aria-label',deskMessage('work.filter'))
const taskButtons=new Map()
function markTaskFilter(){
  for(const [key,button] of taskButtons)button.setAttribute('aria-pressed',String(key===taskFilter))
}
for(const [key,label] of [['all','shell.all'],['open','work.open'],['done','failure.completed']]){
  const b=btn('',()=>{taskFilter=key;markTaskFilter();list.scrollTop=0;render()},deskMessage(label))
  b.localeKey=label;taskButtons.set(key,b);taskTabs.append(b)
}
markTaskFilter();$('filter').append(taskTabs)
function localizePanel(){
  chatSendHint=deskMessage('chat.enter_to_send_shift_enter_for_a')
  const top=list.scrollTop,position=detail.scrollTop
  $('query').placeholder=deskMessage('panel.search_tasks')
  $('query').setAttribute('aria-label',$('query').placeholder)
  taskTabs.setAttribute('aria-label',deskMessage('work.filter'))
  for(const button of taskButtons.values())button.textContent=deskMessage(button.localeKey)
  if(connected){
    serviceStatus(data)
  }
  deskLibrary.localize?.()
  deskActivity.localize?.()
  checkChat?.localize?.()
  render()
  list.scrollTop=top;detail.scrollTop=position
  if(connected&&snapshotLocale!==deskLocale)refresh(false,true)
}
// Arrows move focus without activating a command. Tab and Escape keep
// their native behavior in the topmost dialog.
document.addEventListener('keydown',e=>{
  if(e.isComposing||e.keyCode===229||e.altKey||e.ctrlKey||e.metaKey||e.defaultPrevented||
    !['ArrowUp','ArrowDown','Home','End'].includes(e.key))return
  const menu=e.target.closest?.('.project-tools,#threadMenu')
  if(!menu)return
  const items=[...menu.querySelectorAll('button:not(:disabled)')]
  const at=items.indexOf(e.target)
  if(at<0)return
  e.preventDefault()
  items[e.key==='Home'?0:e.key==='End'?items.length-1:(at+(e.key==='ArrowDown'?1:-1)+items.length)%items.length].focus()
})
document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.isComposing||e.keyCode===229||e.target.closest?.('dialog[open]')||e.key==='Escape'&&e.repeat)return
  if(retired||deskEnvironment.isOpen()||deskContext.isOpen()||deskPulls.isOpen()||deskLifecycle.isOpen()||deskSettings.isOpen()||deskCalendar.isOpen()||deskActivity.isOpen()||window.deskAttention?.isOpen()||window.deskResults?.isOpen()||window.deskFailure?.isOpen())return
  if(dialog.open||$('start').open||data?.setup||$('threadMenu').open||$('coordination').open||e.metaKey||e.ctrlKey||e.altKey)return
  if(tab==='context'&&data)return deskLibrary.keys(e)
  if(e.key==='Escape'){
    // A return can reopen a modal. Do not let the same key cancel it.
    if(stack.length){e.preventDefault();back()}
    else if(!$('filter').hidden){$('query').value='';render()}
  }else if(e.key==='/'&&!e.target.matches('textarea,input')){
    e.preventDefault()
    if(tab==='threads'){stack=[];render();$('findThread').focus()}
    else{stack=[];render();$('query').focus()}
  }
})
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&connected)refresh(false,true,true)})
window.addEventListener('focus',()=>{if(!document.hidden&&connected&&!refreshing)refresh(false,true,true)})
window.addEventListener('hashchange',()=>{
  const fresh=takeTicket()
  ticket=''
  if(fresh&&!retired){dialog.close();connect(fresh)}
})
window.addEventListener('pagehide',()=>{ticket='';if(opening){needsPair=true;clearOpening()}})
document.addEventListener('DOMContentLoaded',()=>{
  $('settings').append(icon('gear'))
  connect(ticket)
  ticket=''
},{once:true})
setInterval(()=>{
  if(!connected)return
  if(!document.hidden)refresh()
  else window.deskSystemAlerts?.sync(false)
},3000)
