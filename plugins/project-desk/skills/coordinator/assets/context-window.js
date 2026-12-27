'use strict'

const deskContext=(()=>{
  let heading,transferName
  deskOnLanguage(()=>{
    heading=deskMessage('context-window.context_window')
    transferName=deskMessage('context-window.hand_off_to_a_new_thread')
  })
  const head=el('div','line cw-head'),body=el('div','cw-body'),status=el('div','cw-status'),foot=el('div','cw-foot')
  const box=el('dialog','',head,body,status,foot)
  box.id='desk-context-window'
  status.setAttribute('role','status')
  document.body.append(box)
  let generation=0,current='',timer,busy=false,editing=null,discard=null
  const title=t=>el('div','cw-heading',t)
  const hint=t=>el('div','cw-hint',t)
  const row=(...parts)=>el('div','line cw-row',...parts)
  const group=(...parts)=>el('section','cw-group',...parts)
  const worker=id=>data?.workers.find(w=>w.id===id&&!w.unavailable&&!w.archived)
  const coordinator=id=>id===data?.coordinator
  const display=id=>coordinator(id)?deskMessage('activity.coordinator'):worker(id)?.label||deskMessage('context-window.unavailable_thread')
  const member=id=>id&&(coordinator(id)||worker(id))
  const editor=()=>data?.settings?.canEdit===true
  const writable=()=>editor()&&!projectLocked()
  const available=()=>writable()&&!dispatchOff()
  const policy=()=>data?.contextInfo||{threads:{},remind:75,limit:null,revision:0}
  const role=id=>coordinator(id)?'coordinator':'worker'
  const resolved=id=>({...policy(),...policy()[role(id)]})
  const tasks=id=>data.tasks.filter(t=>t.thread===id&&!t.archived&&['working','waiting','queued'].includes(t.state))
  const related=id=>(data.successors||[]).filter(s=>s.source===id||s.target===id)
  const ongoing=s=>['pending','unknown'].includes(s.state)
  const verified=s=>!!worker(s.source)&&!!worker(s.target)
  const format=n=>Number.isFinite(n)?n.toLocaleString(deskFormat()):'—'
  const tokenCount=n=>Number.isFinite(n)?deskPlural('count.tokens',n):deskMessage('count.tokens.other',{n:'—'})
  const usable=p=>Number.isFinite(p?.used)&&p.used>0&&Number.isFinite(p.window)&&p.window>0&&!!p.utc
  const ratio=p=>usable(p)&&!p.stale?Math.floor(p.used*100/p.window)+'%':null
  // Translate only known system messages. Labels, ownership notes and the
  // exact brief sent to the successor always stay verbatim.
  let systemMessages
  deskOnLanguage(()=>{
    systemMessages=new Map([
      [sourceText('context_window.compacted_in_codex'),deskMessage('context_window.compacted_in_codex')],
      [sourceText('context_window.compaction_recorded_in_a_codex_turn'),deskMessage('context_window.compaction_recorded_in_a_codex_turn')],
      [sourceText('context_window.automatic_compaction'),deskMessage('context_window.automatic_compaction')],
      [sourceText('context_window.waiting_for_codex_to_compact'),deskMessage('context_window.waiting_for_codex_to_compact')],
      [sourceText('context_window.compaction_confirmed'),deskMessage('context_window.compaction_confirmed')],
      [sourceText('context_window.compaction_failed_no_retry_sent'),deskMessage('context_window.compaction_failed_no_retry_sent')],
      [sourceText('context-window.compaction_interrupted'),deskMessage('context-window.compaction_interrupted')],
      [sourceText('context_window.compaction_unverified_no_retry_sent'),deskMessage('context_window.compaction_unverified_no_retry_sent')],
      [sourceText('context_window.the_desktop_controls_this_thread_no_compaction'),deskMessage('context_window.the_desktop_controls_this_thread_no_compaction')],
      [sourceText('context_window.could_not_connect_no_compaction_was_submitted'),deskMessage('context_window.could_not_connect_no_compaction_was_submitted')],
      [sourceText('context_window.restore_and_resume_the_archived_project_first'),deskMessage('context_window.restore_and_resume_the_archived_project_first')],
      [sourceText('context_window.resume_the_project_first'),deskMessage('context_window.resume_the_project_first')],
      [sourceText('context_window.dispatch_is_off_you_can_view_and'),deskMessage('context_window.dispatch_is_off_you_can_view_and')],
      [sourceText('context_window.the_main_chat_or_target_thread_could'),deskMessage('context_window.the_main_chat_or_target_thread_could')],
      [sourceText('context_window.conversation_is_outside_this_project'),deskMessage('context_window.conversation_is_outside_this_project')],
      [sourceText('context_window.main_chat_could_not_be_verified'),deskMessage('context_window.main_chat_could_not_be_verified')],
      [sourceText('context_window.check_the_first_message_in_the_original'),deskMessage('context_window.check_the_first_message_in_the_original')],
      [sourceText('context_window.open_overview_as_the_current_coordinator_to'),deskMessage('context_window.open_overview_as_the_current_coordinator_to')],
      [sourceText('context_window.this_first_message_id_is_invalid_or'),deskMessage('context_window.this_first_message_id_is_invalid_or')],
      [sourceText('context_window.check_the_first_message_thread_ownership_and'),deskMessage('context_window.check_the_first_message_thread_ownership_and')],
      [sourceText('context_window.enter_a_single_line_thread_name_of'),deskMessage('context_window.enter_a_single_line_thread_name_of')],
      [sourceText('context_window.reopen_the_thread_first'),deskMessage('context_window.reopen_the_thread_first')],
      [sourceText('context_window.check_the_original_thread_and_queued_messages'),deskMessage('context_window.check_the_original_thread_and_queued_messages')],
      [sourceText('context_window.a_scheduled_operation_is_unconfirmed_check_the'),deskMessage('context_window.a_scheduled_operation_is_unconfirmed_check_the')],
      [sourceText('context_window.the_project_coordinator_could_not_be_verified'),deskMessage('context_window.the_project_coordinator_could_not_be_verified')],
      [sourceText('context_window.the_project_coordinator_could_not_be_verified_2'),deskMessage('context_window.the_project_coordinator_could_not_be_verified_2')],
      [sourceText('context_window.the_native_project_id_could_not_be'),deskMessage('context_window.the_native_project_id_could_not_be')],
      [sourceText('context_window.the_project_thread_list_changed_refresh_to'),deskMessage('context_window.the_project_thread_list_changed_refresh_to')],
      [sourceText('context_window.project_threads_could_not_be_verified_check'),deskMessage('context_window.project_threads_could_not_be_verified_check')],
      [sourceText('context_window.check_the_newly_created_worker_thread'),deskMessage('context_window.check_the_newly_created_worker_thread')],
      [sourceText('context_window.this_thread_could_not_be_verified_in'),deskMessage('context_window.this_thread_could_not_be_verified_in')],
      [sourceText('sidechat.complete_or_cancel_the_handoff_first'),deskMessage('context_window.confirm_or_cancel_the_pending_handoff_first')],
      [sourceText('context_window.unlink_this_task_from_its_current_thread'),deskMessage('context_window.unlink_this_task_from_its_current_thread')],
      [sourceText('context_window.check_the_form_and_try_again'),deskMessage('context_window.check_the_form_and_try_again')],
      [sourceText('context_window.stop_the_current_turn_or_wait_for'),deskMessage('context_window.stop_the_current_turn_or_wait_for')],
      [sourceText('context_window.the_task_changed_refresh_and_try_again'),deskMessage('context_window.the_task_changed_refresh_and_try_again')],
      [sourceText('context_window.the_thread_changed_refresh_and_try_again'),deskMessage('context_window.the_thread_changed_refresh_and_try_again')],
      [sourceText('sidechat.all_project_slots_are_occupied_try_again'),deskMessage('context_window.all_project_slots_are_occupied_wait_for')],
      [sourceText('context_window.all_project_slots_are_occupied'),deskMessage('context_window.all_project_slots_are_occupied')],
      [sourceText('context_window.this_batch_s_task_limit_is_reached'),deskMessage('context_window.this_batch_s_task_limit_is_reached')],
      [sourceText('context_window.all_project_slots_are_occupied_wait_for_2'),deskMessage('context_window.all_project_slots_are_occupied_wait_for_2')],
      [sourceText('context_window.main_chat_changed'),deskMessage('context_window.main_chat_changed')],
      [sourceText('context_window.reopen_this_thread_first'),deskMessage('context_window.reopen_this_thread_first')],
      [sourceText('context_window.finish_or_cancel_the_handoff_review_first'),deskMessage('context_window.finish_or_cancel_the_handoff_review_first')],
      [sourceText('context_window.resolve_active_turns_or_pending_retries_first'),deskMessage('context_window.resolve_active_turns_or_pending_retries_first')],
      [sourceText('context_window.the_previous_turn_is_still_settling_wait'),deskMessage('context_window.the_previous_turn_is_still_settling_wait')],
      [sourceText('context_window.overview_cannot_control_this_thread_independently'),deskMessage('context_window.overview_cannot_control_this_thread_independently')],
      [sourceText('context_window.this_thread_is_running_or_waiting_for'),deskMessage('context_window.this_thread_is_running_or_waiting_for')],
      [sourceText('context_window.the_thread_or_its_state_changed_refresh'),deskMessage('context_window.the_thread_or_its_state_changed_refresh')],
      [sourceText('context_window.check_the_unfinished_turn_in_the_original'),deskMessage('context_window.check_the_unfinished_turn_in_the_original')],
      [sourceText('context_window.resolve_queued_messages_first'),deskMessage('context_window.resolve_queued_messages_first')],
      [sourceText('context_window.use_a_whole_percentage_from_10_to'),deskMessage('context_window.use_a_whole_percentage_from_10_to')],
      [sourceText('context_window.enter_4_096_to_2_000_000'),deskMessage('context_window.enter_4_096_to_2_000_000')],
      [sourceText('context_window.context_preferences_changed_refresh_before_saving'),deskMessage('context_window.context_preferences_changed_refresh_before_saving')],
      [sourceText('context_window.the_project_configuration_changed_reload_before_saving'),deskMessage('context_window.the_project_configuration_changed_reload_before_saving')],
      [sourceText('context_window.check_the_path_contents_and_permissions_of'),deskMessage('context_window.check_the_path_contents_and_permissions_of')],
      [sourceText('context_window.an_existing_project_value_or_edited_block'),deskMessage('context_window.an_existing_project_value_or_edited_block')],
      [sourceText('context_window.could_not_verify_project_compaction_check_project'),deskMessage('context_window.could_not_verify_project_compaction_check_project')],
      [sourceText('context_window.could_not_back_up_the_project_configuration'),deskMessage('context_window.could_not_back_up_the_project_configuration')],
      [sourceText('context_window.save_unconfirmed_the_previous_project_configuration_was'),deskMessage('context_window.save_unconfirmed_the_previous_project_configuration_was')],
      [sourceText('context_window.the_project_configuration_may_have_changed_no'),deskMessage('context_window.the_project_configuration_may_have_changed_no')],
      [sourceText('context_window.the_handoff_changed_cancel_this_review_and'),deskMessage('context_window.the_handoff_changed_cancel_this_review_and')],
      [sourceText('context_window.review_unverified_the_current_coordinator_stays_in'),deskMessage('context_window.review_unverified_the_current_coordinator_stays_in')],
      [sourceText('context_window.wait_for_both_chats_to_be_idle'),deskMessage('context_window.wait_for_both_chats_to_be_idle')],
      [sourceText('context_window.unable_to_verify_both_chats_in_this'),deskMessage('context_window.unable_to_verify_both_chats_in_this')],
      [sourceText('context_window.unable_to_verify_the_coordinator_s_model'),deskMessage('context_window.unable_to_verify_the_coordinator_s_model')],
      [sourceText('context_window.the_coordinator_provider_changed_choose_a_project'),deskMessage('context_window.the_coordinator_provider_changed_choose_a_project')],
      [sourceText('context_window.work_thread_defaults_changed_preview_the_handoff'),deskMessage('context_window.work_thread_defaults_changed_preview_the_handoff')],
      [sourceText('context_window.work_thread_defaults_changed_refresh_and_confirm'),deskMessage('context_window.work_thread_defaults_changed_refresh_and_confirm')],
      [sourceText('context_window.batch_paused_before_launch_check_model_and'),deskMessage('context_window.batch_paused_before_launch_check_model_and')],
      [sourceText('context_window.the_work_thread_provider_changed_check_your'),deskMessage('context_window.the_work_thread_provider_changed_check_your')],
      [sourceText('context_window.the_default_model_or_effort_is_unavailable'),deskMessage('context_window.the_default_model_or_effort_is_unavailable')],
      [sourceText('context_window.could_not_verify_reasoning_effort_the_first'),deskMessage('context_window.could_not_verify_reasoning_effort_the_first')],
      [sourceText('context_window.the_new_chat_changed_the_first_message'),deskMessage('context_window.the_new_chat_changed_the_first_message')],
      [sourceText('context_window.the_new_chat_returned_a_different_model'),deskMessage('context_window.the_new_chat_returned_a_different_model')],
      [sourceText('context_window.refresh_the_catalog_and_select_an_available'),deskMessage('context_window.refresh_the_catalog_and_select_an_available')],
      [sourceText('context_window.select_a_reasoning_effort_supported_by_this'),deskMessage('context_window.select_a_reasoning_effort_supported_by_this')],
      [sourceText('context_window.confirmation_expired_check_again'),deskMessage('context_window.confirmation_expired_check_again')],
      [sourceText('context_window.project_or_permissions_changed_preview_the_handoff'),deskMessage('context_window.project_or_permissions_changed_preview_the_handoff')],
      [sourceText('context_window.finish_active_queued_or_retrying_turns_first'),deskMessage('context_window.finish_active_queued_or_retrying_turns_first')],
      [sourceText('context_window.confirm_or_cancel_the_worker_handoff_first'),deskMessage('context_window.confirm_or_cancel_the_worker_handoff_first')],
      [sourceText('context_window.check_the_project_defaults_and_role_settings'),deskMessage('context_window.check_the_project_defaults_and_role_settings')],
      [sourceText('context_window.select_one_compaction_method'),deskMessage('context_window.select_one_compaction_method')],
      [sourceText('context_window.use_a_whole_percentage_from_10_to_2'),deskMessage('context_window.use_a_whole_percentage_from_10_to_2')],
      [sourceText('context_window.unable_to_connect_to_the_compaction_service'),deskMessage('context_window.unable_to_connect_to_the_compaction_service')],
      [sourceText('context_window.preview_compaction_again'),deskMessage('context_window.preview_compaction_again')],
      [sourceText('context_window.confirmation_expired_preview_again'),deskMessage('context_window.confirmation_expired_preview_again')],
      [sourceText('context_window.the_thread_changed_or_confirmation_expired_preview'),deskMessage('context_window.the_thread_changed_or_confirmation_expired_preview')],
      [sourceText('context_window.the_original_task_thread_or_handoff_evidence'),deskMessage('context_window.the_original_task_thread_or_handoff_evidence')],
      [sourceText('context_window.handoff_unverified_the_original_owner_remains_and'),deskMessage('context_window.handoff_unverified_the_original_owner_remains_and')],
      [sourceText('context_window.handoff_files_changed_or_cannot_be_read'),deskMessage('context_window.handoff_files_changed_or_cannot_be_read')],
      [sourceText('context_window.a_message_is_being_sent_try_again'),deskMessage('context_window.a_message_is_being_sent_try_again')],
      [sourceText('context_window.could_not_verify_the_thread_or_its'),deskMessage('context_window.could_not_verify_the_thread_or_its')],
      [sourceText('context_window.wait_for_the_scheduled_run_to_finish'),deskMessage('context_window.wait_for_the_scheduled_run_to_finish')],
      [sourceText('context_window.check_the_unfinished_batch_first'),deskMessage('context_window.check_the_unfinished_batch_first')],
      [sourceText('context_window.resolve_active_work_or_cancel_pending_retries'),deskMessage('context_window.resolve_active_work_or_cancel_pending_retries')],
      [sourceText('context_window.auto_fix_in_progress_check_the_result'),deskMessage('context_window.auto_fix_in_progress_check_the_result')],
      [sourceText('context_window.review_and_save_uncommitted_changes_in_the'),deskMessage('context_window.review_and_save_uncommitted_changes_in_the')],
      [sourceText('context_window.select_a_task_owned_by_this_thread'),deskMessage('context_window.select_a_task_owned_by_this_thread')],
      [sourceText('context_window.resolve_the_pending_handoff_decision_or_review'),deskMessage('context_window.resolve_the_pending_handoff_decision_or_review')],
      [sourceText('context_window.the_brief_exceeds_7_000_characters_shorten'),deskMessage('context_window.the_brief_exceeds_7_000_characters_shorten')],
      [sourceText('context_window.another_handoff_review_is_pending'),deskMessage('context_window.another_handoff_review_is_pending')],
      [sourceText('context_window.preview_expired_or_already_confirmed_preview_again'),deskMessage('context_window.preview_expired_or_already_confirmed_preview_again')],
      [sourceText('context_window.stop_the_review_or_wait_for_it'),deskMessage('context_window.stop_the_review_or_wait_for_it')],
      [sourceText('context_window.review_unverified_acceptance_unavailable'),deskMessage('context_window.review_unverified_acceptance_unavailable')],
      [sourceText('context_window.review_unfinished_or_superseded_restart_the_handoff'),deskMessage('context_window.review_unfinished_or_superseded_restart_the_handoff')],
      [sourceText('native.context_window.label'),deskMessage('context-window.missing_reply',{phrase:sourceText('native.context_window.label_2')})],
      [sourceText('context_window.the_task_files_or_project_settings_changed'),deskMessage('context_window.the_task_files_or_project_settings_changed')]
    ])
  })
  const systemText=text=>(systemMessages.get(text)??text)
  const labelState=s=>({
    running:deskMessage('chat.compacting'),completed:deskMessage('context-window.compacted'),failed:deskMessage('context-window.compaction_failed'),
    interrupted:deskMessage('context-window.compaction_interrupted'),lost:deskMessage('context-window.unverified_no_retry_sent'),
    pending:deskMessage('context-window.pending_acceptance'),accepted:deskMessage('context-window.task_ownership_transferred'),
    unknown:deskMessage('context-window.check_handoff_status'),cancelled:deskMessage('context-window.handoff_canceled')
  })[s]||s
  function report(text='',error=false){
    status.textContent=text
    status.classList.toggle('cw-error',error)
  }
  function close(){
    generation++;clearTimeout(timer)
    if(box.open)box.close()
    busy=false;editing=discard=null;current=''
    head.replaceChildren();body.replaceChildren();foot.replaceChildren()
    report()
  }
  function leave(next=close){
    if(busy)return
    if(editing?.()){
      const focus=document.activeElement
      discard=()=>{report();body.inert=foot.inert=head.inert=false;discard=null;focus?.focus()}
      const cancel=btn('action',discard,deskMessage('context-window.keep_editing'))
      status.replaceChildren(deskMessage('context-window.discard_unsaved_changes'),row(cancel,btn('action',next,deskMessage('context-window.discard'))))
      head.inert=body.inert=foot.inert=true
      cancel.focus()
    }else next()
  }
  box.oncancel=e=>{e.preventDefault();discard?discard():leave()}
  box.onkeydown=e=>e.stopPropagation()
  function page(name,id,back,active){
    generation++;clearTimeout(timer)
    openedScope=''
    current=id;busy=false;editing=discard=null
    head.inert=foot.inert=body.inert=false
    head.replaceChildren()
    if(back)head.append(compactIcon('back',deskMessage('activity.back'),()=>leave(back)))
    head.append(el('strong','',name),grow())
    if(!back)head.append(compactIcon('refresh',deskMessage('context-window.refresh_readings'),()=>open(id,active)))
    head.append(compactIcon('close',deskMessage('shell.close'),()=>leave()))
    body.replaceChildren();body.scrollTop=0;foot.replaceChildren();report()
    box.setAttribute('aria-label',name)
    if(!box.open)box.showModal()
  }
  async function run(op,payload,then){
    if(busy)return
    const currentPage=generation
    busy=body.inert=foot.inert=head.inert=true
    report(deskMessage('context-window.checking'))
    try{
      const result=await api(op,payload)
      if(generation!==currentPage)return
      report()
      await then(result)
    }catch(e){
      if(generation!==currentPage)return
      report(e.httpStatus?systemText(e.message):deskMessage('context-window.result_unverified_refresh_to_check_no_retry'),true)
      if(['successor-start','successor-finish','context-apply'].includes(op)){
        foot.replaceChildren(btn('action',async()=>{await refresh(false,true,true);if(generation===currentPage)open(current)},deskMessage('context-window.check_again')))
      }
    }finally{
      if(generation===currentPage)busy=body.inert=foot.inert=head.inert=false
    }
  }
  function update(b){
    const p=policy().threads?.[b.dataset.contextThread]
    b.replaceChildren(icon('idle'),ratio(p)||deskMessage('context-window.context'))
    b.classList.toggle('cw-high',!!(!p?.stale&&(p?.high||p?.handoffDue)))
    b.disabled=!editor()
    b.title=editor()?heading+(ratio(p)?' · '+ratio(p):''):deskMessage('context-window.coordinator_access_required')
    b.setAttribute('aria-label',b.title)
  }
  function button(w){
    const b=btn('link cw-button',()=>open(w.id))
    b.dataset.contextThread=w.id
    update(b)
    return b
  }
  const warned=new Map()
  function sync(){
    if(box.open&&(!editor()||!member(current)||openedScope&&openedScope!==usageScope(current)))close()
    document.querySelectorAll('.cw-button').forEach(update)
    if(!editor())return
    for(const [id,p] of Object.entries(policy().threads||{})){
      const level=p.stale?0:p.handoffDue?2:p.high?1:0
      if(!member(id)||!level){
        if(!member(id)||p.utc&&!p.stale)warned.delete(id)
        continue
      }
      const previous=warned.get(id)||0
      warned.set(id,level)
      if(!box.open&&level>previous)notice(display(id)+' · '+deskMessage('context-window.context_usage_reached')+ratio(p)+
        (p.handoffDue?deskMessage('context-window.consider_a_handoff'):''))
    }
  }
  // Native calls are deliberately separate from the frequent snapshot poll.
  // Request only this board's lead. No turn is started and there is no write.
  let checking=false
  if(typeof window!=='undefined'&&window.setInterval)window.setInterval(async()=>{
    if(checking||document.hidden||!data?.coordinator||!writable()||box.open||!connected||retired)return
    checking=true
    try{await api('context-read',{thread:data.coordinator})}catch{}finally{checking=false}
  },60000)
  const compactLabel=p=>p.percent?deskMessage('context-window.end_of_turn')+p.percent+'%':
    p.limit?tokenCount(p.limit):deskMessage('context-window.codex_default')
  const limitKey='model_auto_compact_token_limit',scopeKey=limitKey+'_scope',pctKey='model_post_turn_compact_threshold_percent'
  let reloadHint,unchecked
  deskOnLanguage(()=>{
    reloadHint=deskMessage('context-window.direct_and_queued_desktop_messages_use_the')
    unchecked=deskMessage('context-window.native_project_settings_unverified_reload_in_project')
  })
  function nativeLabel(v){
    if(!v)return unchecked
    const parts=[]
    if(v[limitKey]!=null)parts.push(tokenCount(v[limitKey])+(v[scopeKey]==='total'?deskMessage('context-window.total'):
      v[scopeKey]==='body_after_prefix'?deskMessage('context-window.after_prefix'):deskMessage('context-window.native_scope')))
    if(v[pctKey]!=null)parts.push(compactLabel({percent:v[pctKey]}))
    return parts.join(' + ')||deskMessage('context-window.model_default')
  }
  function nativeReading(info){
    if(!info?.effective)return unchecked
    const label=deskMessage('context-window.codex_config_readback')+nativeLabel(info.effective)
    return Object.entries(info.local||{}).some(([k,v])=>info.effective[k]!==v)?
      label+deskMessage('context-window.this_differs_from_the_project_file_check'):label
  }
  function fixedHint(info,limits,scope=''){
    const values=[...new Set(limits.filter(n=>Number.isSafeInteger(n)&&n>0))]
    if(!values.length)return null
    const cap=info?.fixedCap,windowSize=info?.resolvedWindow
    const prefix=scope?scope+(info?.model?' · '+info.model:'')+' · ':''
    if(!Number.isSafeInteger(cap)||!Number.isSafeInteger(windowSize)||cap<=0||windowSize<=0)
      return hint(prefix+deskMessage('context-window.fixed_threshold_cap_unknown_the_model_window'))
    const higher=values.filter(n=>n>cap)
    const label=deskMessage('context-window.fixed_threshold_cap')+tokenCount(cap)+
      deskMessage('context-window.model_window')+format(windowSize)+deskMessage('context-window.90_end_of_turn_percentages_use_the')
    const extra=higher.length?deskMessage('context-window.with_this_configuration')+higher.map(format).join(' / ')+
      deskMessage('context-window.effective_limit',{limit:tokenCount(cap)}):''
    return el('div',higher.length?'cw-warning':'cw-hint',prefix+label+extra)
  }
  function leadButton(){
    const b=btn('action',()=>{
      if(!writable())return
      if(box.open)close()
      window.leadHandoff.open()
    },deskMessage('context-window.hand_off_coordinator'))
    b.disabled=!writable()||typeof window==='undefined'||!window.leadHandoff?.open
    return b
  }
  function section(){
    const b=btn('action',()=>open(),deskMessage('context-window.view_context'))
    b.disabled=!editor()
    return el('section','ps-group',el('div','ps-row',el('div','ps-label',
      el('div','ps-title',deskMessage('context-window.view_usage_and_compaction_history_for_the')),
      editor()?null:el('div','ps-hint',deskMessage('context-window.only_the_coordinator_can_view_this'))),b))
  }
  const usageScope=id=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,id,
    worker(id)?.revision,!!worker(id)?.nativeArchived,data?.operations?.ready!==false])
  let openedScope=''
  function usageHistory(id){
    const gen=generation,scope=usageScope(id)
    const enabled=()=>editor()&&member(id)&&!worker(id)?.nativeArchived&&data.operations?.ready!==false
    const valid=()=>box.open&&gen===generation&&current===id&&enabled()&&scope===usageScope(id)
    const name=deskMessage('context-window.token_usage_history')
    const label=el('summary','',name)
    const area=el('div','cw-usage-body')
    const fold=el('details','cw-usage',label,area)
    const zone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC'
    const amount=(n,approx=false,show=format)=>Number.isSafeInteger(n)&&n>=0?(approx?'≈':'')+show(n):show(null)
    const parts=v=>el('div','cw-breakdown',
      el('div','',deskMessage('context-window.input')+amount(v.input),hint(deskMessage('context-window.cached')+amount(v.cached))),
      el('div','',deskMessage('context-window.output')+amount(v.output),hint(deskMessage('context-window.reasoning')+amount(v.reasoning))))
    let loaded=null,serial=0,busy=false,axis='days'
    const refresh=compactIcon('refresh',deskMessage('context-window.refresh_usage_history'),()=>load())
    const failure=deskMessage('context-window.usage_unavailable_or_records_changed_refresh_usage')
    function display(){
      const v=loaded.totals,total=amount(v.total,v.estimated)
      const caption=deskMessage('context-window.thread_total')
      label.textContent=name+' · '+total
      area.replaceChildren(row(title(caption),grow(),el('b','cw-count',amount(v.total,v.estimated,tokenCount)),refresh),parts(v))
      const source=v.source==='account'?deskMessage('context-window.account_estimate'):v.source==='session'?
        deskMessage('context-window.local_session'):deskMessage('context-window.no_verified_readings')
      area.append(hint(source+' · '+time(loaded.utc).title),
        hint(deskMessage('context-window.lifetime_usage_is_separate_from_the_context')))
      if(v.conflict)return area.append(hint(deskMessage('context-window.sources_disagree_only_account_usage_is_shown')))
      if(v.gaps?.length)area.append(hint(deskMessage('context-window.some_counters_are_missing_or_decreased_increments')))
      const tabs=el('div','cw-tabs')
      for(const [key,text] of [['days',deskMessage('context-window.by_date')],['turns',deskMessage('context-window.by_turn')]]){
        const b=btn('',()=>{if(!busy&&valid()){axis=key;display()}},text)
        b.setAttribute('aria-pressed',String(key===axis))
        tabs.append(b)
      }
      const dates=axis==='days',page=loaded[axis]
      area.append(tabs,hint(dates?deskMessage('context-window.sample_dates')+loaded.zone:
        deskMessage('context-window.verified_increments_grouped_by_turn')))
      if(page.missing>0)area.append(hint(deskMessage('context-window.text',{n:amount(page.missing,v.estimated)})+
        deskMessage('context-window.tokens_unallocated_due_to_a_missing_baseline')))
      if(!page.count)return area.append(hint(deskMessage('context-window.no_verified_breakdown_available')))
      const list=el('div','cw-receipts')
      for(const item of page.items){
        const entry=el('details','cw-receipt',el('summary','',
          el('span','',dates?item.id:deskMessage('context-window.turn')+item.id.slice(-6)),
          el('b','',amount(item.total,item.estimated))),parts(item))
        if(!dates){
          const stamp=item.utc?time(item.utc).title:deskMessage('context-window.time_unavailable')
          entry.append(hint(stamp+(item.lastUtc&&item.lastUtc!==item.utc?' – '+time(item.lastUtc).title:'')),
            el('code','',item.id))
        }
        list.append(entry)
      }
      area.append(list)
      const end=page.offset+page.items.length
      if(page.offset||end<page.count)area.append(row(
        page.offset?btn('link',()=>load(Math.max(0,page.offset-loaded.pageSize)),deskMessage('context-window.previous')):null,
        grow(),hint((page.offset+1)+'–'+end+' / '+page.count),grow(),
        end<page.count?btn('link',()=>load(end),deskMessage('context-window.next')):null))
    }
    async function load(offset){
      if(!valid()||busy||!fold.open)return
      busy=true
      const key=++serial,more=offset!==undefined
      const params={thread:id,zone,...(more?{axis,offset,revision:loaded.revision}:{})}
      area.replaceChildren(hint(deskMessage('context-window.checking_usage')))
      try{
        const r=await api('context-usage',params)
        if(key!==serial||!valid())return
        if(r?.thread!==id||r.coordinator!==data.coordinator||!r.totals||!r.revision||
          more&&(r.revision!==loaded.revision||r[axis]?.offset!==offset))throw Error()
        loaded=more?{...loaded,[axis]:r[axis]}:r
        display()
      }catch(error){
        if(key!==serial||!valid())return
        loaded=null;label.textContent=name
        const message=(error.original||error.message)===sourceText('native.context_window.load')?
          deskMessage('context-window.readings_are_updating_refresh_to_try_again'):failure
        area.replaceChildren(row(hint(message),btn('action',()=>load(),deskMessage('context-window.reload'))))
      }finally{if(key===serial)busy=false}
    }
    fold.ontoggle=()=>{if(fold.open&&!loaded)return load()}
    return group(fold)
  }
  function details(p,id,historyUsage){
    const measured=ratio(p)!==null
    const historical=usable(p)&&p.stale
    const percent=usable(p)?p.used*100/p.window:null
    const pct=percent!==null?format(Math.floor(percent*10)/10)+'%':null
    const bar=el('progress','cw-progress')
    bar.max=100;bar.setAttribute('aria-label',deskMessage('context-window.window_usage'))
    if(percent!==null)bar.value=Math.min(100,percent)
    const source=p.source==='live'?deskMessage('context-window.live_event'):p.source==='session'?deskMessage('context-window.local_session'):''
    const summary=group(row(title(historical?deskMessage('context-window.last_recorded_usage'):deskMessage('context-window.estimated_context_usage')),grow(),
        el('b',measured&&p.high?'cw-high':'',historical?pct:measured?deskMessage('context-window.used')+pct:deskMessage('context-window.unknown'))),
      pct?bar:null,
      row(el('span','cw-count',deskMessage('context-window.last_request_estimate')+tokenCount(p.used)),
        el('span','cw-count',deskMessage('context-window.window_capacity')+tokenCount(p.window)),grow(),
        measured?el('span','cw-count',deskPlural('context-window.tokens_left',Math.max(0,p.window-p.used))):null),
      hint([p.utc?time(p.utc).title:deskMessage('context-window.time_unavailable'),source,
        p.model||deskMessage('context-window.model_unknown')].filter(Boolean).join(' · ')))
    if(historical)summary.append(hint(deskMessage('context-window.this_reading_is_over_30_minutes_old')))
    else if(!pct)summary.append(hint(deskMessage('context-window.last_request_usage_or_window_size_is')))
    else summary.append(hint(deskMessage('context-window.snapshot')))
    if(measured&&p.handoffDue)summary.append(el('div','cw-warning',deskMessage('context-window.handoff_alert_reached_review_decisions_and_prepare')))
    else if(measured&&p.high)summary.append(el('div','cw-warning',deskMessage('context-window.alert_threshold_reached_save_important_decisions')))
    body.append(summary)
    const active=p.policy||resolved(id)
    const creation=hint(p.requested||p.requestedPercent?deskMessage('context-window.requested_at_creation')+
      compactLabel({limit:p.requested,percent:p.requestedPercent}):deskMessage('context-window.no_custom_threshold_recorded_at_creation'))
    const threshold=hint(deskMessage('context-window.a_fixed_total_may_trigger_just_before'))
    const native=hint(nativeReading(p.native))
    const ceiling=fixedHint(p.native,[active.limit,p.requested,p.native?.effective?.[limitKey]])
    const adoption=el('div','cw-adoption',deskMessage('context-window.adoption'))
    const evidence=el('details','cw-evidence',el('summary','',deskMessage('context-window.policy_evidence')),
      p.native?.local?hint(deskMessage('context-window.file_value')+nativeLabel(p.native.local)):null,
      native,hint(reloadHint),threshold)
    if(p.native?.local&&Object.entries(p.native.local).some(([key,v])=>p.native.effective?.[key]!==v))evidence.open=true
    if(coordinator(id)){
      body.append(group(title(deskMessage('context-window.coordinator_auto_compaction')),creation,
        hint(deskMessage('context-window.next_coordinator')+(active.percent||active.limit?compactLabel(active):deskMessage('context-window.follow_project'))),
        ceiling,adoption,evidence,hint(deskMessage('context-window.the_coordinator_override_is_requested_only_for')),
        row(leadButton())))
    }else{
      const compact=btn('action',()=>previewCompact(id),icon('history'),deskMessage('context-window.compact_now'))
      const pass=btn('action',()=>handoff(id),icon('next'),transferName)
      const locked=worker(id)?.transferring
      compact.disabled=!p.canCompact||!available()||locked||p.state==='running'
      pass.disabled=!available()||locked||worker(id)?.resolved||!tasks(id).length||p.state==='running'||!!p.settling
      const reason=locked?deskMessage('context-window.dispatch_is_paused_during_handoff_review'):
        p.settling?deskMessage('context-window.compaction_complete_releasing_the_slot'):
        p.state==='running'?labelState('running'):systemText(p.reason)
      const tools=el('details','cw-tools',el('summary','',deskMessage('context-window.recovery_tools')),
        row(compact,pass),reason?hint(reason):null,!tasks(id).length?hint(deskMessage('context-window.no_unfinished_tasks_available_for_handoff')):null)
      tools.open=!!(locked||p.state==='running'||p.settling)
      body.append(group(title(deskMessage('context-window.worker_auto_compaction_threshold')),
        creation,hint(deskMessage('context-window.next_live_resume')+(p.followWorker?compactLabel(active):
          p.requested||p.requestedPercent?deskMessage('context-window.original_settings'):compactLabel({}))),
        ceiling,adoption,evidence,tools))
      if(related(id).length)tools.append(title(deskMessage('context-window.task_handoffs')),...related(id).map(s=>transferRow(s,id)))
    }
    const h=p.history||[]
    const history=el('details','cw-history',el('summary','',deskMessage('context-window.recent_compactions')+' · '+h.length))
    history.open=p.state==='running'||p.state==='lost'||p.state==='failed'
    for(const item of h)history.append(row(systemText(item.detail)||labelState(item.state),grow(),hint(item.utc?time(item.utc).title:'—')))
    if(!h.length)history.append(hint(deskMessage('context-window.no_verified_compactions_yet')))
    body.append(group(history),historyUsage)
    if(editor())body.append(group(btn('link',()=>{
      if(!editor()||!member(id)||openedScope!==usageScope(id))return
      close();deskSettings.open('usage')
    },deskMessage('context-window.accounting'),icon('next'))))
  }
  function open(tid,selectedWorker){
    // Keep the original worker across tab changes. A project-only view has
    // no worker tab, even when the board lists hundreds of workers.
    const opened=tid||stack.at(-1)?.thread
    const active=worker(selectedWorker)?.id||worker(opened)?.id
    const id=tid||active||data.coordinator
    if(!member(id)||!editor())return notice(deskMessage('context-window.open_overview_from_the_coordinator'))
    page(heading,id,null,active)
    openedScope=usageScope(id)
    const historyUsage=usageHistory(id)
    const tabs=el('div','cw-tabs')
    tabs.setAttribute('role','group')
    tabs.setAttribute('aria-label',deskMessage('context-window.conversation'))
    if(active){
      for(const key of [active,data.coordinator]){
        const name=coordinator(key)?deskMessage('activity.coordinator'):deskMessage('context-window.current_thread')
        const button=btn('',()=>{if(key!==id)open(key,active)},name)
        button.setAttribute('aria-pressed',String(key===id))
        tabs.append(button)
      }
    }
    function resetContent(){
      body.replaceChildren()
      if(active)body.append(tabs)
      body.append(el('div','cw-target',display(id)+(coordinator(id)?'':' · '+id.slice(-6))))
      if(!coordinator(id))return
      const blocked=(data.successors||[]).filter(s=>ongoing(s)&&(s.state==='unknown'||!verified(s)))
      if(blocked.length)body.append(group(title(deskMessage('context-window.unverified_handoffs')),
        hint(deskMessage('context-window.a_thread_may_have_left_the_project')),
        ...blocked.map(s=>transferRow(s,id))))
    }
    resetContent()
    const gen=generation
    let retries=2,native
    const load=async()=>{
      if(gen!==generation)return
      try{
        const p=await api('context-read',{thread:id,includeNative:native===undefined})
        if(gen!==generation||!member(id)||p.thread!==id)return
        if(native===undefined)native=p.native??null
        p.native=native
        report()
        resetContent()
        details(p.settling&&!retries?{...p,settling:false}:p,id,historyUsage)
        const scope=p.policy||resolved(id)
        foot.replaceChildren(hint(deskMessage('context-window.usage_alert')+scope.remind+'%'+
          (scope.handoff?deskMessage('context-window.handoff_alert')+scope.handoff+'%':'')))
        if(p.state==='running')timer=setTimeout(load,4000)
        else if(p.settling&&retries>0){
          retries--
          timer=setTimeout(load,3500)
        }
      }catch(e){
        if(gen===generation){
          if(!historyUsage.isConnected)body.append(historyUsage)
          report(systemText(e.message),true)
        }
      }
    }
    report(deskMessage('context-window.reading_context'))
    load()
  }
  // Only Project settings owns the policy. Reading a thread never opens
  // or creates a thread-specific editor.
  function preferences(changed=()=>{}){
    const initial=policy(),locked=!writable()
    const roles={coordinator:deskMessage('activity.coordinator'),worker:deskMessage('context-window.workers')}
    const labels={remind:deskMessage('context-window.usage_alert_2'),handoff:deskMessage('context-window.handoff_alert_2'),compact:deskMessage('context-window.auto_compaction')}
    const choices={off:deskMessage('context-window.off'),custom:deskMessage('context-window.custom'),model:deskMessage('context-window.codex_default'),
      percent:deskMessage('context-window.end_of_turn_2'),tokens:deskMessage('context-window.fixed_tokens')}
    const help=el('div','cw-guidance'),regions=el('div','cw-roles')
    const native=el('div','cw-native')
    native.setAttribute('role','status')
    const node=el('div','cw-prefs',regions,native,help)
    let info=null,reading=false,error='',applyExisting=false
    // Keep the legacy base and sparse role overrides intact. In particular,
    // materializing an inherited worker limit would supersede old thread pins.
    const base={remind:initial.remind??75,handoff:initial.handoff===undefined?90:initial.handoff,
      limit:initial.limit??null,percent:initial.percent??null}
    const panels={}
    function number(name,value,min,max){
      const input=el('input','cw-number')
      Object.assign(input,{type:'number',min,max,step:1,value:value??'',required:true})
      input.setAttribute('aria-label',name)
      input.oninput=()=>{update();changed()}
      return input
    }
    for(const [key,name] of Object.entries(roles)){
      const legacy=key==='coordinator'&&!initial.worker&&base.limit!=null
      const override=initial[key]??(legacy?{limit:null,percent:null}:{})
      const saved={...base,...override}
      const region=el('section','cw-role',title(name))
      region.setAttribute('role','group')
      region.setAttribute('aria-label',name)
      regions.append(region)
      const controls={}
      for(const [k,label] of Object.entries(labels)){
        const compact=k==='compact',accessible=name+' · '+label
        const mode=el('select','cw-mode')
        mode.disabled=locked
        mode.setAttribute('aria-label',accessible+deskMessage('context-window.mode'))
        const modes=compact?['model','percent','tokens']:k==='handoff'?['custom','off']:['custom']
        for(const item of modes){
          const text=key==='coordinator'&&item==='model'?deskMessage('context-window.follow_project'):choices[item]
          mode.add(new Option(text,item))
        }
        mode.value=compact?(saved.limit!=null?'tokens':saved.percent!=null?'percent':'model'):
          saved[k]===null?'off':'custom'
        mode.onchange=()=>{update();changed()}
        const pct=number(accessible+' (%)',compact?saved.percent??85:saved[k]??90,10,k==='remind'?95:99)
        const tokens=compact?number(deskMessage('context-window.token_input',{label:accessible}),saved.limit,4096,2000000):null
        const value=el('div','cw-value')
        region.append(el('div','cw-field',el('div','cw-field-name',label),
          el('div','cw-controls',modes.length>1?mode:null,value)))
        controls[k]={mode,pct,tokens,value}
      }
      panels[key]={controls,saved,override}
    }
    function read(key){
      const {remind,handoff,compact}=panels[key].controls
      return {remind:remind.pct.valueAsNumber,handoff:handoff.mode.value==='off'?null:handoff.pct.valueAsNumber,
        percent:compact.mode.value==='percent'?compact.pct.valueAsNumber:null,
        limit:compact.mode.value==='tokens'?compact.tokens.valueAsNumber:null}
    }
    function changes(key){
      const {saved,override}=panels[key],out={...override},values=read(key)
      for(const field of ['remind','handoff']){
        if(saved[field]!==values[field])out[field]=values[field]
      }
      if(saved.percent!==values.percent||saved.limit!==values.limit){
        out.percent=values.percent
        out.limit=values.limit
      }
      return out
    }
    const same=(a,b)=>a.limit===b.limit&&a.percent===b.percent
    const sync=()=>applyExisting||!same(read('worker'),panels.worker.saved)
    const draft=()=>({revision:initial.revision,...base,coordinator:changes('coordinator'),worker:changes('worker'),
      ...(sync()&&info?{nativeRevision:info.nativeRevision}:{})})
    const dirty=()=>applyExisting||Object.keys(panels).some(k=>{
      const values=read(k)
      return Object.keys(values).some(field=>values[field]!==panels[k].saved[field])
    })
    function matches(v,w){
      if(!v)return false
      const expected=w.limit!=null?{[limitKey]:w.limit,[scopeKey]:'total'}:w.percent!=null?{[pctKey]:w.percent}:{}
      return Object.keys(expected).length===Object.keys(v).length&&Object.keys(expected).every(k=>v[k]===expected[k])
    }
    const conflict=()=>info&&!info.managed&&Object.keys(info.local).length&&!matches(info.local,read('worker'))
    async function checkNative(){
      if(locked||!writable()||reading)return
      reading=true;info=null;error=''
      update()
      try{
        const value=await api('context-native-read',{})
        if(value?.revision!==initial.revision||policy().revision!==initial.revision)throw Error(sourceText('context_window.context_preferences_changed_refresh_before_saving'))
        if(!value.local||!value.effective||typeof value.managed!=='boolean'||typeof value.nativeRevision!=='string'||
          !/^[a-f0-9]{64}$/.test(value.nativeRevision))throw Error()
        info=value
      }catch(e){error=systemMessages.has(e.original||e.message)?systemText(e.original||e.message):unchecked}
      finally{reading=false;update()}
    }
    function showNative(w){
      if(locked)return
      if(!info){
        native.replaceChildren(hint(reading?deskMessage('context-window.reading_native_project_config'):error||unchecked))
        if(!reading)native.append(btn('link',checkNative,deskMessage('context-window.read_again')))
        return
      }
      const local=Object.keys(info.local).length>0
      const source=info.managed?deskMessage('context-window.project_managed_by_project_desk'):
        local?deskMessage('context-window.project_manually_configured'):deskMessage('context-window.project_inherited')
      native.replaceChildren(title(source),hint(nativeReading(info)))
      if(info.effective[limitKey]!=null&&info.effective[pctKey]!=null||
          sync()&&(w.limit!=null&&info.effective[pctKey]!=null&&info.local[pctKey]==null||
            w.percent!=null&&info.effective[limitKey]!=null&&info.local[limitKey]==null))
        native.append(hint(deskMessage('context-window.inherited_settings_may_also_apply_a_fixed')))
      if(conflict()){
        native.append(el('div','cw-warning',systemText(sourceText('context_window.an_existing_project_value_or_edited_block'))))
      }else if(sync()){
        native.append(hint(w.limit!=null||w.percent!=null?
          deskMessage('context-window.saving_sets_the_shared_threshold_for_this')+compactLabel(w):
          deskMessage('context-window.saving_removes_the_managed_override_and_restores')))
      }else if(!matches(info.local,w)||local&&!initial.followWorker){
        native.append(hint(deskMessage('context-window.the_project_and_existing_worker_settings_are')))
      }
      if(same(w,panels.worker.saved)&&!conflict()&&(applyExisting||!matches(info.local,w)||local&&!initial.followWorker)){
        const select=btn('link',()=>{applyExisting=!applyExisting;update();changed()},
          applyExisting?deskMessage('context-window.cancel_sync'):deskMessage('context-window.sync_current_settings'))
        native.append(select)
      }
    }
    function confirmation(){
      const w=read('worker')
      const label=w.limit!=null||w.percent!=null?compactLabel(w):deskMessage('context-window.remove_the_managed_override_and_restore_inherited')
      const ceiling=fixedHint(info,[w.limit])
      return deskMessage('context-window.native_compaction_for_this_project')+label+
        (ceiling?' · '+ceiling.textContent:'')+
        deskMessage('context-window.only_compaction_keys_in_codex_config_toml')
    }
    function update(){
      for(const {controls} of Object.values(panels)){
        for(const {mode,pct,tokens,value} of Object.values(controls)){
          const kind=mode.value
          pct.disabled=locked||!['percent','custom'].includes(kind)
          if(tokens)tokens.disabled=locked||kind!=='tokens'
          if(value.dataset.mode!==kind){
            if(kind==='tokens')value.replaceChildren(tokens)
            else if(['percent','custom'].includes(kind))value.replaceChildren(pct,el('span','','%'))
            else value.replaceChildren()
            value.dataset.mode=kind
          }
        }
      }
      const scopes=Object.keys(roles).map(read)
      const [lead,w]=scopes
      showNative(w)
      const caps=info?.roleCaps
      const notices=caps?[
        fixedHint(caps.worker,[w.limit],roles.worker),
        fixedHint(caps.coordinator,[lead.limit],roles.coordinator),
        caps.native?.model!==caps.worker?.model||info?.effective?.[limitKey]!==w.limit?
          fixedHint(caps.native,[info?.effective?.[limitKey],w.limit],deskMessage('context-window.codex_default_model')):null
      ]:[fixedHint(info,[lead.limit,w.limit,info?.effective?.[limitKey]])]
      if(!locked)native.append(...notices.filter(Boolean))
      const tips=[hint(deskMessage('context-window.alerts_never_trigger_compaction_or_handoff'))]
      if(scopes.some(s=>s.limit!=null))tips.push(hint(deskMessage('context-window.a_fixed_total_can_trigger_before_the')))
      if(scopes.some(s=>s.percent!=null))tips.push(hint(deskMessage('context-window.codex_checks_context_usage_at_turn_end')))
      if(lead.limit!=null&&w.percent!=null||lead.percent!=null&&w.limit!=null)
        tips.push(hint(deskMessage('context-window.the_two_methods_can_coexist_project_compaction')))
      help.replaceChildren(
        hint(deskMessage('context-window.worker_threshold_changes_sync_to_this_project')),
        hint(deskMessage('context-window.follow_project_uses_native_codex_project_settings')),
        hint(reloadHint),...tips)
    }
    function validate(){
      for(const panel of Object.values(panels)){
        for(const c of Object.values(panel.controls)){
          for(const x of [c.pct,c.tokens]){
            if(!x||x.disabled)continue
            if(!Number.isInteger(x.valueAsNumber)||x.valueAsNumber<x.min||x.valueAsNumber>x.max){
              x.reportValidity();x.focus();return false
            }
          }
        }
      }
      return !locked&&writable()&&(!sync()||!!info&&!conflict())
    }
    update()
    return {node,draft,dirty,validate,checkNative,sync,confirmation}
  }
  function previewCompact(id){
    run('context-preview',{thread:id},r=>{
      const back=()=>open(id)
      page(deskMessage('context-window.confirm_compaction'),id,back)
      body.append(group(title(display(id)),hint(deskMessage('context-window.compaction_may_consume_quota_and_lose_details'))))
      foot.append(btn('action',back,deskMessage('shell.cancel')),btn('primary',()=>run('context-apply',{ticket:r.ticket},result=>{
        open(id);report(labelState(result.state));refresh(false,true)
      }),deskMessage('context-window.confirm_compaction')))
    })
  }
  function jump(id){
    if(!worker(id))return report(deskMessage('context-window.thread_unavailable_refresh_and_check_again'),true)
    close()
    if(deskSettings.isOpen())deskSettings.close()
    if(tab!=='threads')switchTo('threads')
    if(stack.at(-1)?.thread!==id)visit({thread:id})
  }
  function ownsHandoff(s,id){
    return editor()&&s.state==='accepted'&&s.target===id&&
      data.tasks.some(t=>t.id===s.id&&t.thread===id&&!t.archived&&t.state!=='done')
  }
  function continuation(s,id){
    const summary=el('summary','')
    const guide=el('details','cw-continuation',summary)
    const current=()=>ownsHandoff(s,id)&&related(id).some(r=>r.serial===s.serial&&r.state==='accepted')
    const create=btn('link',()=>{
      if(!current()||!available()||busy)return
      close()
      if(deskSettings.isOpen())deskSettings.close()
      launchDialog()
    },deskMessage('context-window.new_regular_worker'))
    create.disabled=!available()
    const task=btn('link',()=>{
      if(!current()||busy)return
      close()
      if(deskSettings.isOpen())deskSettings.close()
      switchTo('tasks',true);visit({task:s.id})
    },deskMessage('context-window.view_task')+s.id)
    guide.append(hint(deskMessage('context-window.this_thread_started_with_a_read_only')),
      hint(deskMessage('context-window.for_edits_get_user_confirmation_first_choose')),
      hint(deskMessage('context-window.verify_access_and_wait_for_both_threads')),
      row(create,task))
    guide.syncAccess=run=>{
      const mode=run?.sandboxType
      const text=run?.active&&mode==='workspaceWrite'?
        deskMessage('context-window.workspace_write_mode_this_turn_verify_the'):
        run?.active&&mode==='readOnly'?deskMessage('context-window.this_turn_is_still_read_only'):
        !run?.active&&mode==='readOnly'?deskMessage('context-window.last_turn_was_read_only_write_access'):
        deskMessage('context-window.write_access_unverified')
      const message=text+deskMessage('context-window.view_next_steps')
      if(summary.textContent!==message)summary.textContent=message
      return message
    }
    guide.syncAccess(null)
    return guide
  }
  function transferRow(s,id){
    const original=id===s.source,other=original?s.target:s.source
    const node=el('div','cw-case',row(el('span','','#'+s.id+' · '+labelState(s.state)),grow(),
      s.utc?time(s.utc):null))
    const actions=row()
    if(worker(other))actions.append(btn('link',()=>jump(other),original?deskMessage('context-window.view_successor'):deskMessage('context-window.view_original'),icon('next')))
    if(ongoing(s)&&editor()){
      const review=btn('action',()=>checkTransfer(id,s),deskMessage('context-window.review_handoff'))
      review.disabled=!writable()
      actions.append(review)
    }
    if(actions.childElementCount)node.append(actions)
    if(ownsHandoff(s,id)){
      const guide=continuation(s,id)
      node.append(guide)
      node.syncAccess=guide.syncAccess
    }
    return node
  }
  function transfers(w){
    const cases=related(w.id)
    if(!cases.length)return document.createDocumentFragment()
    const s=cases.find(ongoing)||cases.find(s=>ownsHandoff(s,w.id))||cases[0]
    const entry=transferRow(s,w.id)
    const subject=transferName+' · #'+s.id+' · '+labelState(s.state)
    const summary=el('summary','',subject)
    const node=el('details','cw-inline',summary,entry)
    if(entry.syncAccess){
      node.syncAccess=run=>{
        const text=subject+' · '+entry.syncAccess(run)
        if(summary.textContent!==text)summary.textContent=text
      }
      node.syncAccess(null)
    }
    if(cases.length>1)node.append(btn('link',()=>open(w.id),deskMessage('context-window.all_handoffs')+cases.length))
    return node
  }
  function handoff(id,n){
    const w=worker(id)
    if(!w||coordinator(id)||!available()||w.resolved||w.transferring)return notice(deskMessage('context-window.handoff_unavailable_for_this_thread'))
    // A task entry has no context dialog underneath it to return to.
    const back=n?close:()=>open(id)
    page(transferName,id,back)
    const list=tasks(id),pick=el('select','')
    for(const task of list)pick.add(new Option('#'+task.id+' · '+task.title,String(task.id)))
    if(n)pick.value=String(n)
    const notes=el('textarea','')
    Object.assign(notes,{rows:5,maxLength:2000,placeholder:deskMessage('context-window.correct_earlier_conclusions_cite_reliable_evidence_and')})
    const counter=hint('0 / 2,000')
    notes.oninput=()=>{counter.textContent=format(notes.value.length)+' / 2,000'}
    editing=()=>!!notes.value.trim()
    body.append(group(title(display(id)),hint(deskMessage('context-window.only_the_selected_task_transfers_a_new'))))
    if(!list.length)return report(deskMessage('context-window.no_unfinished_tasks_available_for_handoff_2'),true)
    body.append(group(el('label','',title(deskMessage('context-window.original_task')),pick),
      el('label','',title(deskMessage('context-window.corrections_and_notes_optional')),notes),counter))
    const draft=()=>{page(transferName,id,back);body.append(...fields);foot.append(cancel,preview);editing=()=>!!notes.value.trim()}
    const fields=[...body.children],cancel=btn('action',()=>leave(back),deskMessage('shell.cancel'))
    const preview=btn('primary',()=>{
      if(!pick.value)return report(deskMessage('context-window.select_a_task'),true)
      run('successor-preview',{thread:id,id:Number(pick.value),notes:notes.value},r=>{
        if(!r.ticket||r.blockers?.length)return report(r.blockers.map(systemText).join('\n'),true)
        page(deskMessage('context-window.preview_handoff'),id,draft)
        body.append(group(hint(deskMessage('start.from')+' · '+display(id)+' · '+id.slice(-6)),
          title(deskMessage('start.to')+' · '+r.title),hint(deskMessage('start.review_rights')),
          hint(modelSummary(r.workerDefault)),el('pre','cw-brief',r.brief)),
          group(hint(deskMessage('context-window.starts_a_read_only_review_using_one'))))
        foot.append(btn('action',draft,deskMessage('context-window.back_to_edit')),btn('primary',()=>run('successor-start',{ticket:r.ticket},r=>showResult(r,'start',!!n)),deskMessage('context-window.create_and_review')))
      })
    },deskMessage('context-window.preview_handoff'))
    foot.append(cancel,preview)
  }
  async function showResult(r,action,fromTask=false){
    const gen=generation
    await refresh(false,true,true)
    if(gen!==generation)return
    const message={
      start:deskMessage('context-window.review_started'),
      cancel:deskMessage('context-window.review_canceled'),
        accept:deskMessage('context-window.review_accepted')
    }[action]
    function done(){
      if(worker(r.thread))jump(r.thread)
      else close()
      notice(message)
    }
    if(worker(r.thread)||action==='cancel')return done()

    // Creation succeeded. Only refresh the directory while waiting for
    // Codex to index the new thread. Never reuse the submission ticket.
    const source=current,back=fromTask?close:()=>open(source)
    page(deskMessage('context-window.handoff_submitted'),source,back)
    body.append(group(hint(message)))
    foot.append(btn('action',back,fromTask?deskMessage('context-window.back_to_task'):deskMessage('context-window.back_to_context')))
    report(deskMessage('context-window.waiting_for_the_new_thread_to_appear'))
    const waiting=generation
    let remaining=2
    async function check(){
      if(waiting!==generation)return
      await refresh(false,true,true)
      if(waiting!==generation)return
      if(worker(r.thread))return done()
      if(--remaining>0)timer=setTimeout(check,2200)
      else report(deskMessage('context-window.the_new_thread_is_still_missing_refresh'))
    }
    timer=setTimeout(check,1200)
  }
  function checkTransfer(id,s){
    page(deskMessage('context-window.review_handoff'),id,()=>open(id))
    const ready=s.state==='pending'&&verified(s)
    body.append(group(title('#'+s.id+' · '+labelState(s.state)),
      hint(deskMessage('start.from')+' · '+display(s.source)+' · '+s.source.slice(-6)),
      hint(deskMessage('start.to')+' · '+display(s.target)+' · '+s.target.slice(-6)),
      s.brief?el('pre','cw-brief',s.brief):null,worker(s.target)?btn('link',()=>jump(s.target),deskMessage('context-window.view_successor_reply'),icon('next')):null),
      group(hint(ready?deskMessage('context-window.review_first',{phrase:sourceText('native.context_window.label_2')}):
        deskMessage('context-window.outcome_unverified_check_the_original_conversation_before')),
        hint(deskMessage('context-window.canceling_keeps_the_original_owner_paused_automations'))))
    const finish=action=>run('successor-finish',{id:s.id,serial:s.serial,source:s.source,target:s.target,action},r=>showResult(r,action))
    const cancel=btn('action',()=>finish('cancel'),deskMessage('context-window.cancel_handoff'))
    cancel.disabled=!writable()
    foot.append(cancel)
    if(ready){
      const accept=btn('primary',()=>finish('accept'),deskMessage('context-window.accept_handoff'))
      accept.disabled=!available();foot.append(accept)
    }
  }
  return {open,close,isOpen:()=>box.open,button,section,handoff,transfers,sync,preferences,leadButton,systemText}
})()
