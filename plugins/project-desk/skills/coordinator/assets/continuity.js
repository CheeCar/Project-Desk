'use strict'

// Only an authenticated snapshot may restore a view. A public session label,
// version, URL, or worker ID on its own cannot establish continuity.
window.deskContinuity=(()=>{
  const slot='desk-view-v1'
  const hex=(value,n)=>typeof value==='string'&&value.length===n&&/^[a-f0-9]+$/.test(value)
  const samePage=()=>location.origin===entryPage.origin&&location.pathname===entryPage.path&&!location.hash
  const identity=b=>b&&!b.setup&&b.root&&b.coordinator&&hex(b.away?.scope,32)&&
    typeof b.settings?.canEdit==='boolean'?JSON.stringify([b.root,b.coordinator,b.away.scope,b.settings.canEdit]):null
  const visible=(b,id)=>b.workers.some(w=>w.id===id&&!w.unavailable&&!w.archived&&!w.nativeArchived)
  let pending,attempted='',opened=false,incoming

  function code(value){
    value=value.trim()
    const prefix=entryPage.origin+entryPage.path+'#'
    if(/^\d{9}$/.test(value))return value
    if(value.startsWith(prefix)&&/^[\w-]{43}$/.test(value.slice(prefix.length)))return value.slice(prefix.length)
    return ''
  }
  function paired(info){
    if(!pending||!samePage()||!hex(info.session,32)||info.session===entryPage.session)return false
    // Never substitute a Basic session when an editor credential has expired.
    const name='project-desk-'+info.session
    try{
      const saved=(pending.editor?sessionStorage:localStorage).getItem(name)
      if(!saved||saved===key||saved.startsWith('once:'))return false
      key=saved;storageKey=name;entryPage.session=info.session
      guarded=info.guarded===true;needsPair=false
      return true
    }catch{return false}
  }
  async function check(epoch){
    if(!pending||!samePage())return
    try{
      const res=await fetch('/session',{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(4000)})
      const info=await res.json()
      if(!res.ok||info.recovery||key||retired||connected||opening||epoch!==connectionEpoch||dialog.open)return
      if(paired(info))await refresh(false,true,true)
    }catch{} // The explicit pairing control remains available.
  }
  function capture(board){
    const messages=[]
    for(const [id,d] of drafts.entries()){
      const sent=submissions.get(id)
      // A temporary directory outage must not erase an existing draft.
      // Hold it in memory until the same board verifies this member again.
      if(!board.unverified&&!visible(board,id))continue
      // Only draft fields and reading positions. Do not carry send tickets,
      // command approvals, queued prompts, live messages or pending callbacks.
      const {text,selection,model,provider,effort,reviewer,historyLimit,anchor}=d
      const unconfirmed=!!(d.unconfirmed||sent?.queued||sent?.sending&&sent.text)
      if(text||d.files.length||unconfirmed||model||effort||reviewer||historyLimit||readingPosition.has(id))
        messages.push([id,{text,selection,model,provider,effort,reviewer,historyLimit,anchor,unconfirmed,
          files:d.files.slice()},readingPosition.get(id)])
    }
    return {identity:identity(board),editor:coordinatorView(board),session:entryPage.session,
      tab,stack:stack.map(v=>v.thread?{thread:v.thread}:{task:v.task}),messages,
      taskFilter,query:$('query').value,search:$('findThread').value,scope:$('scope').value,
      top:list.scrollTop,detail:detail.scrollTop,library:tab==='context'?deskLibrary.position?.():null}
  }
  function retain(board){
    if(identity(board)&&!(board.unverified&&pending))pending=capture(board)
  }
  function restore(view,board,replace){
    const tasks=new Set(board.tasks.map(t=>t.id))
    if(replace){
      for(const [id,d,distance] of view.messages){
        if(!visible(board,id)||drafts.busy(id))continue
        Object.assign(drafts.record(id),d)
        if(Number.isFinite(distance))readingPosition.set(id,distance)
      }
    }
    tab=tabs.includes(view.tab)?view.tab:'threads'
    stack=view.stack.filter(v=>v.thread?visible(board,v.thread):tasks.has(v.task))
    taskFilter=view.taskFilter;markTaskFilter()
    $('query').value=view.query;$('findThread').value=view.search;$('scope').value=view.scope
    if(tab==='context'&&view.library)deskLibrary.restorePosition(view.library)
  }

  // A short-lived encrypted envelope stays in this tab through one reload.
  // The separate key lives only in the authorized service's memory.
  const utf8=new TextEncoder()
  async function material(fields){
    const reply=await api('overview-view',fields)
    if(!hex(reply.material,64))throw Error()
    const raw=Uint8Array.from(reply.material.match(/../g),pair=>parseInt(pair,16))
    const secret=await crypto.subtle.importKey('raw',raw,'AES-GCM',false,['encrypt','decrypt'])
    return {secret,handle:reply.handle,upgradeKey:reply.upgradeKey,tabReceipt:reply.tabReceipt,
      presentation:reply.presentation}
  }
  function parameters(fields,iv){
    return {name:'AES-GCM',iv,additionalData:utf8.encode(JSON.stringify([entryPage.origin,entryPage.path,fields]))}
  }
  async function save(view,fields,current){
    const saved=sessionStorage.getItem(storageKey)||localStorage.getItem(storageKey)
    const rotating=view.editor&&/^once:[A-Za-z0-9_-]{43}$/.test(saved)
    if(!saved||!rotating&&saved!==key)throw Error()
    const {secret,handle,presentation}=await material(fields)
    if(!current()||!hex(handle,32))throw Error()
    const iv=crypto.getRandomValues(new Uint8Array(12))
    const plain=JSON.stringify(view)
    const encrypted=await crypto.subtle.encrypt(parameters(fields,iv),secret,utf8.encode(plain))
    let binary=''
    const bytes=new Uint8Array(encrypted)
    for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192))
    const blob=JSON.stringify({expires:Date.now()+120000,handle,iv:[...iv],box:btoa(binary)})
    if(!current()||!samePage()||document.querySelector('dialog[open]')||
        data&&JSON.stringify(capture(data))!==plain)throw Error()
    sessionStorage.setItem(slot,blob)
    if(sessionStorage.getItem(slot)!==blob)throw Error()
    if(rotating&&presentation!==undefined){
      if(!/^[A-Za-z0-9_-]{43}$/.test(presentation)||sessionStorage.getItem(storageKey)!==saved)throw Error()
      sessionStorage.setItem(storageKey,presentation)
    }
    location.reload()
    retired=true;connected=false;turn++
  }
  async function read(fields,scope){
    let raw
    try{raw=sessionStorage.getItem(slot)}catch{return}
    if(!raw)return
    sessionStorage.removeItem(slot)
    attempted=fields.build
    const {expires,handle,iv,box}=JSON.parse(raw)
    if(!hex(handle,32)||!Number.isFinite(expires)||expires<Date.now()||iv?.length!==12)throw Error()
    const previous=key
    const {secret,upgradeKey,tabReceipt}=await material({...fields,handle})
    const bytes=Uint8Array.from(atob(box),c=>c.charCodeAt(0))
    const plain=await crypto.subtle.decrypt(parameters(fields,new Uint8Array(iv)),secret,bytes)
    const view=JSON.parse(new TextDecoder().decode(plain))
    if(upgradeKey!==undefined){
      if(!view.editor||view.identity!==scope||view.session!==entryPage.session||!samePage()||previous!==key||
          typeof upgradeKey!=='string'||!/^[A-Za-z0-9_-]{43}$/.test(upgradeKey)||
          !/^[A-Za-z0-9_-]{43}$/.test(tabReceipt)||sessionStorage.getItem(storageKey)!==previous)throw Error()
      // Keep the live key in memory only. Even a reload of this tab must
      // exchange a fresh, one-use receipt with the exact same service.
      sessionStorage.setItem(storageKey,'once:'+tabReceipt)
      key=upgradeKey
      view.upgraded=true
    }
    return view
  }
  async function prepare(board,current){
    const scope=identity(board)
    if(!scope||!samePage())return
    const fields={session:entryPage.session,scope:board.away.scope,build:board.overviewBuild}
    let view=pending,replace=!!view&&(view.reloaded||view.session!==entryPage.session),warning=''
    const upgrade=hex(fields.build,64)&&hex(entryPage.build,64)&&fields.build!==entryPage.build
    if(!opened){
      opened=true
      incoming=read(fields,scope)
    }
    if(incoming){
      try{
        const restored=await incoming
        if(restored){view=restored;view.reloaded=true;replace=true}
      }catch{warning='resume.unavailable'}
      if(current())incoming=null
    }
    if(!current())return
    if(board.upgradePending&&!upgrade&&!view?.upgraded){
      needsPair=true;key='';turn++;refreshing=false
      offline(deskMessage('resume.unavailable'))
      return
    }
    if((view&&view.identity!==scope)||(data&&identity(data)&&identity(data)!==scope)){
      pending=null
      return {apply(){
        pending=null
        views.clear();stack=[];tab='threads';taskFilter='all';markTaskFilter()
        $('findThread').value=$('query').value='';$('scope').value='all'
        deskLibrary.reset()
      },finish:()=>notice(deskMessage('resume.different'))}
    }
    if(board.unverified&&(view||upgrade)){
      pending=view
      return {finish:()=>notice(deskMessage('resume.unverified'))}
    }
    if(upgrade&&attempted!==fields.build)view??=capture(data||board)
    if(view&&(replace||upgrade)){
      // Never transfer a draft for a removed or still unavailable member
      // across the reload boundary, even inside the encrypted envelope.
      view={...view,messages:view.messages.filter(([id])=>visible(board,id))}
    }
    if(upgrade&&attempted!==fields.build){
      if(view.messages.some(([,d])=>d.files.length)||[...drafts.entries()].some(([,d])=>d.reading||d.files.length)||
          pausedEntry||document.querySelector('dialog[open]')||
          [...submissions.values()].some(s=>s.sending)){
        warning='resume.deferred'
      }else{
        attempted=fields.build
        try{await save(view,fields,current);return}
        catch{warning='resume.deferred'}
      }
    }
    if(!current())return
    pending=null
    return {apply(){if(view)restore(view,board,replace)},finish(){
      if(view){list.scrollTop=view.top;detail.scrollTop=view.detail}
      if(warning)notice(deskMessage(warning))
    }}
  }
  return {retain,waiting:()=>!!pending,code,paired,check,prepare}
})()
