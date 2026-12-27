'use strict'

glyphs.mail='M3 5h18v14H3zM3 6l9 7 9-7'
const coordinationUI=(()=>{
  const box=$('coordination')
  let kinds,states,reminders,labels
  deskOnLanguage(()=>{
    kinds={ask:deskMessage('collab.question'),reply:deskMessage('collab.reply'),decision:deskMessage('collab.decision'),progress:deskMessage('collab.progress'),handoff:deskMessage('attention.handoff'),submit:deskMessage('collab.submit_for_review'),assign:deskMessage('collab.assign'),block:deskMessage('collab.request_a_decision')}
    states={pending:deskMessage('collab.unread'),received:deskMessage('collab.read'),read:deskMessage('collab.awaiting_reply'),answered:deskMessage('collab.replied'),accepted:deskMessage('collab.accepted'),submitted:deskMessage('collab.submitted'),approved:deskMessage('collab.approved'),returned:deskMessage('collab.returned'),declined:deskMessage('chat.declined'),cancelled:deskMessage('collab.recalled')}
    reminders={queued:deskMessage('collab.reminder_queued'),unknown:deskMessage('collab.reminder_unverified'),sent:deskMessage('collab.reminded')}
    labels={reply:deskMessage('collab.reply'),approve:deskMessage('collab.approve'),return:deskMessage('collab.return_for_changes'),cancel:deskMessage('collab.recall_handoff'),configure:deskMessage('collab.dependencies_and_file_scope'),send:deskMessage('collab.write_a_message')}
  })
  const notes=new Map() // Drafts stay in this tab, separate from the Codex conversation.
  const messages=()=>data.messages||[]
  const reviews=()=>data?.settings?.canEdit===true?data.reviews||[]:[]
  let reviewTitle,noticeTitle
  deskOnLanguage(()=>{
    reviewTitle=deskMessage('collab.thread_reviews')
    noticeTitle=deskMessage('collab.thread_notices')
  })
  const notices=()=>data?.settings?.canEdit===true&&Array.isArray(data.threadNotices)?
    data.threadNotices.concat(data.threadNoticeOverflow||[]):[]
  let sendTitle,replyTitle,replyRule,noticeRule
  deskOnLanguage(()=>{
    sendTitle=deskMessage('collab.send_notice')
    replyTitle=deskMessage('collab.reply_to_notice')
    replyRule=deskMessage('collab.your_reply_is_a_new_notice_to')
    noticeRule=deskMessage('collab.delivered_to_the_project_inbox_no_turn')
  })
  const noticeDrafts=new Map()
  let noticeStale
  deskOnLanguage(()=>{
    noticeStale=deskMessage('collab.the_participants_or_notice_changed_refresh_to')
  })
  function noticeError(e){
    if(!e.httpStatus)return deskMessage('collab.no_receipt_check_thread_notices_before_retrying')
    if((e.original||e.message)===sourceText('native.collab.noticeError'))
      return deskMessage('collab.notice_invalid')
    if((e.original||e.message)===sourceText('native.collab.noticeError_2'))return deskMessage('collab.notice_reused')
    return noticeStale
  }
  function reviewIssue(message){
    if(message===sourceText('native.collab.reviewIssue'))return deskMessage('collab.review_invalid')
    if(message===sourceText('native.collab.reviewIssue_2'))return deskMessage('collab.review_path')
    if(message===sourceText('native.collab.reviewIssue_3'))return deskMessage('collab.review_outdated')
    return message
  }
  const worker=id=>id&&id!==data.coordinator&&data.workers.find(w=>w.id===id&&!w.archived&&!w.unavailable)
  const available=id=>{const w=worker(id);return !!w&&!w.resolved}
  const task=id=>data.tasks.find(t=>t.id===id)
  const active=t=>t&&!t.archived&&t.state!=='done'
  const canManage=()=>data?.settings?.canEdit===true&&!projectLocked()
  const noticePeers=scope=>data.workers.filter(w=>(!scope.thread||scope.thread===w.id)&&available(w.id)&&
    !w.transferring&&!w.nativeArchived&&!data.launchIssues?.some(i=>i.thread===w.id))
  const canSend=t=>canManage()&&!dispatchOff()&&active(t)&&!t.unavailable&&available(t.thread)
  function canDecide(r){
    const w=worker(r.sender)
    return canManage()&&!dispatchOff()&&w&&!w.resolved&&!w.transferring&&!w.nativeArchived&&
      reviews().some(x=>x.id===r.id&&x.sender===r.sender&&x.state==='pending'&&x.text===r.text&&x.utc===r.utc)
  }
  const flow=t=>data.workflow?.[t.id]||{depends:[],paths:[],blocked:[]}
  const received=m=>m.recipient&&m.recipient===data.coordinator
  const waiting=m=>['pending','read'].includes(m.state)
  const subject=t=>'#'+t.id+' · '+t.title
  const related=(m,s)=>s.thread?m.sender===s.thread||m.recipient===s.thread:!s.task||s.task===m.task
  let page=null
  deskOnLanguage(()=>box.setAttribute('aria-label',deskMessage('collab.coordination')))
  box.oncancel=e=>{
    if(page?.busy||page?.editor){
      e.preventDefault()
      if(!page.busy)home()
    }
  }
  function summary(){
    const pending=messages().filter(m=>received(m)&&waiting(m)&&active(task(m.task)))
    const blocks=pending.filter(m=>m.kind==='block').length
    const decisions=pendingCount()
    const reviewCount=pending.filter(m=>m.kind==='submit').length+reviews().filter(r=>r.state==='pending').length
    const flags=el('span','co-flags'),parts=[]
    function count(style,text){
      parts.push(text)
      flags.append(el('span',style,text))
    }
    const unread=notices().filter(n=>received(n)&&n.state==='pending').length
    if(unread)count('co-pending',unread+(data.threadNoticeMore?.pending?'+':'')+deskMessage('collab.to_acknowledge'))
    if(blocks)count('waiting',deskMessage('collab.blocks',{n:blocks}))
    if(decisions)count('waiting',deskPlural('count.decisions',decisions)+(data.unverified?'+':''))
    if(reviewCount)count('review',reviewCount+deskMessage('collab.for_review'))
    if(!parts.length&&messages().length)count('',pending.length?pending.length+deskMessage('collab.pending'):deskPlural('count.messages',messages().length))
    const label=deskMessage('collab.coordination')
    const b=btn('co-summary',()=>open(),el('span','co-name',icon('mail'),label),parts.length?flags:null,grow(),icon('next'))
    b.title=[label,...parts].join(' · ')
    b.setAttribute('aria-label',b.title)
    return b
  }
  function taskSection(t){
    const items=messages().filter(m=>t.id===m.task)
    const config=flow(t)
    const section=el('section','co-task',el('h3','line',deskMessage('collab.task_coordination'),grow(),
      btn('link',()=>open({task:t.id}),icon('mail'),deskMessage('collab.related_messages')+items.length,icon('next'))))
    if(items.length){
      const m=items[0]
      section.append(btn('co-preview',()=>open({task:t.id}),el('span','small',m.senderName+' → '+m.recipientName),el('span','',m.text)))
    }
    const defined=config.depends.length||config.paths.length
    const row=el('div','line',deskMessage(defined?'collab.dependencies_and_file_scope':'collab.no_dependencies_or_reserved_files'),grow())
    if(canManage()&&active(t))row.append(btn('link',()=>{open({task:t.id});edit('configure',t)},deskMessage('collab.configure'),icon('next')))
    section.append(row)
    for(const id of config.depends){
      const other=task(id)
      section.append(other?btn('link co-dependency',()=>visit({task:id}),icon(other.state),subject(other),icon('next')):el('div','small',deskMessage('collab.task')+id))
    }
    if(config.paths.length)section.append(el('div','co-paths',...config.paths.map(p=>el('code','',p))))
    for(const text of deskDisplay(config,'blocked'))section.append(el('div','co-block line',icon('waiting'),text))
    return section
  }
  function go(item){
    box.close()
    if(item.thread){
      if(!worker(item.thread))return
      if(tab!=='threads')switchTo('threads',true)
    }
    const current=stack.at(-1)
    if(item.thread?current?.thread!==item.thread:current?.task!==item.task)visit(item)
  }
  function party(id,name){
    if(!worker(id))return el('span','co-party',name||deskMessage('collab.original_thread_unavailable'))
    const b=btn('co-party link',()=>go({thread:id}),name||worker(id).label,icon('chat'))
    b.title=deskMessage('collab.view_original_thread')+(name||worker(id).label)+' · '+id.slice(-6)
    return b
  }
  function allowed(m,t){
    if(!waiting(m)||!canSend(t))return []
    if(received(m)&&m.sender===t.thread&&m.kind!=='handoff')return m.kind==='submit'?['approve','return']:['reply']
    if(m.kind==='handoff'&&m.state==='pending')return ['cancel']
    return []
  }
  const caption=(action,m)=>action==='reply'&&m?.kind==='block'?deskMessage('collab.decide'):labels[action]
  const requests=()=>data?.settings?.canEdit===true?data.decisionRequests||[]:[]
  function pendingCount(thread){
    if(data?.settings?.canEdit!==true)return 0
    const window=data.decisionWindow
    if(window)return thread?window.byThread[thread]||0:window.total
    return requests().filter(r=>r.response==='pending'&&(!thread||r.sender===thread)).length
  }
  function pageKey(scope){
    return JSON.stringify([data.root,data.coordinator,data.away?.scope,data.settings?.canEdit,data.unverified,
      data.decisionWindow?.ref,scope.thread||null])
  }
  function visibleCards(p){
    if(p.paging?.key===pageKey(p.scope)&&p.paging.rows)return p.paging.rows
    return requests().filter(r=>!p.scope.thread||r.sender===p.scope.thread)
  }
  async function loadDecisions(p,offset){
    const w=data.decisionWindow,thread=p.scope.thread||null,total=pendingCount(thread)
    if(page!==p||!w||!total||p.busy||p.mode!=='decisions')return
    const state=p.paging={key:pageKey(p.scope),offset,loading:true}
    const valid=()=>page===p&&box.open&&p.mode==='decisions'&&p.paging===state&&state.key===pageKey(p.scope)
    p.snapshot=null
    refreshView()
    try{
      const reply=await api('decision-page',{ref:w.ref,thread,offset})
      if(!valid())return
      const rows=reply.cards
      if(reply.ref!==w.ref||reply.thread!==thread||reply.offset!==offset||reply.total!==total||
        !Array.isArray(rows)||rows.length!==Math.min(w.size,total-offset)||!rows.length||
        rows.some((r,i)=>!r.choiceRef||r.kind!=='decision'||r.recipient!==data.coordinator||
          thread&&thread!==r.sender||!worker(r.sender)||r.response!=='pending'||i&&r.id>=rows[i-1].id))throw Error()
      state.rows=rows
    }catch{
      if(!valid())return
      state.failed=true
    }
    if(!valid())return
    state.loading=false
    p.snapshot=null
    refreshView()
    p.list.scrollTop=0
    const target=p.list.querySelector('.co-selected')||p.list.querySelector('.co-decision')
    if(target){target.tabIndex=-1;target.focus({preventScroll:true})}
  }
  let decisionTitle
  deskOnLanguage(()=>{
    decisionTitle=deskMessage('collab.decision_requests')
  })
  function choiceIdentity(r){
    return JSON.stringify([data.root,data.away?.scope,data.coordinator,data.lifecycle?.revision,worker(r.sender)?.revision,
      r.id,r.sender,r.recipient,r.ref,r.choiceRef,r.summary,r.text,r.options,r.utc,r.response])
  }
  function decisionRow(r){
    const p=page,owner=data.coordinator,ref=r.choiceRef
    const origin=choiceIdentity(r)
    const pending=r.response==='pending',declined=r.response==='declined'
    const card=el('article','co-message co-decision',
      el('div','co-line',noticeParty(r.sender,r.senderName),grow(),time(r.utc)),
      el('div','co-line small',el('span','co-kind',decisionTitle+' #'+r.id),
        el('span',pending?'co-pending':'co-state',pending?deskMessage('collab.awaiting_choice'):
          declined?deskMessage('chat.declined'):deskMessage('collab.selected')),r.answered?time(r.answered):null),
      el('p','small',r.summary),el('p','co-question',r.text))
    if(p.scope.decision===r.id){card.classList.add('co-selected');card.tabIndex=-1}
    const eligible=()=>canManage()&&!dispatchOff()&&data.coordinator===owner&&r.recipient===owner&&r.kind==='decision'&&
      !!ref&&visibleCards(p).some(x=>x.id===r.id&&x.sender===r.sender&&x.choiceRef===ref&&x.response==='pending'&&choiceIdentity(x)===origin)&&
      noticePeers({thread:r.sender}).length>0
    const valid=()=>box.open&&p===page&&p.mode==='decisions'&&!p.busy&&card.isConnected&&eligible()&&
      p.decisionEpoch===epoch&&!submitted
    const epoch=p.decisionEpoch
    const impact=el('div','co-review-choice',deskMessage('inbox.pick'))
    card.onkeydown=e=>{
      if((e.key==='Enter'||e.key===' ')&&(e.repeat||e.isComposing||e.keyCode===229))e.preventDefault()
    }
    impact.setAttribute('role','status')
    let submitted=false
    const controls=el('div','co-line co-choice-actions')
    const stale=deskMessage('collab.the_request_or_permissions_changed_refresh_to')
    let selected=null
    const buttons=[]
    const confirm=btn('primary',async()=>{
      if(!valid()||selected===null)return
      const choice=selected
      submitted=true
      confirm.disabled=p.busy=true
      for(const b of buttons)b.disabled=true
      let feedback
      try{
        const result=await api('decision-choose',{id:r.id,ref,choice})
        if(result?.choiceRef!==ref||result.id!==r.id||result.sender!==r.sender||result.choice!==choice||
          result.response!==(choice?'selected':'declined'))throw Error()
        feedback=deskMessage('collab.answer_recorded_for_the_originating_thread_only')
      }catch(e){
        feedback=e.httpStatus===400?stale:deskMessage('collab.result_unconfirmed_check_the_record_before_retrying')
      }finally{
        try{await refresh(false,true,true)}catch{feedback=deskMessage('inbox.retry')}
        p.busy=false
        if(page===p&&box.open&&p.mode==='decisions'){
          p.snapshot=null;refreshView()
          p.info.textContent=feedback
        }
      }
    },deskMessage('collab.confirm_choice'))
    confirm.disabled=true
    function select(value){
      if(!valid())return
      selected=value
      for(const [i,b] of buttons.entries())b.setAttribute('aria-pressed',String(i===value))
      confirm.textContent=value?deskMessage('collab.confirm_choice'):deskMessage('collab.confirm_decline')
      impact.textContent=value?deskMessage('inbox.before_choice',{value:r.options[value-1].label,name:worker(r.sender).label+' · '+r.sender.slice(-6)}):
        deskMessage('inbox.decline_scope')
      confirm.disabled=false
    }
    const decline=btn('link',()=>select(0),deskMessage('collab.decline_request'))
    decline.setAttribute('aria-pressed','false')
    buttons.push(decline)
    const allowed=pending&&eligible()
    for(const [index,option] of r.options.entries()){
      const value=index+1
      const text=el('b','',value+'. '+option.label)
      const line=allowed?btn('co-option',()=>select(value),text):el('div','co-option',text)
      line.append(el('span','small',option.detail))
      if(allowed){
        line.setAttribute('aria-pressed','false')
        buttons.push(line)
      }else if(r.choice===value)line.append(el('span','co-picked',deskMessage('collab.selected')))
      card.append(line)
    }
    if(allowed){
      controls.append(decline,grow(),confirm)
      card.append(el('p','co-impact',deskMessage('inbox.decision_scope')),impact,controls)
    }else if(pending)card.append(el('div','co-block',stale))
    else if(r.answerDelivery==='unknown')card.append(el('div','co-block',deskMessage('collab.wake_unconfirmed_no_automatic_retry')))
    const notice=r.ref&&notices().find(n=>n.kind==='decision'&&sameNotice(n,r))
    if(notice)card.append(btn('link co-receipt-link',()=>{
      if(box.open&&p===page&&!p.busy&&card.isConnected&&currentNotice(notice))
        open({thread:r.sender,notice:r.id})
    },icon('mail'),deskMessage('collab.notice')+r.id+' · '+
      deskMessage(notice.received?'collab.acknowledged':'collab.awaiting_receipt'),icon('next')))
    return card
  }
  function reviewRow(r){
    const w=worker(r.sender)
    const pending=r.state==='pending'
    const detail=el('article','co-message co-review',
      el('div','co-line',party(r.sender,w?.label),el('small','',r.sender.slice(-6)),grow(),time(r.utc)),
      el('div','co-line small',el('span','co-kind',deskMessage('collab.thread_review')+r.id),'·',
        el('span',pending?'co-pending':'co-state',pending?deskMessage('collab.awaiting_review'):states[r.state])),
      el('p','',r.text))
    if(page.scope.review===r.id){
      detail.classList.add('co-selected')
      detail.tabIndex=-1
    }
    if(r.reply)detail.append(el('blockquote','co-quote',el('div','co-line',deskMessage('collab.coordinator_feedback'),grow(),r.decided?time(r.decided):null),r.reply))
    if(pending&&canDecide(r))detail.append(el('div','co-line co-controls',...['approve','return'].map(action=>
      btn('link',()=>edit(action,null,null,r),labels[action]))))
    else if(pending)detail.append(el('div','co-block',deskMessage('collab.check_project_dispatch_and_the_original_thread')))
    return detail
  }
  function messageRow(m){
    const t=task(m.task)
    const actions=allowed(m,t)
    const next=actions.length&&received(m)
    const status=next&&m.kind==='block'?deskMessage('collab.pending_decision'):next&&m.kind==='submit'?deskMessage('collab.awaiting_review'):m.kind==='block'&&m.state==='answered'?deskMessage('collab.decided'):states[m.state]
    const header=el('div','co-line',party(m.sender,m.senderName),el('span','small','→'),party(m.recipient,m.recipientName),grow(),time(m.utc))
    const detail=el('article','co-message',header,
      el('div','co-line small',el('span','co-kind',(m.kind==='submit'?deskMessage('inbox.task_review'):kinds[m.kind])+' #'+m.id),'·',el('span',next?'co-pending':'co-state',status),
        t?btn('link co-subject',()=>go({task:t.id}),subject(t)):el('span','',deskMessage('collab.task')+m.task)))
    if(page.scope.message===m.id){
      detail.classList.add('co-selected')
      detail.tabIndex=-1
    }
    if(m.replyTo)detail.append(el('blockquote','co-quote',deskMessage('collab.reply_to')+m.replyTo+' · '+(m.original||deskMessage('collab.original_message_unavailable'))))
    detail.append(el('p','',m.text))
    if(m.file)detail.append(el('div','co-line small',icon('file'),m.file))
    const controls=el('div','co-line co-controls')
    for(const action of actions){
      controls.append(btn('link',()=>edit(action,t,m),caption(action,m)))
    }
    if(canManage()&&!dispatchOff()&&m.state==='pending'&&active(t)&&available(m.recipient)){
      controls.append(m.reminder?el('small','',reminders[m.reminder]||deskMessage('collab.reminder_unverified')):
        btn('link',()=>{box.close();remindWorker(m)},deskMessage('collab.remind_recipient')))
    }
    if(controls.childElementCount)detail.append(controls)
    return detail
  }
  function noticeParty(id,name){
    if(id===data.coordinator)return link(id,deskMessage('activity.coordinator'),'co-party link')
    return party(id,(worker(id)?.label||name||'')+' · '+id.slice(-6))
  }
  function original(n){
    const o=n.original
    return o&&o.id===n.replyTo&&o.id<n.id&&o.sender===n.recipient&&o.recipient===n.sender?o:null
  }
  function sameNotice(a,b){
    return a&&a.id===b.id&&a.ref===b.ref&&a.sender===b.sender&&a.recipient===b.recipient&&
      a.utc===b.utc&&a.text===b.text
  }
  function currentNotice(n){
    return notices().some(row=>sameNotice(row,n)||sameNotice(original(row),n))
  }
  function noticeActions(n){
    if(!received(n)||!canManage()||dispatchOff()||!noticePeers({thread:n.sender}).length)return null
    const p=page,actions=el('div','co-line co-controls')
    const current=()=>page===p&&!p.busy&&!p.editor&&box.open&&canManage()&&!dispatchOff()&&
      received(n)&&currentNotice(n)&&noticePeers({thread:n.sender}).length
    if(!n.kind&&n.ref&&!n.sourceUnavailable)actions.append(btn('action',()=>{
      if(current())composeNotice(n)
    },labels.reply))
    if(n.state==='pending'){
      const ack=btn('action',async()=>{
        if(!current())return
        p.busy=ack.disabled=true
        let message
        try{
          const result=await api('notice-ack',{id:n.id,...(n.ref?{ref:n.ref}:{})})
          if(!sameNotice(result,n)||result.state!=='received')throw Error()
          message=deskMessage('collab.receipt_acknowledged')
        }catch(e){message=noticeError(e)}
        finally{p.busy=ack.disabled=false}
        await refresh(false,true,true)
        if(page===p&&box.open&&!p.editor)p.info.textContent=message
      },deskMessage('collab.acknowledge'))
      actions.append(ack)
    }
    return actions.childElementCount?actions:null
  }
  function noticeRow(n){
    const pending=n.state==='pending'
    const detail=el('article','co-message co-notice',
      el('div','co-line',noticeParty(n.sender,n.senderName),el('span','small','→'),noticeParty(n.recipient,n.recipientName),grow(),time(n.utc)),
      el('div','co-line small',el('span','co-kind',n.kind==='report'?deskMessage('report.notice',{n:n.id}):deskMessage('collab.notice')+n.id),'·',
        el('span',pending?'co-pending':'co-state',pending?deskMessage('collab.awaiting_receipt'):deskMessage('collab.acknowledged')),
        n.received?time(n.received):null))
    if(n.kind==='report'){
      const status=['stored','waiting','paused','canceled','attempted','queued','started','verifying','unconfirmed','reported']
      detail.append(el('div','co-line small',deskMessage('report.'+(status.includes(n.delivery)?n.delivery:'unconfirmed'))))
    }
    const source=original(n)
    if(source){
      const p=page
      const quote=el('details','co-notice-source',
        el('summary','',deskMessage('collab.reply_to_notice_2')+source.id+deskMessage('collab.view_original')),
        el('div','co-line',noticeParty(source.sender,source.senderName),grow(),time(source.utc)),
        el('div','co-line small',source.received?deskMessage('collab.original_acknowledged'):
          deskMessage('collab.original_awaiting_receipt'),source.received?time(source.received):null),
        el('div','co-quote',source.text))
      if(!notices().some(row=>sameNotice(row,source))){
        const actions=noticeActions(source)
        if(actions)quote.append(actions)
      }
      quote.open=p.expanded.has(n.ref)
      quote.ontoggle=()=>{
        if(page!==p||!quote.isConnected)return
        if(quote.open)p.expanded.add(n.ref)
        else p.expanded.delete(n.ref)
      }
      detail.append(quote)
    }else if(n.sourceUnavailable||n.replyTo){
      detail.append(el('div','small',deskMessage('collab.original_notice_unavailable')))
    }
    if(page.scope.notice===n.id){
      detail.classList.add('co-selected')
      detail.tabIndex=-1
    }
    const picked=n.kind==='choice'&&source?.kind==='decision'&&source.answerId===n.id
    const label=picked&&source.options?.[source.choice-1]?.label
    detail.append(el('p','',picked&&source.response==='declined'?deskMessage('collab.request_declined_no_option_selected'):
      label?deskMessage('collab.option')+source.choice+' · '+label:n.text))
    if(n.kind==='decision'&&requests().some(r=>sameNotice(r,n)))
      detail.append(btn('link',()=>open({decision:n.id}),deskMessage('collab.view_decision')))
    const controls=noticeActions(n)
    if(controls)detail.append(controls)
    return detail
  }
  function composeNotice(parent=null){
    if(!canManage()||dispatchOff()||page.busy||page.scope.task)return
    if(parent)parent={...parent}
    const p=page,owner=data.coordinator
    const peers=noticePeers(p.scope).filter(w=>!parent||w.id===parent.sender).map(w=>({...w}))
    if(!peers.length)return
    const to=parent?null:select(deskMessage('collab.recipient_thread'),peers.map(w=>[w.id,w.label+' · '+w.id.slice(-6)]))
    const field=input('textarea',2000,parent?deskMessage('collab.write_a_reply'):deskMessage('collab.write_a_notice'))
    field.rows=5
    const info=el('div','small co-hint')
    info.setAttribute('role','status')
    const back=compactIcon('back',deskMessage('collab.back_to_coordination'),()=>{if(!p.busy)home()})
    const submit=btn('primary',commit,parent?deskMessage('collab.send_reply'):sendTitle)
    const source=parent?el('div','co-notice-target',
      el('div','co-line',el('strong','',deskMessage('collab.notice')+parent.id),grow(),time(parent.utc)),
      el('div','small',peers[0].label+' · '+parent.sender.slice(-6)),el('div','co-quote',parent.text)):null
    const body=el('div','co-editor',source||el('label','',deskMessage('collab.recipient_thread'),to),
      el('label','',parent?labels.reply:deskMessage('collab.notice_2'),field),el('p','small',parent?replyRule:noticeRule))
    let draft,key,peer
    const valid=()=>page===p&&p.editor?.check===check&&field.isConnected&&box.open&&canManage()&&
      !dispatchOff()&&owner===data.coordinator&&(!to||to.value===peer?.id)&&
      (!parent||received(parent)&&parent.sender===peer?.id&&currentNotice(parent))&&
      noticePeers(p.scope).some(w=>w.id===peer?.id&&w.revision===peer.revision)
    function check(){
      const ok=valid()
      if(source)source.hidden=!ok
      if(p.busy)return
      submit.disabled=!ok||!field.value.trim()
      info.textContent=ok?'':noticeStale
    }
    function choose(){
      if(page!==p||p.busy||p.editor?.check!==check)return
      peer=parent?peers[0]:peers.find(w=>w.id===to.value)
      key=owner+'/'+peer?.id+(parent?'/reply/'+parent.ref:'')
      draft=noticeDrafts.get(key)||{text:'',nonce:null}
      field.value=draft.text
      check()
    }
    if(to)to.onchange=choose
    field.oninput=()=>{
      if(page!==p||p.busy||!field.isConnected)return
      draft={text:field.value,nonce:field.value.trim()===draft.text.trim()?draft.nonce:null}
      if(field.value)noticeDrafts.set(key,draft)
      else noticeDrafts.delete(key)
      check()
    }
    async function commit(){
      if(p.busy||!valid()||field.value!==draft.text||!draft.text.trim())return
      draft.nonce ||= crypto.randomUUID()
      p.busy=submit.disabled=back.disabled=body.inert=true
      info.textContent=deskMessage('collab.sending')
      try{
        const payload={revision:peer.revision,text:draft.text.trim(),key:draft.nonce}
        const result=parent?await api('notice-reply',{...payload,id:parent.id,ref:parent.ref}):
          await api('notice-send',{...payload,target:peer.id})
        if(result.recipient!==peer.id||result.sender!==owner||!Number.isSafeInteger(result.id)||
            result.text!==payload.text||(parent?!sameNotice(original(result),parent):!!result.replyTo))throw Error()
        if(noticeDrafts.get(key)===draft)noticeDrafts.delete(key)
        await refresh(false,true,true)
        if(page===p&&box.open){
          p.mode='notices';p.folder='sent';p.list.scrollTop=0
          home(parent?deskMessage('collab.notice_reply',{id:result.id}):
            deskMessage('collab.in_the_inbox_check_here_for_acknowledgement'))
        }
      }catch(e){
        if(!e.httpStatus)await refresh(false,true,true)
        if(page===p&&box.open){info.textContent=noticeError(e);submit.disabled=!valid()}
      }finally{p.busy=back.disabled=body.inert=false}
    }
    p.editor={check}
    box.replaceChildren(el('div','co-line co-heading',back,el('strong','',parent?replyTitle:sendTitle)),body,
      el('div','co-line co-bottom',info,grow(),submit))
    choose()
    field.focus()
  }
  function open(scope={}){
    const list=el('div','co-list')
    const head=el('div','co-toolbar')
    const info=el('div','co-status small')
    info.setAttribute('role','status')
    const showReviews=scope.review||!scope.notice&&!scope.notices&&!scope.message&&!scope.task&&reviews().some(r=>r.state==='pending'&&(!scope.thread||scope.thread===r.sender))&&
      !messages().some(m=>related(m,scope)&&received(m)&&waiting(m)&&active(task(m.task)))
    const showNotices=!scope.task&&!scope.message&&data.settings?.canEdit===true&&Array.isArray(data.threadNotices)&&
      (scope.notice||scope.notices||notices().some(n=>related(n,scope)&&received(n)&&n.state==='pending')||
        !eligible(scope).length&&!messages().some(m=>related(m,scope)))
    const decide=scope.decision||scope.decisions||!scope.review&&!scope.notice&&!scope.notices&&!scope.task&&!scope.message&&
      pendingCount(scope.thread)>0
    page={scope,head,list,info,expanded:new Set(),mode:decide?'decisions':showReviews?'reviews':showNotices?'notices':'messages'}
    if(scope.notice||scope.notices)page.folder='in'
    box.replaceChildren(head,list,info)
    refreshView()
    box.showModal()
    if(scope.older&&data.decisionWindow?.total>data.decisionWindow?.size)
      loadDecisions(page,data.decisionWindow.size)
    if(scope.message||scope.review||scope.notice||scope.decision){
      const current=list.querySelector('.co-selected')
      if(current){
        current.focus({preventScroll:true})
        current.scrollIntoView({block:'nearest'})
      }else info.textContent=deskMessage('collab.the_original_message_changed_check_the_latest')
    }
  }
  function eligible(s){
    return data.tasks.filter(t=>canSend(t)&&(!s.task||t.id===s.task)&&(!s.thread||t.thread===s.thread)).sort(byTime)
  }
  function refreshView(){
    if(!page||!data)return
    if(page.editor){page.editor.check();return}
    const {head,list,scope}=page
    const hasReviews=!scope.task&&data.settings?.canEdit===true&&Array.isArray(data.reviews)
    const hasNotices=!scope.task&&data.settings?.canEdit===true&&Array.isArray(data.threadNotices)
    const windowInfo=data.decisionWindow
    const count=scope.task?0:pendingCount(scope.thread)
    if(page.paging&&(page.mode!=='decisions'||pageKey(scope)!==page.paging.key))page.paging=null
    const state=page.paging
    const cards=scope.task?[]:visibleCards(page)
    if(!cards.length&&!count&&page.mode==='decisions')page.mode='messages'
    if(!state&&page.mode==='decisions'&&scope.thread&&windowInfo&&count&&
       cards.filter(r=>r.response==='pending').length<Math.min(count,windowInfo.size)){
      loadDecisions(page,0)
      return
    }
    const decisionMode=page.mode==='decisions'
    if(!hasNotices&&page.mode==='notices')page.mode='messages'
    if(!hasReviews&&page.mode==='reviews')page.mode='messages'
    const reviewMode=page.mode==='reviews',inbox=page.mode==='inbox'
    const submissions=hasReviews?reviews().filter(r=>!scope.thread||r.sender===scope.thread):[]
    const items=messages().filter(m=>related(m,scope))
    const incoming=items.filter(received)
    const direct=hasNotices?notices().filter(n=>related(n,scope)):[]
    const moreNotices=hasNotices&&(data.threadNoticeMore?.incoming||data.threadNoticeMore?.sent)
    const noticeCount=!moreNotices?String(direct.length):scope.thread?
      deskMessage('collab.loaded',{n:direct.length}):direct.length+'+'
    const noticeMode=page.mode==='notices'
    const folder=page.folder||'all'
    const shown=decisionMode?cards:noticeMode?direct.filter(n=>folder==='all'||(folder==='in'&&received(n))||(folder==='sent'&&!received(n))).slice(0,100):
      reviewMode?submissions:inbox?incoming:items
    const tasks=eligible(scope)
    const name=scope.thread?worker(scope.thread)?.label||deskMessage('collab.original_thread_unavailable'):scope.task?deskMessage('collab.task')+scope.task:''
    const snapshot=JSON.stringify([data.root,data.away?.scope,data.lifecycle?.revision,canManage(),dispatchOff(),shown,cards.length,count,state?.offset,state?.loading,state?.failed,windowInfo?.ref,data.unverified,incoming.length,items.length,hasReviews,submissions.length,hasNotices,noticeCount,page.mode,folder,name,tasks.map(t=>t.id),
      data.coordinator,data.workers.map(w=>[w.id,w.label,w.revision,w.resolved,w.transferring,w.nativeArchived,w.unavailable,w.archived]),data.tasks.map(t=>[t.id,t.title,t.thread,t.state,t.revision,t.archived])])
    if(page.snapshot===snapshot)return
    page.snapshot=snapshot
    page.decisionEpoch=(page.decisionEpoch||0)+1
    const free=hasNotices&&(noticeMode||!tasks.length)
    const compose=free?btn('action',()=>composeNotice(),icon('plus'),sendTitle):
      btn('action',()=>edit('send',eligible(scope)[0]),icon('plus'),deskMessage('collab.write_a_message'))
    compose.disabled=free?!noticePeers(scope).length:!tasks.length
    compose.title=free?noticeRule:tasks.length?deskMessage('collab.send_as_coordinator'):deskMessage('collab.first_link_a_thread_to_an_unfinished')
    const title=el('div','co-line',el('strong','',deskMessage('collab.coordination')),grow(),!decisionMode&&!reviewMode&&canManage()&&!dispatchOff()?compose:null,compactIcon('close',deskMessage('collab.close_coordination'),()=>box.close()))
    function filter(mode,text){
      const b=btn('',()=>{
        page.mode=mode;page.feedback='';list.scrollTop=0;refreshView()
        head.querySelector?.('.co-filters [aria-pressed=true]')?.focus()
      },text)
      b.setAttribute('aria-pressed',String(page.mode===mode))
      return b
    }
    const filters=el('div','co-line co-filters',filter('messages',deskMessage('collab.messages_2')+items.length),filter('inbox',deskMessage('collab.inbox')+incoming.length),
      hasNotices?filter('notices',noticeTitle+' '+noticeCount):null,
      cards.length||count?filter('decisions',decisionTitle+(count?' '+count+(data.unverified?'+':''):'')):null,
      hasReviews?filter('reviews',reviewTitle+' '+submissions.length):null,grow())
    if(name){
      const clear=btn('link co-subject',()=>{page.scope={};list.scrollTop=0;refreshView()},el('span','',name),icon('close'))
      clear.title=deskMessage('collab.clear_filter')+name
      filters.append(clear)
    }
    head.replaceChildren(title,filters)
    const top=list.scrollTop
    if(decisionMode){
      const p=page,offset=state?.offset||0,limit=windowInfo?.size
      list.replaceChildren()
      if(count>limit){
        const nav=el('div','co-line co-filters co-pages')
        const turn=(label,next)=>{
          const b=btn('',()=>{if(page===p&&b.isConnected&&!p.busy)loadDecisions(p,next)},label)
          b.disabled=!!(state?.loading||p.busy||next<0||next>=count||offset===next)
          return b
        }
        nav.append(turn(deskMessage('collab.newer'),offset-limit),
          el('span','small',(offset+1)+'–'+Math.min(count,offset+limit)+' / '+count+(data.unverified?'+':'')),
          turn(deskMessage('collab.older'),offset+limit))
        head.append(nav)
      }
      if(state?.loading)list.append(el('p','small',deskMessage('collab.loading_decisions')))
      else if(state?.failed)list.append(btn('action',async()=>{
        try{await refresh(false,true,true)}catch{}
        if(p===page&&box.open&&state===p.paging)loadDecisions(p,0)
      },deskMessage('collab.reload_decisions')))
      else list.append(...shown.map(decisionRow))
      list.scrollTop=top
      page.info.textContent=''
      return
    }
    if(noticeMode){
      const folders=el('div','co-line co-filters co-notice-folders')
      for(const [key,text] of [['all',deskMessage('shell.all')],['in',deskMessage('collab.received')],['sent',deskMessage('collab.sent_and_receipts')]]){
        const b=btn('',()=>{
          page.folder=key;page.feedback='';list.scrollTop=0;refreshView()
          head.querySelector?.('.co-notice-folders [aria-pressed=true]')?.focus()
        },text)
        b.setAttribute('aria-pressed',String(folder===key))
        folders.append(b)
      }
      head.append(folders)
      list.replaceChildren(...shown.map(noticeRow))
      if(!shown.length)list.append(el('div','blank',icon('mail'),deskMessage('collab.no_thread_notices_yet')))
      list.scrollTop=top
      const rule=shown.some(n=>n.kind==='report')?deskMessage('report.inbox'):noticeRule
      if(!page.feedback)page.info.textContent=rule+(moreNotices||notices().length>100?
        deskMessage('collab.up_to_100_per_list_pending_receipts'):'')
      return
    }
    if(reviewMode){
      list.replaceChildren(...submissions.map(reviewRow))
      if(!submissions.length)list.append(el('div','blank',icon('review'),deskMessage('collab.no_thread_submissions_yet')))
      list.scrollTop=top
      if(!page.feedback)page.info.textContent=deskMessage('collab.ask_a_worker_to_submit_for_review')
      return
    }
    list.replaceChildren(...shown.map(messageRow))
    const waitingFor=items.filter(m=>m.kind==='ask'&&waiting(m)&&m.sender&&m.recipient&&active(task(m.task)))
    if(waitingFor.some(m=>waitingFor.some(r=>r.sender===m.recipient&&r.recipient===m.sender))){
      list.prepend(el('div','co-block',deskMessage('collab.two_threads_are_waiting_for_each_other')))
    }
    if(!shown.length)list.append(el('div','blank',icon('mail'),inbox?deskMessage('collab.coordinator_inbox_is_empty'):deskMessage('collab.no_coordination_messages')))
    list.scrollTop=top
    if(!page.feedback)page.info.textContent=!canManage()||dispatchOff()?
      deskMessage('collab.the_coordinator_can_manage_messages_when_dispatch'):
      tasks.length?deskMessage('collab.messages_go_to_the_project_inbox_for'):hasReviews?deskMessage('collab.chat_in_the_original_thread_see_thread'):deskMessage('collab.coordination_messages_need_an_unfinished_task_for')
  }
  function home(feedback=''){
    page.editor=null
    page.snapshot=null
    page.feedback=feedback
    page.info.textContent=feedback
    box.replaceChildren(page.head,page.list,page.info)
    refreshView()
    page.head.querySelector?.('.co-filters [aria-pressed=true]')?.focus()
  }
  function select(title,options){
    const x=el('select','')
    x.setAttribute('aria-label',title)
    for(const [id,label] of options)x.add(new Option(label,id))
    return x
  }
  function configure(t,body,key){
    const settings=flow(t)
    const saved=notes.get(key)
    const depends=saved?.depends||settings.depends
    const candidates=data.tasks.filter(d=>d.id!==t.id&&(!d.archived||depends.includes(d.id))).sort(byTime)
    const group=el('div','co-options')
    const checks=candidates.map(d=>{
      const c=el('input','')
      c.type='checkbox';c.checked=depends.includes(d.id)
      group.append(el('label','co-line',c,el('span','',subject(d)),grow(),el('small','',names[d.state])))
      return c
    })
    const paths=el('textarea','')
    paths.rows=4;paths.placeholder=deskMessage('collab.e_g_src_panel_js_one_project')
    paths.value=saved?.paths??settings.paths.join('\n')
    body.append(el('p','co-quote',subject(t)),el('div','',deskMessage('collab.dependencies')),candidates.length?group:el('div','small',deskMessage('collab.no_other_tasks')),
      el('label','',deskMessage('collab.reserved_files'),paths),el('div','small',deskMessage('collab.scheduled_turns_without_declared_write_paths_run')))
    for(const text of deskDisplay(settings,'blocked'))body.append(el('div','co-block',text))
    const values=()=>({paths:paths.value,depends:candidates.filter((_,i)=>checks[i].checked).map(d=>d.id)})
    paths.oninput=group.onchange=()=>notes.set(key,values())
    return ()=>({...values(),paths:[...new Set(paths.value.split('\n').map(s=>s.trim()).filter(Boolean))]})
  }
  function edit(action,t,m,review){
    if(!canManage()||action!=='configure'&&dispatchOff()||!t&&!review||review&&!canDecide(review))return
    const p=page,owner=data.coordinator
    const close=compactIcon('back',deskMessage('collab.back_to_coordination'),()=>home())
    const title=caption(action,m)
    const body=el('div','co-editor')
    const submit=btn('primary',commit,action==='send'?deskMessage('collab.send'):action==='configure'?deskMessage('shell.save'):title)
    const info=el('div','small co-hint')
    info.setAttribute('role','status')
    const bar=el('div','co-line co-bottom',info,grow(),submit)
    const form=el('div','co-line co-heading',close,el('strong','',title))
    const writable=()=>page===p&&p.editor?.check===check&&box.open&&canManage()&&(action==='configure'||!dispatchOff())&&owner&&data?.coordinator===owner&&
      (review?canDecide(review):task(t.id)?.revision===t.revision)
    let key,valid,values,last,nonce
    const draftKey=(...parts)=>JSON.stringify([owner,action,review?'thread-review':t.id,...parts])
    if(action==='configure'){
      key=draftKey(t.revision)
      valid=()=>active(task(t.id))
      values=configure(t,body,key)
    }else{
      const text=input('textarea',1000,({return:deskMessage('collab.describe_the_additions_or_changes_you_need'),approve:deskMessage('collab.enter_review_comments'),cancel:deskMessage('collab.explain_why_you_are_recalling_this')})[action]||deskMessage('collab.write_to_the_recipient'))
      text.rows=5
      function draft(...parts){
        key=draftKey(...parts)
        text.value=notes.get(key)||''
      }
      if(review){
        body.append(el('div','small',deskMessage('collab.thread_review')+review.id+' · '+worker(review.sender).label+' · '+review.sender.slice(-6)),
          el('blockquote','co-quote',review.text))
        valid=()=>true
        values=()=>({id:review.id,action,text:text.value.trim()})
        draft(review.sender,review.id,review.utc)
      }else if(m){
        body.append(el('div','small',subject(t)),el('blockquote','co-quote',m.senderName+' → '+m.recipientName+'\n'+m.text))
        valid=()=>{
          const fresh=messages().find(row=>row.id===m.id)
          return fresh&&allowed(fresh,task(t.id)).includes(action)
        }
        values=()=>({message:m.id,text:text.value.trim()})
        draft(m.id)
      }else{
        const tasks=eligible(page.scope)
        const choice=select(deskMessage('collab.linked_task'),tasks.map(d=>[d.id,subject(d)]))
        const kind=select(deskMessage('collab.message_type'),['ask','assign','progress','decision','handoff'].map(k=>[k,kinds[k]]))
        const to=el('label','',deskMessage('collab.recipient_thread'))
        body.append(el('label','',deskMessage('collab.linked_task'),choice),el('div','co-address',el('label','',deskMessage('collab.type'),kind),to))
        let target
        function address(){
          t=tasks.find(d=>d.id===Number(choice.value))
          const others=kind.value==='handoff'
          const options=data.workers.filter(w=>available(w.id)&&(others?w.id!==t.thread:w.id===t.thread))
          target=select(deskMessage('collab.recipient_thread'),options.map(w=>[w.id,w.label+' · '+w.id.slice(-6)]))
          if(!options.length)target.add(new Option(deskMessage('collab.no_other_threads_available'),''))
          target.disabled=options.length<=1
          to.replaceChildren(deskMessage('collab.recipient_thread'),target)
          target.onchange=()=>{draft(kind.value,target.value);check()}
          target.onchange()
        }
        valid=()=>canSend(task(t.id))&&available(target.value)&&(kind.value==='handoff'?target.value!==t.thread:target.value===t.thread)
        values=()=>({target:target.value,kind:kind.value,text:text.value.trim()})
        choice.onchange=kind.onchange=address
        address()
      }
      text.oninput=()=>{notes.set(key,text.value);check()}
      body.append(el('label','',deskMessage('collab.coordinator')+(action==='send'?deskMessage('collab.project_message'):deskMessage('collab.review_comments')),text),
        el('p','small',review?deskMessage('collab.this_records_the_decision_and_leaves_the'):action==='cancel'?deskMessage('collab.recalling_the_handoff_prevents_the_recipient_from'):deskMessage('collab.send_to_the_project_inbox_you_can')))
    }
    function check(){
      if(p.busy)return
      const ready=writable(),ok=ready&&valid()
      submit.disabled=!ok||(action!=='configure'&&!values().text)
      info.textContent=ok?'':review?deskMessage('collab.review_or_thread_changed_go_back_and'):!ready?deskMessage('collab.task_changed_go_back_and_reopen_it'):action==='send'?deskMessage('collab.no_recipient_threads_available'):deskMessage('collab.this_action_is_no_longer_available')
    }
    async function commit(){
      check()
      if(p.busy||submit.disabled)return
      const payload=review?values():{action,task:t.id,revision:t.revision,...values()}
      p.busy=true;close.disabled=submit.disabled=true;body.inert=true
      info.textContent=deskMessage('activity.saving')
      try{
        if(review)await api('review-decision',payload)
        else{
          const fingerprint=JSON.stringify(payload)
          if(last!==fingerprint){nonce=crypto.randomUUID();last=fingerprint}
          await api('coordinate',{...payload,nonce})
        }
        notes.delete(key)
        await refresh(false,true,true)
        if(page!==p||!box.open)return
        if(review)home(action==='approve'?deskMessage('collab.approved_the_thread_remains_open'):deskMessage('collab.returned_for_changes_the_thread_remains_open'))
        else if(action==='configure'){box.close();notice(deskMessage('collab.dependencies_and_file_scope_updated'))}
        else{
          if(payload.kind==='handoff'&&p.scope.thread)p.scope={task:t.id}
          p.mode='messages';p.list.scrollTop=0
          home(action==='cancel'?deskMessage('collab.handoff_recalled'):deskMessage('collab.delivered_to_the_project_inbox_you_can'))
        }
      }catch(e){
        if(review&&!e.httpStatus)await refresh(false,true,true)
        if(page===p&&box.open){
          info.textContent=review?reviewIssue(e.original||e.message):e.message
          if(review&&!e.httpStatus)info.textContent=deskMessage('collab.no_receipt_go_back_and_check_the')
          submit.disabled=!writable()||!valid()
        }
      }finally{p.busy=false;close.disabled=false;body.inert=false}
    }
    p.editor={check}
    box.replaceChildren(form,body,bar)
    check()
    body.querySelector('textarea')?.focus()
  }
  return {summary,taskSection,open,refreshView,kinds,states,pendingCount}
})()
function collaborationSummary(){return coordinationUI.summary()}
function collaborationButton(w){return compactIcon('mail',deskMessage('collab.contact')+w.label,()=>coordinationUI.open({thread:w.id}))}
function taskCollaboration(t){return coordinationUI.taskSection(t)}
function refreshCollaboration(){if($('coordination').open)coordinationUI.refreshView()}

function remindWorker(m){
  if(data?.settings?.canEdit!==true||projectLocked()||dispatchOff())return
  const w=data.workers.find(w=>w.id===m.recipient&&!w.resolved)
  if(!w)return notice(deskMessage('collab.recipient_thread_changed_refresh_to_continue'))
  form(deskMessage('collab.remind_recipient'),[el('p','',w.label+' · '+w.id.slice(-6)),el('p','note',deskMessage('collab.remind_the_recipient_in_the_original_conversation')+m.task+deskMessage('collab.message')+m.id+'.')],
    deskMessage('collab.this_requests_a_codex_turn_if_the'),deskMessage('collab.send_reminder'),async()=>{
      const formHandler=$('form').onsubmit
      const ref={thread:w.id,revision:w.revision}
      const current=await api('conversation',{...ref,limit:1})
      if(!dialog.open||$('form').onsubmit!==formHandler)return
      if(!current.ticket)throw Error(deskMessage('collab.wait_until_the_current_turn_or_queued'))
      const result=await api('remind',{...ref,message:m.id,ticket:current.ticket})
      if($('form').onsubmit===formHandler)dialog.close()
      notice(result.reminder==='queued'?deskMessage('collab.reminder_queued_for_the_original_window'):deskMessage('collab.reminder_requested_in_the_original_conversation'))
      await refresh(false,true,true)
    })
}
