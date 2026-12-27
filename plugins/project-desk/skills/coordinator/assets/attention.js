'use strict'

// The snapshot is the only source of pending work. Opening an item delegates
// to its existing view, with no acknowledgement, approval or retry here.
window.deskAttention=(()=>{
  let heading,groups,sources,labels,causes
  deskOnLanguage(()=>{
    heading=deskMessage('attention.project_inbox')
    groups={action:deskMessage('attention.action'),review:deskMessage('attention.review'),recovery:deskMessage('attention.recovery')}
    sources={
      live:deskMessage('activity.live_chat'),task:deskMessage('attention.task'),mail:deskMessage('attention.coordination'),
      settings:deskMessage('attention.settings'),handoff:deskMessage('attention.handoff'),github:'GitHub',
      quota:deskMessage('attention.quota'),schedule:deskMessage('attention.schedule'),scheduler:deskMessage('attention.scheduler'),
      directory:deskMessage('attention.thread_directory'),chat:deskMessage('attention.chat'),wake:deskMessage('activity.background_wake'),
      batch:deskMessage('activity.batch'),recovery:deskMessage('activity.quota_recovery'),review:deskMessage('attention.thread_review')
    }
    labels={
      decision:deskMessage('inbox.choose'),
      approval:deskMessage('attention.check_the_approval_request'),waiting:deskMessage('attention.review_the_pending_decision'),
      ask:deskMessage('attention.review_the_question'),block:deskMessage('attention.review_the_blocker'),
      review:deskMessage('attention.check_the_submitted_work'),proposal:deskMessage('attention.review_instruction_proposals'),
      'thread-review':deskMessage('attention.review_this_thread_s_submission'),
      memory:deskMessage('attention.review_memory_suggestions'),
      handoff:deskMessage('attention.read_the_handoff_message'),successor:deskMessage('attention.check_the_worker_handoff'),
      coordinator:deskMessage('attention.check_the_coordinator_handoff'),pr:deskMessage('attention.review_the_pull_request'),
      merge:deskMessage('attention.check_merge_readiness'),dependency:deskMessage('attention.check_dependencies_and_write_conflicts'),
      'repo-access':deskMessage('attention.check_repository_access'),'git-receipt':deskMessage('attention.verify_the_last_github_write'),
      'pr-failed':deskMessage('attention.check_outstanding_pr_issues'),quota:deskMessage('attention.check_quota_and_pending_runs'),
      schedule:deskMessage('attention.check_scheduled_runs'),background:deskMessage('attention.check_background_scheduling'),
      directory:deskMessage('attention.verify_thread_links'),failure:deskMessage('attention.view_failure_details')
    }
    causes={
      unknown:deskMessage('attention.outcome_unverified'),failed:deskMessage('attention.run_failed'),
      context:deskMessage('attention.context_full'),limit:deskMessage('attention.usage_limit'),billing:deskMessage('attention.billing_issue'),
      auth:deskMessage('attention.authentication_failed'),network:deskMessage('attention.network_issue'),
      busy:deskMessage('attention.service_busy'),badRequest:deskMessage('attention.invalid_request'),server:deskMessage('attention.server_issue')
    }
  })
  const filters=el('div','at-filters'),body=el('div','at-scroll')
  const box=el('dialog','',el('div','line at-head',el('strong','',heading),grow(),
    compactIcon('refresh',deskMessage('attention.verify_again'),()=>refresh(false,true,true)),
    compactIcon('close',deskMessage('attention.close_inbox'),()=>close())),filters,body)
  box.id='desk-attention'
  box.setAttribute('aria-label',heading)
  box.oncancel=e=>{e.preventDefault();close()}
  box.onkeydown=e=>e.stopPropagation()
  filters.setAttribute('role','group')
  filters.setAttribute('aria-label',deskMessage('attention.filter_inbox'))
  body.tabIndex=0
  document.body.append(box)
  let selected='all',top=0,signature='',embedded=false
  const active=()=>box.open||embedded&&deskActivity.inboxActive()
  const folded=new Set(),tabs=new Map()
  for(const [id,name] of Object.entries({all:deskMessage('shell.all'),...groups})){
    const count=el('span','')
    const tab=btn('',()=>{selected=id;body.scrollTop=0;draw()},name,count)
    filters.append(tab)
    tabs.set(id,{tab,count})
  }
  const incomplete=()=>!!(data?.unverified||data?.attention?.unverified||!data?.attention)
  const editor=()=>data.settings?.canEdit===true
  // One missing link sets attention.unverified but leaves other verified workers usable.
  const thread=id=>id&&data.workers?.find(w=>w.id===id&&!w.archived&&!w.nativeArchived&&!w.unavailable&&!w.resolved)
  const task=id=>id&&data.tasks?.find(t=>t.id===id&&!t.archived&&t.state!=='done')
  let waiting
  deskOnLanguage(changed=>{
    waiting=deskMessage('attention.some_threads_are_unverified_their_links_are')
    if(!changed)return
    box.setAttribute('aria-label',heading)
    box.querySelector('.at-head strong').textContent=heading
    const buttons=box.querySelectorAll('.at-head button')
    deskButtonTitle(buttons[0],'attention.verify_again')
    deskButtonTitle(buttons[1],'attention.close_inbox')
    filters.setAttribute('aria-label',deskMessage('attention.filter_inbox'))
    for(const [id,{tab}] of tabs)tab.firstChild.nodeValue=id==='all'?deskMessage('shell.all'):groups[id]
    signature=''
  })
  const review=i=>editor()&&data.reviews?.find(r=>r.id===i.message&&r.sender===i.thread&&r.state==='pending')
  const decisions=()=>editor()?(data.decisionRequests||[]).filter(r=>r.recipient===data.coordinator&&
    r.kind==='decision'&&r.choiceRef&&r.response==='pending'&&thread(r.sender)):[]
  function items(){
    const rows=(data?.attention?.items||[]).filter(i=>Object.hasOwn(groups,i.group)&&Object.hasOwn(labels,i.kind)&&
      (editor()||!['approval','decision','proposal','memory','successor','thread-review'].includes(i.kind)&&i.source!=='github')&&
      (!i.thread||thread(i.thread))&&(!i.task||task(i.task))&&(i.kind!=='thread-review'||review(i)))
    for(const r of decisions())rows.push({group:'action',kind:'decision',source:'decision',key:'decision/'+r.choiceRef,
      message:r.id,thread:r.sender,title:r.text,utc:r.utc,ref:r.choiceRef})
    const more=editor()?(data.decisionWindow?.total||0)-decisions().length:0
    if(more>0)rows.push({group:'action',kind:'decision',source:'decision',key:'decisions-more',
      more:true,count:more,ref:data.decisionWindow.ref})
    const seen=new Set()
    return rows.filter(i=>{
      const key=JSON.stringify([i.source,i.kind,i.key,i.thread,i.task,i.message,i.job,i.ref])
      if(!i.key||seen.has(key))return false
      seen.add(key);return true
    })
  }
  // A task can be waiting for multiple prerequisites. Count the affected
  // item once, even when it appears under more than one distinct cause.
  const amount=n=>String(n)+(incomplete()&&n?'+':'')
  const total=rows=>rows.reduce((n,i)=>n+(i.kind==='dependency'?1:i.count||1),0)
  function counts(rows){
    return Object.fromEntries(Object.keys(groups).map(g=>[g,total(rows.filter(i=>i.group===g))]))
  }
  function button(){
    const rows=items(),summary=counts(rows),n=total(rows)
    const shown=Object.keys(groups).filter(g=>summary[g])
    const detail=shown.map(g=>groups[g]+' '+amount(summary[g])).join(' · ')
    const fallback=incomplete()?deskMessage('attention.unverified'):deskMessage('attention.all_clear')
    const shapes={action:'waiting',review:'review',recovery:'refresh'}
    const preview=shown.map(g=>el('span','at-stat',icon(shapes[g]),el('span','',groups[g]),amount(summary[g])))
    const b=btn('at-launch',()=>open('all'),icon('plan'),heading,n?el('small','at-count',amount(n)):null,
      grow(),el('span','at-preview',...(n?preview:[fallback])),icon('next'))
    b.title=[heading,detail||fallback,incomplete()?waiting:''].filter(Boolean).join(' · ')
    b.setAttribute('aria-label',b.title)
    b.setAttribute('aria-haspopup','dialog')
    return b
  }

  function repository(i){
    if(!editor()||i.kind!=='repo-access')return null
    const p=data.github?.items?.find(it=>it.task===i.task)
    return p&&data.github.repos?.find(r=>r.id===p.repoId&&r.task===(p.scope??0)&&r.slug.toLowerCase()===p.slug.toLowerCase())
  }
  function route(i){
    switch(i.kind){
      case 'decision':return editor()&&i.ref?()=>coordinationUI.open(i.more?{decisions:true,older:true}:{decision:i.message,thread:i.thread}):null
      case 'failure':return ()=>window.deskFailure.open(i)
      case 'thread-review':return review(i)?()=>coordinationUI.open({thread:i.thread,review:i.message}):null
      case 'coordinator':return editor()&&!projectLocked()?()=>window.leadHandoff.open():null
      case 'proposal':return ()=>deskSettings.open('general')
      case 'memory':return editor()?()=>deskSettings.open('memory'):null
      case 'schedule':return ()=>deskCalendar.open(i.job)
      case 'quota':return ()=>deskActivity.open('running')
      case 'background':case 'directory':
        return editor()&&deskLifecycle.diagnose?()=>deskLifecycle.diagnose():()=>deskSettings.open('advanced')
      case 'repo-access':{
        const r=repository(i)
        return r?()=>deskPulls.openRepository(r.slug,r.task):null
      }
      case 'pr':case 'merge':case 'pr-failed':case 'git-receipt':
        return editor()&&data.github?.items?.some(p=>p.task===i.task)?()=>deskPulls.open(i.task):null
      case 'approval':case 'successor':
        if(thread(i.thread))return ()=>{switchTo('threads',true);visit({thread:i.thread})}
        if(i.kind==='successor'&&editor())return ()=>deskContext.open(data.coordinator)
        return null
    }
    if(i.message)return ()=>coordinationUI.open({task:i.task,message:i.message})
    if(i.task)return ()=>{switchTo('tasks',true);visit({task:i.task})}
    return null
  }
  function binding(i){
    const w=thread(i.thread),t=task(i.task)
    const m=i.source==='mail'?data.messages?.find(m=>m.id===i.message&&m.task===i.task):null
    const j=i.job&&data.operations?.jobs?.find(j=>j.id===i.job)
    return JSON.stringify([data.root,data.away?.scope,data.coordinator,editor(),i,w?.revision,t?.revision,t?.thread,
      i.kind==='approval'?[w?.live?.turn,w?.live?.approvalSerial]:null,m,review(i),j?.revision,
      i.source==='github'?data.github?.revision:null])
  }
  function entry(i,host=null){
    const address=binding(i)
    const title=i.thread||i.task?i.title||task(i.task)?.title||thread(i.thread)?.label:null
    const submission=i.kind==='thread-review'?review(i):null
    const source=[i.kind==='decision'?deskMessage('collab.decision'):sources[i.source],repository(i)?.slug,
      i.task?'#'+i.task:null,i.message?(submission||i.kind==='decision'?'':deskMessage('attention.message'))+'#'+i.message:null,
      i.thread?thread(i.thread)?.label:null]
    const meta=el('span','at-meta',source.filter(Boolean).join(' · '),grow(),i.utc?time(i.utc):deskMessage('attention.time_unknown'))
    const action=i.more?deskMessage('collab.older_decisions'):i.kind==='failure'?(causes[i.code]||causes.unknown)+' · '+labels.failure:labels[i.kind]
    const text=el('span','at-text',meta,title?el('b','',title):null,submission?el('span','at-submission',submission.text):null,
      el('span','at-action',action+(i.count>1?' ('+i.count+')':'')))
    const jump=route(i)
    const row=btn('at-entry',()=>{
      // Resolve again against the latest snapshot, even for a detached button.
      const current=items().find(r=>r.key===i.key&&r.source===i.source&&r.kind===i.kind&&r.thread===i.thread&&r.message===i.message)
      const go=current&&binding(current)===address&&route(current)
      if(row.isConnected===false)return
      if(host){
        if(!host.active()||!go)return
        host.close()
      }else{
        if(!active()||!go)return sync()
        close()
      }
      go()
    },text,jump?icon('next'):null)
    row.dataset.atKey=i.key
    if(i.kind==='approval')text.append(el('small','',deskMessage('inbox.host')))
    if(!jump){
      row.disabled=true
      text.append(el('small','',i.kind==='coordinator'?deskMessage('attention.open_the_active_project_as_the_current'):
        deskMessage('attention.unavailable_verify_again')))
    }
    const alert=embedded&&!host&&i.source==='mail'&&deskActivity.mailAlert(i)
    if(i.kind==='approval'&&jump&&editor()&&thread(i.thread)&&typeof link==='function')
      return el('div','at-original',row,link(i.thread,deskMessage('chat.open_in_main_window')))
    return alert?el('div','line da-entry da-new',row,alert):row
  }
  function groupedCauses(rows){
    const byCode=new Map(),grouped=new Set(),sets=[]
    function include(key,label,i){
      if(!byCode.has(key))byCode.set(key,{key,label,entries:new Map()})
      byCode.get(key).entries.set(i.key,i)
    }
    for(const i of rows){
      if(i.kind==='dependency'){
        for(const cause of i.causes||[]){
          const t=task(cause.task)
          if(!t||!['prerequisite','writer'].includes(cause.kind))continue
          const label=cause.kind==='writer'?deskMessage('attention.write_conflict'):deskMessage('attention.waiting_for_task')
          include(cause.kind+'/'+t.id,label+t.id+' · '+t.title,i)
        }
      }else if(i.kind==='quota')include('quota',deskMessage('attention.waiting_for_quota'),i)
      else if(i.kind==='repo-access'){
        const r=repository(i)
        if(r)include('repo/'+r.id,deskMessage('attention.repository_access')+r.slug,i)
      }else if(i.kind==='failure'&&i.thread&&Object.hasOwn(causes,i.code)&&!['unknown','failed'].includes(i.code)){
        include(i.code,causes[i.code],i)
      }
    }
    for(const {key,label,entries} of byCode.values()){
      const list=[...entries.values()],threads=list[0].kind==='failure'
      const n=new Set(list.map(i=>threads?i.thread:i.key)).size
      if(n<2)continue
      for(const i of list)grouped.add(i.key)
      sets.push({key,label,list,count:n+(threads?deskMessage('attention.threads'):deskMessage('attention.items'))})
    }
    return {sets,single:rows.filter(i=>!grouped.has(i.key))}
  }
  function recovery(rows){
    const {sets,single}=groupedCauses(rows)
    for(const {key:code,label,list,count} of sets){
      const expanded=!folded.has(code)
      const toggle=btn('at-toggle',()=>{
        if(expanded)folded.add(code);else folded.delete(code)
        draw()
      },el('span','at-cause',label),grow(),el('span','at-size',count),icon(expanded?'down':'next'))
      toggle.dataset.atKey='cause:'+code
      toggle.setAttribute('aria-expanded',String(expanded))
      body.append(toggle)
      if(expanded){
        if(list[0].kind==='failure')body.append(el('div','at-note',deskMessage('attention.these_may_share_a_cause_verify_one')))
        body.append(...list.map(i=>entry(i)))
      }
    }
    for(const i of single)body.append(entry(i))
  }
  function preview(host){
    const rows=items().filter(i=>editor()||!['approval','proposal','memory','coordinator','successor','thread-review'].includes(i.kind)&&i.source!=='github')
    const section=el('div','da-current')
    const top=btn('da-link',()=>{if(host.active()){host.close();open('all')}},
      icon('plan'),deskMessage('attention.current_inbox')+total(rows),grow(),icon('next'))
    section.append(top)
    const {sets,single}=groupedCauses(rows)
    for(const {label,count,list} of sets){
      const group=el('details','da-group',el('summary','',label+' · '+count))
      group.append(...list.map(i=>entry(i,host)))
      section.append(group)
    }
    section.append(...single.slice(0,3).map(i=>entry(i,host)))
    if(single.length>3)section.append(el('div','at-note',deskMessage('attention.open_the_inbox_for_the_remaining_items')))
    return section
  }
  function draw(){
    const rows=items(),totals={all:total(rows),...counts(rows)}
    const focus=document.activeElement?.dataset?.atKey,y=body.scrollTop
    for(const [id,{tab,count}] of tabs){
      tab.setAttribute('aria-pressed',String(id===selected))
      count.textContent=amount(totals[id])
    }
    body.replaceChildren()
    if(incomplete())body.append(el('div','at-note',waiting))
    if(!totals[selected])body.append(el('div','at-empty',incomplete()?deskMessage('attention.no_verified_items_yet'):
      selected==='all'?deskMessage('attention.all_clear'):deskMessage('attention.nothing_in_this_group')))
    for(const [g,name] of Object.entries(groups)){
      if(!totals[g]||selected!=='all'&&selected!==g)continue
      if(selected==='all')body.append(el('h3','at-section',name,el('small','',amount(totals[g]))))
      const list=rows.filter(i=>i.group===g)
      if(g==='recovery')recovery(list)
      else body.append(...list.map(i=>entry(i)))
    }
    body.scrollTop=y
    if(focus){
      const keep=[...body.querySelectorAll('[data-at-key]')].find(b=>b.dataset.atKey===focus&&!b.disabled)
      const target=keep||tabs.get(selected).tab
      target.focus({preventScroll:true})
    }
  }
  function sync(){
    if(!active())return
    if(!connected||!data||data.setup)return close()
    const stamp=JSON.stringify([items().map(binding),incomplete(),editor(),projectLocked(),data.github?.revision,data.github?.items?.map(p=>p.task),
      embedded?data.operations?.alerts?.map(a=>[a.id,a.seen]):null])
    if(stamp!==signature){signature=stamp;draw()}
  }
  function close(){
    if(embedded){embedded=false;deskActivity.close()}
    if(box.open){top=body.scrollTop;box.close()}
    signature=''
    body.replaceChildren()
  }
  function open(group){
    if(!connected||!data||data.setup)return
    if(data.operations&&deskActivity.inboxActive)return deskActivity.open('pending',group||selected)
    if(tabs.has(group)){selected=group;top=0;signature=''}
    if(!box.open)box.showModal()
    sync()
    body.scrollTop=top
    tabs.get(selected).tab.focus({preventScroll:true})
  }
  function mount(parent,group){
    embedded=true
    if(tabs.has(group)){selected=group;body.scrollTop=0}
    parent.append(filters,body)
    signature='';sync()
  }
  function detach(){
    if(!embedded)return
    embedded=false;signature='';body.replaceChildren()
    box.append(filters,body)
  }
  return {button,open,close,sync,preview,mount,detach,items,count:()=>total(items()),isOpen:active}
})()
