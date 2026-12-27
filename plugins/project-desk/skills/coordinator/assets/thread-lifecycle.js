'use strict'

// No additional polling. Only a fresh, visible Coordinator snapshot can start
// a check. All tabs, including basic views, protect local drafts with Web Locks.
window.deskThreadLifecycle=(()=>{
  const t=(key,values)=>deskMessage('lifetime.'+key,values)
  const policy=()=>data?.threadLifecycle
  const editor=()=>connected&&data?.settings?.canEdit===true&&!!policy()?.ref
  const allowed=()=>editor()&&!projectLocked()&&!dispatchOff()&&!data.unverified&&!data.missingWorkers&&!data.backgroundError
  const holds=new Map(),cooldown=new Map(),attempted=new Set()
  let failed=false,checking=false,prefix='',cursor=0
  function supported(){
    try{return !failed&&!!navigator.locks?.request&&!!navigator.locks.query}catch{return false}
  }
  const elsewhere=()=>!!document.querySelector('dialog[open]')||!!window.deskKeep?.hasDraft()
  const selected=id=>stack.some(s=>s.thread===id||s.task&&data.tasks.some(v=>v.id===s.task&&v.thread===id))
  const busy=id=>selected(id)||drafts.busy(id)||submissions.has(id)||threadEdits.has(id)
  function guard(){
    if(!connected||!policy()?.scope||!supported())return
    const current='desk-lifetime:'+policy().scope+':'
    if(current!==prefix){
      prefix=current
      cooldown.clear();attempted.clear();cursor=0
    }
    const names=new Set()
    if(elsewhere()||data.unverified||data.missingWorkers)names.add(prefix+'edit')
    for(const w of data.workers)if(busy(w.id))names.add(prefix+w.ref)
    for(const [name,release] of holds)if(!names.has(name)){
      holds.delete(name)
      release()
    }
    for(const name of names)if(!holds.has(name)){
      const held=new Promise(resolve=>holds.set(name,resolve))
      navigator.locks.request(name,{mode:'shared'},()=>held).catch(()=>{failed=true})
    }
  }
  // Never store draft contents, names, or attachment details in a lock.
  function protect(){
    try{guard()}catch{failed=true}
  }
  for(const event of ['input','change','drop','paste','click','focusin','close','toggle','visibilitychange'])
    document.addEventListener(event,()=>queueMicrotask(protect),true)

  function eligible(w){
    const entry=policy()?.workers?.[w.id]
    return entry?.mode==='temporary'&&entry.ended===true&&!entry.expired&&entry.ref&&w.ref&&
      !w.pinned&&!w.resolved&&!w.unavailable&&!w.archived&&!w.nativeArchived&&!w.transferring&&!w.hasGoal&&
      !sidebarPending(w)&&!w.live?.active&&!w.live?.pending&&!unread(w)&&!busy(w.id)&&
      !data.wake?.threads?.includes(w.id)&&!data.pairWake?.threads?.includes(w.id)&&!data.attention?.items?.some(i=>i.thread===w.id)&&
      !data.launchIssues?.some(i=>i.thread===w.id)&&!data.tasks.some(i=>i.thread===w.id&&i.state!=='done')&&
      !data.reviews?.some(r=>r.sender===w.id&&r.state==='pending')
  }
  function ready(){
    return supported()&&allowed()&&policy().enabled===true&&!document.hidden&&!elsewhere()
  }
  async function check(w,scope){
    const ref=policy().workers[w.id].ref,fields={thread:w.id,revision:w.revision,ref}
    const handle=w.ref,owner=data.coordinator,board=policy().scope
    const current=()=>{
      if(!ready()||prefix!==scope||policy().scope!==board||owner!==data.coordinator||
          policy().workers[fields.thread]?.ref!==ref)return false
      const live=data.workers.find(v=>v.id===w.id)
      return live&&live.ref===handle&&live.revision===fields.revision&&eligible(live)
    }
    async function clear(){
      const {held,pending}=await navigator.locks.query()
      return ![...held,...pending].some(l=>l.name===scope+'edit'||l.name===scope+handle)&&current()
    }
    if(!await clear())return
    cooldown.set(w.id,{ref,until:Date.now()+45000})
    const plan=await api('thread-auto-check',fields)
    if(!plan?.ready||!plan.ticket||!plan.turn||!await clear())return
    const live=data.workers.find(v=>v.id===w.id)?.live
    if(live?.turn&&live.turn!==plan.turn)return
    // An interrupted write must be reconciled from the board. Never replay
    // the ticket or synthesize a resolved row from the preflight.
    attempted.add(ref)
    let result
    try{result=await api('thread-auto-apply',{...fields,ticket:plan.ticket})}
    catch{}
    if(!editor()||prefix!==scope)return
    await refresh(false,true,true)
    if(!editor()||prefix!==scope)return
    const row=data.workers.find(i=>i.id===w.id)
    if(row?.resolved&&row.revision===fields.revision+1){
      notice(t(sidebarPending(row)?'partial':'resolved',{name:row.label}))
    }else if(!result?.ok)notice(t('verify'))
  }
  function sync(manual=false){
    protect()
    if(checking||!ready())return
    // A user-initiated verification gets new evidence and a new ticket.
    if(manual){attempted.clear();cooldown.clear()}
    const workers=data.workers
    for(let n=0;n<workers.length;n++){
      const index=(cursor+n)%workers.length,w=workers[index],entry=policy().workers[w.id]
      if(!entry?.ended||attempted.has(entry.ref)||!eligible(w))continue
      const last=cooldown.get(w.id)
      if(last?.ref===entry.ref&&last.until>Date.now())continue
      checking=true
      cursor=index+1
      const scope=prefix
      navigator.locks.request(scope+'check',{ifAvailable:true},async lock=>{
        if(lock&&ready()&&scope===prefix){
          try{await check(w,scope)}
          catch{cooldown.set(w.id,{ref:entry.ref,until:Date.now()+45000})}
        }
      }).catch(()=>{failed=true}).finally(()=>{checking=false})
      return
    }
  }

  const note=message=>el('p','lifetime-note',message)
  function status(w){
    const entry=policy()?.workers?.[w.id]
    if(w.resolved)return deskMessage('shell.resolved')
    if(!entry)return t('unspecified')
    if(entry.expired)return t('expired')
    if(entry.ended)return attempted.has(entry.ref)?t('verify'):t('accepted')
    return t(entry.mode)
  }
  async function save(payload){
    const scope=policy()?.scope
    const submit=$('form').onsubmit
    try{
      const result=await api('thread-lifecycle',payload)
      if(payload.action==='set'?result.mode!==payload.mode:result.enabled!==(payload.action==='enable'))
        throw Error(t('verify'))
    }catch(e){
      await refresh(false,true,true)
      throw Error(e.httpStatus?e.message:t('verify'))
    }
    if(dialog.open&&submit===$('form').onsubmit)dialog.close()
    await refresh(false,true,true)
    if(editor()&&policy().scope===scope)notice(t('saved'))
  }
  function edit(w){
    if(!editor()||projectLocked())return
    const current=data.workers.find(r=>r.id===w.id)
    const entry=policy().workers[w.id]
    if(!entry||!current||current.revision!==w.revision||current.resolved||current.transferring)
      return notice(t('verify'))
    const select=el('select','')
    for(const mode of ['unspecified','long-term','temporary'])select.append(new Option(t(mode),mode))
    select.value=entry.mode
    const rule=entry.tasks.length?t('tasks',{tasks:entry.tasks.map(n=>'#'+n).join(', ')}):t('review')
    const detail=note('')
    const protection=note(t('tabs'))
    select.onchange=()=>{
      const temporary=select.value==='temporary'
      detail.textContent=temporary?rule:t('keep')
      protection.hidden=!temporary||!policy()?.enabled
    }
    select.onchange()
    const settings=btn('link',open,t('title')+' · '+t(policy().enabled?'on':'off'))
    const renewal=entry.mode==='temporary'
    form(t('lifetime'),[el('bdi','lifetime-id',w.label+' · '+w.id),note(status(w)),
      el('label','',t('assignment'),select),detail,renewal?note(t('renew')):null,protection,settings],
      t('manual'),deskMessage('shell.save'),async()=>{
        if(!editor()||policy().workers[w.id]?.ref!==entry.ref)throw Error(t('verify'))
        await save({action:'set',thread:w.id,revision:w.revision,ref:entry.ref,mode:select.value})
      })
  }
  function open(){
    if(!editor())return
    const {ref,enabled,workers}=policy()
    const rows=data.workers.filter(w=>!w.resolved&&workers[w.id]?.mode==='temporary')
    const list=el('div','lifetime-list',...rows.map(w=>{
      const item=btn('row',()=>edit(w),el('span','body',el('bdi','headline',w.label),
        el('span','caption',w.id.slice(-6)+' · '+status(w))),icon('next'))
      item.disabled=projectLocked()||!!w.transferring
      item.title=w.id
      return item
    }))
    const state=enabled?(!supported()||!allowed()?'suspended':'on'):'off'
    const items=[el('strong','lifetime-state',t(state)),note(t('how')),note(t('tabs')),
      note(t('protection')),note(t(data.sidebarLinked?'linked':'local')),note(t('manual')),
      note(t('scope',{n:rows.length})),list]
    if(!supported())items.unshift(note(t('unsupported')))
    const action=enabled?'stop':'enable'
    const canChange=enabled||supported()&&allowed()
    form(t('title'),items,canChange?'':t('unavailable'),canChange?t(action):deskMessage('shell.close'),
      canChange?async()=>{
        if(!editor()||ref!==policy().ref||!enabled&&(!supported()||!allowed()))throw Error(t('verify'))
        await save({action,ref})
      }:null)
  }
  return {sync,protect,open,edit,status}
})()
