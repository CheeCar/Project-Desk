'use strict'

// Only a deliberate check reads native state. A suggestion opens the original
// thread, where the existing, separately authorized resolution control lives.
window.deskSuggestions=(()=>{
  let title,reasons
  deskOnLanguage(()=>{
    title=deskMessage('suggestions.resolution_suggestions')
    reasons={
      approved:deskMessage('suggestions.review_approved'),
      merged:deskMessage('suggestions.linked_pr_merged'),
      idle:deskMessage('suggestions.inactive_for_at_least_7_days')
    }
  })
  const launch=btn('suggestions-button',open,icon('done'),el('span','',title))
  launch.title=title
  launch.hidden=true
  launch.setAttribute('aria-label',title)
  launch.setAttribute('aria-haspopup','dialog')
  $('threadTools').append(launch)
  const rows=el('div',''),status=el('div','small suggestions-status')
  status.setAttribute('role','status')
  const more=btn('link suggestions-more',()=>check(false),deskMessage('suggestions.check_next_group'))
  const retry=compactIcon('refresh',deskMessage('context-window.check_again'),()=>check(true))
  const box=el('dialog','thread-suggestions',
    el('div','line',el('strong','',title),grow(),retry,compactIcon('close',deskMessage('shell.close'),close)),
    el('p','suggestions-note',deskMessage('suggestions.check_threads_with_approved_work_a_merged')),
    rows,status,more)
  deskOnLanguage(changed=>{
    box.setAttribute('aria-label',title)
    if(!changed)return
    launch.lastElementChild.textContent=title
    launch.title=title
    launch.setAttribute('aria-label',title)
    box.querySelector('strong').textContent=title
    box.querySelector('.suggestions-note').textContent=deskMessage('suggestions.check_threads_with_approved_work_a_merged')
    more.textContent=deskMessage('suggestions.check_next_group')
    deskButtonTitle(retry,'context-window.check_again')
    deskButtonTitle(box.querySelector('.line button:last-child'),'shell.close')
  })
  box.oncancel=e=>{e.preventDefault();close()}
  box.onkeydown=e=>e.stopPropagation()
  document.body.append(box)
  let session=null
  const allowed=()=>connected&&data?.settings?.canEdit===true&&!data.setup&&!projectLocked()
  function eligible(){
    const busy=new Set(data.tasks.filter(t=>t.state!=='done').map(t=>t.thread))
    for(const i of data.attention?.items||[])if(i.thread)busy.add(i.thread)
    for(const i of data.launchIssues||[])busy.add(i.thread)
    for(const i of data.reviews||[])if(i.state==='pending')busy.add(i.sender)
    return new Map(data.workers.filter(w=>!w.resolved&&!w.archived&&!w.pinned&&!w.transferring&&!w.hasGoal&&
      !w.unavailable&&!w.live?.active&&!w.live?.pending&&!sidebarPending(w)&&!busy.has(w.id)&&
      !submissions.has(w.id)&&!threadEdits.has(w.id)&&!drafts.busy(w.id)).map(w=>[w.id,w]))
  }
  function available(w,item){
    if(!w||w.revision!==item.revision||w.live?.turn&&w.live.turn!==item.turn)return false
    if(item.needsSeen===false)return true
    // A panel visit is local. Never acknowledge native messages to make a match.
    try{return localStorage.getItem(seenKey(w.id))===item.turn}catch{return false}
  }
  function close(){
    session=null
    if(box.open)box.close()
    rows.replaceChildren()
  }
  function sync(){
    launch.hidden=!allowed()
    if(!box.open)return
    if(!allowed()||!session||session.owner!==data.coordinator)return close()
    draw()
  }
  function draw(){
    const current=eligible(),s=session
    s.items=s.items.filter(i=>available(current.get(i.thread),i))
    // An unrelated board refresh should leave keyboard focus and scroll alone.
    const signature=JSON.stringify(s.items.map(i=>[i.thread,current.get(i.thread).label]))
    if(s.signature!==signature){
      s.signature=signature
      rows.replaceChildren(...s.items.map(i=>row(s,i,current.get(i.thread))))
    }
    retry.disabled=s.loading
    more.hidden=s.loading||!s.todo.length||s.failed
    const notes=[]
    if(s.loading)notes.push(deskMessage('suggestions.checking_original_threads'))
    else if(s.failed)notes.push(deskMessage('suggestions.check_incomplete_try_again'))
    else{
      if(!s.items.length)notes.push(deskMessage('suggestions.no_suggestions_so_far'))
      if(s.incomplete||data.unverified||data.missingWorkers)notes.push(deskMessage('suggestions.unverified_threads_were_skipped'))
      if(s.todo.length)notes.push(deskMessage('suggestions.remaining',{n:s.todo.length}))
    }
    const note=notes.join(' ')
    if(status.textContent!==note)status.textContent=note
  }
  function row(s,i,w){
    return btn('row',()=>{
      if(!box.open||s!==session||!s.items.includes(i)||!allowed()||s.owner!==data.coordinator)return
      if(!available(eligible().get(i.thread),i))return draw()
      close()
      visit({thread:i.thread})
    },icon('chat'),el('span','body',
      el('span','line',el('span','headline',w.label),grow(),time(new Date(i.at*1000).toISOString().slice(0,19).replace('T',' '))),
      el('span','caption',i.thread.slice(-6),' · ',reasons[i.reason])),icon('next'))
  }
  async function check(reset){
    if(!box.open||!allowed()||session?.loading)return
    const current=eligible()
    if(reset)session={owner:data.coordinator,todo:[...current.values()],items:[]}
    const s=session
    if(!s||s.owner!==data.coordinator)return close()
    s.todo=s.todo.filter(w=>current.get(w.id)?.revision===w.revision)
    const workers=s.todo.splice(0,16).map(w=>({thread:w.id,revision:w.revision}))
    if(!workers.length)return draw()
    s.loading=true
    draw()
    try{
      const r=await api('thread-suggestions',{workers})
      if(session!==s)return
      s.incomplete||=r.incomplete
      for(const i of r.items){
        if(workers.some(w=>w.thread===i.thread&&w.revision===i.revision)&&Object.hasOwn(reasons,i.reason)&&
          typeof i.turn==='string'&&i.turn&&Number.isSafeInteger(i.at)&&i.at>0&&i.at<=Date.now()/1000&&
          !s.items.some(v=>v.thread===i.thread))s.items.push(i)
      }
    }catch{s.failed=true}
    finally{
      s.loading=false
      if(session===s)sync()
    }
  }
  function open(){
    if(!allowed()||box.open)return
    box.showModal()
    check(true)
  }
  return {sync,close,isOpen:()=>box.open}
})()
