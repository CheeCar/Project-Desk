'use strict'

// Persist opaque positions, never account credentials, chat text, paths,
// notification bodies or the titles of private work.
window.deskAway=(()=>{
  const prefix='desk-away-v1:',memory=new Map(),localOnly=new Set()
  let suspended=!!document.hidden,returning=true,gap=false,scope='',report=null,fresh=false,epoch=0
  const categories=['messages','requests','tasks','errors','finished','schedule','quota']
  const labels={
    notice:deskMessage('away.thread_notice_received'),submission:deskMessage('away.thread_review_submitted'),
    mail:deskMessage('away.coordination_message_received'),proposal:deskMessage('away.new_instruction_suggestion'),
    task:deskMessage('away.task_created'),working:deskMessage('away.task_in_progress'),done:deskMessage('away.task_completed'),
    review:deskMessage('away.task_moved_to_inbox'),approval:deskMessage('away.approval_requested'),
    pull:deskMessage('away.pr_updated'),retry:deskMessage('away.work_resumed'),
    finished:deskMessage('away.turn_ended'),messages:deskMessage('away.message_received'),
    requests:deskMessage('away.approval_requested'),tasks:deskMessage('away.task_updated'),
    errors:deskMessage('away.run_issue_reported'),schedule:deskMessage('away.scheduled_run_started'),
    quota:deskMessage('away.quota_updated')
  }
  const token=x=>typeof x==='string'&&/^[0-9a-f]{32}$/.test(x)
  const validRefs=(list,max)=>Array.isArray(list)&&list.length<=max&&list.every(token)
  const hidden=()=>suspended||document.hidden
  const enabled=(d,k)=>categories.includes(k)&&d.settings?.notifications?.[k]!==false
  const permitted=(d,e)=>enabled(d,e.category)&&(d.settings?.canEdit===true||
    !['notice','submission','proposal','pull','approval'].includes(e.kind)&&e.category!=='requests')
  function read(id){
    if(localOnly.has(id))return memory.get(id)
    let raw
    try{raw=localStorage.getItem(prefix+id)}catch{return memory.get(id)}
    if(!raw)return memory.get(id)
    try{
      const v=JSON.parse(raw)
      if(v.scope!==id||!v.heads||!validRefs(v.pending,200)||!Array.isArray(v.muted)||
          Object.values(v.heads).some(h=>!Number.isSafeInteger(h.id)||h.id<0||h.ref&&!token(h.ref))||
          v.report&&(!validRefs(v.report.refs,600)||!Number.isSafeInteger(v.report.at)||
            v.report.at<0||v.report.at>8640000000000000))return null
      return v
    }catch{return null}
  }
  function save(v){
    memory.set(v.scope,v)
    if(!localOnly.has(v.scope))try{localStorage.setItem(prefix+v.scope,JSON.stringify(v))}catch{localOnly.add(v.scope)}
  }
  function leave(){
    suspended=true
    returning=true
    epoch++
  }
  function resume(){if(!document.hidden)suspended=false}
  function disconnect(){
    scope='';report=null;fresh=false;returning=true;epoch++
  }
  document.addEventListener('visibilitychange',()=>document.hidden?leave():resume())
  window.addEventListener('pagehide',leave)
  window.addEventListener('pageshow',resume)
  window.addEventListener('blur',leave)
  window.addEventListener('focus',resume)

  function advance(d){
    const s=d.away,id=s.scope,prior=read(id),away=returning||scope!==id
    const heads={},delta=[],pending=s.pending.map(x=>x.ref)
    const muted=categories.filter(k=>!enabled(d,k))
    let partial=gap||s.partial
    for(const [name,feed] of Object.entries(s.feeds)){
      const first=feed.events[0],h=prior?.heads[name]
      const newest=feed.through??first?.id??0
      heads[name]={id:newest,ref:first?.id===newest?first.ref:null}
      if(!h)continue
      // A different tab can already have observed a more recent snapshot.
      // A missing anchor in a full window is a possible gap. INSERT OR
      // IGNORE can skip many IDs even if just one event was inserted.
      if(newest<h.id){heads[name]=h;partial=true;continue}
      const anchor=h.id&&feed.events.find(e=>e.id===h.id)
      if(h.ref&&anchor&&anchor.ref!==h.ref)partial=true
      if(feed.floor>h.id||feed.full&&!anchor&&(newest>h.id||!h.id))partial=true
      for(const e of feed.events)if(e.id>h.id&&permitted(d,e)&&!prior.muted.includes(e.category))delta.push(e)
    }
    const oldOpen=new Set(prior?.pending)
    const added=prior&&s.pending.some(x=>!oldOpen.has(x.ref)&&enabled(d,x.category)&&!prior.muted.includes(x.category))
    const changed=prior&&away&&(delta.length||added)
    if(scope!==id)fresh=false
    scope=id
    report=prior?.report||null
    if(changed){
      report={refs:delta.map(e=>e.ref),at:Date.now(),partial:!!partial,claim:Math.random().toString(36).slice(2)}
      fresh=true
    }
    const next={scope,heads,pending,muted,report}
    if(JSON.stringify(next)!==JSON.stringify(prior))save(next)
    returning=false;gap=false
    // A live tab gets ordinary alerts. A returning tab gets just one summary.
    return {quiet:away||!delta.length,prompt:changed?report:null}
  }
  async function observe(next,current){
    const id=next.away?.scope
    if(!token(id)||next.setup){disconnect();return {quiet:true}}
    if(hidden())return {quiet:true}
    if(next.unverified){
      returning=true;gap=true
      if(scope!==id)disconnect()
      return {quiet:true}
    }
    const cycle=epoch
    const update=()=>current()&&!hidden()&&cycle===epoch?advance(next):{quiet:true}
    const locks=window.navigator?.locks
    if(locks?.request){
      try{return await locks.request(prefix+id,update)}catch{/* Restricted browser storage. */}
    }
    return update()
  }
  function remind(result){
    const item=result?.prompt,id=scope,cycle=epoch
    if(!item)return
    // Also arbitrate concurrent writes on browsers without Web Locks.
    setTimeout(()=>{
      if(cycle!==epoch||!connected||hidden()||scope!==id||!fresh||data?.away?.scope!==id||
          read(id)?.report?.claim!==item.claim||deskActivity.isOpen())return
      const n=item.refs.length
      const text=!n?deskMessage('away.new_items_while_you_were_away'):item.partial?
        deskPlural('away.verified',n):
        deskPlural('away.updates',n)
      notice(text,()=>{if(connected&&scope===id&&data?.away?.scope===id)deskActivity.open('away')})
    },60)
  }

  function notices(){
    return data.settings.canEdit===true?(data.threadNotices||[]).concat(data.threadNoticeOverflow||[]):[]
  }
  function source(e){
    const w=e.thread&&data.workers.find(w=>w.id===e.thread&&!w.archived&&!w.unavailable)
    const t=e.task&&data.tasks.find(t=>t.id===e.task&&!t.archived&&!t.unavailable)
    const j=e.job&&data.operations.jobs?.find(j=>j.id===e.job)
    const target=[scope,data.coordinator,data.settings.canEdit,w?.revision,t?.revision,j?.revision]
    let name='',go
    if(e.kind==='notice'){
      const n=notices().find(n=>n.id===e.id&&n.sender===e.thread&&n.recipient===data.coordinator)
      if(n&&w&&!w.resolved){
        target.push(n.ref);name=w.label+' · #'+n.id
        go=()=>coordinationUI.open({thread:w.id,notice:n.id})
      }
    }else if(e.kind==='submission'){
      const r=data.reviews?.find(r=>r.id===e.id&&r.sender===e.thread)
      if(r&&w&&!w.resolved&&data.settings.canEdit){
        target.push(r.text,r.utc);name=w.label+' · #'+r.id
        go=()=>coordinationUI.open({thread:w.id,review:r.id})
      }
    }else if(e.kind==='mail'){
      const m=data.messages?.find(m=>m.id===e.message&&m.task===e.task&&m.recipient===data.coordinator&&m.sender===e.thread)
      if(m&&t&&w){
        target.push(m.text,m.utc);name='#'+t.id+' · '+t.title
        go=()=>coordinationUI.open({task:t.id,message:m.id})
      }
    }else if(e.kind==='proposal'&&data.settings.canEdit){
      go=()=>deskSettings.open('general')
    }else if(t){
      target.push(t.thread,t.title);name='#'+t.id+' · '+t.title
      go=()=>{switchTo('tasks',true);visit({task:t.id})}
    }else if(w&&!e.task){
      name=w.label+' · '+w.id.slice(-6)
      go=()=>{switchTo('threads',true);visit({thread:w.id})}
    }else if(j&&!e.thread){
      target.push(j.title);name=j.title
      go=()=>deskCalendar.open(j.id)
    }
    return {name,go,identity:JSON.stringify(target)}
  }
  function events(){
    return Object.values(data.away.feeds).flatMap(f=>f.events)
  }
  function row(e,host){
    const target=source(e)
    const label=labels[e.kind]||labels[e.category]
    const text=el('span','da-text',el('b','',label),el('span','da-meta',target.name||
      deskMessage('away.source_unavailable')))
    const item=btn('da-item',()=>{
      if(!host.active())return
      const current=events().find(v=>v.ref===e.ref&&v.id===e.id&&v.kind===e.kind)
      const now=current&&permitted(data,current)&&source(current)
      if(!now?.go||now.identity!==target.identity)return
      host.close();now.go()
    },text,e.utc?time(e.utc):null,target.go?icon('next'):null)
    item.disabled=!target.go
    item.dataset.awayKey=e.ref
    return item
  }
  function render(body){
    const id=scope
    const host={active:()=>connected&&scope===id&&id===data?.away?.scope&&deskActivity.isAway()&&body.isConnected,
      close:()=>deskActivity.close()}
    fresh=false
    const saved=report&&data.away?.scope===scope?report:null
    const all=new Map(events().map(e=>[e.ref,e]))
    const found=(saved?.refs||[]).map(k=>all.get(k)).filter(Boolean)
    const visible=found.filter(e=>permitted(data,e)).sort((a,b)=>(b.utc||'').localeCompare(a.utc||'')||b.id-a.id)
    const n=visible.length
    const heading=saved?deskPlural('away.verified',n):
      deskMessage('away.while_away')
    const header=el('div','da-recap-heading',el('strong','',heading),grow(),
      saved?el('span','da-meta',deskMessage('away.returned'),time(new Date(saved.at).toISOString().slice(0,19).replace('T',' '))):null)
    body.append(header)
    if(data.unverified||data.away.partial||saved&&(saved.partial||found.length<saved.refs.length)){
      body.append(el('div','da-gap',deskMessage('away.history_may_be_incomplete_only_verified_updates')))
    }
    if(!visible.length)body.append(el('div','da-meta',saved?deskMessage('away.no_available_updates'):
      deskMessage('away.changes_while_away_will_appear_here_when')))
    if(visible.length){
      const list=el('div','da-updates')
      for(const e of visible.slice(0,5))list.append(row(e,host))
      if(visible.length>5){
        const more=el('details','da-group',el('summary','',deskMessage('away.more',{n:visible.length-5})))
        more.ontoggle=()=>{if(more.open&&more.childElementCount===1)more.append(...visible.slice(5).map(e=>row(e,host)))}
        list.append(more)
      }
      body.append(list)
    }
    if(window.deskAttention?.preview)body.append(window.deskAttention.preview(host))
    const awaiting=notices().filter(n=>n.recipient===data.coordinator&&n.state==='pending')
    if(awaiting.length){
      const n=awaiting.length+(data.threadNoticeMore?.pending?'+':'')
      body.append(btn('da-link',()=>{
        if(!host.active()||!data.settings.canEdit)return
        host.close();coordinationUI.open({notices:true})
      },icon('mail'),deskMessage('away.notices_awaiting_receipt')+n,grow(),icon('next')))
    }
  }
  return {observe,remind,disconnect,render,needsSync:()=>returning,fresh:()=>fresh,stamp:()=>report?.claim}
})()
