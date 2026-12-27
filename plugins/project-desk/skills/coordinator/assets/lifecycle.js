'use strict'

const deskLifecycle=(()=>{
  Object.assign(glyphs,{
    lcPause:'M19 15.5A8 8 0 0 1 8.5 5 8.5 8.5 0 1 0 19 15.5ZM14 4h3l-3 4h3M19 9h3l-3 4h3',
    lcPlay:'M6 4l13 8-13 8Z',
    lcRestore:'M3 4h18v4H3zM5 8v11h14V8M12 16v-5m-3 3 3-3 3 3',
    lcPulse:'M2 12h5l3-8 4 16 3-8h5'
  })
  let actions,states,levels
  deskOnLanguage(()=>{
    actions={
      pause:[deskMessage('lifecycle.pause_project'),deskMessage('lifecycle.pause'),'lcPause'],resume:[deskMessage('lifecycle.resume_project'),deskMessage('lifecycle.resume'),'lcPlay'],
      archive:[deskMessage('lifecycle.archive_project'),deskMessage('lifecycle.archive'),'archive'],restore:[deskMessage('lifecycle.restore_project'),deskMessage('lifecycle.restore'),'lcRestore'],
      restart:[deskMessage('lifecycle.restart_coordinator'),deskMessage('lifecycle.restart'),'refresh'],delete:[deskMessage('lifecycle.delete_project'),deskMessage('lifecycle.delete'),'trash']
    }
    states={active:deskMessage('environment.running'),paused:deskMessage('environment.paused'),archived:deskMessage('shell.archived')}
    levels={ok:[deskMessage('lifecycle.healthy'),'done'],warn:[deskMessage('lifecycle.needs_attention'),'waiting'],error:[deskMessage('lifecycle.error'),'remove'],unknown:[deskMessage('lifecycle.unverified'),'idle']}
  })
  const banner=$('projectState')
  const heading=el('strong',''),content=el('div','lc-content'),footer=el('div','lc-actions'),status=el('div','lc-message')
  const dismiss=compactIcon('close',deskMessage('lifecycle.close_project_actions'),()=>close())
  deskOnLanguage(changed=>{if(changed)deskButtonTitle(dismiss,'lifecycle.close_project_actions')})
  const box=el('dialog','',el('div','line lc-head',heading,grow(),dismiss),content,status,footer)
  box.id='desk-lifecycle';heading.id='lc-title'
  box.setAttribute('aria-labelledby',heading.id)
  status.setAttribute('role','status');content.tabIndex=0
  box.oncancel=e=>{e.preventDefault();if(!sending)close()}
  document.body.append(box)

  let serial=0,sending=false,preview=null,diagnosing=false,backupRevision=null
  const project=()=>data?.lifecycle
  const identity=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,project()?.revision])
  // The service sends a formatted preview. Match only complete, known system
  // sentences and keep counts as strings. Project names never enter this map.
  const phrases=new Map([
    'pause','inflight','archive','restore','resume','restart','restart_limits','blocked','git','name','work','kept',
    'paused','resumed','archived','restored','restarted','deleted','invalid','state','changed','expired','unverified',
    'updated','exact','location','identity','logs','service','busy','board'
  ].map(name=>[sourceText('impact.'+name),'impact.'+name]))
  const counts=['impact.live','impact.scheduled','impact.listeners','impact.remove'].map(key=>{
    const parts=sourceText(key).split(/\{([a-z]+)\}/)
    const names=parts.filter((_,i)=>i%2)
    const pattern=parts.map((value,i)=>i%2?'([0-9]+)':escapeWords(value)).join('')
    return {key,names,pattern:new RegExp('^'+pattern+'$')}
  })
  function systemLine(text){
    const key=phrases.get(text)
    if(key)return deskMessage(key)
    for(const line of counts){
      const values=line.pattern.exec(text)
      if(values&&values[0]===text)return deskMessage(line.key,Object.fromEntries(line.names.map((k,i)=>[k,values[i+1]])))
    }
    return text
  }
  function projectName(scope){
    const prefix=sourceText('impact.scope').split('{name}')[0]
    return scope?.startsWith(prefix)?deskMessage('impact.scope',{name:scope.slice(prefix.length)}):scope||data.settings.name
  }
  function outstanding(){
    const c=project()?.counts
    const count=k=>Number.isSafeInteger(c?.[k])&&c[k]>=0?c[k]:deskMessage('lifecycle.unverified')
    return deskMessage('prefs.pending',{running:count('running'),queued:count('queued'),messages:count('pending')})
  }
  const editable=()=>!!project()&&data?.settings?.canEdit===true
  const current=id=>box.open&&serial===id
  const title=text=>el('div','ps-title',text)
  const hint=text=>el('div','ps-hint',text)
  const row=(name,note,button)=>el('div','ps-row',el('div','ps-label',title(name),hint(note)),button)
  const group=(...kids)=>el('section','ps-group',...kids)
  const small=text=>el('div','lc-small',text)
  const cancel=()=>btn('action',close,deskMessage('shell.cancel'))
  function close(){
    serial++;preview=null;backupRevision=null;diagnosing=false;sending=dismiss.disabled=false
    if(box.open)box.close()
    content.replaceChildren();footer.replaceChildren();status.replaceChildren()
  }
  function begin(name,loading){
    preview=null;backupRevision=null
    heading.textContent=name
    status.replaceChildren()
    content.replaceChildren(el('div','line lc-loading',icon('refresh'),loading))
    content.scrollTop=0
    footer.replaceChildren(cancel())
    if(!box.open)box.showModal()
    dismiss.focus()
    return ++serial
  }
  function fail(message,again){
    preview=null
    content.replaceChildren(el('div','lc-warning',message))
    footer.replaceChildren(btn('action',close,deskMessage('shell.close')))
    if(again)footer.append(btn('action',again,icon('refresh'),deskMessage('lifecycle.check_again')))
  }
  function leave(fn){
    if(deskSettings.isOpen())deskSettings.leaveLifecycle(fn)
    else fn()
  }
  function backups(){
    if(!editable()||sending)return
    return manageBackups({
      start(name,loading){
        const id=begin(name,loading)
        backupRevision=project().revision
        return id
      },
      current,editable,close,content,footer,status,
      lock:value=>{sending=dismiss.disabled=value},
      pause:()=>inspect('pause')
    })
  }
  function activity(){
    close()
    leave(()=>{deskSettings.close(true);deskActivity.open('running')})
  }
  function command(action,disabled=false){
    const [,label,shape]=actions[action]
    const b=btn(action==='delete'?'lc-danger':'lc-quiet',()=>leave(()=>inspect(action)),icon(shape),label)
    b.disabled=!editable()||disabled
    b.setAttribute('aria-haspopup','dialog')
    return b
  }
  function guardControls(info){
    const owner=identity()
    const restart=deskMessage('lifecycle.restart_panel'),stop=deskMessage('lifecycle.stop_guard')
    function confirm(action){
      if(!editable()||sending||identity()!==owner||project()?.guard?.generation!==info.generation)return
      const off=action==='stop',verb=off?stop:restart
      const id=begin(verb,'')
      content.replaceChildren(small(data.settings.name),small(outstanding()),small(off?
        deskMessage('lifecycle.stops_this_project_s_panel_and_guard'):
        deskMessage('lifecycle.restarts_the_local_panel_with_the_same')))
      footer.replaceChildren(cancel(),btn('primary',async()=>{
        if(!current(id)||sending||!editable()||identity()!==owner||project()?.guard?.generation!==info.generation)return
        sending=dismiss.disabled=true
        try{
          const result=await api('service-control',{action,generation:info.generation})
          if(!result.accepted||!current(id))return
          close()
          if(off){guarded=false;key=''}
          offline(off?deskMessage('lifecycle.stop_requested_reopen_overview_from_the_main'):
            deskMessage('lifecycle.restarting_panel'),!off)
        }catch{
          if(current(id))fail(deskMessage('lifecycle.unconfirmed_check_active_work_and_the_current'))
        }finally{sending=dismiss.disabled=false}
      },verb))
    }
    const last=info.lastExit
    const reason={crash:deskMessage('lifecycle.unexpected_exit'),stopped:deskMessage('lifecycle.stopped'),
      normal:deskMessage('lifecycle.normal_exit'),restart:deskMessage('lifecycle.manual_restart'),changed:deskMessage('lifecycle.project_or_version_change'),
      failed:deskMessage('lifecycle.recovery_paused')}[last?.reason]
    const details=last&&reason?deskMessage('lifecycle.last_exit')+reason+' · '+time(last.utc).title+
      (last.exitCode==null?'':' ('+last.exitCode+')'):''
    return group(row(deskMessage('lifecycle.local_panel_guard'),deskMessage('lifecycle.active_restarts')+info.restarts+details,
      btn('lc-quiet',()=>leave(()=>confirm('restart')),restart)),
      row(deskMessage('lifecycle.shut_down_panel'),deskMessage('lifecycle.stops_automatic_recovery'),
        btn('lc-quiet',()=>leave(()=>confirm('stop')),stop)))
  }
  function sections(type,node){
    const p=project()
    if(!p)return
    const archived=p.state==='archived',paused=p.state==='paused'
    if(type==='general'){
      node.replaceChildren(group(archived?
        row(deskMessage('lifecycle.restore_project'),deskMessage('lifecycle.the_restored_project_stays_paused_resume_it'),command('restore')):
        row(deskMessage('lifecycle.archive_project'),deskMessage('lifecycle.stop_new_dispatches_and_keep_project_data'),command('archive'))),
        group(title(deskMessage('lifecycle.danger_zone')),row(deskMessage('lifecycle.delete_project'),
          (archived?'':deskMessage('lifecycle.archive_the_project_first'))+deskMessage('lifecycle.permanently_delete_the_local_board_instructions_memory'),
          command('delete',!archived))))
      return
    }
    if(type==='work'){
      const o=data.operations
      const slots=Number.isSafeInteger(o?.used)&&Number.isSafeInteger(o?.cap)?o.used+' / '+o.cap:deskMessage('lifecycle.unverified')
      node.replaceChildren(group(el('div','ps-row',
        el('div','ps-label',outstanding(),el('div','ps-hint',deskMessage('activity.concurrency')+slots)),
        btn('lc-quiet',activity,icon('usage'),deskMessage('lifecycle.view_runs')))))
      return
    }
    const check=btn('lc-quiet',diagnose,icon('lcPulse'),deskMessage('lifecycle.diagnostics'))
    check.disabled=!editable()
    const manage=btn('lc-quiet',()=>leave(backups),icon('history'),deskMessage('lifecycle.manage_backups'))
    manage.disabled=!editable()
    manage.setAttribute('aria-haspopup','dialog')
    const restarted=p.lastRestart?deskMessage('lifecycle.last_restarted')+time(p.lastRestart).title+'.':''
    const pauseRow=archived?
      row(deskMessage('lifecycle.project_archived'),deskMessage('lifecycle.restore_the_project_then_resume_it_manually'),command('restore')):
      paused?row(deskMessage('lifecycle.resume_project'),deskMessage('lifecycle.allow_new_dispatches_resume_paused_schedules_and'),command('resume')):
      row(deskMessage('lifecycle.pause_project'),deskMessage('lifecycle.block_new_dispatches_messages_and_scheduled_runs'),command('pause'))
    node.replaceChildren(
      group(title(deskMessage('settings.maintenance')),
        row(deskMessage('lifecycle.troubleshooting'),deskMessage('lifecycle.check_the_project_threads_and_background_tasks'),check),
        row(deskMessage('backups.backup_and_restore'),deskMessage(p.backupDue&&editable()?
          'backups.new_owner':'lifecycle.save_a_local_board_backup_review_tasks'),manage),
        row(deskMessage('lifecycle.restart_coordinator'),deskMessage('lifecycle.if_coordination_stalls_restart_the_local_service')+restarted,command('restart'))),
      editable()&&p.guard?guardControls(p.guard):el('div',''),
      group(title(deskMessage('prefs.controls')),pauseRow,
        archived?null:row(deskMessage('lifecycle.archive_project'),deskMessage('lifecycle.stop_new_dispatches_and_keep_project_data'),command('archive'))))
  }
  function renderSection(node){
    const p=project()
    const key=JSON.stringify([deskLocale,p,editable(),identity(),data.operations?.used,data.operations?.cap])
    if(node.dataset.scope!==key){
      node.dataset.scope=key
      sections(node.dataset.part,node)
    }
  }
  function section(type){
    const node=el('div','lc-settings')
    node.dataset.part=type;renderSection(node)
    return node
  }
  function sync(){
    if(diagnosing&&!editable())close()
    const p=project()
    if(backupRevision!==null&&!sending&&(!editable()||p.revision!==backupRevision))close()
    const protect=!!p?.backupDue&&editable()
    banner.hidden=!p||p.state==='active'&&!dispatchOff()&&!protect
    if(!p)return
    const key=JSON.stringify([deskLocale,p.state,dispatchOff(),editable(),p.counts.running,p.counts.queued,protect])
    if(banner.dataset.scope!==key){
      banner.dataset.scope=key;banner.replaceChildren()
      if(p.state==='active'&&dispatchOff()){
        banner.append(icon('shield'),el('div','lc-summary',el('b','',deskMessage('lifecycle.dispatch_off')),small(deskMessage('lifecycle.you_can_still_manage_records_and_stop'))),
          btn('link',()=>deskSettings.open('environment'),deskMessage('lifecycle.view_settings')))
      }else if(p.state!=='active'){
        const archived=p.state==='archived',inflight=p.counts.running+p.counts.queued
        const text=archived?deskMessage('lifecycle.project_archived'):deskMessage('lifecycle.project_paused')
        const sub=archived?deskMessage('lifecycle.project_data_and_native_conversations_are_retained'):deskMessage('lifecycle.new_dispatches_and_scheduled_runs_are_blocked')+(inflight?deskMessage('lifecycle.ongoing_turns')+inflight+deskMessage('lifecycle.text'):'')
        banner.append(icon(archived?'archive':'lcPause'),el('div','lc-summary',el('b','',text),small(sub)),
          !archived&&inflight?btn('link',activity,deskMessage('lifecycle.view_runs')):'',editable()?command(archived?'restore':'resume'):'')
      }
      if(protect)banner.append(el('div','lc-backup-due',icon('shield'),
        el('span','lc-summary',deskMessage('backups.after_handoff')),
        btn('link',backups,deskMessage('lifecycle.manage_backups'))))
    }
    // Refresh only the lifecycle controls, leaving the current settings draft intact.
    for(const node of document.querySelectorAll('#desk-settings .lc-settings'))renderSection(node)
    if(preview&&!sending&&(!editable()||preview.owner!==identity())){
      const action=preview.action
      fail(deskMessage('lifecycle.project_status_changed_review_the_impact_again'),editable()?()=>inspect(action):null)
    }
  }

  async function inspect(action){
    if(!editable()||sending)return
    diagnosing=false
    const id=begin(actions[action][0],deskMessage('lifecycle.checking_impact'))
    const revision=project().revision,owner=identity()
    try{
      const plan=await api('project-preview',{action,revision})
      if(!current(id))return
      if(!editable()||identity()!==owner||action!==plan.action)throw Error(deskMessage('lifecycle.project_status_changed_refresh_and_review'))
      const danger=action==='delete'
      heading.textContent=danger?deskMessage('impact.delete_title'):actions[action][0]
      const [scope,...effects]=plan.details
      content.replaceChildren(el('div','line lc-project',icon('folder'),el('bdi','',projectName(scope)),grow(),small(states[project().state])),
        el('ul','lc-effects',...effects.map(detail=>el('li','',systemLine(detail)))))
      footer.replaceChildren(cancel())
      if(plan.blockers.length){
        content.append(el('div','lc-warning',el('b','',deskMessage('lifecycle.temporarily_unavailable')),...plan.blockers.map(reason=>el('div','',systemLine(reason)))))
        if(project().counts.running||project().counts.queued)footer.append(btn('action',activity,deskMessage('lifecycle.view_runs')))
        footer.append(btn('action',()=>inspect(action),icon('refresh'),deskMessage('lifecycle.check_again')))
        return
      }
      if(!plan.ticket||danger&&!plan.confirm)throw Error(deskMessage('lifecycle.missing_confirmation_details_preview_again'))
      preview={owner,action}
      if(project().counts.running||project().counts.queued)footer.prepend(btn('link',activity,deskMessage('lifecycle.view_runs')),grow())
      const confirm=btn(danger?'primary lc-destroy':'primary',apply,danger?deskMessage('actions.delete_permanently'):deskMessage('lifecycle.confirm')+actions[action][1])
      // Enter in the name field must never submit a destructive action.
      const field=el('input','')
      if(plan.confirm){
        field.autocomplete='off';field.spellcheck=false
        field.setAttribute('aria-label',deskMessage('backups.enter_project_name'))
        confirm.disabled=true
        field.oninput=()=>{confirm.disabled=field.value!==plan.confirm}
        content.append(el('div','lc-warning',el('b','',deskMessage('lifecycle.this_action_can_t_be_undone')),
          el('label','',deskMessage('backups.enter_the_project_name'),el('b','lc-name',plan.confirm),deskMessage('backups.to_confirm'),field)))
      }
      footer.append(confirm)
      // One attempt per preview. A lost response never authorizes an automatic replay.
      async function apply(){
        if(!current(id)||!preview||sending||confirm.disabled||!editable()||identity()!==owner)return
        if(plan.confirm&&field.value!==plan.confirm)return
        sending=dismiss.disabled=true
        status.textContent=deskMessage('lifecycle.in_progress')+actions[action][1]+'…'
        footer.replaceChildren();field.disabled=true
        let result
        try{
          result=await api('project-apply',{action,ticket:plan.ticket,confirm:field.value})
        }catch(e){
          if(!current(id))return
          sending=dismiss.disabled=false;status.replaceChildren()
          fail(e.httpStatus?systemLine(e.message):deskMessage('lifecycle.no_confirmation_received_check_the_project_status'))
          if(!danger)refresh(false,true)
          return
        }
        if(!current(id))return
        close();projectApplied({...result,notice:deskDisplay(result,'notice')!==result.notice?deskDisplay(result,'notice'):systemLine(result.notice)})
      }
    }catch(e){
      if(current(id))fail(systemLine(e.message))
    }
  }
  async function diagnose(){
    if(!editable()||sending||preview)return
    diagnosing=true
    const id=begin(deskMessage('lifecycle.troubleshooting'),deskMessage('lifecycle.checking_project_and_threads_this_may_take'))
    try{
      const result=await api('project-diagnose')
      if(!current(id))return
      if(!editable())return close()
      const report=result.reportEn
      const checks=result.checks
      const ok=checks.filter(item=>item.level==='ok').length
      content.replaceChildren(el('div','line lc-project lc-results',icon('shield'),deskMessage('lifecycle.passed')+ok+' / '+checks.length,
        grow(),small(time(result.utc).title)))
      // Surface blockers first. The copied report keeps a stable check order.
      const rank={error:0,warn:1,unknown:2,ok:3}
      for(const check of [...checks].sort((a,b)=>rank[a.level]-rank[b.level])){
        const [label,shape]=levels[check.level]||levels.unknown
        const text=Object.fromEntries(['title','scope','detail','advice'].map(field=>{
          const shown=deskDisplay(check,field)
          return [field,shown===check[field]?check.en[field]:shown]
        }))
        const observed=time(check.utc)
        observed.textContent=new Date(check.utc.replace(' ','T')+'Z').toLocaleTimeString(deskLocale)
        observed.setAttribute('aria-label',deskMessage('lifecycle.checked_at')+observed.title)
        const card=el('section','lc-check lc-'+check.level,
          el('div','line lc-check-head',icon(shape),el('b','',text.title),grow(),el('span','lc-pill',label)),
          el('div','lc-basis',el('span','',text.scope),observed),
          el('div','lc-observation',text.detail),
          text.advice?el('div','lc-advice',text.advice):null)
        if(check.id==='cloud'&&data.environment?.cloudState&&data.environment.cloudState!=='hidden'){
          card.append(btn('link',()=>{if(current(id)&&editable()){close();deskEnvironment.cloudGuide()}},
            deskMessage('lifecycle.cloud_verification_guide')))
        }
        if(check.id==='github'&&check.level==='warn'){
          card.append(btn('link',()=>{if(current(id)&&editable()){close();window.deskAttention.open('recovery')}},
            deskMessage('lifecycle.view_recovery_items')))
        }
        content.append(card)
      }
      const copy=btn('action',async()=>{
        if(!current(id)||!editable())return
        try{
          await navigator.clipboard.writeText(report)
          if(current(id))status.textContent=deskMessage('lifecycle.redacted_report_copied')
        }catch{
          if(!current(id)||!editable())return
          const field=el('textarea','')
          field.value=report;field.readOnly=true;field.rows=3
          field.setAttribute('aria-label',deskMessage('lifecycle.redacted_report'))
          status.replaceChildren(deskMessage('lifecycle.copy_the_report_below'),field);field.focus();field.select()
        }
      },icon('copy'),deskMessage('environment.copy_redacted_report'))
      footer.replaceChildren(btn('link',activity,deskMessage('lifecycle.view_runs')),grow(),copy,btn('action',diagnose,icon('refresh'),deskMessage('lifecycle.check_again')))
    }catch(e){
      if(!current(id))return
      if(!editable())return close()
      fail(deskMessage('lifecycle.no_diagnostic_result_verify_the_current_coordinator'),diagnose)
    }
  }
  function shortcuts(){
    if(!editable())return []
    const archived=project().state==='archived'
    const items=archived?['restore','delete']:['archive']
    return items.map(action=>btn(action==='delete'?'lc-danger':'action',()=>{
      dialog.close();inspect(action)
    },icon(actions[action][2]),actions[action][0]))
  }
  return {shortcuts,backups,pauseControl:()=>command(project()?.state==='paused'?'resume':'pause'),general:()=>section('general'),
    work:()=>section('work'),advanced:()=>section('advanced'),diagnose,sync,close,isOpen:()=>box.open}
})()
