'use strict'

const deskCalendar=(()=>{
  glyphs.calendar='M4 5h16a1 1 0 0 1 1 1v14H3V6a1 1 0 0 1 1-1ZM7 3v4m10-4v4M3 10h18M7 14h2m3 0h2m3 0h.1M7 17h2m3 0h2'
  let periods,calendarHint,states,results,verbs
  deskOnLanguage(()=>{
    periods={once:deskMessage('timetable.once'),hourly:deskMessage('timetable.hourly'),daily:deskMessage('timetable.daily'),weekly:deskMessage('timetable.weekly'),
      monthly:deskMessage('timetable.monthly'),quarterly:deskMessage('timetable.quarterly'),yearly:deskMessage('timetable.yearly')}
    calendarHint={
      quarterly:deskMessage('timetable.every_3_months_from_the_starting_month'),
      yearly:deskMessage('timetable.every_12_months_in_the_starting_month')
    }
    states={scheduled:deskMessage('timetable.enabled'),paused:deskMessage('environment.paused'),pending:deskMessage('timetable.pending'),running:deskMessage('environment.running'),blocked:deskMessage('timetable.blocked'),
      uncertain:deskMessage('timetable.unverified'),finished:deskMessage('timetable.ended'),cancelled:deskMessage('timetable.canceled')}
    results={reserved:deskMessage('timetable.reserved'),sent:deskMessage('settings.sent'),blocked:deskMessage('timetable.not_sent'),uncertain:deskMessage('timetable.unverified'),completed:deskMessage('timetable.run_completed'),failed:deskMessage('chat.failed'),interrupted:deskMessage('timetable.interrupted')}
    verbs={pause:deskMessage('timetable.pause_schedule'),resume:deskMessage('timetable.resume_schedule'),cancel:deskMessage('timetable.cancel_schedule'),now:deskMessage('timetable.run_now')}
  })
  const local=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC'
  const jobs=()=>data?.operations?.jobs||[]
  const lookup=id=>jobs().find(j=>j.id===id)
  const projectKey=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope])
  const canEdit=()=>!dispatchOff()&&!projectLocked()&&data?.settings?.canEdit===true&&data?.operations?.ready!==false
  const task=id=>data.tasks.find(t=>t.id===id)
  const worker=t=>t?.thread&&!t.archived&&!t.unavailable&&t.state!=='done'&&data.workers.find(w=>w.id===t.thread&&!w.resolved&&!w.archived&&!w.transferring)
  const targets=()=>data.tasks.filter(worker)
  const fresh=j=>j.mode==='new'
  let modes
  deskOnLanguage(()=>{
    modes={new:deskMessage('timetable.new_thread_each_run'),reuse:deskMessage('timetable.reuse_a_thread')}
  })
  const modeName=j=>fresh(j)?modes.new:modes.reuse
  let scopeChanged,readOnly,reuseRisk
  deskOnLanguage(()=>{
    scopeChanged=deskMessage('timetable.write_paths_changed_or_have_not_been')
    readOnly=deskMessage('timetable.this_turn_is_read_only_with_no')
    reuseRisk=deskMessage('timetable.later_turns_on_the_original_thread_may')
  })
  const pathsFor=id=>data.workflow?.[id]?.paths||[]
  const scopeText=paths=>paths?.length
    ?deskMessage('timetable.existing_thread_permissions_apply_declared_paths_are')+' '+paths.join(' · ')
    :readOnly+' '+reuseRisk
  let newPolicy,reviewDefaults
  deskOnLanguage(()=>{
    newPolicy=deskMessage('timetable.each_run_creates_a_separate_task_and')
    reviewDefaults=deskMessage('timetable.worker_defaults_changed_go_back_and_preview')
  })
  const sameDefault=(a,b)=>a===b||!!a&&!!b&&['provider','model','effort'].every(k=>a[k]===b[k])
  // The scheduler supplies these messages. Do not translate user content.
  let messages
  deskOnLanguage(()=>{
    messages=new Map([
      [sourceText('timetable.write_paths_changed_or_have_not_been'),scopeChanged],
      [sourceText('timetable.declare_write_paths_on_the_task_schedules'),deskMessage('timetable.declare_write_paths_on_the_task_schedules')],
      [sourceText('timetable.choose_a_valid_run_mode'),deskMessage('timetable.choose_a_valid_run_mode')],
      [sourceText('timetable.a_new_thread_schedule_cannot_specify_an'),deskMessage('timetable.a_new_thread_schedule_cannot_specify_an')],
      [sourceText('native.timetable.label'),reviewDefaults],
      [sourceText('timetable.worker_defaults_changed_review_the_schedule_before'),deskMessage('timetable.worker_defaults_changed_review_the_schedule_before')],
      [sourceText('timetable.worker_defaults_changed_future_runs_are_paused'),deskMessage('timetable.worker_defaults_changed_future_runs_are_paused')],
      [sourceText('timetable.schedules_use_the_project_worker_defaults_you'),deskMessage('timetable.schedules_use_the_project_worker_defaults_you')],
      [sourceText('timetable.could_not_verify_this_project_s_coordinator'),deskMessage('timetable.could_not_verify_this_project_s_coordinator')],
      [sourceText('timetable.project_identity_could_not_be_verified'),deskMessage('timetable.project_identity_could_not_be_verified')],
      [sourceText('timetable.coordinator_changed_reopen_the_schedule'),deskMessage('timetable.coordinator_changed_reopen_the_schedule')],
      [sourceText('timetable.schedule_changed_refresh_and_check_again'),deskMessage('timetable.schedule_changed_refresh_and_check_again')],
      [sourceText('timetable.next_trigger_changed_preview_again'),deskMessage('timetable.next_trigger_changed_preview_again')],
      [sourceText('timetable.invalid_frequency'),deskMessage('timetable.invalid_frequency')],
      [sourceText('timetable.this_time_has_passed_choose_a_future'),deskMessage('timetable.this_time_has_passed_choose_a_future')],
      [sourceText('timetable.choose_a_valid_iana_time_zone'),deskMessage('timetable.choose_a_valid_iana_time_zone')],
      [sourceText('timetable.time_zone_not_found_check_local_iana'),deskMessage('timetable.time_zone_not_found_check_local_iana')],
      [sourceText('timetable.enter_the_local_start_date_and_time'),deskMessage('timetable.enter_the_local_start_date_and_time')],
      [sourceText('timetable.invalid_start_time_or_daylight_saving_gap'),deskMessage('timetable.invalid_start_time_or_daylight_saving_gap')],
      [sourceText('timetable.thread_link_changed_preview_again'),deskMessage('timetable.thread_link_changed_preview_again')],
      [sourceText('timetable.task_completed_or_thread_link_changed_review'),deskMessage('timetable.task_completed_or_thread_link_changed_review')],
      [sourceText('timetable.could_not_verify_both_chats_belong_to'),deskMessage('timetable.could_not_verify_both_chats_belong_to')],
      [sourceText('timetable.select_an_unresolved_thread'),deskMessage('timetable.select_an_unresolved_thread')],
      [sourceText('timetable.a_run_is_pending_or_in_progress'),deskMessage('timetable.a_run_is_pending_or_in_progress')],
      [sourceText('timetable.requires_the_local_project_service_missed_runs'),deskMessage('timetable.requires_the_local_project_service_missed_runs')],
      [sourceText('timetable.paused_resuming_starts_at_the_next_future'),deskMessage('timetable.paused_resuming_starts_at_the_next_future')],
      [sourceText('timetable.future_runs_paused_active_turns_continue'),deskMessage('timetable.future_runs_paused_active_turns_continue')],
      [sourceText('timetable.future_runs_paused_manually'),deskMessage('timetable.future_runs_paused_manually')],
      [sourceText('timetable.manual_run_ended_recurring_runs_remain_paused'),deskMessage('timetable.manual_run_ended_recurring_runs_remain_paused')],
      [sourceText('timetable.paused'),deskMessage('timetable.paused')],
      [sourceText('timetable.canceled_no_more_runs'),deskMessage('timetable.canceled_no_more_runs')],
      [sourceText('timetable.run_requested_waiting_for_the_project_service'),deskMessage('timetable.run_requested_waiting_for_the_project_service')],
      [sourceText('timetable.reserved_waiting_for_delivery_confirmation'),deskMessage('timetable.reserved_waiting_for_delivery_confirmation')],
      [sourceText('timetable.awaiting_delivery_confirmation_the_request_will_not'),deskMessage('timetable.awaiting_delivery_confirmation_the_request_will_not')],
      [sourceText('timetable.sent_waiting_for_the_turn_to_finish'),deskMessage('timetable.sent_waiting_for_the_turn_to_finish')],
      [sourceText('timetable.paused_verify_the_previous_delivery_in_the'),deskMessage('timetable.paused_verify_the_previous_delivery_in_the')],
      [sourceText('timetable.paused_due_to_a_blocked_run_check'),deskMessage('timetable.paused_due_to_a_blocked_run_check')],
      [sourceText('timetable.run_limit_reached_automatic_runs_have_stopped'),deskMessage('timetable.run_limit_reached_automatic_runs_have_stopped')],
      [sourceText('timetable.schedule_ended'),deskMessage('timetable.schedule_ended')],
      [sourceText('timetable.coordinator_transferred_review_the_schedule'),deskMessage('timetable.coordinator_transferred_review_the_schedule')],
      [sourceText('timetable.service_restarted_pending_manual_runs_paused'),deskMessage('timetable.service_restarted_pending_manual_runs_paused')],
      [sourceText('timetable.paused_after_service_restart_verify_the_last'),deskMessage('timetable.paused_after_service_restart_verify_the_last')],
      [sourceText('timetable.thread_busy_checking_again_in_15_seconds'),deskMessage('timetable.thread_busy_checking_again_in_15_seconds')],
      [sourceText('timetable.out_of_quota_waiting_for_codex_to'),deskMessage('timetable.out_of_quota_waiting_for_codex_to')],
      [sourceText('timetable.out_of_quota_check_manually'),deskMessage('timetable.out_of_quota_check_manually')],
      [sourceText('timetable.sent_to_the_linked_thread'),deskMessage('timetable.sent_to_the_linked_thread')],[sourceText('timetable.sent_to_the_new_thread'),deskMessage('timetable.sent_to_the_new_thread')],
      [sourceText('timetable.not_sent_check_project_status_concurrency_and'),deskMessage('timetable.not_sent_check_project_status_concurrency_and')],
      [sourceText('timetable.delivery_unverified_no_automatic_resend'),deskMessage('timetable.delivery_unverified_no_automatic_resend')],
      [sourceText('timetable.not_sent_check_thread_availability_the_previous'),deskMessage('timetable.not_sent_check_thread_availability_the_previous')],
      [sourceText('timetable.turn_completed'),deskMessage('timetable.turn_completed')],[sourceText('timetable.turn_stopped'),deskMessage('timetable.turn_stopped')],[sourceText('timetable.turn_failed'),deskMessage('timetable.turn_failed')],
      [sourceText('timetable.result_unverified_no_automatic_resend'),deskMessage('timetable.result_unverified_no_automatic_resend')]
    ])
  })
  const systemText=s=>(messages.get(s)??deskContext.systemText(s))
  const name=t=>'#'+t.id+' · '+t.title
  const address=w=>w.label+' · '+w.id.slice(-6)
  function destination(j){
    if(fresh(j))return modes.new
    const w=worker(task(j.task))
    return w&&w.id===j.thread&&!w.nativeArchived&&!w.unavailable?address(w):deskMessage('timetable.link_unavailable')
  }
  function allowance(j){
    if(!Number.isSafeInteger(j.used)||!Number.isSafeInteger(j.limit)||j.used<0||j.limit<j.used)return deskMessage('attention.unverified')
    return j.used+' / '+j.limit+' · '+deskMessage('run.remaining',{n:j.limit-j.used})
  }
  const info=text=>el('div','tt-info',text)
  const label=(key,value)=>el('div','tt-pair',el('span','',key),el('span','',value))
  const status=(state,names=states)=>el('span','tt-state tt-'+state,names[state]||state)
  const policy=()=>el('div','tt-policy',icon('info'),el('span','',deskMessage('timetable.schedules_use_the_local_service_even_with')))
  function date(value,zone){
    if(value==null)return '—'
    if(!zone)return deskMessage('timetable.time_unavailable')
    const d=/^\d+$/.test(value)?new Date(Number(value)*1000):new Date(value.replace(' ','T')+'Z')
    try{
      return new Intl.DateTimeFormat('en-US',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',
        hourCycle:'h23',hour:'2-digit',minute:'2-digit',timeZoneName:'shortOffset'}).format(d)
    }catch{return deskMessage('timetable.time_unavailable')}
  }
  function defaultStart(){
    const d=new Date(Date.now()+3600000)
    const two=n=>String(n).padStart(2,'0')
    return d.getFullYear()+'-'+two(d.getMonth()+1)+'-'+two(d.getDate())+'T'+two(d.getHours())+':'+two(d.getMinutes())
  }
  const shell=el('div','tt-shell'),question=el('div','tt-question')
  question.hidden=true
  const modal=el('dialog','',shell,question)
  modal.id='desk-calendar'
  deskOnLanguage(()=>modal.setAttribute('aria-label',deskMessage('settings.scheduled_tasks')))
  document.body.append(modal)
  let view,busy=false,dismiss
  function close(force=false){
    function finish(){
      dismiss?.();view=null;busy=false
      shell.inert=false;shell.replaceChildren();modal.close()
    }
    if(force)finish()
    else leave(finish)
  }
  function leave(next){
    if(busy||dismiss)return
    if(!view?.dirty?.())return next()
    const focus=document.activeElement
    dismiss=()=>{
      dismiss=null;question.hidden=true;question.replaceChildren()
      shell.inert=false;focus?.focus()
    }
    const stay=btn('action',dismiss,deskMessage('context-window.keep_editing'))
    question.replaceChildren(el('div','',deskMessage('timetable.discard_unsaved_changes_to_this_schedule')),
      el('div','line',grow(),stay,btn('primary danger',()=>{dismiss();next()},deskMessage('pulls.discard_changes_2'))))
    shell.inert=true;question.hidden=false;stay.focus()
  }
  modal.oncancel=e=>{
    e.preventDefault()
    if(dismiss)dismiss()
    else if(!busy)(view.back||close)()
  }
  function show({title,back,content,tools,controls,dirty,guard,jobId,update}){
    const head=el('div','line tt-head',back?compactIcon('back',deskMessage('activity.back'),back):icon('calendar'),
      el('strong','',title),grow(),tools,compactIcon('close',deskMessage('timetable.close_schedules'),()=>close()))
    const body=el('div','tt-body',content)
    const feedback=el('div','tt-feedback')
    feedback.setAttribute('role','status')
    const bar=el('div','tt-actions',...(controls||[]))
    view={back,body,feedback,bar,dirty,guard,jobId,update}
    shell.replaceChildren(head,body,feedback,bar)
    if(!modal.open)modal.showModal()
    validate()
  }
  function tell(message,error=false){
    view.feedback.classList.toggle('tt-error',error)
    view.feedback.textContent=message
  }
  function validate(){
    if(!view.guard)return true
    const problem=canEdit()?view.guard():deskMessage('timetable.view_only_the_coordinator_manages_schedules')
    if(problem||view.problem)tell(problem,!!problem)
    view.problem=problem
    view.bar.lastElementChild.disabled=!!problem
    return !problem
  }
  function open(id){
    if(!data?.operations||data.setup)return
    leave(()=>lookup(id)?details(id):list())
  }
  function sync(){
    if(!modal.open||busy||dismiss)return
    if(!data?.operations||data.setup)return close(true)
    if(view.guard){validate();return}
    if(view.update&&view.signature!==signature(view.jobId)){
      const top=view.body.scrollTop
      view.update()
      view.body.scrollTop=top
    }
  }
  function signature(id){
    const items=id?[lookup(id)]:jobs()
    return JSON.stringify([projectKey(),canEdit(),data.operations?.used,data.operations?.cap,data.workerDefault,items.map(j=>j&&[j,task(j.task)?.title,destination(j),
      id&&j.history?.map(item=>historyLink(item)?.label)])])
  }
  function list(){
    const all=jobs()
    const add=btn('primary',()=>edit(),icon('plus'),el('span','',deskMessage('timetable.new_schedule')))
    add.title=deskMessage('timetable.new_schedule')
    add.setAttribute('aria-label',add.title)
    const content=el('div','')
    if(!canEdit())content.append(info(dispatchOff()?deskMessage('timetable.dispatch_is_off_schedules_remain_paused'):projectLocked()?deskMessage('timetable.resume_the_project_to_manage_schedules'):deskMessage('timetable.view_only_the_coordinator_manages_scheduled_tasks')))
    if(!all.length)content.append(el('div','tt-empty',icon('calendar'),el('b','',deskMessage('timetable.no_scheduled_tasks'))))
    const finished=j=>j.state==='cancelled'||j.state==='finished'
    for(const past of [false,true]){
      const entries=all.filter(j=>finished(j)===past)
      if(!entries.length)continue
      content.append(el('div','tt-subtitle',(past?deskMessage('timetable.ended'):deskMessage('timetable.current_schedules'))+' · '+entries.length))
      for(const j of entries){
        const next=j.state==='pending'?deskMessage('timetable.run_now_requested'):j.catchUp?
          deskMessage('timetable.one_run_due'):j.recheck?deskMessage('timetable.awaiting_recheck'):
          j.enabled&&j.next?deskMessage('timetable.next')+date(j.next,j.zone):''
        content.append(btn('tt-item',()=>details(j.id),icon(past?'history':'calendar'),
          el('span','tt-item-body',el('span','line',el('b','',j.title),grow(),status(j.state)),
            el('small','',[periods[j.interval],next,j.zone].filter(Boolean).join(' · ')),
            el('small','',(fresh(j)?'':'#'+j.task+' · ')+destination(j)),
            el('small','',deskMessage('timetable.total_runs')+' · '+allowance(j))),icon('next')))
      }
    }
    content.append(policy())
    show({title:deskMessage('settings.scheduled_tasks'),content,tools:canEdit()?add:null,update:list})
    view.signature=signature()
  }
  function upcoming(j){
    if(!Array.isArray(j.upcoming))return label(deskMessage('timetable.next_trigger'),j.state==='pending'?
      deskMessage('timetable.request_run_now'):j.enabled&&j.next?date(j.next,j.zone):deskMessage('timetable.no_automatic_runs'))
    const section=el('section','tt-upcoming')
    if(j.calendarUnavailable){
      section.append(info(deskMessage('timetable.check_the_start_time_and_time_zone')))
      return section
    }
    if(j.state==='pending')section.append(info(deskMessage('timetable.run_now_uses_one_run_and_is')))
    else if(j.catchUp)section.append(info(deskMessage('timetable.one_run_is_due_missed_dates_are')))
    else if(j.recheck)section.append(info(deskMessage('timetable.one_run_awaits_a_recheck_at')+date(j.next,j.zone)))
    if(j.upcoming.length){
      const times=el('ol','tt-times')
      for(const stamp of j.upcoming.slice(0,3)){
        const at=el('time','',date(stamp,j.zone))
        at.dateTime=new Date(stamp*1000).toISOString()
        times.append(el('li','',at))
      }
      section.append(el('strong','',deskMessage('timetable.upcoming_triggers')),times)
      if(['pending','running'].includes(j.state)||j.catchUp||j.recheck)
        section.append(info(deskMessage('timetable.after_this_run_finishes_the_original_schedule')))
    }else if(j.state==='paused')section.append(info(deskMessage('timetable.paused_preview_resuming_to_see_future_dates')))
    else section.append(info(deskMessage('timetable.no_further_automatic_triggers')))
    return section
  }
  function facts(j,warned=false){
    const t=task(j.task),o=data.operations
    const slots=Number.isSafeInteger(o?.used)&&Number.isSafeInteger(o?.cap)?o.used+' / '+o.cap:deskMessage('attention.unverified')
    return el('div','tt-facts',el('div','tt-title',j.title),
      label(deskMessage('timetable.run_mode'),modeName(j)),
      label(deskMessage('start.write_scope'),j.scopeChanged?scopeChanged:fresh(j)||warned?readOnly:scopeText(j.writePaths)),
      ...(fresh(j)?[
        label(deskMessage('timetable.current_defaults'),modelSummary(Object.hasOwn(j,'workerDefault')?j.workerDefault:data.workerDefault)),
        info(newPolicy)
      ]:[
        label(deskMessage('collab.linked_task'),t?name(t):deskMessage('collab.task')+j.task),
        label(deskMessage('timetable.target_thread'),destination(j))
      ]),
      label(deskMessage('timetable.schedule'),periods[j.interval]+' · '+j.start.replace('T',' ')),
      calendarHint[j.interval]?info(calendarHint[j.interval]):null,
      label(deskMessage('timetable.time_zone'),j.zone||deskMessage('attention.unverified')),
      label(deskMessage('timetable.total_runs'),allowance(j)),
      label(deskMessage('run.slots'),slots),
      upcoming(j),
      el('div','tt-subtitle',deskMessage('timetable.instructions')),el('pre','',j.prompt||deskMessage('timetable.content_unavailable')))
  }
  // Never substitute the schedule's current destination for a historical run.
  function historyLink(item){
    const t=task(item.task)
    if(!item.thread||!t||data.unverified||t.unavailable||t.archived||t.thread!==item.thread)return
    return data.workers.find(w=>w.id===item.thread&&!w.archived)
  }
  function historyTarget(id,item){
    const w=historyLink(item)
    const parts=[modeName(item)]
    if(item.task)parts.push(deskMessage('collab.task')+item.task)
    if(w)parts.push(address(w))
    const row=el('div','tt-run',el('small','',parts.join(' · ')))
    if(!w){
      if(item.task||item.thread)row.append(info(deskMessage('timetable.link_unavailable_or_not_yet_verified')))
      return row
    }
    function go(key){
      const current=lookup(id)?.history?.find(row=>row.id===item.id)
      if(!current||current.task!==item.task||current.thread!==item.thread||!historyLink(current))
        return tell(deskMessage('timetable.run_link_changed_refresh_to_check'),true)
      close(true)
      switchTo(key+'s',true)
      visit({[key]:item[key]})
    }
    row.append(el('div','tt-links',btn('link',()=>go('task'),deskMessage('results.view_task')),
      btn('link',()=>go('thread'),deskMessage('timetable.view_thread'),icon('next'))))
    return row
  }
  function details(id){
    const j=lookup(id)
    if(!j)return list()
    const controls=[],locked=['pending','running'].includes(j.state)
    const target=fresh(j)||!!j.thread&&worker(task(j.task))?.id===j.thread
    const content=el('div','',facts(j))
    if(j.notes)content.append(info(systemText(j.notes)))
    if(!target)content.append(info(deskMessage('timetable.check_the_unfinished_task_and_its_linked')))
    if(j.state==='uncertain')content.append(info(deskMessage('timetable.last_delivery_is_unverified_check_the_original')))
    else if(j.used>=j.limit&&!locked&&j.state!=='cancelled')content.append(info(deskMessage('guide.scheduleLimit')))
    const history=j.history||[]
    content.append(history.length?el('div','tt-subtitle',deskMessage('timetable.recent_runs')+history.length):
      info(deskMessage('timetable.no_runs_yet')))
    for(const item of history){
      content.append(el('div','tt-history',el('div','line',status(item.status,results),grow(),el('small','',date(item.utc,j.zone))),
        historyTarget(id,item),item.note?el('div','',systemText(item.note)):null,item.turn?el('small','',deskMessage('context-window.turn')+item.turn):null))
    }
    if(canEdit()&&j.state!=='cancelled'){
      const add=(action,cls='action')=>controls.push(btn(cls,()=>preview({action,id,revision:j.revision},()=>details(id),j),verbs[action]))
      if(!locked)controls.push(btn('action',()=>edit(j),deskMessage('timetable.edit_schedule')))
      const ready=!locked&&j.state!=='finished'&&j.used<j.limit&&target&&!j.scopeChanged
      if(j.enabled||j.state==='pending')add('pause')
      else if(ready)add('resume')
      if(ready)add('now','primary')
      add('cancel','link danger-text')
    }
    content.append(policy())
    show({title:deskMessage('timetable.schedule_details'),tools:status(j.state),back:list,content,controls,jobId:id,update:()=>details(id)})
    view.signature=signature(id)
  }

  function select(name,options,value){
    const field=el('select','')
    field.setAttribute('aria-label',name)
    for(const [key,title] of options)field.add(new Option(title,key))
    field.value=String(value)
    return field
  }
  function edit(job){
    const choices=targets().map(t=>({id:t.id,thread:t.thread,label:name(t)+' · '+address(worker(t))}))
    const use=choices.find(c=>c.id===job?.task&&c.thread===job?.thread)
    const newThread=el('input',''),reuse=el('input','')
    Object.assign(newThread,{type:'radio',name:'tt-mode',value:'new',checked:!job||fresh(job)})
    Object.assign(reuse,{type:'radio',name:'tt-mode',value:'reuse',checked:!newThread.checked,disabled:!choices.length&&newThread.checked})
    const mode=el('fieldset','tt-mode',el('legend','',deskMessage('timetable.run_mode')),
      el('div','tt-fields',el('label','',newThread,modes.new),el('label','',reuse,modes.reuse)))
    const unavailable=deskMessage('timetable.no_reusable_threads_first_link_an_unfinished')
    const taskId=select(deskMessage('collab.linked_task'),[['',deskMessage('timetable.select_a_task_and_thread')],...choices.map(c=>[c.id,c.label])],
      use?.id||(!job&&choices.length===1?choices[0].id:''))
    const link=el('label','',deskMessage('collab.linked_task'),taskId)
    const title=input('input',120,deskMessage('timetable.e_g_review_the_delivery_checklist_weekly'))
    const prompt=input('textarea',4000,deskMessage('timetable.full_instructions_sent_on_each_run'))
    title.value=job?.title||'';prompt.value=job?.prompt||'';prompt.rows=5
    const counter=el('small','tt-count')
    prompt.oninput=()=>counter.textContent=prompt.value.length.toLocaleString(deskFormat())+' / '+(4000).toLocaleString(deskFormat())
    prompt.oninput()
    const target=info(''),scope=info('')
    const selected=()=>choices.find(c=>c.id===Number(taskId.value))
    newThread.onchange=reuse.onchange=taskId.onchange=()=>{
      const row=selected()
      link.hidden=taskId.disabled=newThread.checked||!choices.length
      target.textContent=newThread.checked?newPolicy:!choices.length?unavailable:row?row.label:deskMessage('timetable.only_unfinished_tasks_linked_to_unresolved_threads')
      validate()
    }
    const interval=select(deskMessage('timetable.repeat'),Object.entries(periods),job?.interval||'once')
    const start=el('input','')
    start.type='datetime-local';start.step='60';start.required=true
    start.value=job?.start||defaultStart()
    const zone=input('input',128,deskMessage('timetable.e_g_america_new_york'))
    zone.value=job?.zone||local;zone.setAttribute('list','tt-zones')
    zone.spellcheck=false
    const zones=el('datalist','')
    zones.id='tt-zones'
    const options=Intl.supportedValuesOf?.('timeZone')||['America/New_York','Asia/Shanghai','Asia/Tokyo','Europe/London']
    for(const z of new Set([local,'UTC',...options]))zones.append(new Option(z,z))
    const limit=el('input','')
    const used=job?.used||0
    Object.assign(limit,{type:'number',required:true,min:String(used+1),max:'1000',step:'1'})
    let repeatLimit=job?.limit>used&&job.interval!=='once'?job.limit:Math.max(used+1,3)
    const timing=info('')
    function schedule(){
      const once=interval.value==='once'
      limit.disabled=once
      limit.value=String(once?1:repeatLimit)
      timing.textContent=[calendarHint[interval.value],
        ['monthly','quarterly','yearly'].includes(interval.value)?deskMessage('timetable.short_months_use_their_last_day_later'):null,
        deskMessage('timetable.enter_local_time_in_the_selected_zone'),
        deskMessage('timetable.preview_the_schedule_to_check_up_to')].filter(Boolean).join(' ')
    }
    interval.onchange=schedule
    limit.oninput=()=>{if(!limit.disabled)repeatLimit=limit.value}
    schedule()
    const enabled=el('input','')
    enabled.type='checkbox';enabled.checked=true
    const content=el('div','tt-form',el('label','',deskMessage('timetable.schedule_name'),title),mode,link,target,
      reuse.disabled?info(unavailable):null,scope,
      el('label','',deskMessage('timetable.instructions'),prompt),counter,
      el('div','tt-fields',el('label','',deskMessage('timetable.repeat'),interval),el('label','',deskMessage('timetable.run_limit'),limit)),
      info(used?deskMessage('timetable.this_schedule_has_used')+used+deskMessage('timetable.runs_editing_keeps_the_count'):deskMessage('timetable.run_now_also_counts_toward_the_limit')),
      el('label','',deskMessage('timetable.start_time'),start),el('label','',deskMessage('timetable.time_zone_iana'),zone),zones,timing,
      job?info(job.enabled?deskMessage('timetable.continue_on_schedule_after_saving'):deskMessage('timetable.save_paused_automatic_runs_begin_when_you')):
        el('label','tt-enable',enabled,deskMessage('timetable.enable_after_saving')),policy())
    function payload(){
      return {action:'save',...(job?{id:job.id,revision:job.revision}:{enabled:enabled.checked}),
        mode:newThread.checked?'new':'reuse',task:newThread.checked?null:Number(taskId.value),title:title.value.trim(),prompt:prompt.value.trim(),
        interval:interval.value,start:start.value,zone:zone.value.trim(),limit:Number(limit.value)}
    }
    const baseline=JSON.stringify(payload())
    const dirty=()=>JSON.stringify(payload())!==baseline
    const guard=()=>{
      const row=selected()
      scope.textContent=newThread.checked?readOnly:row?scopeText(pathsFor(row.id)):''
      if(job&&lookup(job.id)?.revision!==job.revision)return deskMessage('timetable.schedule_changed_recheck_the_details')
      if(!newThread.checked){
        if(!choices.length)return deskMessage('timetable.choose_a_new_thread_each_run_or')
        if(row&&worker(task(row.id))?.id!==row.thread)return deskMessage('timetable.the_linked_thread_changed_select_the_task')
      }
      return ''
    }
    function check(){
      for(const [field,text] of [[title,deskMessage('timetable.enter_a_schedule_name')],[taskId,deskMessage('timetable.select_a_task_and_thread_2')],[prompt,deskMessage('timetable.enter_instructions')],
          [start,deskMessage('timetable.enter_a_complete_start_time')],[zone,deskMessage('timetable.enter_an_iana_time_zone')]]){
        if(!field.disabled&&!field.value.trim()){field.focus();return tell(text,true)}
      }
      const req=payload()
      if(!Number.isInteger(req.limit)||req.limit<=used||req.limit>1000){
        limit.focus()
        return tell(used?deskMessage('timetable.set_a_limit_above_the_number_of'):deskMessage('timetable.enter_a_whole_number_from_1_to'),true)
      }
      if(!validate())return
      if(!fresh(req))req.expectedThread=selected().thread
      preview(req,draw,job,()=>{
        // Keep form values, discard the former thread and obtain a new preview.
        newThread.checked=true;reuse.checked=false
        draw()
        check()
      })
    }
    function draw(){
      const back=()=>leave(()=>job?details(job.id):list())
      show({title:job?deskMessage('timetable.edit_schedule'):deskMessage('timetable.new_schedule'),content,back,dirty,guard,controls:[
        btn('action',back,deskMessage('shell.cancel')),btn('primary',check,deskMessage('timetable.preview_schedule'))]})
      taskId.onchange()
    }
    draw()
  }

  async function request(op,payload,done){
    if(!canEdit()||busy||!validate())return
    const page=view,commit=op==='schedule-edit'
    busy=shell.inert=true
    tell(commit?deskMessage('timetable.submitting'):deskMessage('timetable.checking_task_time_and_run_requirements'))
    try{
      const result=await api(op,payload)
      if(commit)await refresh(false,true)
      if(view!==page||!modal.open)return
      busy=shell.inert=false
      done(result)
    }catch(e){
      if(view!==page||!modal.open)return
      busy=shell.inert=false
      if(commit&&!e.httpStatus){
        page.bar.inert=true
        tell(deskMessage('timetable.submission_unverified_refresh_and_check_the_run'),true)
      }else tell(systemText(e.message),true)
    }
  }
  function preview(req,back,job,independent){
    const dirty=view.dirty,owner=projectKey()
    request('schedule-preview',req,plan=>{
      const {action,id,revision}=req
      const saving=action==='save'
      const submit=saving?(job?deskMessage('start.confirm_save'):deskMessage('start.confirm_creation')):deskMessage('lifecycle.confirm')+verbs[action]
      const changes={
        save:plan.enabled?deskMessage('timetable.at_the_next_trigger_the_schedule_will'):deskMessage('timetable.this_schedule_will_be_saved_paused'),
        pause:deskMessage('timetable.pausing_stops_new_deliveries_active_turns_keep'),
        resume:deskMessage('timetable.resume_automatic_runs_and_skip_missed_ones'),
        now:deskMessage('timetable.request_a_live_turn_now_this_counts'),
        cancel:deskMessage('timetable.cancellation_is_permanent_history_and_active_turns')
      }
      const caution=!fresh(plan)&&plan.readOnly===true&&!plan.scopeChanged&&['save','resume','now'].includes(action)
      const summary=el('div','tt-summary',changes[action])
      if(caution){
        const switchMode=btn('link',()=>{
          if(busy||!validate())return
          if(saving)independent()
          else edit(lookup(id))
        },saving?deskMessage('timetable.preview_with_a_new_thread_each_run'):deskMessage('timetable.edit_schedule'))
        summary.append(el('div','tt-reuse',el('strong','',reuseRisk),
          deskMessage('timetable.to_keep_editing_files_in_that_thread'),
          switchMode))
      }
      const content=el('div','',summary)
      if(job?.state==='uncertain'&&['resume','now'].includes(action))content.append(
        el('div','tt-error',deskMessage('timetable.last_result_unverified_check_the_original_conversation')))
      if(['save','resume','now'].includes(action))content.append(policy())
      content.append(facts(plan,caution))
      function guard(){
        if(owner!==projectKey())return deskMessage('timetable.schedule_updated_go_back_and_preview_again')
        const current=id?lookup(id):null
        if(id&&(!current||current.revision!==revision))return deskMessage('timetable.schedule_updated_go_back_and_preview_again')
        if(!['pause','cancel'].includes(action)){
          if(fresh(plan)!==fresh(saving?req:current))return deskMessage('timetable.run_mode_changed_go_back_and_preview')
          if(fresh(plan))return plan.workerDefault!==undefined&&sameDefault(plan.workerDefault,data.workerDefault)?'':reviewDefaults
          if(plan.scopeChanged||JSON.stringify(plan.writePaths||[])!==JSON.stringify(pathsFor(plan.task)))return scopeChanged
          const w=worker(task(plan.task))
          if(!w||w.id!==plan.thread)return deskMessage('timetable.task_or_thread_changed_check_again')
        }
        return ''
      }
      function confirm(){
        const payload={...req}
        if(fresh(plan)&&['save','resume','now'].includes(action))payload.expectedWorkerDefault=plan.workerDefault
        if(plan.writePaths&&['save','resume','now'].includes(action))payload.expectedWritePaths=plan.writePaths
        if(saving&&!fresh(plan))Object.assign(payload,{expectedThread:plan.thread,expectedBinding:plan.binding})
        if(saving||action==='resume')payload.expectedNext=plan.next
        if(Array.isArray(plan.upcoming)&&(saving||action==='resume'||action==='now'))payload.expectedUpcoming=plan.upcoming
        request('schedule-edit',payload,result=>{
          details(result.id??id)
          tell(action==='now'?deskMessage('timetable.run_requested_check_the_run_history_for'):saving?deskMessage('timetable.schedule_saved'):deskMessage('timetable.schedule_updated'))
        })
      }
      show({title:saving?deskMessage('timetable.review_schedule'):verbs[action],back,content,guard,dirty,
        controls:[btn('action',back,saving?deskMessage('context-window.back_to_edit'):deskMessage('activity.back')),btn(action==='cancel'?'primary danger':'primary',confirm,submit)]})
    })
  }
  sync()
  return {open,close,isOpen:()=>modal.open,sync}
})()
