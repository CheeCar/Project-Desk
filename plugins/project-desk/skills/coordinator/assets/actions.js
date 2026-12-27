'use strict'

const menu=$('threadMenu'),filterFolds=new Set()
$('threadSearch').prepend(icon('search'))
$('findThread').oninput=$('scope').onchange=()=>{
  filterFolds.clear()
  render()
  list.scrollTop=0
}
let actionsText
deskOnLanguage(()=>{
  actionsText={
    archive:[deskMessage('actions.archive_chat'),deskMessage('actions.archive_in_codex'),deskMessage('actions.this_chat_will_leave_the_active_list')],
    restore:[deskMessage('actions.restore_chat'),deskMessage('actions.restore_in_codex'),deskMessage('actions.the_chat_will_return_to_codex_with')],
    remove:[deskMessage('actions.remove_from_project'),deskMessage('actions.confirm_removal'),deskMessage('actions.remove_the_thread_from_this_project_and')],
    delete:[deskMessage('actions.delete_chat_permanently'),deskMessage('actions.delete_permanently'),deskMessage('actions.permanently_delete_the_listed_codex_chats_including')]
  }
})
const references=new Map()
function forgetDraft(id){
  drafts.delete(id);readingPosition.delete(id);submissions.delete(id)
  try{localStorage.removeItem(seenKey(id))}catch{}
  references.delete(id);sidebarReceipts.delete(id)
  for(const view of views.values())view.stack=view.stack.filter(v=>v.thread!==id)
}
// Keep transient chat state across transport outages, never across identities.
let chatIdentity=''
function syncThreadViews(next){
  const identity=JSON.stringify([next.root,next.coordinator,next.away?.scope,next.settings?.canEdit,storageKey])
  if(chatIdentity&&identity!==chatIdentity){
    drafts.clear();readingPosition.clear();submissions.clear();references.clear();sidebarReceipts.clear()
    views.clear();stack=[];checkChat=null;detail.replaceChildren()
  }
  chatIdentity=identity
  const visible=new Set(next.workers.map(w=>w.id))
  const archived=new Set(next.archivedWorkers.map(w=>w.id))
  const previous=new Map(data?.workers?.map(w=>[w.id,w]))
  for(const worker of next.workers){
    references.set(worker.id,worker.ref)
    const before=previous.get(worker.id)
    if(before&&!threadEdits.has(worker.id)&&next.sidebarLinked&&worker.sidebar==='verified'&&
        (!!before.resolved!==!!worker.resolved||sidebarPending(before)))rememberSidebar(worker)
  }
  if(!next.unverified&&!next.missingWorkers){
    for(const [id,ref] of references){
      if(!visible.has(id)&&!archived.has(ref)&&!next.tasks.some(t=>t.unavailable&&!t.nativeArchived))forgetDraft(id)
    }
  }
  const selected=stack.at(-1)?.thread
  if(selected&&!visible.has(selected)&&archived.has(references.get(selected))){
    folded.delete('archived')
    notice(deskMessage('actions.archived_in_codex_drafts_stay_on_this'))
  }
}
function moreButton(w,header){
  const button=compactIcon('more',deskMessage('actions.more_actions')+w.label+' · '+(w.tail||w.id.slice(-6)),()=>openMenu(w,button,header))
  button.setAttribute('aria-haspopup','dialog')
  button.disabled=!header&&(data.settings.canEdit!==true||projectLocked())
  if(button.disabled)button.title=deskMessage('actions.the_coordinator_can_manage_threads_while_the')
  return button
}
menu.addEventListener('click',e=>{
  if(e.target===menu)menu.close()
})
function openMenu(w,button,header){
  // The conversation header persists across live status changes.
  const revision=w.revision
  w=(w.archived?data.archivedWorkers:data.workers).find(row=>row.id===w.id)
  if(!w||header&&(button.isConnected===false||w.revision!==revision)){notice(deskMessage('actions.thread_status_changed_refresh_and_try_again'));return}
  menu.replaceChildren(el('div','menu-heading',w.label,el('small','',w.tail||w.id.slice(-6))))
  const extra=header?.()
  function choice(label,k,fn,disabled=false,shortcut=false){
    const b=btn(k==='trash'?'danger':'',()=>{
      menu.close()
      if(header&&(button.isConnected===false||!data?.workers.some(row=>row.id===w.id&&row.revision===revision)))return
      if(!shortcut&&(data.settings.canEdit!==true||projectLocked()))return
      fn()
    },icon(k),label)
    b.disabled=(!shortcut&&(data.settings.canEdit!==true||projectLocked()))||disabled
    menu.append(b)
  }
  if(extra){
    for(const [label,key,fn,disabled] of extra.shortcuts)choice(label,key,fn,disabled,true)
    menu.append(el('hr',''))
  }
  const editing=threadEdits.has(w.id)
  const checking=data.launchIssues?.some(i=>i.thread===w.id)
  const active=editing||!!w.live?.active||submissions.has(w.id)||!!w.transferring||!!checking||!!extra?.busy
  if(!w.archived){
    if(!w.resolved&&data.settings.canEdit&&data.threadLifecycle?.workers[w.id]&&window.deskThreadLifecycle)
      choice(deskMessage('lifetime.lifetime')+' · '+window.deskThreadLifecycle.status(w),'history',
        ()=>window.deskThreadLifecycle.edit(w),editing||w.transferring||checking)
    if(!w.resolved)choice(deskMessage('actions.link_existing_task'),'chain',()=>linkTaskDialog(w),active||projectLocked())
    if(!extra)choice(w.pinned?deskMessage('actions.unpin'):deskMessage('actions.pin'),'pin',()=>editThread(w,w.pinned?'unpin':'pin'),editing||!!w.transferring||!!checking||w.live?.status==='compacting')
    choice(w.resolved?deskMessage('actions.reopen_thread'):deskMessage('actions.mark_as_resolved'),w.resolved?'history':'done',
      ()=>editThread(w,w.resolved?'reopen-thread':'resolve-thread'),active||projectLocked()||sidebarReadOnly())
    if(sidebarPending(w)&&data.settings.canEdit===true)
      choice(sidebarRetryLabel(w),desktopPending(w.sidebar)?'copy':'refresh',()=>sidebarNext(w),active||projectLocked())
    const note=sidebarPending(w)?editNotice(w,'sidebar-retry',w.sidebar):
      sidebarReadOnly()?deskMessage('actions.only_the_coordinator_can_sync_the_sidebar'):
      !data.sidebarLinked?deskMessage('actions.resolving_only_changes_the_group_in_project'):
      w.resolved?deskMessage('actions.reopen_to_continue_without_sending_a_message'):
        deskMessage('actions.resolving_keeps_the_conversation_the_sidebar_may')
    menu.append(el('div','small menu-note',note),el('hr',''))
  }
  choice(w.archived?deskMessage('actions.restore_chat'):deskMessage('actions.archive_chat'),w.archived?'history':'archive',
    ()=>reviewThread(w,w.archived?'restore':'archive'),active)
  choice(deskMessage('actions.remove_from_project'),'remove',()=>reviewThread(w,'remove'),active)
  choice(deskMessage('actions.delete_permanently_2'),'trash',()=>reviewThread(w,'delete'),active)
  if(active)menu.append(el('div','small menu-note',checking?deskMessage('actions.verify_the_first_message_before_continuing'):editing?deskMessage('actions.updating_thread'):w.transferring?
    deskMessage('actions.confirm_or_cancel_the_handoff_first'):
    w.live?.status==='compacting'?deskMessage('actions.wait_for_compaction_to_finish'):
    deskMessage('actions.stop_this_turn_or_wait_for_it')))
  const rect=button.getBoundingClientRect()
  menu.showModal()
  menu.style.left=Math.max(6,Math.min(rect.right-menu.offsetWidth,innerWidth-menu.offsetWidth-6))+'px'
  menu.style.top=Math.max(6,Math.min(rect.bottom+5,innerHeight-menu.offsetHeight-8))+'px'
}

async function reviewThread(w,action){
  if(data?.settings?.canEdit!==true||projectLocked())return
  const [title,label,explanation]=actionsText[action]
  const ref={thread:w.id,revision:w.revision,archived:!!w.archived,action}
  const scope=el('div','impact')
  const deleting=action==='delete'
  const removes=deleting||action==='remove'
  const phrase=sourceText('native.actions.reviewThread')+(w.tail||w.id.slice(-6))
  const proof=input('input',32,phrase)
  const ready=()=>scope.isConnected&&dialog.open
  let plan,saving=false
  form(title,[el('p',deleting?'danger-text':'',explanation),scope],
    deskMessage('actions.checking_the_chat_and_affected_items_in'),label,async()=>{
      if(!plan||saving||deleting&&proof.value.trim()!==phrase)return
      saving=true
      proof.disabled=true
      $('cancel').disabled=$('dismiss').disabled=true
      const hold=e=>e.preventDefault()
      dialog.addEventListener('cancel',hold)
      $('hint').textContent=deskMessage('actions.verifying_result')
      try{
        const outcome=await api('thread-apply',{...ref,ticket:plan.ticket,confirm:deleting?proof.value.trim():''})
        if(ready())dialog.close()
        if(removes)outcome.affected.forEach(forgetDraft)
        if(tab==='threads'){
          stack=[]
          $('scope').value='all';$('findThread').value=''
          if(action==='archive')folded.delete('archived')
          if(action==='restore')folded.delete(w.resolved?'resolved':w.pinned?'pinned':'idle')
          saveFolds()
        }
        await refresh(false,true,true)
        if(action==='restore'&&w.resolved){
          const text=outcome.sidebar==='verified'?deskMessage('actions.restored_to_resolved_sidebar_groups_may_refresh'):
            outcome.sidebar?editNotice(w,'sidebar-retry',outcome.sidebar):deskMessage('actions.restored_to_resolved_reopen_to_continue_chatting')
          notice(text)
          return
        }
        notice(({archive:deskMessage('actions.archived_restore_from_archived'),restore:deskMessage('actions.restored_chat_no_message_sent'),
                 remove:deskMessage('actions.thread_unlinked_codex_chat_kept'),delete:deskMessage('actions.chat_deleted_tasks_and_files_kept')})[action])
      }catch(err){
        if(ready())dialog.close()
        notice(err.name==='TimeoutError'||err.name==='TypeError'?deskMessage('actions.codex_did_not_confirm_the_result_refresh'):err.message||deskMessage('actions.unconfirmed_refresh_to_check'))
        await refresh(false,true,true)
      }finally{
        dialog.removeEventListener('cancel',hold)
        $('cancel').disabled=$('dismiss').disabled=false
      }
    })
  $('submit').disabled=true
  try{
    plan=await api('thread-plan',ref)
    if(!ready())return
    if(plan.restoreGroup)scope.append(el('p','small',deskMessage('actions.restoring_keeps_the_chat_resolved_and_checks')))
    const members=plan.members
    const tasks=members.flatMap(m=>m.tasks)
    const files=members.flatMap(m=>m.files)
    const draftsCount=members.filter(m=>drafts.hasDraft(m.id)).length
    if(draftsCount)scope.append(el('p',removes?'danger-text':'small',
      deskMessage(removes?'actions.drafts_clear':'actions.drafts_keep',{n:draftsCount})))
    scope.append(el('strong','',deskMessage('actions.counts',{chats:members.length,tasks:tasks.length,files:files.length})))
    if(action==='archive'&&members.length>1)scope.append(el('div','small',deskMessage('actions.the_following_child_chats_will_also_be')))
    for(const [index,m] of members.entries()){
      scope.append(el('div','impact-row',el('span','',m.label),
        el('small','',(index?deskMessage('actions.child'):'')+(m.archived?deskMessage('actions.archived'):'')+m.id.slice(-6))))
      for(const t of m.tasks)scope.append(el('div','small','#'+t.id+' '+t.title+' · '+(t.archived?deskMessage('actions.past_task'):names[t.state])))
      for(const f of m.files)scope.append(el('div','small',deskMessage('actions.keep')+f.path))
    }
    $('hint').textContent=deskMessage('actions.tasks_review_records_project_files_and_decisions')
    if(deleting){
      $('submit').classList.add('danger')
      proof.oninput=()=>{$('submit').disabled=proof.value.trim()!==phrase}
      $('content').append(el('label','',deskMessage('actions.proof',{phrase}),proof))
      proof.focus()
    }else $('submit').disabled=false
  }catch(err){
    if(!ready())return
    $('hint').textContent=err.message||deskMessage('actions.unable_to_verify_no_changes_made')
    $('submit').disabled=true
    refresh(false,true,true)
  }
}
