'use strict'

// Notifications remain on this project's board. Only unseen events arriving
// after the current snapshot can generate a toast.
const deskActivity=(()=>{
  const bell=$('alerts'),slots=$('slots')
  const box=el('dialog',''),body=el('div','da-scroll'),filters=el('div','da-filter')
  const msg=el('div','da-status')
  box.id='desk-activity';box.setAttribute('aria-label',deskMessage('inbox.title'))
  msg.setAttribute('role','status')
  const go=fn=>()=>{close();fn()}
  const prefs=compactIcon('gear',deskMessage('activity.notification_settings'),go(()=>deskSettings.open('notifications')))
  const head=el('div','line da-head',icon('bell'),el('strong','',deskMessage('inbox.title')),grow(),
    compactIcon('refresh',deskMessage('attention.verify_again'),()=>refresh(false,true,true)),prefs,
    compactIcon('close',deskMessage('activity.close_notifications'),()=>close()))
  box.append(head,filters,body,msg);document.body.append(box)
  let tab='messages',stamp='',busy=false,confirmation=null,fold='',mailAlerts=new Map(),pageSize=40
  const scope=()=>JSON.stringify([data?.root,data?.away?.scope,data?.coordinator,data?.settings?.canEdit])
  const ops=()=>data.operations
  const canEdit=()=>data.settings.canEdit&&ops().ready
  const worker=id=>data.workers.find(w=>w.id===id&&!w.archived&&!w.nativeArchived&&!w.unavailable)
  const name=id=>worker(id)?.label
  function detail(a){
    if(a.kind==='pull')return deskPulls.alertText(a.detail)
    if(a.kind==='queue-check')return deskMessage('activity.queue_check')
    if(a.kind==='end'&&a.detail===sourceText('native.activity.detail'))
      return deskMessage('activity.queue_unmatched')
    return a.detail
  }
  const kinds={requests:'waiting',messages:'mail',tasks:'plan',errors:'waiting',finished:'done',quota:'usage',schedule:'calendar'}
  const sources={get batch(){return deskMessage('activity.batch')},get chat(){return deskMessage('activity.live_chat')},get schedule(){return deskMessage('activity.scheduled_task')},get recovery(){return deskMessage('activity.quota_recovery')},get wake(){return deskMessage('activity.background_wake')},get direct(){return deskMessage('activity.thread_questions_and_decisions')},get pull(){return deskMessage('activity.pr_auto_fix')}}
  const sub=text=>el('div','da-meta',text)
  function thread(id,exchange){
    if(!name(id))return
    close();switchTo('threads',true);visit(exchange?{thread:id,exchange}:{thread:id})
  }
  function close(){
    window.deskAttention?.detach?.()
    if(box.open)box.close()
    stamp='';confirmation=null;body.replaceChildren();mailAlerts.clear()
  }
  function notify(prev,next){
    if(!prev?.operations||!next.operations||next.unverified||prev.unverified||prev.root!==next.root||
        prev.coordinator!==next.coordinator||prev.away?.scope!==next.away?.scope||prev.settings?.canEdit!==next.settings?.canEdit)return
    const last=prev.operations.alerts[0]?.id||0
    const events=next.operations.alerts.filter(a=>!a.seen&&a.id>last&&next.settings?.notifications?.[a.category]!==false&&
      (next.settings?.canEdit===true||!['proposal','pull','approval'].includes(a.kind)&&a.category!=='requests')&&
      (!a.thread||a.thread!==stack.at(-1)?.thread||['errors','requests','quota'].includes(a.category)))
    if(events.length&&!box.open)notice(detail(events[0])+(events.length>1?deskMessage('activity.text')+events.length+deskMessage('activity.new_notifications'):''))
  }
  async function send(op,payload,then){
    if(busy||!canEdit())return
    busy=true;msg.textContent=deskMessage('activity.saving');body.inert=true
    try{
      await api(op,payload)
      confirmation=null
      await refresh(false,true)
      if(box.open&&data){msg.textContent='';then?.()}
    }catch(e){msg.textContent=e.message}
    finally{body.inert=false;busy=false;if(box.open)draw()}
  }
  const attention=()=>window.deskAttention
  const visible=()=>ops().alerts.filter(a=>data.settings.canEdit||a.category!=='requests'&&
    !['proposal','approval','pull'].includes(a.kind))
  const address=(entry,kind)=>kind+':'+entry.id
  const safeTime=v=>v?time(v):deskMessage('attention.time_unknown')
  const editor=()=>data.settings.canEdit===true
  // Only the snapshot's typed event may join an alert to a task or message.
  // Numeric IDs in display text and across record families are unrelated.
  function index(){
    const alerts=visible(),rows=[],owner=data.coordinator
    const pending=attention()?.items?.()||[]
    const openMail=new Set(pending.filter(i=>i.source==='mail').map(i=>i.task+'/'+i.message+'/'+i.thread))
    const headers=new Map((data.away?.feeds?.alerts?.events||[]).map(e=>[e.id,e]))
    const incoming=new Map((data.messages||[]).filter(m=>m.recipient===owner).map(m=>[m.id,m]))
    const matched=new Map()
    const seen=new Set()
    const add=(kind,r,handled,label,title,go,alert=null,target=null)=>{
      const key=address(r,kind)
      const binding=JSON.stringify([scope(),kind,r,target,alert])
      if(seen.has(binding))return
      seen.add(binding)
      rows.push({kind,key,binding,handled,label,title,go,alert,utc:r.decided||r.answered||r.received||r.utc})
    }
    for(const a of alerts){
      const e=headers.get(a.id)
      const source=e?.kind===a.kind&&e.utc===a.utc&&e.category===a.category&&e.thread===a.thread&&e.ref?e:null
      const m=source?.kind==='mail'&&incoming.get(source.message)
      if(m&&source.task===m.task&&source.thread===m.sender&&m.sender===a.thread&&!matched.has(m.id)){
        matched.set(m.id,a);continue
      }
      const t=source?.task&&data.tasks?.find(t=>t.id===source.task)
      const w=worker(a.thread)
      const job=a.job&&ops().jobs?.find(j=>j.id===a.job)
      let go
      if(a.kind==='pull'&&canEdit())go=()=>deskPulls.open()
      else if(a.kind==='proposal'&&editor())go=()=>deskSettings.open('general')
      else if(a.category==='quota'&&ops().retries.length)go=()=>open('running')
      else if(t)go=()=>{switchTo('tasks',true);visit({task:t.id})}
      else if(job)go=()=>deskCalendar.open(job.id)
      else if(w)go=()=>thread(w.id)
      else if(a.kind==='mail')go=()=>coordinationUI.open()
      add('alert',a,false,deskMessage('inbox.alert')+' #'+a.id+(w?' · '+w.label:''),detail(a),go,a,
        [source?.ref,w?.revision,t?.revision,t?.thread,job?.revision])
    }
    for(const m of incoming.values()){
      if(openMail.has(m.task+'/'+m.id+'/'+m.sender))continue
      const w=worker(m.sender),t=data.tasks?.find(t=>t.id===m.task)
      const handled=['answered','approved','returned','received','declined','accepted','cancelled'].includes(m.state)
      add('mail',m,handled,deskMessage('collab.task')+m.task+' · '+deskMessage('attention.message')+'#'+m.id+
        (w?' · '+w.label:''),m.text,t?()=>coordinationUI.open({task:m.task,message:m.id}):null,
        matched.get(m.id),[w?.revision,t?.revision,t?.thread])
    }
    if(editor()){
      const requests=new Map()
      for(const r of data.decisionRequests||[]){
        const w=worker(r.sender)
        if(r.kind!=='decision'||!w||w.resolved||r.recipient!==owner||!r.choiceRef)continue
        if(r.ref)requests.set(r.ref,r)
        if(r.response==='pending')continue
        if(!['selected','declined'].includes(r.response))continue
        add('decision',r,true,deskMessage('collab.decision')+' #'+r.id+' · '+w.label+' · '+
          (r.response==='declined'?deskMessage('chat.declined'):deskMessage('collab.selected')),r.text,
          ()=>coordinationUI.open({decision:r.id,thread:w.id}),null,w.revision)
      }
      for(const n of [...(data.threadNotices||[]),...(data.threadNoticeOverflow||[])]){
        const w=worker(n.sender),request=requests.get(n.ref)
        if(n.recipient!==owner||!w||w.resolved)continue
        if(request&&n.kind==='decision'&&n.id===request.id&&n.sender===request.sender&&n.utc===request.utc&&n.text===request.text)continue
        add('notice',n,!!n.received,deskMessage('collab.notice')+n.id+' · '+w.label+' · '+
          deskMessage(n.received?'collab.acknowledged':'collab.awaiting_receipt'),n.text,
          n.ref?()=>coordinationUI.open({thread:n.sender,notice:n.id}):null,null,w.revision)
      }
      for(const q of data.threadQuestions||[]){
        const from=worker(q.sender),to=worker(q.recipient)
        if(!q.ref||!from||!to||from.resolved||to.resolved||q.kind!=='ask')continue
        add('question',q,q.response==='answered',deskMessage('inbox.question')+' #'+q.id+' · '+from.label+' → '+to.label,
          q.text,()=>thread(from.id,q.ref),null,[from.revision,to.revision])
      }
      for(const r of data.reviews||[]){
        if(!['approved','returned'].includes(r.state))continue
        const w=worker(r.sender)
        if(!w)continue
        add('review',r,true,deskMessage('collab.thread_review')+r.id+' · '+w.label+' · '+
          deskMessage(r.state==='approved'?'collab.approved':'collab.returned'),r.text,
          ()=>coordinationUI.open({thread:r.sender,review:r.id}),null,w.revision)
      }
    }
    rows.sort((a,b)=>Number(!!b.alert&&!b.alert.seen)-Number(!!a.alert&&!a.alert.seen)||
      (b.utc||'').localeCompare(a.utc||''))
    return {rows,matched,alerts}
  }
  function mark(a){
    if(!a||a.seen||!canEdit())return null
    const stamp=JSON.stringify([scope(),a])
    const b=compactIcon('check',deskMessage('activity.mark_as_read')+a.id,()=>{
      if(!box.open||b.isConnected===false||!visible().some(x=>JSON.stringify([scope(),x])===stamp))return
      send('alert-read',{id:a.id})
    })
    return b
  }
  function mailAlert(i){return mark(mailAlerts.get(i.message))}
  function record(r){
    const unread=r.alert&&!r.alert.seen
    const text=el('span','da-text',sub(r.label),el('span','da-preview',r.title),
      r.alert?.seen?sub(deskMessage('inbox.state_read')):null,!r.go?sub(deskMessage('inbox.unknown')):null)
    const row=btn('da-item',()=>{
      if(!box.open||row.isConnected===false||busy)return
      const now=index().rows.find(x=>x.key===r.key&&x.binding===r.binding)
      if(!now?.go){msg.textContent=deskMessage('inbox.unknown');return}
      close();now.go()
    },icon(kinds[r.alert?.category]||'mail'),text,safeTime(r.utc))
    row.disabled=!r.go
    row.dataset.inboxKey=r.key
    return el('div','line da-entry'+(unread?' da-new':''),row,mark(r.alert))
  }
  function feed(view){
    const rows=view.rows.filter(x=>x.handled===(tab==='handled'))
    const unread=view.alerts.filter(a=>!a.seen)
    const tools=el('div','line da-tools',sub(deskMessage('inbox.unread',{n:unread.length})),grow())
    if(unread.length&&canEdit()){
      const id=ops().alerts[0].id,owner=scope()
      const all=btn('link',()=>{
        if(box.open&&owner===scope()&&all.isConnected!==false&&ops().alerts[0]?.id===id)
          send('alert-read',{id,all:true})
      },deskMessage('inbox.alerts_read'))
      tools.append(all)
    }
    if(view.alerts.length){
      body.append(sub(deskMessage('inbox.alerts_only')),tools)
    }
    if(data.unverified||data.away?.partial||data.threadNoticeMore?.incoming||view.alerts.length>=200||
       (data.decisionRequestsMore??data.decisionRequests?.length>=100)||(data.threadQuestionsMore??data.threadQuestions?.length>=100))
      body.append(el('div','da-gap',deskMessage('inbox.partial')))
    if(!rows.length)body.append(el('p','da-quiet',deskMessage(tab==='handled'?'inbox.no_handled':'inbox.no_messages')))
    let count=0
    function more(){
      body.append(...rows.slice(count,pageSize).map(record))
      count=pageSize
      if(count<rows.length){
        const next=btn('link da-more',()=>{
          if(!box.open||!next.isConnected)return
          next.remove();pageSize+=40;more()
        },deskMessage('inbox.more'))
        body.append(next)
      }
    }
    more()
  }
  function actions(r){
    const controls=el('div','line da-buttons')
    if(!canEdit())return controls
    const target=JSON.stringify([scope(),r])
    const valid=()=>box.open&&tab==='running'&&controls.isConnected&&canEdit()&&
      ops().retries.some(item=>JSON.stringify([scope(),item])===target)
    if(confirmation?.target===target){
      const choice=confirmation
      const resume=confirmation.action==='resume'
      const check=()=>{
        if(!valid()||confirmation!==choice||resume&&(projectLocked()||dispatchOff()))return
        confirmation=null
        return send('quota-control',{id:r.id,action:choice.action})
      }
      controls.append(sub(resume?deskMessage('activity.once_quota_is_available_the_task_will'):deskMessage('activity.cancel_this_wait_and_end_the_associated')),
        btn('action',()=>{confirmation=null;draw()},deskMessage('activity.back')),btn('primary',check,resume?deskMessage('activity.confirm_resume'):deskMessage('activity.cancel_resume')))
    }else{
      const confirm=action=>()=>{if(valid()){confirmation={action,target};draw()}}
      controls.append(btn('action',confirm('dismiss'),deskMessage('activity.stop_waiting')))
      if(!projectLocked()&&!dispatchOff()&&r.thread&&r.status!=='requested')controls.append(btn('action',confirm('resume'),deskMessage('activity.check_and_resume')))
    }
    return controls
  }
  function running(){
    const o=ops()
    body.append(el('div','line da-title',deskMessage('activity.concurrency')+o.used+' / '+o.cap,grow(),
      canEdit()&&!projectLocked()?btn('link',go(()=>deskSettings.open('general')),deskMessage('activity.adjust'),icon('next')):null),
      sub(deskMessage('activity.live_turns_queued_messages_temporary_side_chats')))
    for(const r of o.running){
      if(r.source==='lead-wake'){
        const queued=r.state==='queued'
        const state=r.unverified?deskMessage('activity.reminder_unverified_slot_reserved'):
          queued?deskMessage('activity.reminder_queued'):deskMessage('activity.checking_with_existing_permissions')
        body.append(el('div','da-item',icon(r.unverified?'waiting':queued?'idle':'working'),
          el('span','da-text',deskMessage('activity.coordinator'),sub(state)),time(r.utc)))
        continue
      }
      if(r.source==='sidechat'){
        body.append(el('div','da-item',icon('chat'),el('span','da-text',deskMessage('activity.temporary_side_chat'),
          sub(r.state==='stopping'?deskMessage('activity.waiting_for_stop_confirmation'):deskMessage('activity.running_using_one_project_slot'))),time(r.utc)))
        continue
      }
      const owner=scope(),w=worker(r.thread)
      const row=btn('da-item',()=>{
        if(owner===scope()&&box.open&&tab==='running'&&!data.unverified&&w&&worker(r.thread)?.revision===w.revision)thread(r.thread)
      },icon(r.state==='queued'?'idle':'working'),
        el('span','da-text',w?w.label+' · '+w.id.slice(-6):deskMessage('activity.unverified_thread'),
          sub(r.state==='queued'?deskMessage('activity.queued_in_desktop'):sources[r.source]||deskMessage('attention.unverified'))),safeTime(r.utc))
      row.disabled=!w||!!data.unverified;body.append(row)
    }
    if(!o.used)body.append(el('div','da-quiet',deskMessage('activity.no_active_turns')))
    body.append(el('div','line da-title',deskMessage('activity.quota_recovery'),grow(),sub(o.auto?deskMessage('activity.auto_resume_is_on'):deskMessage('activity.manual_resume'))),
      sub(deskMessage('activity.threads_waiting_for_quota_release_their_slots')))
    for(const r of o.retries){
      const card=el('div','da-retry',el('div','line',icon('waiting'),
        r.thread?btn('link',()=>thread(r.thread),name(r.thread)):deskMessage('activity.unverified_thread'),grow(),time(r.utc)),
        sub((r.status==='waiting'?deskMessage('activity.auto_wait'):r.status==='requested'?deskMessage('activity.checking'):deskMessage('activity.manual'))+r.note),actions(r))
      body.append(card)
    }
    if(!o.retries.length)body.append(el('div','da-quiet',deskMessage('activity.no_tasks_paused_for_quota')))
    body.append(el('div','line da-options',btn('action',go(()=>deskCalendar.open()),icon('calendar'),deskMessage('activity.scheduled_task')),
      btn('action',go(()=>deskSettings.open('usage')),icon('usage'),deskMessage('activity.view_usage'))))
  }
  function draw(){
    const o=ops(),host=attention(),view=index()
    const pos=body.scrollTop,focused=document.activeElement?.dataset
    const needs=host?.count?.()||0
    const limits=!!(data.unverified||data.threadNoticeMore?.incoming||(data.decisionRequestsMore??data.decisionRequests?.length>=100)||(data.threadQuestionsMore??data.threadQuestions?.length>=100))
    const count=n=>n+(limits?'+':'')
    mailAlerts=view.matched
    if(tab!=='pending')host?.detach?.()
    filters.replaceChildren();body.replaceChildren()
    const tabs=[['pending',deskMessage('inbox.pending')+' '+needs+((data.unverified||data.attention?.unverified)&&needs?'+':'')],
      ['messages',deskMessage('inbox.messages')+' '+count(view.rows.filter(r=>!r.handled).length)],
      ['handled',deskMessage('inbox.handled')+' '+count(view.rows.filter(r=>r.handled).length)]]
    if(data.away&&window.deskAway)tabs.push(['away',deskMessage('activity.catch_up')])
    tabs.push(['running',deskMessage('activity.runs_and_recovery')+(o.retries.length?' · '+o.retries.length:'')])
    for(const [id,label] of tabs){
      const b=btn('',()=>open(id),label)
      b.setAttribute('aria-pressed',String(tab===id));b.dataset.inboxKey=id;filters.append(b)
    }
    body.classList.toggle('da-pending',tab==='pending')
    if(data.backgroundError)body.append(el('p','warning',backgroundNote(deskDisplay(data,'backgroundError'))))
    if(tab==='pending'&&host?.mount){host.mount(body,fold);fold=''}
    else if(tab==='away'&&data.away&&window.deskAway)window.deskAway.render(body)
    else if(tab==='running')running()
    else feed(view)
    body.scrollTop=pos
    const key=focused?.atKey?'atKey':focused?.inboxKey?'inboxKey':null
    if(key){
      const next=[...box.querySelectorAll('button')].find(n=>n.dataset[key]===focused[key]&&!n.disabled)||
        [...filters.children].find(n=>n.dataset.inboxKey===tab)
      next?.focus?.({preventScroll:true})
    }
  }
  function open(key='messages',group='all'){
    if(!data?.operations||busy)return
    tab=['all','new'].includes(key)?'messages':key
    fold=group;confirmation=null;pageSize=40;msg.textContent='';body.scrollTop=0
    if(!box.open)box.showModal()
    draw()
    const focus=[...filters.children].find(n=>n.dataset.inboxKey===tab)
    focus?.focus?.({preventScroll:true})
  }
  function sync(){
    const o=ops()
    if(!o)return
    const n=visible().filter(a=>!a.seen).length
    const needs=attention()?.count?.()||0
    bell.disabled=false;bell.title=deskMessage('inbox.title')+' · '+deskMessage('inbox.status',{pending:needs,unread:n})
    bell.setAttribute('aria-label',bell.title)
    bell.replaceChildren(icon('bell'))
    const badge=needs||n
    if(badge)bell.append(el('span','da-badge'+(needs?' needs':''),badge>99?'99+':String(badge)))
    slots.hidden=false;slots.replaceChildren(icon('usage'),deskMessage('activity.concurrency_2')+o.used+'/'+o.cap)
    slots.classList.toggle('da-full',o.used>=o.cap)
    if(box.open&&!busy){
      const key=JSON.stringify([o,projectLocked(),data.backgroundError,data.settings.canEdit,data.unverified,
        data.away,data.messages,data.threadQuestions,data.threadNotices,data.threadNoticeOverflow,data.threadNoticeMore,
        data.workers.map(w=>[w.id,w.label,w.revision,w.resolved,w.archived,w.nativeArchived,w.unavailable]),
        data.tasks.map(t=>[t.id,t.revision,t.thread]),
        data.decisionRequests,data.decisionWindow,data.decisionRequestsMore,data.reviews,data.attention,data.github?.revision,data.root,data.coordinator,
        tab==='away'?[window.deskAway?.stamp(),data.settings.notifications]:null])
      if(key!==stamp){stamp=key;draw()}
    }
  }
  bell.onclick=()=>open(window.deskAway?.fresh()?'away':attention()?.count?.()?'pending':'messages')
  slots.onclick=()=>open('running')
  box.oncancel=e=>{e.preventDefault();close()}
  function localize(){
    box.setAttribute('aria-label',deskMessage('inbox.title'))
    head.querySelector('strong').textContent=deskMessage('inbox.title')
    const labels=['attention.verify_again','activity.notification_settings','activity.close_notifications']
    head.querySelectorAll('button').forEach((button,i)=>{
      button.title=deskMessage(labels[i]);button.setAttribute('aria-label',button.title)
    })
    stamp=''
  }
  function latest(){
    let stamp=ops()?.alerts&&visible()[0]?.utc
    if(!editor())return stamp
    const members=new Set((data.workers||[]).filter(w=>!w.archived&&!w.nativeArchived&&!w.unavailable&&!w.resolved).map(w=>w.id))
    const consider=row=>{
      if(members.has(row.sender)&&row.utc&&(!stamp||row.utc>stamp))stamp=row.utc
    }
    for(const row of [...(data.threadNotices||[]),...(data.threadNoticeOverflow||[])])
      if(row.recipient===data.coordinator)consider(row)
    for(const row of data.reviews||[])if(row.state==='pending')consider(row)
    return stamp
  }
  return {localize,open,close,notify,sync,mailAlert,latest,inboxActive:()=>box.open&&tab==='pending',
    isOpen:()=>box.open,isAway:()=>box.open&&tab==='away'}
})()
