'use strict'

// System notifications are a browser opt-in. The board's inbox, read
// receipts, and delivery grants are independent of this local cursor.
window.deskSystemAlerts=(()=>{
  const t=(name,args)=>deskMessage('desktop.'+name,args)
  const slot=id=>'desk-system-v1:'+id
  const scope=()=>connected&&coordinatorView()&&!data?.setup&&
    /^[a-f0-9]{32}$/.test(data?.away?.scope)?data.away.scope:null
  const kinds=['messages','requests','finished','errors','schedule','quota','tasks']
  const outcomes=['requested','shown','failed']
  let panel,working=null,polling=null,next=0,issue='',current='',serial=0,active=null
  let permissionWatch
  function permission(){
    try{
      const N=window.Notification
      if(!window.isSecureContext||typeof N!=='function'||typeof N.requestPermission!=='function')
        return 'unsupported'
      if(N.permission==='denied')return 'denied'
      if(!window.navigator?.locks?.request)return 'restricted'
      return ['default','denied','granted'].includes(N.permission)?N.permission:'unsupported'
    }catch{return 'unsupported'}
  }
  const position=d=>d&&Array.isArray(d.heads)&&d.heads.length===3&&
    d.heads.every(n=>Number.isSafeInteger(n)&&n>=0)&&Array.isArray(d.categories)&&
    d.categories.length<=kinds.length&&d.categories.every(c=>kinds.includes(c))
  function saved(id){
    if(!id)return null
    try{
      const raw=localStorage.getItem(slot(id))
      if(!raw)return null
      const optIn=JSON.parse(raw)
      const cursor=JSON.parse(localStorage.getItem(slot(id)+':cursor'))
      const last=JSON.parse(localStorage.getItem(slot(id)+':result'))
      const state=cursor?.epoch===optIn.epoch?cursor:optIn
      if(position(state)&&state.scope===id&&typeof state.epoch==='string'&&state.epoch&&
          (!state.outcome||outcomes.includes(state.outcome))){
        if(state.claim&&last?.claim===state.claim&&last.epoch===state.epoch&&outcomes.includes(last.outcome))
          state.outcome=last.outcome
        return state
      }
    }catch{}
    issue='storage'
    return null
  }
  // Only the explicit opt-in writes the authorization slot. A delayed
  // callback cannot revive it or replace a newer tab's delivery cursor.
  function write(id,state,suffix=''){
    try{
      const name=slot(id)+suffix
      const value=state?JSON.stringify(state):null
      if(state)localStorage.setItem(name,value)
      else for(const part of ['',':cursor',':result'])localStorage.removeItem(name+part)
      if(localStorage.getItem(name)===value)return true
    }catch{}
    issue='storage'
    return false
  }
  function closeAlert(){
    const previous=active
    active=null
    try{previous?.close()}catch{}
  }
  function revoke(id,state){
    if(!state||!['denied','default'].includes(permission()))return false
    if(saved(id)?.epoch===state.epoch){
      serial++;stopWaiting();polling=null
      write(id,null)
      closeAlert()
    }
    return true
  }
  function watchPermission(){
    if(permissionWatch||!scope())return
    // Observe existing access only. A change back to granted is not opt-in.
    permissionWatch=true
    try{
      window.navigator.permissions?.query?.({name:'notifications'}).then(status=>{
        permissionWatch=status
        status.addEventListener('change',()=>{
          const id=scope()
          if(working&&permission()==='denied')stopWaiting()
          if(id)revoke(id,saved(id))
          render()
        })
      }).catch(()=>{}) // Polls also verify access in browsers without a watcher.
    }catch{}
  }
  function stopWaiting(reason=''){
    if(!working)return
    clearTimeout(working.timer)
    working.release()
    working=null
    issue=reason
    render()
  }
  function dismiss(){
    panel=null
    stopWaiting()
  }
  function disconnect(){
    serial++;stopWaiting();polling=null;current='';next=0;issue=''
    closeAlert()
  }
  function locked(state){
    // A hidden tab can have a paused snapshot long after a verified resume.
    return projectLocked()&&!(Number.isSafeInteger(state?.revision)&&
      state.revision>data?.lifecycle?.revision)
  }
  function render(){
    if(!panel?.node.isConnected)return
    const id=scope(),state=saved(id),p=permission()
    const enabled=!!state
    if(!enabled&&p==='granted'&&['cancelled','timeout'].includes(issue))issue=''
    const status=!id?'basic':issue==='storage'?issue:working?working.stage:
      !enabled&&p==='default'&&issue?issue:p!=='granted'?p:
      !enabled?issue||'off':locked(state)||state.paused?'paused':issue||state.outcome||'on'
    const {info,button,context}=panel
    const text=t(status)
    if(info.textContent!==text)info.textContent=text
    const detail=working?'':t(!id?'inbox':enabled?'scope':'explain')
    if(context.textContent!==detail)context.textContent=detail
    button.hidden=!id
    button.disabled=!working&&!enabled&&(issue==='storage'||projectLocked()||data?.upgradePending||
      ['unsupported','restricted','denied'].includes(p))
    button.textContent=t(working?'stopWaiting':enabled?'disable':p==='default'?'ask':'enable')
  }
  function supportedStorage(id){
    try{
      localStorage.getItem(slot(id))
      return true
    }catch{issue='storage';render();return false}
  }
  async function configure(){
    const id=scope()
    if(!id)return
    if(working)return stopWaiting('cancelled')
    issue=''
    const state=saved(id)
    if(state){
      serial++
      write(id,null)
      closeAlert()
      render()
      return
    }
    if(projectLocked()||data.upgradePending||issue==='storage'||!supportedStorage(id))return
    const generation=++serial,session=key,origin=panel,revision=data.lifecycle?.revision
    const attempt=working={}
    const cancelled=new Promise(resolve=>{attempt.release=resolve})
    const valid=()=>working===attempt&&generation===serial&&id===scope()&&session===key&&!projectLocked()&&
      !data.upgradePending&&revision===data.lifecycle?.revision&&origin===panel&&origin.node.isConnected
    async function wait(stage,read){
      const start=Date.now(),limit=15000
      const expire=()=>{
        if(working===attempt)stopWaiting(stage==='waiting'?'timeout':'unavailable')
      }
      attempt.stage=stage
      render()
      attempt.timer=setTimeout(expire,limit)
      const value=await Promise.race([read(),cancelled])
      clearTimeout(attempt.timer)
      // Background timers can be throttled or suspended past the deadline.
      if(Date.now()-start>=limit||Date.now()<start)expire()
      return value
    }
    try{
      // Permission can only be requested by this explicit button gesture.
      if(permission()==='default'){
        const answer=await wait('waiting',()=>new Promise((resolve,reject)=>{
          const done=value=>{
            // Late permission may change the button, never the opt-in.
            if(working!==attempt&&origin===panel&&id===scope()&&session===key)render()
            resolve(value)
          }
          const result=window.Notification.requestPermission(done)
          if(result?.then)result.then(done,reject)
          else if(permission()!=='default')done(permission())
        }))
        if(answer&&answer!=='granted')return
      }
      if(!valid()||permission()!=='granted')return
      const base=await wait('checking',()=>api('system-events',{scope:id,heads:null,categories:[]}))
      if(!valid()||permission()!=='granted'||saved(id))return
      if(!position(base)||base.scope!==id||base.paused!==false||base.unavailable)throw Error()
      write(id,{scope:id,epoch:crypto.randomUUID(),heads:base.heads,categories:base.categories})
      watchPermission()
      next=0
    }catch{if(valid()&&issue!=='storage')issue='unavailable'}
    finally{if(working===attempt)stopWaiting(issue)}
  }
  function report(id,epoch,claim,outcome){
    if(scope()!==id)return
    const state=saved(id)
    if(state?.epoch!==epoch||state.claim!==claim)return
    if(state.outcome==='failed')return
    if(write(id,{epoch,claim,outcome},':result')&&outcome==='failed'&&!document.hidden)notice(t('failed'))
    render()
  }
  function display(id,state){
    const {epoch,claim}=state
    const end=result=>report(id,epoch,claim,result)
    try{
      closeAlert()
      // Never include names, file paths, counts, message bodies or URLs.
      const event=new window.Notification('Project Desk',{body:t('body'),tag:'desk-'+id})
      active=event
      event.onshow=()=>end('shown')
      event.onerror=()=>end('failed')
      event.onclick=()=>{
        const latest=saved(id)
        if(id!==scope()||latest?.epoch!==epoch||latest.claim!==claim||latest.paused||
            locked(latest)||permission()!=='granted')return
        window.focus()
        if(!document.querySelector('dialog[open]'))deskActivity.open('messages')
      }
    }catch{end('failed')}
  }
  async function poll(id,state){
    const session=key,generation=serial,request={}
    const valid=()=>id===scope()&&session===key&&serial===generation&&!data?.upgradePending&&
      saved(id)?.epoch===state.epoch
    polling=request
    try{
      // A frozen tab must not own the Web Lock while awaiting a network read.
      const revision=data?.lifecycle?.revision
      const reply=await api('system-events',{scope:id,heads:state.heads,categories:state.categories,
        ...(Number.isSafeInteger(revision)?{revision}:{})})
      if(!valid()||revoke(id,state)||permission()!=='granted')return
      if(!position(reply)||reply.scope!==id||reply.unavailable||typeof reply.paused!=='boolean'||
          typeof reply.notify!=='boolean'||(Number.isSafeInteger(revision)&&
          (!Number.isSafeInteger(reply.revision)||reply.revision<revision))||
          reply.heads.some((n,i)=>n<state.heads[i]))throw Error()
      await window.navigator.locks.request(slot(id),{ifAvailable:true},lock=>{
        if(!lock||!valid()||revoke(id,state)||permission()!=='granted')return
        const before=saved(id)
        // A different tab might have handled part of this range already.
        // Re-read any remainder from the new cursor instead of replaying it.
        if(!before||before.epoch!==state.epoch||before.heads.some((n,i)=>n!==state.heads[i])||
            before.categories.join()!==state.categories.join()||
            before.revision!==state.revision||before.paused!==state.paused||
            reply.revision<data?.lifecycle?.revision||reply.revision<before.revision||
            (!reply.paused&&locked(reply))){
          next=0
          return
        }
        issue=''
        const paused=reply.paused
        const notify=!paused&&reply.notify===true&&reply.heads.some((n,i)=>n>before.heads[i])
        const updated={...before,heads:reply.heads,categories:reply.categories,paused,revision:reply.revision}
        if(notify)Object.assign(updated,{claim:crypto.randomUUID(),outcome:'requested'})
        if(JSON.stringify(updated)===JSON.stringify(before))return
        // Reserve before the browser call. Unknown or failed deliveries are
        // never replayed by a reconnect, a competing tab, or a service restart.
        if(write(id,updated,':cursor')&&notify&&valid()&&saved(id)?.claim===updated.claim&&
            !revoke(id,updated)&&permission()==='granted')display(id,updated)
      })
    }catch{if(valid()&&!revoke(id,state)&&issue!=='storage')issue='unavailable'}
    finally{if(polling===request)polling=null;render()}
  }
  function sync(force=false){
    const id=scope()
    if(current!==id){disconnect();current=id}
    if(working&&(projectLocked()||data?.upgradePending||!panel?.node.isConnected))stopWaiting()
    const state=saved(id)
    if(revoke(id,state)){render();return}
    if(state)watchPermission()
    render()
    if(!id||!state||working||polling||data.upgradePending||permission()!=='granted'||
        (!force&&Date.now()<next&&next-Date.now()<=15000))return
    next=Date.now()+(document.hidden?15000:6000)
    return poll(id,state)
  }
  function section(){
    dismiss()
    watchPermission()
    const button=btn('action',configure)
    const context=el('div','ps-hint'),info=el('div','ps-hint')
    info.setAttribute('role','status')
    context.id='desktop-scope'
    info.id='desktop-status'
    button.setAttribute('aria-describedby',info.id+' '+context.id)
    const node=el('section','ps-group desktop-alerts',el('div','ps-title',t('title')),
      info,context,button)
    panel={node,button,context,info}
    queueMicrotask(render)
    return node
  }
  window.addEventListener('storage',e=>{
    if(current&&(e.key===null||e.key===slot(current)||e.key?.startsWith(slot(current)+':'))){
      if(working&&(e.key===null||e.key===slot(current)))stopWaiting()
      if(!saved(current))closeAlert()
      render()
    }
  })
  return {section,sync,disconnect,dismiss}
})()
