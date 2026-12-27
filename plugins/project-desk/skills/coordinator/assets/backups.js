'use strict'

// This flow shares the project lifecycle dialog, including its request generation,
// permission checks and modal dismissal lock. No browser-supplied file paths.
function manageBackups({start,current,editable,close,content,footer,status,lock,pause}){
  const title=deskMessage('backups.backup_and_restore')
  const kinds={
    manual:deskMessage('backups.manual_backup'),safety:deskMessage('backups.before_restore'),upgrade:deskMessage('backups.before_upgrade')
  }
  const reasons={
    busy:deskMessage('backups.finish_running_queued_or_pending_approval_work'),
    handoff:deskMessage('backups.finish_or_cancel_outstanding_handoffs_first'),
    directory:deskMessage('backups.could_not_verify_thread_ownership_check_the'),
    archived:deskMessage('backups.restore_the_archived_project_first_and_keep'),
    pause:deskMessage('backups.pause_this_project_then_review_the_backup'),
    invalid:deskMessage('backups.could_not_verify_this_backup_check_it'),
    storage:deskMessage('backups.storage_missing')
  }
  const scope=deskMessage('backups.backups_include_only_the_local_board_database')
  const small=text=>el('div','lc-small',text)
  const action=(fn,label)=>btn('action',fn,label)
  const rows=(name,value)=>el('div','lc-backup-row',el('span','',name),el('b','',value))
  const count=n=>Number.isSafeInteger(n)&&n>=0?n.toLocaleString(deskLocale):'—'
  const stamp=item=>{
    const date=new Date(item.utc)
    return item.utc&&Number.isFinite(date.valueOf())?date.toLocaleString(deskLocale):deskMessage('backups.unknown_time')
  }
  const quantity=(key,n)=>Number.isSafeInteger(n)&&n>=0?deskPlural(key,n):deskMessage(key+'.other',{n:'—'})
  const counts=item=>quantity('count.tasks',item.tasks)+' · '+quantity('count.file_records',item.files)
  const size=bytes=>bytes>=1048576?(bytes/1048576).toFixed(1)+' MiB':Math.ceil(bytes/1024)+' KiB'
  const info=item=>[kinds[item.kind],item.version?'v'+item.version:null,
    Number.isFinite(item.bytes)?size(item.bytes):null].filter(Boolean).join(' · ')
  const project=()=>el('div','lc-backup-scope',el('div','line',icon('folder'),el('b','',data.settings.name)),small(data.root))
  const dismiss=()=>action(close,deskMessage('shell.close'))
  const back=()=>action(list,deskMessage('backups.back_to_backups'))
  const identity=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,data?.lifecycle?.revision])
  const owner=identity()
  const currentPage=id=>current(id)&&editable()&&owner===identity()

  function fail(text){
    status.replaceChildren()
    content.replaceChildren(el('div','lc-warning',text))
    footer.replaceChildren(back(),dismiss())
  }
  async function list(){
    if(!editable())return close()
    const id=start(title,deskMessage('backups.reading_local_backups'))
    try{
      const result=await api('backup-list')
      if(currentPage(id))showList(id,result)
    }catch{
      if(current(id))fail(deskMessage('backups.cannot_read_backups_check_the_coordinator_and'))
    }
  }
  function showList(id,result){
    content.replaceChildren(project(),small(scope),el('div','lc-backup-current',deskMessage('backups.current_board'),counts(result.current)))
    if(result.backupDue)content.append(el('div','lc-warning',deskMessage('backups.new_owner')))
    for(const item of result.items){
      const heading=stamp(item)
      const show=action(()=>{if(currentPage(id))return preview(item)},deskMessage('backups.preview'))
      show.setAttribute('aria-label',deskMessage('backups.preview_backup')+heading)
      show.disabled=!item.valid||!item.id||item.compatible===false
      const detail=!item.valid?deskMessage(item.reason==='version'?'backups.version_unknown':'backups.unverified_restore_unavailable'):
        item.compatible===false?deskMessage(item.reason==='coordinator'?'backups.other_coordinator':'backups.other_project'):counts(item)
      content.append(el('div','lc-backup-item',el('div','',el('b','',heading),small(info(item)),small(detail)),show))
    }
    if(!result.items.length)content.append(el('div','lc-backup-empty',deskMessage('backups.no_backups_for_this_project_yet')))
    else if(result.items.length>=30)content.append(small(deskMessage('backups.showing_the_30_latest_backups_earlier_copies')))
    footer.replaceChildren(btn('link',list,icon('refresh'),deskMessage('backups.refresh_list')),grow(),dismiss(),
      btn('primary',()=>{if(currentPage(id))return create(result)},deskMessage('backups.create_backup')))
  }
  async function create(result){
    const id=start(title,deskMessage('backups.backing_up_the_board'))
    lock(true);footer.replaceChildren()
    try{
      const item=await api('backup-create')
      if(!current(id))return
      if(!currentPage(id))return close()
      if(!item?.valid||!item.id||item.compatible===false)throw Error()
      showList(id,{current:item,items:[item,...result.items].slice(0,30)})
      status.textContent=deskMessage('backups.local_backup_created')+stamp(item)
      if(result.backupDue&&typeof refresh==='function')refresh(false,true)
    }catch{
      if(current(id))fail(deskMessage('backups.backup_creation_is_unconfirmed_check_the_list'))
    }finally{if(current(id))lock(false)}
  }
  async function preview(item){
    const id=start(deskMessage('backups.review_restore'),deskMessage('backups.checking_backup_and_thread_links'))
    try{
      const plan=await api('backup-preview',{id:item.id})
      if(!currentPage(id))return
      if(!plan?.item||plan.item.id!==item.id||plan.item.utc!==item.utc||!plan.item.valid||plan.item.compatible===false||!Array.isArray(plan.blockers))return fail(reasons.invalid)
      const {kept,detached}=plan
      const compare=(key,label)=>rows(label,count(plan.current[key])+' → '+count(plan.item[key]))
      const num=k=>Number.isSafeInteger(data.lifecycle.counts?.[k])?data.lifecycle.counts[k]:deskMessage('lifecycle.unverified')
      content.replaceChildren(project(),small(deskMessage('prefs.pending',{running:num('running'),queued:num('queued'),messages:num('pending')})),
        el('div','lc-backup-source',el('b','',stamp(plan.item)),small(info(plan.item)),
          el('p','lc-backup-impact',deskMessage('backups.the_project_stays_paused_previous_work_will'))),
        el('div','lc-backup-compare',small(deskMessage('backups.current_board_after_restore')),
          compare('tasks',deskMessage('shell.tasks')),compare('files',deskMessage('backups.file_records')),
          rows(deskMessage('backups.backup_links_kept'),count(kept)),rows(deskMessage('backups.backup_links_skipped'),count(detached))),
        el('ul','lc-effects',
          el('li','',deskMessage('backups.a_safety_backup_is_made_before_restoring')),
          el('li','',deskMessage('backups.newer_tasks_and_links_will_remain_in')),
          el('li','',deskMessage('backups.only_verified_threads_registered_on_both_the')),
          el('li','',scope)))
      footer.replaceChildren(back())
      if(plan.blockers.length){
        content.append(el('div','lc-warning',el('b','',deskMessage('backups.restore_unavailable')),
          ...plan.blockers.map(key=>el('div','',reasons[key]||reasons.invalid))))
        if(plan.blockers.includes('pause')&&data.lifecycle.state==='active')
          footer.append(action(()=>{if(currentPage(id))return pause()},deskMessage('backups.review_pause')))
        return
      }
      if(data.lifecycle.state!=='paused'||!plan.ticket||typeof plan.confirm!=='string'||!plan.confirm.trim()||
        ![kept,detached].every(n=>Number.isSafeInteger(n)&&n>=0))return fail(deskMessage('backups.project_status_changed_or_confirmation_is_missing'))
      const field=el('input','')
      field.autocomplete='off';field.spellcheck=false
      field.setAttribute('aria-label',deskMessage('backups.enter_project_name'))
      const submit=btn('primary lc-destroy',()=>{
        if(!currentPage(id)||data.lifecycle.state!=='paused'||submit.disabled||field.value!==plan.confirm)return
        submit.disabled=true
        return restore(plan)
      },deskMessage('backups.restore_board'))
      submit.disabled=true
      field.oninput=()=>{submit.disabled=field.value!==plan.confirm}
      content.append(el('div','lc-warning',
        el('b','',deskMessage('backups.save_unsent_drafts_before_restoring_overview_will')),
        el('label','',deskMessage('backups.enter_the_project_name'),el('b','lc-name',plan.confirm),deskMessage('backups.to_confirm'),field)))
      footer.append(submit)
    }catch{
      if(current(id))fail(deskMessage('backups.preview_failed_check_this_backup_and_the'))
    }
  }
  async function restore(plan){
    const id=start(title,deskMessage('backups.saving_a_safety_backup_and_restoring_keep'))
    lock(true);footer.replaceChildren()
    let result,unsynced=false
    try{
      result=await api('backup-apply',{ticket:plan.ticket,confirm:plan.confirm})
    }catch(e){
      if(e.httpStatus===400&&current(id)){
        lock(false)
        fail(deskMessage('backups.restore_unconfirmed_check_the_current_board_and'))
        return
      }
      unsynced=e.httpStatus===500
    }
    // A dropped receipt may follow a committed restore. Never let stale forms
    // or callbacks act on the replacement board, even when the outcome is unknown.
    const ok=!!result?.safety?.valid
    let paired=false
    try{sessionStorage.removeItem(storageKey)}catch{}
    try{localStorage.removeItem(storageKey)}catch{}
    if(ok&&/^[a-f0-9]{32}$/.test(result.session)&&result.key&&result.basicKey&&result.key!==result.basicKey){
      const name='project-desk-'+result.session
      try{
        sessionStorage.setItem(name,result.key)
        localStorage.setItem(name,result.basicKey)
        paired=true
      }catch{}
    }
    retired=true;turn++;connected=false;key='';data=null;signature='';checkChat=null;stack=[];views.clear()
    clearTimeout(toastTimer)
    close();deskSettings.close(true)
    const label=ok?deskMessage('backups.board_restored_project_paused'):
      unsynced?deskMessage('backups.board_replaced_project_paused'):deskMessage('backups.restore_unconfirmed')
    document.title=label+' · Project Desk'
    const reload=btn('primary',()=>location.reload(),icon('refresh'),deskMessage('backups.reload_overview'))
    document.body.replaceChildren(el('div','blank lc-backup-complete',icon(ok?'done':'waiting'),el('strong','',label),
      unsynced?el('p','',deskMessage('backups.the_safety_backup_was_kept_directory_sync')):null,
      ok?el('p','',deskMessage('backups.safety_backup'),stamp(result.safety),el('br',''),
        deskMessage('backups.backup_links_kept_2'),count(result.kept),deskMessage('backups.skipped'),count(result.detached)):
        el('p','',deskMessage('backups.check_the_board_and_backup_list_do')),
      paired?reload:el('p','',deskMessage('backups.type_open_overview_in_the_main_chat'))))
    if(paired)reload.focus()
  }
  return list()
}
