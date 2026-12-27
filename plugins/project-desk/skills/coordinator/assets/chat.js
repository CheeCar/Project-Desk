'use strict'

// Keep drafts in this tab only. Never put thread text in the board or localStorage.
// Keep one record per thread. Removing a thread via forgetDraft also releases
// its attachments.
const drafts=(()=>{
  const records=new Map()
  const changed=d=>d.text||d.model||d.effort||d.reviewer||d.files.length||d.reading||d.unconfirmed
  function record(id){
    if(!records.has(id))records.set(id,{text:'',provider:'',model:'',effort:'',reviewer:'',files:[],reading:false})
    return records.get(id)
  }
  return {
    record,owns:(id,draft)=>records.get(id)===draft,get:id=>records.get(id)?.text,set:(id,text)=>{record(id).text=text},
    delete:id=>records.delete(id),clear:()=>records.clear(),entries:()=>records.entries(),
    hasDraft:id=>records.has(id)&&!!changed(records.get(id)),
    busy:id=>records.has(id)&&!!(changed(records.get(id))||records.get(id).finishing),
    values:()=>Array.from(records.values(),changed)
  }
})()
const submissions = new Map()
// Old clients wrote generated blocks into history. A separator on its own
// cannot identify one, and new live, pending and steering text is always literal.
const legacyContext=sourceText('native.chat.label')
const legacyFiles=sourceText('native.chat.label_2')
function legacyParts(text){
  let body=text,context='',files=''
  const cut=body.lastIndexOf(legacyContext)
  if(cut>0){
    const tail=body.slice(cut+legacyContext.length)
    const intro=sourceText('native.chat.legacyParts')
    const generated=tail.startsWith(intro)
    const payload=generated?tail.slice(intro.length):tail
    const rules=/^Project Instructions v\d+\n\S/.test(payload)
    const memory=new RegExp("(^|\\n)"+escapeWords(sourceText('native.chat.legacyParts_2'))+"\\n\\{\"revision\":\\s*\\d+,").test(payload)
    const git=new RegExp("^(?:"+escapeWords(sourceText('native.chat.legacyParts_3'))+" Git "+escapeWords(sourceText('native.chat.legacyParts_4'))+"|"+escapeWords(sourceText('native.chat.legacyParts_5'))+" [^\\n]+"+escapeWords(sourceText('native.chat.legacyParts_6'))+")").test(payload)
    if((rules&&(generated||new RegExp("^Project Instructions v\\d+\\n(?:# Project Desk\\n|"+escapeWords(sourceText('native.chat.legacyParts_7'))+")").test(payload)))||
       (memory&&(rules||payload.startsWith(sourceText('native.chat.legacyParts_8'))))||git||
       new RegExp("^"+escapeWords(sourceText('native.chat.legacyParts_9'))+"(?:"+escapeWords(sourceText('native.chat.legacyParts_10'))+"|"+escapeWords(sourceText('native.chat.legacyParts_11'))+")$").test(payload)){
      context=body.slice(cut)
      body=body.slice(0,cut)
    }
  }
  const at=body.lastIndexOf(legacyFiles)
  if(at>0){
    const tail=body.slice(at+legacyFiles.length)
    if(new RegExp("^"+escapeWords(sourceText('native.chat.legacyParts_12'))+"\\n(?:"+escapeWords(sourceText('document.text'))+"|"+escapeWords(sourceText('document.images'))+") 1 · \"").test(tail)||
       new RegExp("^"+escapeWords(sourceText('native.chat.legacyParts_13'))+"\\n(?:"+escapeWords(sourceText('document.images'))+" 1 · \"|"+escapeWords(sourceText('native.chat.legacyParts_14'))+" · \".+\" · \\d+ bytes · \"\\.project-desk\\/chat-uploads\\/)").test(tail)){
      files=body.slice(at)
      body=body.slice(0,at)
    }
  }
  return {body,context,files}
}
// Inline formatting is text-only. No HTML or clickable targets from the conversation.
function messageText(m,literal=false){
  const content=el('div','message-text')
  if(m.role==='user'){
    const parts=literal||m.pending||m.phase==='steer'?{body:m.text}:legacyParts(m.text)
    content.textContent=parts.body
    if(parts.files)content.append(el('details','small',el('summary','',deskMessage('chat.previous_attachments')),parts.files))
    if(parts.context)content.append(el('details','small',el('summary','',deskMessage('chat.previous_project_context')),parts.context))
    return content
  }
  const text=m.text
  if(text.length>16000||text.split('\n',122).length>120){
    // Bound the number of nodes even in a long terminal transcript.
    const fold=el('details','reply-long',el('summary','',deskMessage('chat.long_output')))
    const excerpt=el('div','reply-excerpt',text.slice(0,240)+'…')
    const full=el('div','reply-body')
    fold.ontoggle=()=>{
      excerpt.hidden=fold.open
      if(fold.open&&!full.childElementCount)formatReply(full,text)
    }
    fold.append(full);content.append(excerpt,fold)
  }else formatReply(content,text)
  return content
}
function inlineReply(content,text){
  if(text.length>8192){content.append(text);return}
  const inline=/\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(<?(\/[^)\n]+?)>?\)/g
  let start=0
  for(const part of text.matchAll(inline)){
    content.append(text.slice(start,part.index))
    const span=el(part[1]?'strong':'code','',part[1]||part[2]||part[3])
    if(part[4])span.title=part[4]
    content.append(span)
    start=part.index+part[0].length
  }
  content.append(text.slice(start))
}
function formatReply(content,text){
  if(!text.includes('\n')&&!/^ *(?:[-+*]|\d{1,6}\.) /.test(text))return inlineReply(content,text)
  const lines=text.split(/\r?\n/)
  if(lines.length>1000||text.length>65000){
    content.append(el('pre','reply-code',text))
    return
  }
  const list=/^ {0,3}([-+*]|\d{1,6}\.)\s+(.+)$/
  const fence=/^ {0,3}(`{3,}|~{3,})[^\n]*$/
  const cells=s=>s.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim())
  const isTable=i=>lines[i].includes('|')&&lines[i+1]?.includes('|')&&
    cells(lines[i+1]).every(s=>/^:?-{3,}:?$/.test(s))&&cells(lines[i+1]).length===cells(lines[i]).length
  let i=0
  while(i<lines.length){
    const line=lines[i],start=fence.exec(line),item=list.exec(line)
    if(!line.trim()){i++;continue}
    if(start){
      const begin=++i,marker=start[1]
      while(i<lines.length&&!(lines[i].trim().startsWith(marker)&&
        [...lines[i].trim()].every(ch=>ch===marker[0])))i++
      const count=i-begin
      const pre=el('pre','reply-code',el('code','',lines.slice(begin,i).join('\n')))
      pre.tabIndex=0
      content.append(count>12||pre.textContent.length>1400?
        el('details','reply-long',el('summary','',deskMessage('chat.long_code',{n:count})),pre):pre)
      i++
    }else if(item){
      const kind=item[1].endsWith('.')?'ol':'ul'
      const group=el(kind,'reply-list')
      if(kind==='ol')group.start=Number.parseInt(item[1],10)
      while(i<lines.length){
        const entry=list.exec(lines[i])
        if(!entry||entry[1].endsWith('.')!==(kind==='ol'))break
        const child=el('li','')
        inlineReply(child,entry[2]);group.append(child);i++
      }
      content.append(group)
    }else if(isTable(i)){
      const table=el('table','')
      const add=(tag,str)=>{
        const tr=el('tr','')
        for(const value of cells(str)){
          const td=el(tag,'');inlineReply(td,value);tr.append(td)
        }
        table.append(tr)
      }
      add('th',line);i+=2
      while(i<lines.length&&lines[i].includes('|')&&!fence.test(lines[i]))add('td',lines[i++])
      const scroll=el('div','reply-table',table)
      scroll.tabIndex=0;content.append(scroll)
    }else{
      const begin=i++
      while(i<lines.length&&lines[i].trim()&&!list.test(lines[i])&&!fence.test(lines[i])&&!isTable(i))i++
      const p=el('p','')
      inlineReply(p,lines.slice(begin,i).join('\n'));content.append(p)
    }
  }
}
function compactIcon(shape,label,fn) {
  const b=btn('ico',fn,icon(shape))
  b.title=label
  b.setAttribute('aria-label',label)
  return b
}
let chatSendHint=deskMessage('chat.enter_to_send_shift_enter_for_a')
function bindChatEnter(field,submit){
  field.onkeydown=e=>{
    // Leave IME confirmation and native line breaks to the textarea.
    if(e.key!=='Enter'||e.defaultPrevented||e.isComposing||e.keyCode===229||e.shiftKey||e.altKey)return
    e.preventDefault()
    if(!e.repeat&&!field.disabled&&!field.readOnly&&!submit.disabled)submit.click()
  }
}
// A background snapshot may arrive between the local edit and the Codex receipt.
// Keep the thread locked across a re-render, including its list menu.
const threadEdits=new Set()
const desktopPending=state=>['desktop','checking','synced'].includes(state)
const sidebarPending=w=>!w.archived&&(desktopPending(w.sidebar)||['pending','conflict'].includes(w.sidebar))
const sidebarReadOnly=()=>data?.settings?.canEdit!==true
const sidebarRetryLabel=w=>deskMessage(desktopPending(w.sidebar)?'chat.copy_desktop_check':'chat.retry_sidebar_sync')
async function sidebarNext(w){
  if(!desktopPending(w.sidebar))return editThread(w,'sidebar-retry')
  const current=data.workers.find(row=>row.id===w.id)
  if(!current||current.revision!==w.revision||current.sidebar!==w.sidebar||!data.sidebarLinked||
      !sidebarPending(current)||threadEdits.has(w.id)||sidebarReadOnly()||projectLocked())return
  try{
    await navigator.clipboard.writeText(deskMessage('chat.desktop_check_request',{id:w.id,revision:w.revision}))
    notice(deskMessage('chat.desktop_check_copied'))
  }catch{notice(deskMessage('chat.desktop_copy_failed'))}
}
function editNotice(w,op,state){
  if(op==='pin')return deskMessage('chat.pinned')
  if(op==='unpin')return deskMessage('chat.unpinned')
  const resolved=op==='sidebar-retry'?w.resolved:op==='resolve-thread'
  const saved=resolved?deskMessage('chat.thread_marked_as_resolved'):
    deskMessage('chat.thread_reopened_you_can_continue_the_conversation')
  if(state==='conflict')return saved+deskMessage('chat.sidebar_sync_conflict_check_sidebar_groups_before')
  if(state==='pending')return saved+deskMessage('chat.sidebar_sync_pending_you_can_retry_later')
  if(state==='checking')return saved+deskMessage('chat.desktop_readback')
  if(desktopPending(state))return saved+deskMessage('chat.desktop_pending')
  if(state==='verified')return saved+(resolved?
    deskMessage('chat.it_may_appear_in_the_resolved_section'):
    deskMessage('chat.it_may_return_to_its_original_project'))
  if(op==='sidebar-retry')return deskMessage('chat.sidebar_sync_is_off')
  return saved+(resolved?deskMessage('chat.linked_tasks_are_unchanged'):deskMessage('chat.no_message_sent'))
}
// Keep feedback available when the user opens the chat after the toast fades.
// Never show an earlier receipt on another thread or a newer revision.
const sidebarReceipts=new Map()
function rememberSidebar({id,revision,resolved}){
  const receipt={revision,resolved:!!resolved,until:Date.now()+20000}
  sidebarReceipts.set(id,receipt)
  setTimeout(()=>{
    if(sidebarReceipts.get(id)!==receipt)return
    sidebarReceipts.delete(id)
    if(connected&&stack.at(-1)?.thread===id)checkChat?.sync?.()
  },20000)
}
function sidebarNote(w){
  if(threadEdits.has(w.id))return deskMessage('actions.updating_thread')
  if(!w.archived&&desktopPending(w.sidebar))
    return deskMessage(w.sidebar==='checking'?'chat.desktop_uncertain':'panel.desktop_pending')
  if(sidebarPending(w))return editNotice(w,'sidebar-retry',w.sidebar)
  const receipt=sidebarReceipts.get(w.id)
  if(w.sidebar==='verified'&&data.sidebarLinked&&receipt&&receipt.revision===w.revision&&
    receipt.resolved===!!w.resolved&&receipt.until>Date.now())return editNotice(w,'sidebar-retry','verified')
  return ''
}
async function editThread(w,op) {
  if(threadEdits.has(w.id)||projectLocked()||sidebarReadOnly())return
  const pinning=op==='pin'||op==='unpin'
  if(pinning){
    const row=data.workers.find(item=>item.id===w.id)
    if(!row||row.revision!==w.revision||!!row.pinned!==(op==='unpin')||row.archived||
      row.transferring||row.live?.status==='compacting'||submissions.get(w.id)?.sending||
      data.launchIssues?.some(item=>item.thread===w.id))return
  }
  if(op==='sidebar-retry'&&(!sidebarPending(w)||desktopPending(w.sidebar)))return
  threadEdits.add(w.id)
  try {
    render()
    const result=await api(op,{thread:w.id,revision:w.revision})
    if(pinning&&result?.ok!==true)throw new TypeError()
    if(op==='pin')folded.delete('pinned')
    if(op==='reopen-thread')folded.delete('idle')
    saveFolds()
    if(!pinning)notice(editNotice(w,op,result.sidebar))
    // A background snapshot may have caught up while the edit was in flight.
    const revision=w.revision+(op==='sidebar-retry'?0:1)
    const current=data?.workers.find(row=>row.id===w.id)
    if(!current||current.revision!==revision||current.sidebar!==result.sidebar||
        (pinning&&!!current.pinned!==(op==='pin'))||
        (op==='sidebar-retry'&&sidebarPending(current)))await refresh(false,true)
    if(pinning){
      const latest=data?.workers.find(row=>row.id===w.id)
      const confirmed=latest?.revision===revision&&!!latest.pinned===(op==='pin')
      const prefix=stack.at(-1)?.thread===w.id?'':w.id.slice(-6)+' · '
      notice(prefix+(confirmed?editNotice(w,op,result.sidebar):deskMessage('chat.action_unconfirmed_refresh_to_check')))
    }
    if(result.sidebar==='verified'&&op!=='pin'&&op!=='unpin')
      rememberSidebar({id:w.id,revision,resolved:op==='sidebar-retry'?w.resolved:op==='resolve-thread'})
  } catch(e) {
    notice(e.name==='TimeoutError'||e.name==='TypeError'?
      deskMessage('chat.action_unconfirmed_refresh_to_check'):e.message)
    await refresh(false,true)
  } finally {
    threadEdits.delete(w.id)
    if(connected)render()
  }
}
const readingPosition=new Map()
// Translate only known server labels. Prompts, replies, questions, paths,
// commands and decision details must stay byte-for-byte as received.
const chatLabels={
  [sourceText('chat.running_a_command')]:'chat.running_a_command',[sourceText('chat.editing_files')]:'chat.editing_files',[sourceText('chat.using_a_tool')]:'chat.using_a_tool',
  [sourceText('chat.searching')]:'chat.searching',[sourceText('chat.coordinating')]:'chat.coordinating',[sourceText('chat.generating_an_image')]:'chat.generating_an_image',
  [sourceText('chat.compacting_context_2')]:'chat.compacting_context_2',[sourceText('chat.updating_plan')]:'chat.updating_plan',[sourceText('chat.run_command')]:'chat.run_command',
  [sourceText('chat.file_changes')]:'chat.file_changes',[sourceText('chat.temporary_permissions')]:'chat.temporary_permissions',[sourceText('chat.your_input_is_needed')]:'chat.your_input_is_needed',
  [sourceText('chat.command')]:'chat.command',[sourceText('chat.working_directory')]:'chat.working_directory',[sourceText('collab.type')]:'collab.type',[sourceText('chat.additional_permissions')]:'chat.additional_permissions',
  [sourceText('chat.network_request')]:'chat.network_request',[sourceText('chat.access_path')]:'chat.access_path',[sourceText('chat.changes')]:'chat.changes',[sourceText('chat.permissions_for_this_turn')]:'chat.permissions_for_this_turn',
  [sourceText('settings.environment')]:'settings.environment',[sourceText('timetable.turn_stopped')]:'chat.turn_stopped',[sourceText('timetable.turn_failed')]:'chat.turn_failed',
  [sourceText('chat.read_only_turns_cannot_grant_extra_permissions')]:'chat.read_only_turns_cannot_grant_extra_permissions',
  [sourceText('chat.could_not_verify_this_request_no_permission')]:'chat.could_not_verify_this_request_no_permission',
  [sourceText('chat.too_many_events_arrived_before_confirmation_check')]:'chat.too_many_events_arrived_before_confirmation_check',
  [sourceText('chat.the_connection_timed_out_was_canceled_or')]:'chat.the_connection_timed_out_was_canceled_or',
  [sourceText('chat.reconnecting_2')]:'chat.reconnecting_2',[sourceText('chat.turn_failed_check_the_original_conversation')]:'chat.turn_failed_check_the_original_conversation',
  [sourceText('chat.response_sent_waiting_for_the_thread_to')]:'chat.response_sent_waiting_for_the_thread_to'
}
const chatLabel=s=>Object.hasOwn(chatLabels,s)?deskMessage(chatLabels[s]):s
const uncertainDelivery=new Set(['chat.turn_uncertain','chat.check_new_turn','chat.check_steer','chat.check_queue',
  'chat.the_connection_timed_out_was_canceled_or'].map(k=>{
    const text=sourceText(k)
    chatLabels[text]=k
    return text
  }))
// Fetch the goal only on demand. It has its own version and never enters the composer.
function threadGoalButton(w){
  const owner=data.coordinator,ref={thread:w.id,revision:w.revision}
  const caption=el('span','')
  const trigger=btn('link thread-goal',open,icon('flag'),caption)
  trigger.setAttribute('aria-haspopup','dialog')
  let loading=false
  const current=()=>data?.workers.find(t=>t.id===ref.thread&&t.revision===ref.revision&&!t.archived&&!t.unavailable)
  const valid=()=>connected&&trigger.isConnected&&owner===data?.coordinator&&!sidebarReadOnly()&&!!current()&&!projectLocked()
  let title,stale,locked,empty
  trigger.localize=()=>{
    title=deskMessage('chat.thread_goal')
    trigger.setAttribute('aria-label',title)
    caption.textContent=deskMessage('chat.goal')
    stale=deskMessage('chat.the_thread_or_its_goal_changed_reopen')
    locked=deskMessage('chat.editing_unavailable_check_dispatch_handoffs_and_thread')
    empty=deskMessage('chat.fill_in_at_least_one_field_use')
  }
  trigger.localize()
  const error=e=>{
    const labels=new Map([
      [sourceText('chat.the_thread_or_its_goal_changed_reopen'),stale],
      [sourceText('chat.editing_unavailable_check_dispatch_handoffs_and_thread'),locked],
      [sourceText('chat.fill_in_at_least_one_field_use'),empty],
      [sourceText('native.chat.threadGoalButton'),deskMessage('chat.goal_invalid')],
      [sourceText('native.chat.threadGoalButton_2'),deskMessage('chat.goal_unavailable')]
    ])
    return labels.get(e.original||e.message)||deskMessage('chat.result_unconfirmed_reopen_the_thread_goal_to')
  }
  trigger.sync=()=>{
    const set=!!current()?.hasGoal
    trigger.setAttribute('data-set',String(set))
    trigger.disabled=loading||projectLocked()||!current()||sidebarReadOnly()
    trigger.title=projectLocked()?deskMessage('chat.resume_the_project_to_view_its_thread'):
      set?deskMessage('chat.view_thread_goal_and_next_step'):deskMessage('chat.set_thread_goal')
  }
  async function open(){
    if(loading||!valid()||dialog.open)return
    loading=true;trigger.sync()
    try{
      const row=await api('thread-goal-read',ref)
      if(valid()&&!dialog.open&&row.thread===w.id)edit(row)
    }catch(e){if(valid())notice(error(e))}
    finally{loading=false;trigger.sync()}
  }
  function edit(row){
    const editable=row.editable&&!dispatchOff()&&!current().resolved&&!current().transferring
    const box=el('div','thread-goal-form',el('div','small',w.label+' · '+w.id.slice(-6)))
    const fields={}
    for(const [key,name,limit,lines] of [['role',deskMessage('chat.ongoing_role'),240,1],
      ['goal',deskMessage('chat.current_goal'),1200,3],['next',deskMessage('chat.next_step'),1200,2]]){
      const field=fields[key]=el('textarea','')
      Object.assign(field,{rows:lines,maxLength:limit,readOnly:!editable,value:row[key],placeholder:deskMessage('chat.not_set')})
      field.setAttribute('aria-label',name)
      box.append(el('label','',name,field))
    }
    const explanation=deskMessage('chat.side_questions_spot_checks_and_reviews_leave')
    const save=deskMessage('chat.save_goal'),clear=deskMessage('chat.clear_goal')
    let clearing=false,busy=false
    const remove=btn('link thread-goal-clear',()=>{
      if(busy||!editable)return
      clearing=!clearing
      remove.textContent=clearing?deskMessage('chat.keep_goal'):clear
      for(const field of Object.values(fields))field.readOnly=clearing
      $('hint').textContent=clearing?deskMessage('chat.clear_the_role_goal_and_next_step'):explanation
      $('submit').textContent=clearing?deskMessage('chat.confirm_clear'):save
    },clear)
    if(editable&&Object.keys(fields).some(k=>row[k]))box.append(remove)
    const here=()=>dialog.open&&box.isConnected&&valid()
    form(title,[box],editable?explanation:locked,editable?save:deskMessage('shell.close'),!editable?null:async()=>{
      if(busy||!here())throw Error(stale)
      if(dispatchOff()||current().resolved||current().transferring)throw Error(locked)
      const values=Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.value.trim()]))
      if(!clearing&&!Object.values(values).some(Boolean))throw Error(empty)
      const req={...ref,base:row.revision,...(clearing?{}:values)}
      busy=true;box.inert=true
      try{
        const result=await api(clearing?'thread-goal-clear':'thread-goal-save',req)
        if(!here())return
        if(result.thread!==w.id||!Number.isSafeInteger(result.revision))throw Error()
        dialog.close()
        await refresh(false,true)
        notice(clearing?deskMessage('chat.thread_goal_cleared'):deskMessage('chat.thread_goal_saved'))
      }catch(e){if(here())throw Error(error(e))}
      finally{busy=false;box.inert=false}
    })
  }
  return trigger
}
// Keep observations separate from replies, receipt matching and live controls.
// Position each span between the messages that surrounded it (including steers).
function withTurnProgress(messages,blocks){
  if(!blocks?.length)return messages
  const slots=new Map()
  for(const block of blocks){
    let span
    const single=block.items[0]?.after===block.items.at(-1)?.after
    for(const item of block.items){
      if(!span||span.after!==item.after){
        const pos=block.start+item.after
        span={type:'progress',turn:block.turn,after:item.after,items:[],
          ended:block.ended,partial:block.partial,files:single?block.files:0}
        if(!slots.has(pos))slots.set(pos,[])
        slots.get(pos).push(span)
      }
      span.items.push(item)
    }
  }
  const lines=[]
  for(let i=0;i<=messages.length;i++){
    if(slots.has(i))lines.push(...slots.get(i))
    if(i<messages.length)lines.push(messages[i])
  }
  return lines
}
function turnProgress(row,expanded){
  const key=row.turn+'/'+row.after
  const kinds=['commentary','command','edit','search','tool']
  const label=(kind,n)=>kinds.includes(kind)?deskPlural('chat.progress.'+kind,n):''
  const summary=[]
  for(const kind of kinds){
    const n=row.items.filter(item=>item.kind===kind).length
    if(n)summary.push(kind==='edit'&&row.files?deskPlural('chat.progress.file',row.files):label(kind,n))
  }
  if(row.partial)summary.unshift(deskMessage('chat.partial_progress'))
  const wrap=el('details','turn-progress',el('summary','',summary.join(' · ')))
  wrap.open=expanded.get(key)??!row.ended
  let previous=wrap.open
  wrap.ontoggle=()=>{
    if(!wrap.isConnected||previous===wrap.open)return
    previous=wrap.open
    expanded.set(key,wrap.open)
  }
  const groups=[]
  for(const item of row.items){
    const last=groups.at(-1)
    if(item.kind!=='commentary'&&last?.kind===item.kind&&last.state===item.state)last.count++
    else groups.push({...item,count:1})
  }
  for(const item of groups){
    if(item.kind==='commentary')wrap.append(messageText(item))
    else{
      const state=item.state==='failed'?deskMessage('chat.failed'):item.state==='declined'?deskMessage('chat.declined'):
        item.state==='inProgress'&&!row.ended?deskMessage('chat.in_progress'):''
      wrap.append(el('div','small turn-action',[label(item.kind,item.count),state].filter(Boolean).join(' · ')))
    }
  }
  return wrap
}

// One display preference per project, independent of drafts and thread permissions.
const headerKey=()=>'compact-header:'+location.pathname
let compactHeader=true
try{compactHeader=localStorage.getItem(headerKey())!=='0'}catch{}

function renderChat(w) {
  const id=w.id,ref={thread:id,revision:w.revision}
  const tasks=data.tasks.filter(t=>t.thread===id).sort(byTime)
  const taskIds=new Set(tasks.map(t=>t.id))
  const files=data.files.filter(f=>taskIds.has(f.task))
  const pinLabel=deskMessage(w.pinned?'actions.unpin':'actions.pin')
  const pin=btn('chat-pin',async()=>{
    const focused=document.activeElement===pin
    await editThread(w,w.pinned?'unpin':'pin')
    if(focused&&document.activeElement===document.body&&stack.at(-1)?.thread===id)
      detail.querySelector('.chat-pin')?.focus()
  },icon(w.pinned?'check':'pin'),el('span','',pinLabel))
  pin.title=pinLabel
  pin.setAttribute('aria-label',pinLabel)
  pin.setAttribute('aria-pressed',String(!!w.pinned))
  const brief=el('span','small chat-brief')
  const foldLabel=el('span','')
  const fold=btn('chat-fold',toggleHeader,icon('down'),foldLabel)
  const moreMenu=moreButton(w,()=>({
    busy:!!run?.active||isCompacting(),
    shortcuts:[
      [deskMessage('chat.open_in_main_window'),'out',()=>open.click()],
      [deskMessage('chat.sync_thread'),'refresh',()=>reload.click()],
      [deskMessage('chat.related'),'chain',showRelated],
      ...(data.settings.canEdit===true?[[deskMessage('conditions.title'),'idle',()=>deskEnvironment.conditions(ref)]]:[]),
      [deskMessage('chat.contact_thread'),'mail',()=>collaboration.click()],
      ...(!pendingChoices.hidden?[[pendingChoices.textContent,'plan',()=>pendingChoices.click()]]:[]),
      ...(!archive.hidden?[[deskMessage('timeline.all'),'chat',()=>archive.click()]]:[]),
      ...(goal&&!sidebarReadOnly()?[
        [deskMessage('chat.thread_goal'),'flag',()=>goal.click(),goal.disabled],
        [deskMessage('chat.working_branch_and_pr'),'prPull',()=>branch.click(),projectLocked()]
      ]:[])
    ]
  }))
  const context=deskContext.button(w)
  function showRelated(){
    if(compactHeader)toggleHeader()
    related.hidden=false;related.open=true
    chain.setAttribute('aria-expanded','true')
    relationTitle.focus()
  }
  const chain=compactIcon('chain',deskMessage('chat.related'),showRelated)
  chain.setAttribute('aria-controls','thread-relations')
  const collaboration=collaborationButton(w)
  const pendingChoices=btn('link co-thread-pending',()=>coordinationUI.open({thread:id,decisions:true}))
  pendingChoices.hidden=true
  const title=btn('thread-title',()=>window.deskKeep?.details(w,[
    [deskMessage('chat.thread_goal'),'plan',goal?()=>goal.click():null],
    [deskMessage('context-window.context_window'),'idle',!context.disabled?()=>context.click():null],
    [deskMessage('chat.related'),'chain',showRelated],
    [deskMessage('chat.sync_thread'),'refresh',()=>reload.click()],
    [deskMessage('chat.open_in_main_window'),'out',()=>open.click()]
  ]),el('strong','subject',w.label),icon('down'))
  title.title=w.label+' · '+id.slice(-6)+' · '+deskMessage('keep.details')
  title.setAttribute('aria-label',title.title)
  const returnLabel=typeof stack!=='undefined'&&stack.at(-1)?.returnView?deskMessage('work.back_results'):deskMessage('activity.back')
  const bar=el('div','chat-head line',compactIcon('back',returnLabel,back),title,
    brief,context,pin,moreMenu,fold)
  const checking=data.launchIssues?.some(i=>i.thread===id)
  const relationTitle=el('summary','',deskMessage('chat.related_counts',{tasks:tasks.length,files:files.length}))
  const addTask=btn('link link-task',e=>{e.preventDefault();linkTaskDialog(w)},icon('chain'),deskMessage('chat.link_task'))
  if(!sidebarReadOnly()&&!projectLocked()&&!w.resolved&&!w.transferring&&!checking)relationTitle.append(addTask)
  const related=el('details','relations')
  related.ontoggle=()=>{
    related.hidden=compactHeader||!related.open
    chain.setAttribute('aria-expanded',String(!related.hidden))
    if(!compactHeader&&!related.open&&document.activeElement===relationTitle)chain.focus()
  }
  function showRelations(){
    related.replaceChildren(relationTitle,...tasks.map(taskRow),...files.map(fileRow))
    if(!data.settings.version&&!data.settings.memoryRevision)return
    const current=w.rules?.version===data.settings.version&&w.rules?.memoryRevision===data.settings.memoryRevision
    related.append(btn('link',()=>deskSettings.open(),icon('book'),deskMessage('chat.project_instructions_v')+data.settings.version+
      (current?(w.rules.queued?deskMessage('chat.legacy_queue_unconfirmed'):deskMessage('chat.sent')):deskMessage('chat.syncs_in_live_chat'))))
  }
  showRelations()
  const body=el('div','messages')
  const anchors=new WeakMap()
  body.setAttribute('aria-label',deskMessage('chat.thread_messages'))
  body.setAttribute('role','log')
  const status=el('span','small',deskMessage('chat.loading_thread'))
  const reload=compactIcon('refresh',deskMessage('chat.sync_thread'),()=>{editor.invalidate();load(true)})
  const open=link(id,deskMessage('chat.open_in_main_window'))
  open.hidden=true
  const branch=compactIcon('prPull',deskMessage('chat.working_branch_and_pr'),()=>{
    const current=tasks.filter(t=>!t.archived&&t.state!=='done')
    const pick=current.find(t=>data.github?.items.some(i=>i.task===t.id&&!['closed','merged'].includes(i.state)))||current[0]
    deskPulls.open(pick?.id||0)
  })
  const jumpCount=el('span','')
  const jump=btn('link jump-exchange',()=>deskTimeline.jump(body),
    el('span','exchange-name',deskMessage('chat.coordination').trim()),icon('chat'),jumpCount)
  jump.hidden=true
  jump.title=deskMessage('chat.expand_latest_coordination_messages')
  const archive=btn('link all-exchanges',()=>{archive.check=deskTimeline.browse(ref,here)},deskMessage('timeline.all'))
  archive.hidden=true
  const goal=sidebarReadOnly()?null:threadGoalButton(w)
  const shortcuts=el('span','',goal,sidebarReadOnly()?null:branch,open)
  shortcuts.hidden=true
  const meta=el('div','chat-meta line',status,jump,archive,pendingChoices,chain,collaboration,reload,shortcuts)
  const inputBox=input('textarea',4000,deskMessage('chat.message_this_thread'))
  inputBox.rows=1
  inputBox.value=drafts.get(id)||''
  inputBox.setAttribute('aria-label',deskMessage('chat.message_thread'))
  const submit=compactIcon('send',deskMessage('chat.send_to_thread'),()=>act(run?.active?'steer':'send'))
  const stop=compactIcon('stop',deskMessage('chat.stop_turn'),()=>act('interrupt'))
  stop.classList.add('halt')
  const withdraw=btn('action withdraw',cancelPending,deskMessage('chat.withdraw'))
  withdraw.title=deskMessage('chat.withdraw_this_queued_message_only')
  const hint=el('div','small send-hint','')
  hint.setAttribute('role','status')
  const progress=el('div','chat-progress')
  const desktopProgress=link(id,deskMessage('chat.main_window_check_progress_or_approvals'),'link chat-progress-link')
  const desktopRunning=link(id,deskMessage('chat.running_in_main_window_check_progress_or'),'link chat-progress-link')
  const requests=el('section','requests')
  const requestTitle=el('summary','')
  const requestGroup=el('details','chat-requests',requestTitle,requests)
  const activity=el('div','activity')
  const externalNote=el('span','')
  const external=el('div','chat-external line',icon('shield'),externalNote,
    link(id,deskMessage('chat.open_in_main_window_2'),'link chat-external-link'))
  external.setAttribute('role','status')
  const draft=drafts.record(id)
  const checked=btn('action checked-delivery',()=>{
    if(!here()||!drafts.owns(id,draft))return
    draft.unconfirmed=false;controls();inputBox.focus()
  },deskMessage('chat.checked'))
  const receipt=el('div','chat-receipt',el('span','',deskMessage('chat.check_delivery')),
    link(id,deskMessage('chat.open_in_main_window')),checked)
  receipt.setAttribute('role','status')
  const editor=deskComposer.create(w,draft,inputBox,withdraw,stop,submit,controls,canReview)
  const composer=el('div','composer',activity,external,progress,receipt,editor.row,hint)
  const sidebar=el('div','sidebar-sync small line')
  sidebar.setAttribute('role','status')
  const retry=btn('link',()=>sidebarNext(w),icon(desktopPending(w.sidebar)?'copy':'refresh'),sidebarRetryLabel(w))
  const sidebarText=el('span','')
  sidebar.append(sidebarText)
  if(data.settings.canEdit===true)sidebar.append(retry)
  let handoffs=deskContext.transfers(w)
  meta.id='thread-meta'
  related.id='thread-relations'
  fold.setAttribute('aria-controls','desk-header thread-meta thread-relations')
  function showHeader(){
    bar.setAttribute('data-compact',String(compactHeader))
    meta.hidden=compactHeader
    related.hidden=compactHeader||!related.open
    chain.setAttribute('aria-expanded',String(!related.hidden))
    brief.hidden=!compactHeader
    fold.setAttribute('aria-expanded',String(!compactHeader))
    fold.title=compactHeader?deskMessage('chat.expand_header'):deskMessage('chat.collapse_header')
    fold.setAttribute('aria-label',fold.title)
    foldLabel.textContent=compactHeader?deskMessage('chat.expand'):deskMessage('chat.collapse')
  }
  function toggleHeader(){
    const top=body.scrollTop
    const atEnd=body.scrollHeight-body.clientHeight-top<3
    compactHeader=!compactHeader
    try{localStorage.setItem(headerKey(),compactHeader?'1':'0')}catch{}
    showHeader()
    // Keep the log, selection and composer mounted. Preserve the reading position.
    body.scrollTop=atEnd?body.scrollHeight:top
  }
  showHeader()
  detail.replaceChildren(bar,meta,sidebar,handoffs,related,body,requestGroup,composer)
  let loading=null,watching=null,offline=false,limit=draft.historyLimit||8,history=[],more=false,run=null,mode='loading'
  let historyKey=null,fullRefreshAt=0,historyVersion=0,latestContent='',lastWindow=''
  let finishing=draft.finishing?.revision===ref.revision?draft.finishing:null
  const rendered=new WeakMap()
  let labelRevision=0
  let ticket=null,baseline='',lastCards='',lastLog='',lastActivity='',nextRefresh=0,shownLimit=0
  let pending=null,canceling=false,paginated=null,desktopApproval=false,desktopApprovalSignal=false,runningElsewhere=false
  let contextPending=false
  const queuedNote=()=>deskMessage('chat.only_your_message_was_queued_project_context')
  let modelSettings='',following=false,recordedAccess=null
  const expandedProgress=new Map()
  const here=()=>body.isConnected&&connected
  const selection=deskComposer.selection(w,body,inputBox,here,paint)
  const workerLive=()=>data.workers.find(x=>x.id===id)?.live
  const isCompacting=()=>run?.status==='compacting'||workerLive()?.status==='compacting'
  const changedTurn=()=>{
    const observed=workerLive()
    return !!observed?.active&&(!run?.active||observed.turn!==run.turn)
  }
  const liveIdle=()=>here()&&!offline&&!pending&&!canceling&&!submissions.has(id)&&!threadEdits.has(id)&&
    !inputBox.disabled&&!!ticket&&paginated===true&&['ready','failed','interrupted'].includes(mode)&&
    !run?.active&&!workerLive()?.active
  function canReview(){
    const current=data?.workers.find(x=>x.id===id)
    return data?.settings?.canEdit===true&&!!current&&current.revision===ref.revision&&
      !current.archived&&!current.unavailable&&!current.resolved&&!current.transferring&&
      !dispatchOff()&&!projectLocked()&&!isCompacting()&&liveIdle()
  }
  function controls(){
    goal?.sync()
    const busy=submissions.get(id),active=!!run?.active,waiting=active&&!!(run.pending||run.cards?.length)
    const delivery=busy?.label?deskMessage(busy.label)+(busy.contextPending?' '+queuedNote():''):''
    const basic=data?.settings?.canEdit!==true
    const managed=active&&run.canSteer===false
    const compacting=isCompacting(),locked=compacting||!!w.transferring||!!checking
    const stopping=run?.status==='stopping',canAct=active&&!compacting&&run.status==='running'&&!!run.controls
    const label=active?deskMessage('chat.steer_turn'):deskMessage('chat.send_to_thread')
    inputBox.disabled=locked||managed||dispatchOff()||projectLocked()||!!w.resolved||!!busy?.sending
    inputBox.placeholder=checking?deskMessage('chat.verify_the_first_message'):
      compacting?deskMessage('chat.compacting_context'):
      w.transferring?deskMessage('chat.reviewing_handoff'):
      dispatchOff()?deskMessage('chat.enable_dispatch_to_continue_chatting'):
      projectLocked()?deskMessage('chat.resume_project_to_continue_chatting'):
      w.resolved?deskMessage('chat.reopen_thread_to_continue_chatting'):
      waiting&&basic?deskMessage('chat.waiting_for_the_coordinator'):
      managed?deskMessage('chat.coordinator_managed_turn'):
      waiting?deskMessage('chat.respond_to_the_request_above_first'):
      active?deskMessage('chat.steer_this_turn'):deskMessage('chat.message_this_thread')
    inputBox.rows=Math.min(5,Math.max(1,inputBox.value.split('\n').reduce((n,x)=>n+Math.max(1,Math.ceil(x.length/36)),0)))
    if(submit.title!==label){
      submit.title=label;submit.setAttribute('aria-label',label)
      submit.replaceChildren(icon(active?'steer':'send'))
    }
    const lastAccess=offline||(run?.turn&&run.turn!==baseline)?null:recordedAccess
    const options=editor.sync(liveIdle(),!!busy?.sending,paginated===false,paginated!==null&&!offline&&here(),run,lastAccess)
    receipt.hidden=!draft.unconfirmed
    submit.disabled=inputBox.disabled||offline||!!busy||!!draft.unconfirmed||changedTurn()||!inputBox.value.trim()||options.blocked||(active?!canAct||waiting:!ticket)
    stop.hidden=!active||compacting
    stop.disabled=!canAct||offline||!!busy?.sending
    withdraw.hidden=!pending||active||locked
    withdraw.disabled=canceling||offline||!!busy?.sending
    const editing=threadEdits.has(id)
    addTask.disabled=basic||editing||active||!!busy||locked||projectLocked()
    const cannotResolve=editing||sidebarReadOnly()||locked||projectLocked()||active||!!busy
    pin.disabled=basic||editing||locked||projectLocked()||!!busy?.sending
    const note=sidebarNote(w)
    sidebar.hidden=!note
    retry.hidden=editing||!sidebarPending(w)
    retry.disabled=cannotResolve
    if(sidebarText.textContent!==note)sidebarText.textContent=note
    const flags={loading:deskMessage('chat.loading_thread'),ready:deskMessage('chat.last_turn_complete'),interrupted:deskMessage('chat.last_turn_stopped'),failed:deskMessage('chat.last_turn_failed'),
      desktop:deskMessage('chat.queued_on_desktop'),locked:deskMessage('chat.check_turn'),unavailable:deskMessage('chat.sending_unavailable'),lost:deskMessage('chat.check_connection')}
    status.className='small '+(waiting?'waiting':active&&!offline?'active':'')
    const stage=offline?deskMessage('chat.reconnecting'):compacting?deskMessage('chat.compacting'):
      w.transferring&&!active?deskMessage('chat.handoff_pending'):
      w.resolved?deskMessage('shell.resolved'):stopping?deskMessage('chat.stopping'):waiting&&basic?deskMessage('chat.waiting_for_coordinator'):waiting?deskMessage('chat.needs_you'):
      active?deskMessage('chat.live'):busy?.queued?deskMessage('chat.queued_on_desktop'):flags[mode]||deskMessage('chat.syncing')
    const externalTurn=!active&&!offline&&!w.resolved&&!locked&&!stopping&&!busy?.sending&&mode!=='lost'
    const needsDesktop=externalTurn&&(desktopApproval||desktopApprovalSignal)
    const verifiedRun=offline||run?.status==='lost'?null:run
    handoffs.syncAccess?.(verifiedRun)
    const access=!verifiedRun?.active?'':verifiedRun.reviewOnly?deskMessage('chat.read_only_review'):
      verifiedRun.sandboxType==='readOnly'?deskMessage('chat.read_only_turn'):
      verifiedRun.sandboxType==='workspaceWrite'?deskMessage('chat.workspace_write_mode'):
      deskMessage('chat.write_access_unverified')
    const observed=externalTurn&&following&&mode==='locked'
    const observedStage=observed?(runningElsewhere?deskMessage('chat.running_in_main_window'):
      deskMessage('chat.following_main_window')):stage
    const currentStage=needsDesktop&&desktopApproval?deskMessage('chat.approval_pending_in_main_window'):observedStage
    status.textContent=[currentStage,access,id.slice(-6)].filter(Boolean).join(' · ')
    brief.textContent=currentStage===flags.ready?deskMessage('chat.complete_short'):
      currentStage===flags.desktop?deskMessage('chat.queued_short'):[currentStage,access].filter(Boolean).join(' · ')
    brief.title=status.textContent
    brief.className='small chat-brief '+(waiting||needsDesktop?'waiting':(active||observed)&&!offline?'active':'')
    // A PermissionRequest signal reports arrival, never whether the request is still pending.
    const message=!needsDesktop?'':desktopApproval?deskMessage('chat.an_approval_is_waiting_in_the_main'):
      deskMessage('chat.the_main_window_received_an_approval_request')
    if(externalNote.textContent!==message)externalNote.textContent=message
    external.hidden=!needsDesktop
    const reasons={loading:deskMessage('chat.checking_the_original_conversation'),desktop:deskMessage('chat.queued_on_desktop_2'),
      locked:deskMessage('chat.this_panel_cannot_control_the_current_turn'),lost:deskMessage('chat.live_connection_lost_check_the_original_conversation'),
      unavailable:deskMessage('chat.cannot_verify_the_queue_check_the_original')}
    const showProgress=externalTurn&&mode==='locked'&&!needsDesktop
    const target=showProgress&&!observed?(runningElsewhere?desktopRunning:desktopProgress):null
    if((progress.querySelector('a')||null)!==target)progress.replaceChildren(...(target?[target]:[]))
    hint.hidden=(showProgress||draft.unconfirmed&&!offline&&!active&&!options.blocked)&&
      !dispatchOff()&&!projectLocked()&&!delivery&&!locked&&!w.resolved
    hint.textContent=checking?deskMessage('chat.go_to_threads_to_verify_the_first'):
      offline?deskMessage('chat.connection_lost_draft_saved_nothing_was_resent'):
      compacting?deskMessage('chat.draft_saved_wait_for_compaction_to_finish'):
      w.transferring?deskMessage('chat.dispatch_paused_during_handoff_accepting_or_canceling'):
      dispatchOff()?deskMessage('chat.dispatch_is_off_you_can_still_stop'):
      projectLocked()?deskMessage('chat.project_paused_or_archived_drafts_are_saved'):delivery||(
      w.resolved?deskMessage('chat.resolved_reopen_to_continue'):stopping?deskMessage('chat.waiting_for_codex_to_confirm_the_stop'):
      waiting&&basic?deskMessage('chat.only_the_current_coordinator_can_respond_to'):
      managed?deskMessage('chat.the_coordinator_manages_this_turn_you_can'):
      waiting?deskMessage('chat.respond_to_this_request_only_typing_does'):
      options.hint?options.hint:
      active?deskMessage('chat.enter_to_steer_shift_enter_for_a'):
      mode==='desktop'?deskMessage('chat.desktop_approval_route')+(contextPending?' '+queuedNote():''):
      mode==='ready'&&lastAccess?.reviewer==='user'?chatSendHint+deskMessage('chat.preserve_manual'):
      contextPending&&mode==='ready'?deskMessage('chat.project_context_will_sync_on_the_next'):
      reasons[mode]||chatSendHint+deskMessage('chat.queued_if_the_desktop_is_busy'))
    const key=JSON.stringify([run?.step,run?.plan,run?.note,waiting,stopping,active])
    if(key!==lastActivity){
      lastActivity=key;activity.replaceChildren()
      if(active){
        const text=stopping?deskMessage('chat.stopping_2'):waiting?deskMessage('chat.awaiting_confirmation'):chatLabel(run.step)||deskMessage('chat.codex_is_responding')
        const row=el('div','progress-row line',el('span','pulse'),text)
        activity.append(row)
        for(const s of run.plan||[])activity.append(el('div','plan-step '+s.status,
          icon(s.status==='completed'?'check':s.status==='inProgress'?'working':'idle'),s.step))
      }
      if(run?.note&&(run.earlyOverflow||active&&!waiting))activity.append(el('div','small',chatLabel(run.note)))
    }
    const cardKey=JSON.stringify([basic,run?.turn,run?.cards?.map(c=>c.key)])
    if(lastCards!==cardKey){
      lastCards=cardKey
      const cards=basic?[]:run?.cards||[]
      requestGroup.hidden=!cards.length
      requestGroup.open=false
      requestTitle.textContent=deskMessage('chat.show_requests',{n:cards.length})
      requests.replaceChildren(...cards.map(card))
    }
    for(const b of requests.querySelectorAll('button')){
      if(!b.dataset.expand)b.disabled=offline||!canAct||!!busy||((locked||dispatchOff()||projectLocked())&&!b.dataset.decline)
    }
  }
  function card(c){
    const out=el('div','approval')
    // Keep the same approval controls and any typed answers across switches.
    const labels=[]
    const bind=(node,text,field='textContent')=>{
      const apply=()=>{node[field]=text()}
      labels.push(apply);apply()
      return node
    }
    out.localize=()=>labels.forEach(apply=>apply())
    const turn=run.turn.slice(-6)
    const heading=el('strong','line',icon('shield'),bind(el('span',''),()=>chatLabel(c.title)),grow(),
      bind(el('small',''),()=>id.slice(-6)+deskMessage('chat.turn')+turn))
    out.append(heading)
    const content=el('div','decision-content')
    if(c.reason)content.append(el('p','',c.reason))
    for(const [k,v] of Object.entries(c.details)){
      if((k===sourceText('collab.type')&&v==='command')||(k===sourceText('settings.environment')&&v==='local'))continue
      const text=typeof v==='string'?v:JSON.stringify(v,null,2)
      content.append(bind(el('div','small'),()=>chatLabel(k)),el('pre','',text))
      if((k===sourceText('chat.command')||k==='command')&&(text.length>160||text.split('\n').length>4)){
        let expanded=false
        const toggle=btn('link decision-expand',()=>{
          expanded=!expanded
          content.classList.toggle('decision-expanded',expanded)
          toggle.setAttribute('aria-expanded',String(expanded))
          toggle.textContent=caption()
        })
        const caption=()=>expanded?deskMessage('chat.collapse_command'):deskMessage('chat.expand_command')
        bind(toggle,caption)
        toggle.dataset.expand='1'
        toggle.setAttribute('aria-expanded','false')
        heading.append(toggle)
      }
    }
    const actions=el('div','line decision-actions')
    const invoke=(action,answers)=>act('decide-request',{request:c.key,action,answers})
    if(c.questions.length){
      content.classList.add('decision-questions')
      const fields=new Map()
      for(const q of c.questions){
        const field=bind(input('textarea',2000,''),()=>deskMessage('chat.enter_your_answer'),'placeholder')
        field.rows=2
        const label=el('label','',q.question,field)
        const options=el('div','actions')
        for(const opt of q.options||[]){
          const detail=opt.description?.trim()
          const pick=btn('action decision-option',()=>{field.value=opt.label;field.focus()},el('bdi','',opt.label))
          if(detail&&detail!==opt.label.trim())pick.append(el('small','',detail))
          options.append(pick)
        }
        content.append(label,options); fields.set(q.id,field)
      }
      actions.append(bind(btn('primary',()=>{
        const answers=Object.fromEntries([...fields].map(([id,f])=>[id,f.value]))
        if(Object.values(answers).every(x=>x.trim()))invoke('answer',answers)
        else notice(deskMessage('chat.answer_each_question'))
      }),()=>deskMessage('chat.submit_answers')))
    }else{
      const decline=bind(btn('action',()=>invoke('deny')),()=>c.cancel?deskMessage('chat.deny_and_stop'):deskMessage('chat.deny'))
      decline.dataset.decline='1'
      actions.append(decline,grow())
      if(c.allow)actions.append(bind(btn('primary',()=>invoke('allow')),()=>c.scope==='turn'?deskMessage('chat.allow_for_this_turn'):deskMessage('chat.allow_once')))
      else actions.append(bind(el('span','small'),()=>deskMessage('chat.details_incomplete_approval_is_unavailable')))
    }
    out.append(content,actions)
    return out
  }
  function paint(){
    const busy=submissions.get(id)
    const mail=(data.messages||[]).filter(m=>m.sender===id||m.recipient===id)
    const questions=data.settings?.canEdit===true?[...(data.threadQuestions||[]),...(data.decisionRequests||[])]
      .filter(m=>m.sender===id||m.recipient===id):[]
    const peers=new Set([...mail,...questions].map(m=>m.sender===id?m.recipient:m.sender))
    const pendingCount=data.settings?.canEdit===true?(data.decisionWindow?.byThread?.[id]||0):0
    pendingChoices.hidden=!pendingCount
    if(pendingCount)pendingChoices.textContent=deskPlural('count.decisions',pendingCount)+(data.unverified?'+':'')
    archive.check?.()
    archive.hidden=!(data.settings?.canEdit===true&&data.threadQuestionsMore&&!w.resolved&&!w.unavailable&&!w.archived&&!w.nativeArchived)
    const wakes=questions.length?[data.pairWake,data.wake?.active,data.wake?.threads,data.wake?.directAfter,
      data.backgroundError,data.unverified,data.environment?.enabled,data.lifecycle?.state]:null
    const repos=data.github?.repos?.filter(r=>taskIds.has(r.task))
    const displayed=run?.active?run:finishing
    const signature=JSON.stringify([historyVersion,labelRevision,limit,more,displayed?[displayed.turn,displayed.seq]:null,
      pending?.key,pending?.text,busy?.queued&&busy.text,mail,questions,repos,wakes,
      peers.size?data.workers.filter(w=>peers.has(w.id)||w.id===id).map(w=>
        [w.id,w.unavailable,w.archived,w.resolved,w.transferring]):null])
    if(lastLog===signature||selection.deferPaint())return
    const lines=displayed?history.filter(m=>m.turn!==displayed.turn).concat(displayed.messages):[...history]
    if(pending||busy?.queued)lines.push({role:'user',text:pending?.text||busy.text,pending:true})
    const rows=deskTimeline.merge(lines,id,data)
    const distance=lastLog?body.scrollHeight-body.scrollTop-body.clientHeight:readingPosition.get(id)||0
    const saved=!lastLog&&distance>=70?draft.anchor:null
    const keepTop=lastLog&&shownLimit===limit&&distance>=70
    const previousTop=body.scrollTop
    shownLimit=limit
    lastLog=signature
    const nodes=[],occurrences=new Map()
    let restored=null
    if(more&&limit<40)nodes.push(btn('link older',e=>{
      if(!here()||limit>=40||e?.currentTarget?.disabled)return
      if(e?.currentTarget)e.currentTarget.disabled=true
      draft.historyLimit=limit=Math.min(40,limit+8);load(true)
    },deskMessage('chat.show_earlier_messages')))
    const count=rows.reduce((n,m)=>n+(m.entries?.length||0),0)
    jump.hidden=!count
    jumpCount.textContent=String(count)
    jump.setAttribute('aria-label',deskMessage('chat.coordination')+count)
    if(!rows.length)nodes.push(el('div','empty',deskMessage('chat.no_text_messages_on_this_page')))
    for(const m of rows){
      if(m.type==='exchange'||m.type==='repository'){nodes.push(deskTimeline.render(m));continue}
      if(m.type==='progress'){nodes.push(turnProgress(m,expandedProgress));continue}
      if(!m.text)continue
      if(m.role==='notice'){nodes.push(el('div','small turn-end',chatLabel(m.text)));continue}
      const prior=rendered.get(m)
      const reuse=prior?.revision===labelRevision
      const node=reuse?prior.node:el('article','bubble '+m.role+(m.pending?' pending':'')+(m.phase==='commentary'?' commentary':''))
      if(m.turn&&!m.pending){
        const group=JSON.stringify([m.turn,m.role,m.phase])
        const index=occurrences.get(group)||0
        occurrences.set(group,index+1)
        const key=group+index
        anchors.set(node,key)
        if(saved?.key===key)restored=node
      }
      if(reuse){nodes.push(node);continue}
      if(m.role!=='user'){
        const copy=compactIcon('copy',deskMessage('chat.copy_reply'),async()=>{
          try{await navigator.clipboard.writeText(m.text);notice(deskMessage('chat.copied'))}
          catch{notice(deskMessage('chat.copy_failed'))}
        })
        node.append(el('div','byline',m.phase==='commentary'?deskMessage('chat.codex_progress'):'Codex',copy))
      }
      if(m.phase==='steer')node.append(el('div','small',deskMessage('chat.steering_message')))
      node.append(messageText(m,!!displayed&&m.turn===displayed.turn))
      if(m.role==='user'&&m.phase!=='steer'&&!m.pending){
        const files=draft.sentFiles?.get(m.turn)
        if(files?.length)node.append(el('details','small',el('summary','',deskMessage('chat.attachments')+files.length),
          ...files.map(name=>el('div','',name))))
        else if(m.imageCount)node.append(el('div','small',deskMessage('chat.images')+m.imageCount))
      }
      if(m.truncated)node.append(el('div','small',deskMessage('chat.message_truncated_open_the_main_window_to')))
      if(m.pending)node.append(el('div','small',deskMessage('chat.waiting_for_the_thread_to_confirm')))
      // Only an explicit language switch invalidates cached captions. Keep
      // disclosures open without changing the message or the history cursor.
      if(prior){
        const folds=prior.node.querySelectorAll('details')
        node.querySelectorAll('details').forEach((fold,i)=>{if(folds[i]?.open)fold.open=true})
      }
      if(!m.pending)rendered.set(m,{node,revision:labelRevision})
      nodes.push(node)
    }
    body.replaceChildren(...nodes)
    if(restored){
      body.scrollTop+=restored.getBoundingClientRect().top-body.getBoundingClientRect().top-saved.offset
    }else body.scrollTop=keepTop?previousTop:distance<70?body.scrollHeight:body.scrollHeight-body.clientHeight-distance
    const target=typeof stack!=='undefined'&&stack.at(-1)
    if(target?.thread===id&&target.exchange&&here()){
      const ref=target.exchange
      delete target.exchange
      deskTimeline.jump(body,ref)
    }
  }
  // New turns may arrive while another worker is open. Store the visible
  // turn and offset, with a distance fallback for legacy or missing turns.
  body.onscroll=()=>{
    if(!here()||!lastLog||!body.clientHeight)return
    const distance=Math.max(0,body.scrollHeight-body.scrollTop-body.clientHeight)
    readingPosition.set(id,distance)
    delete draft.anchor
    if(distance<70||!document.elementFromPoint)return
    const rect=body.getBoundingClientRect()
    const row=document.elementFromPoint(rect.left+rect.width/2,rect.top+12)?.closest('article.bubble')
    const key=anchors.get(row)
    if(key)draft.anchor={key,offset:row.getBoundingClientRect().top-rect.top}
  }
  // A receipt or terminal watch supersedes any history read it overtook.
  // The late read must not restore a pre-send ticket, model or access label.
  function retireRead(){
    loading=null
    reload.classList.remove('busy')
  }
  function holdFinal(previous,final){
    if(final.active||final.status!=='completed'||!final.turn)return
    // A compact slot has no user message or transcript to await. Its local
    // watch ID will never appear in history. Only a fresh native read may
    // restore sending, even when the compact turn was already the head.
    if(final.compaction||previous?.status==='compacting'){
      ticket=historyKey=recordedAccess=null
      nextRefresh=0;mode='loading'
      return
    }
    const lines=previous?.turn===final.turn?[...(previous.messages||[])]:[]
    const last=(final.messages||[]).filter(m=>(!m.turn||m.turn===final.turn)&&(!m.threadId||m.threadId===id))
    if(last.some(m=>m.role==='user'))lines.length=0
    else if(last.some(m=>m.role==='assistant')&&lines.at(-1)?.role==='assistant'&&lines.at(-1).phase!=='commentary')lines.pop()
    const entry=finishing=draft.finishing={turn:final.turn,seq:final.seq,messages:lines.concat(last),
      previous:baseline,revision:ref.revision,until:Date.now()+15000}
    // Tab-local only. Switching away cannot pin a completed transcript.
    window.setTimeout?.(()=>{if(draft.finishing===entry)delete draft.finishing},15000)
    ticket=historyKey=recordedAccess=null
    nextRefresh=0;mode='loading'
    historyVersion++
    paint()
  }
  function awaitingHistory(r){
    if(!finishing)return false
    const same=r.turn===finishing.turn
    const oldHead=!r.turn||!same&&r.turn===finishing.previous
    const staleLive=r.live?.active&&r.live.turn===finishing.turn&&r.live.seq<=finishing.seq
    const missing=same&&finishing.messages.some(m=>m.role==='assistant'&&m.phase!=='commentary')&&
      !r.messages.some(m=>m.turn===r.turn&&m.role==='assistant'&&m.phase!=='commentary')
    if(r.live?.active&&!staleLive)return false
    const expired=Date.now()>=finishing.until
    if(!oldHead&&!staleLive&&(!missing||r.live?.status==='lost'||r.status==='failed'||
          r.complete&&r.status==='interrupted'||expired))return false
    // A previous head cannot authorize a new send, even if indexing is slow.
    ticket=null
    mode=expired?'lost':'loading'
    nextRefresh=Date.now()+(expired?4000:1500)
    return true
  }
  async function cancelPending(){
    if(!here()||!pending||canceling||offline||run?.active)return
    const old=pending
    retireRead()
    canceling=true;controls()
    try{
      await api('withdraw',{...ref,key:old.key})
      pending=null
      submissions.delete(id)
      if(drafts.owns(id,draft)&&!drafts.get(id)){
        drafts.set(id,old.text)
        inputBox.value=old.text
        if(!here())checkChat?.restoreDraft?.(id,draft)
      }
      notice(deskMessage('chat.queued_message_withdrawn'))
    }catch(e){notice(e.message)}
    finally{
      canceling=false;nextRefresh=0
      if(here()){controls();paint();load(true)}
      else checkChat?.refreshThread?.(id)
    }
  }
  async function load(force=false){
    if(!here()||canceling||submissions.get(id)?.sending)return
    if(loading){
      if(force)loading.again=true
      return
    }
    if(!force&&(Date.now()<nextRefresh||run?.active&&!offline)){watch();return}
    const read=loading={run,again:false}
    const known=!force&&!offline&&Date.now()<fullRefreshAt?historyKey:null
    if(force)reload.classList.add('busy')
    try{
      const r=await api('conversation',{...ref,limit,...(known?{historyKey:known}:{})})
      if(!here()||loading!==read||read.again||canceling||submissions.get(id)?.sending)return
      if((r.thread!==undefined&&r.thread!==id)||(r.revision!==undefined&&r.revision!==ref.revision)||
          !Array.isArray(r.messages)||r.messages.some(m=>m.threadId!==undefined&&m.threadId!==id)||
          r.progress?.some(p=>p.threadId!==undefined&&p.threadId!==id)||
          (r.live?.threadId!==undefined&&r.live.threadId!==id))throw Error()
      if(run?.active&&(r.live?.turn===run.turn?r.live.seq<run.seq:read.run!==run))return
      // A manual refresh may see the same terminal event before watch does.
      // Keep watching if the index only has the previous, now unsendable head.
      if(run?.active&&!r.live&&!offline&&!r.complete&&r.turn===baseline&&r.turn!==run.turn)return
      if(run?.active&&r.live?.turn===run.turn&&!r.live.active&&r.live.status==='completed'){
        const previous=run
        run=r.live
        holdFinal(previous,run)
      }
      // A terminal notification can beat the native transcript to disk.
      // Retain the last displayed live messages and never re-arm its old ticket.
      if(awaitingHistory(r))return
      if(r.headOnly&&(!known||known!==r.historyKey||r.turn!==baseline||
         r.messages.some(m=>m.turn!==r.turn)||r.progress?.some(p=>p.turn!==r.turn))){
        historyKey=null;read.again=!!known
        throw Error()
      }
      const sent=submissions.get(id)
      if(finishing===draft.finishing)delete draft.finishing
      finishing=null
      pending=r.withdrawal
      contextPending=r.contextPending===true
      if(sent?.queued&&r.queued===false&&!pending&&!sent.sending){
        submissions.delete(id)
        if(r.turn===sent.turn){
          draft.unconfirmed=true
          notice(deskMessage('chat.message_left_the_queue_check_the_original'))
        }
      }
      // A freshly typed draft may be identical to an earlier queued prompt.
      // Only the send receipt itself may clear that draft.
      const evidence=r.reviewEvidence
      const trusted=!evidence||evidence.turn===r.turn&&evidence.source==='turn_context'
      recordedAccess={reviewer:trusted?r.recordedReviewer:null,readOnly:trusted&&r.recordedReadOnly===true,
        evidence:trusted?evidence:null,queued:!!(r.queued||pending),incomplete:!r.complete}
      if(draft.requestedMode?.turn===r.turn&&r.complete&&draft.requestedMode.requested!==recordedAccess.reviewer){
        notice(deskMessage('chat.approval_unconfirmed'))
        delete draft.requestedMode
      }
      const settingsKey=JSON.stringify(r.modelSettings)
      if(baseline!==r.turn||modelSettings!==settingsKey)editor.invalidate(r.modelSettings)
      modelSettings=settingsKey
      const lines=withTurnProgress(r.messages,r.progress)
      if(r.headOnly){
        const content=JSON.stringify(lines)
        if(content!==latestContent){
          history=history.filter(m=>m.turn!==r.turn).concat(lines)
          latestContent=content;lastWindow='';historyVersion++
        }
      }else{
        historyKey=r.historyKey||null
        fullRefreshAt=Date.now()+60000
        const content=JSON.stringify(lines)
        if(content!==lastWindow){
          history=lines;lastWindow=content;historyVersion++
          latestContent=historyKey?JSON.stringify(lines.filter(m=>m.turn===r.turn)):''
        }
        more=r.more
      }
      baseline=r.turn
      if(!run||!r.live||run.turn!==r.live.turn||r.live.seq>=run.seq)run=r.live
      const externalTurn=r.complete===false&&!run?.active
      following=externalTurn&&r.progress?.some(p=>p.turn===r.turn&&!p.ended&&p.items.length)
      runningElsewhere=externalTurn&&r.runtime==='active'&&r.status==='inProgress'
      desktopApproval=externalTurn&&r.desktopApproval===true
      desktopApprovalSignal=externalTurn&&r.desktopApprovalSignal===true
      ticket=!r.complete||r.queued||pending||run?.active?null:r.ticket
      paginated=r.paginated===true;open.hidden=false;offline=false
      mode=r.queued?'desktop':!r.complete?'locked':!ticket?'unavailable':
        r.status==='interrupted'?'interrupted':r.status==='failed'?'failed':'ready'
      if(!run?.active)markSeen(id,r.turn)
      if(r.live?.status==='lost'&&!ticket)mode='lost'
      nextRefresh=Date.now()+(r.queued||sent||!r.complete?2100:13000)
      paint()
    }catch(e){
      if(!here()||loading!==read||read.again||read.run!==run&&run?.active)return
      desktopApproval=desktopApprovalSignal=runningElsewhere=false
      offline=true;ticket=null;open.hidden=true
      nextRefresh=Date.now()+4000
      if(!lastLog)body.replaceChildren(el('div','empty',deskMessage('chat.cannot_load_the_conversation_refresh_and_check')))
    }finally{
      if(loading===read){
        retireRead()
        if(here()){
          if(read.again)load(true)
          else{controls();if(!offline)watch()}
        }
      }
    }
  }
  async function watch(){
    if(!here()||!run?.active||watching?.turn===run.turn||offline||document.hidden)return
    const observer=watching={turn:run.turn}
    try{
      while(here()&&run?.active&&watching===observer&&observer.turn===run.turn&&!document.hidden){
        const r=await api('watch',{...ref,turn:run.turn,after:run.seq})
        if(!here()||watching!==observer||!run?.active||r.turn!==observer.turn||r.turn!==run.turn)return
        if(r.threadId!==undefined&&r.threadId!==id)throw Error()
        if(r.seq<run.seq||r.seq===run.seq&&r.active&&r.canSteer===run.canSteer&&r.controls===run.controls){
          await new Promise(done=>setTimeout(done,80))
          continue
        }
        const previous=run
        run=r
        if(!r.active){
          retireRead()
          historyKey=null;recordedAccess=null
          ticket=null;nextRefresh=0;mode=r.status==='lost'?'lost':'loading'
          holdFinal(previous,r)
          controls()
          await load(true)
          refresh()
          return
        }
        paint();controls()
        await new Promise(done=>setTimeout(done,80))
      }
    }catch(e){
      if(here()&&watching===observer&&observer.turn===run?.turn&&run.active){
        offline=true;ticket=null;nextRefresh=Date.now()+1800;controls()
      }
    }finally{if(watching===observer)watching=null}
  }
  let editSerial=0
  async function act(op,extra={}){
    if(op==='decide-request'&&data?.settings?.canEdit!==true)return
    if(op==='steer'&&run?.canSteer===false)return
    const isText=op==='send'||op==='steer'
    const text=isText?inputBox.value:''
    if(!here()||offline||submissions.has(id)||w.resolved||isText&&(!text.trim()||submit.disabled))return
    if(isText&&changedTurn()){controls();return}
    if(op==='send'&&(!ticket||run?.active))return
    if(op!=='send'&&(!run?.active||!run.controls))return
    const options=isText&&editor.payload()
    if(options&&(op!=='send'||!liveIdle())){controls();return}
    const reviewer=isText&&draft.reviewer
    if(reviewer&&(op!=='send'||!canReview()||!['user','auto_review'].includes(reviewer))){controls();return}
    const label=options?.uploads?'chat.sending_local_files':({send:'chat.connecting_to_thread',steer:'chat.steering_turn',
      interrupt:'chat.requesting_stop','decide-request':'chat.submitting_response'})[op]
    const item={text,turn:baseline,sending:true,label}
    retireRead()
    submissions.set(id,item)
    const proof=op==='send'?{ticket}:{turn:run.turn,controls:run.controls}
    const edit=editSerial,files=draft.files.slice()
    const scope=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,data?.settings?.canEdit,
      typeof connectionEpoch==='undefined'?0:connectionEpoch,draft.provider,draft.model,draft.effort,draft.reviewer])
    const initial=scope()
    function unchanged(){
      const current=data?.workers.find(x=>x.id===id)
      return here()&&!offline&&submissions.get(id)===item&&drafts.owns(id,draft)&&editSerial===edit&&
        current?.revision===ref.revision&&!current.resolved&&!current.unavailable&&!current.transferring&&
        !current.archived&&!pending&&!run?.active&&!changedTurn()&&!isCompacting()&&!dispatchOff()&&!projectLocked()&&
        baseline===item.turn&&initial===scope()&&!draft.unconfirmed&&draft.text===text&&inputBox.value===text&&
        !draft.reading&&draft.files.length===files.length&&files.every((file,i)=>draft.files[i]===file)
    }
    let succeeded=false
    ticket=null;controls()
    try{
      const request={...ref,...proof,...extra,...(isText?{text}:{}),
        ...(options?{composer:options.composer}:{}),...(reviewer?{reviewer}:{})}
      let result
      try{
        result=await api(op,request,undefined,options?.uploads)
      }catch(e){
        if(op!=='send'||e.httpStatus!==400||e.sendTicket!=='unused-expired'||!unchanged())throw e
        item.label='chat.renewing'
        controls()
        let fresh
        try{fresh=await api('conversation',{...ref,limit:1,renewTicket:proof.ticket})}
        catch{throw e}
        if(!unchanged()||fresh?.thread!==id||fresh.revision!==ref.revision||fresh.turn!==item.turn||
            fresh.renewed!==true||!fresh.ticket||fresh.ticket===proof.ticket||fresh.complete!==true||
            fresh.queued!==false||fresh.withdrawal||fresh.live?.active||fresh.paginated!==paginated)throw e
        // Only this explicit rejection can lead to one new attempt. A lost
        // response, another rejection or a changed draft never loops here.
        result=await api(op,{...request,ticket:fresh.ticket},undefined,options?.uploads)
      }
      if(submissions.get(id)!==item)return
      if((result.thread!==undefined&&result.thread!==id)||(result.live?.threadId!==undefined&&result.live.threadId!==id)||
          (op!=='send'&&result.turn!==proof.turn))throw Error(deskMessage('chat.receipt_mismatch_check_the_original_thread'))
      const confirmed=op==='send'&&result.queued===false&&typeof result.live?.turn==='string'&&!!result.live.turn&&result.live.turn!==item.turn
      if(op==='send'&&!confirmed&&(result.queued!==true||result.live||reviewer||options))
        throw Error(deskMessage('chat.live_turn_unconfirmed_check_the_thread_before'))
      succeeded=true
      if(confirmed&&reviewer&&drafts.owns(id,draft)){
        draft.requestedMode={turn:result.live.turn,requested:reviewer}
        if(result.live.reviewer&&result.live.reviewer!==reviewer){
          notice(deskMessage('chat.approval_unconfirmed'))
          delete draft.requestedMode
        }
      }
      if(confirmed&&options?.composer.attachments?.length&&drafts.owns(id,draft)){
        // Only display names, in this tab, scoped to the actual receipt.
        const files=draft.sentFiles??=new Map()
        files.set(result.live.turn,options.composer.attachments.map(file=>file.name))
        if(files.size>40)files.delete(files.keys().next().value)
      }
      if(isText&&drafts.owns(id,draft)&&draft.text===text){
        inputBox.value=''
        editor.clear(confirmed)
        if(!here())checkChat?.restoreDraft?.(id,draft)
      }
      if(result.queued){
        item.queued=true
        item.label='chat.desktop_approval_route'
        item.contextPending=!!result.contextPending
      }else{
        submissions.delete(id)
        const v=result.live||result
        const previous=run
        if(!run||run.turn!==v.turn||v.seq>=run.seq)run=v
        if(here()&&run===v&&previous?.active&&previous.turn===v.turn&&!v.active)holdFinal(previous,v)
        if(here()&&run.active){paint();watch()}
      }
    }catch(e){
      if(submissions.get(id)!==item)return
      submissions.delete(id)
      if(isText&&drafts.owns(id,draft)&&(!e.httpStatus||e.httpStatus>=500||e.sendTicket==='check-receipt'||uncertainDelivery.has(e.original||e.message)))
        draft.unconfirmed=true
      const message=chatLabel(e.message)||deskMessage('chat.action_unconfirmed_check_the_original_conversation_first')
      if(e.sendTicket==='unused-expired')notice(deskMessage('chat.renew_stopped'))
      else if(options?.uploads&&['TimeoutError','TypeError','NotReadableError','AbortError','SyntaxError'].includes(e.name))
        notice(deskMessage('chat.file_delivery_unconfirmed_draft_kept_check_the'))
      else notice(options||reviewer?deskComposer.failure(e.original||message):message)
    }finally{
      item.sending=false
      nextRefresh=0
      if(here()){
        controls()
        if(!run?.active||!succeeded)load(true)
        if(isText&&!w.resolved)inputBox.focus()
        refresh()
      }else checkChat?.refreshThread?.(id)
    }
  }
  inputBox.oninput=()=>{
    if(!here())return
    editSerial++
    drafts.set(id,inputBox.value)
    draft.selection=[inputBox.selectionStart,inputBox.selectionEnd]
    controls()
  }
  const rememberSelection=()=>{
    if(here())draft.selection=[inputBox.selectionStart,inputBox.selectionEnd]
  }
  inputBox.onblur=inputBox.onselect=rememberSelection
  if(draft.selection&&inputBox.value)inputBox.setSelectionRange?.(...draft.selection)
  bindChatEnter(inputBox,submit)
  checkChat=(force=true)=>{if(here())load(force)}
  checkChat.refreshThread=thread=>{if(thread===id&&here())load(true)}
  checkChat.restoreDraft=(thread,record)=>{
    if(thread===id&&draft===record&&here()){inputBox.value=draft.text;controls()}
  }
  checkChat.selection=selection
  checkChat.dismissPicker=editor.dismiss
  checkChat.dismissHistory=()=>archive.check?.(true)
  checkChat.alignPicker=editor.align
  checkChat.localize=()=>{
    const key=w.pinned?'actions.unpin':'actions.pin'
    deskButtonTitle(pin,key);pin.lastElementChild.textContent=pin.title
    deskButtonTitle(reload,'chat.sync_thread')
    deskButtonTitle(chain,'chat.related')
    deskButtonTitle(moreMenu,'actions.more_actions',w.label+' · '+(w.tail||id.slice(-6)))
    deskButtonTitle(collaboration,'collab.contact',w.label)
    goal?.localize()
    deskButtonTitle(branch,'chat.working_branch_and_pr')
    deskButtonTitle(bar.firstElementChild,stack.at(-1)?.returnView?'work.back_results':'activity.back')
    body.setAttribute('aria-label',deskMessage('chat.thread_messages'))
    relationTitle.firstChild.nodeValue=deskMessage('chat.related_counts',{tasks:tasks.length,files:files.length})
    addTask.lastChild.nodeValue=deskMessage('chat.link_task')
    showRelations()
    if(handoffs.isConnected){
      const next=deskContext.transfers(w)
      if(handoffs.open)next.open=true
      handoffs.replaceWith(next);handoffs=next
    }
    jump.title=deskMessage('chat.expand_latest_coordination_messages')
    jump.firstElementChild.textContent=deskMessage('chat.coordination').trim()
    archive.textContent=deskMessage('timeline.all')
    title.title=w.label+' · '+id.slice(-6)+' · '+deskMessage('keep.details')
    title.setAttribute('aria-label',title.title)
    inputBox.setAttribute('aria-label',deskMessage('chat.message_thread'))
    withdraw.textContent=deskMessage('chat.withdraw')
    withdraw.title=deskMessage('chat.withdraw_this_queued_message_only')
    deskButtonTitle(stop,'chat.stop_turn')
    retry.lastChild.nodeValue=sidebarRetryLabel(w)
    for(const [anchor,key] of [[open,'chat.open_in_main_window'],[desktopProgress,'chat.main_window_check_progress_or_approvals'],
      [desktopRunning,'chat.running_in_main_window_check_progress_or'],[external.querySelector('a'),'chat.open_in_main_window_2'],
      [receipt.querySelector('a'),'chat.open_in_main_window']]){
      if(anchor?.firstChild)anchor.firstChild.nodeValue=deskMessage(key)
    }
    receipt.firstElementChild.textContent=deskMessage('chat.check_delivery')
    checked.textContent=deskMessage('chat.checked')
    requestTitle.textContent=deskMessage('chat.show_requests',{n:requests.childElementCount})
    for(const request of requests.children)request.localize()
    lastActivity=''
    labelRevision++
    selection.localize()
    editor.localize?.()
    showHeader()
    controls()
  }
  checkChat.sync=()=>{
    if(!here())return
    controls()
    if(lastLog)paint()
    if(!loading&&!run?.active&&(isCompacting()||changedTurn()))load(true)
  }
  if(finishing)paint()
  controls();load(true)
}
setInterval(()=>{if(!document.hidden&&checkChat)checkChat(false)},1000)
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&checkChat)checkChat()})
