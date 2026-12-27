'use strict'
// Coordinator authority is never inferred from a role, title or client-supplied ID.
window.leadHandoff=(()=>{
  const body=el('div','lh-body'),status=el('div','lh-status'),footer=el('div','lh-footer')
  const dismiss=compactIcon('close',deskMessage('shell.close'),close)
  const title=el('strong','',deskMessage('lead-handoff.coordinator_handoff'))
  const box=el('dialog','lead-handoff',el('div','line lh-top',title,grow(),dismiss),body,status,footer)
  document.body.append(box)
  deskOnLanguage(changed=>{
    title.textContent=deskMessage('lead-handoff.coordinator_handoff')
    box.setAttribute('aria-label',title.textContent)
    if(changed)deskButtonTitle(dismiss,'shell.close')
  })
  status.setAttribute('role','status')
  let busy=false,timer,notes='',epoch=0
  const hint=t=>el('div','small',t)
  const action=(t,f)=>btn('action',f,t)
  const primary=(t,f)=>btn('primary',f,t)
  const summary=t=>el('div','lh-paper',t)
  const destination=id=>link(id,deskMessage('lead-handoff.open_chat')+' · '+id.slice(-6))
  const origin=()=>hint(deskMessage('start.from')+' · '+deskMessage('activity.coordinator')+
    (data?.coordinator?' · '+data.coordinator.slice(-6):''))
  const effects=()=>hint(deskMessage('lead-handoff.the_original_chat_loses_management_access_tasks'))
  function paint(items,...buttons){
    body.replaceChildren(...items.filter(Boolean))
    body.scrollTop=0
    footer.replaceChildren(...buttons)
    status.textContent=''
  }
  function close(){
    if(busy)return
    epoch++;clearTimeout(timer);box.close()
    notes='';paint([])
  }
  box.oncancel=e=>{e.preventDefault();close()}
  box.onkeydown=e=>e.stopPropagation()
  function message(e){
    if(!e.httpStatus)return deskMessage('lead-handoff.no_confirmation_check_the_current_coordinator_and')
    return deskContext.systemText(e.message)
  }
  async function request(op,fields,done){
    if(busy)return
    const id=++epoch
    busy=true;clearTimeout(timer)
    dismiss.disabled=body.inert=footer.inert=true
    status.textContent=deskMessage('lead-handoff.checking')
    try{
      const r=await api('lead-'+op,fields)
      if(epoch===id&&box.open)done(r)
    }catch(e){
      status.textContent=message(e)
      if(op!=='preview'&&op!=='return')
        footer.replaceChildren(action(deskMessage('lead-handoff.check_status'),load))
    }finally{
      busy=false
      dismiss.disabled=body.inert=footer.inert=false
    }
  }
  function start(r){
    const inputNotes=input('textarea',1500,deskMessage('lead-handoff.corrections_open_questions_or_next_steps_optional'))
    inputNotes.required=false;inputNotes.value=notes;inputNotes.oninput=()=>{notes=inputNotes.value}
    const previous=r.previous?btn('link',()=>request('return',{},confirmReturn),icon('history'),
      deskMessage('lead-handoff.return_to_previous_coordinator')+' · '+r.previous.slice(-6)):null
    paint([el('b','',deskMessage('lead-handoff.continue_in_a_fresh_chat')),
      hint(deskMessage('lead-handoff.preview_a_summary_and_start_a_read')),
      el('label','',deskMessage('lead-handoff.notes'),inputNotes),previous],
      action(deskMessage('shell.cancel'),close),primary(deskMessage('context-window.preview_handoff'),()=>request('preview',{notes},v=>preview(v,r))))
  }
  function preview(v,home){
    const cfg=v.config,threshold=cfg.model_post_turn_compact_threshold_percent?
      cfg.model_post_turn_compact_threshold_percent+'%':cfg.model_auto_compact_token_limit?
        deskPlural('count.tokens',cfg.model_auto_compact_token_limit,{},{useGrouping:false}):deskMessage('context-window.follow_project')
    paint([origin(),el('b','',deskMessage('start.to')+' · '+v.title),hint(deskMessage('start.review_rights')),
      hint(modelSummary(v)+' · '+deskMessage('lead-handoff.auto_compaction')+threshold),
      hint(deskMessage('lead-handoff.includes_project_instructions_v')+v.version+
        (v.memory?deskMessage('lead-handoff.and_memory_index'):deskMessage('lead-handoff.memory_off'))),
      hint(deskMessage('lead-handoff.review_uses_model_quota_full_chat_history')),summary(v.brief)],
      action(deskMessage('activity.back'),()=>start(home)),primary(deskMessage('lead-handoff.start_review'),()=>request('start',{ticket:v.ticket},review)))
  }
  function confirmReturn(v){
    paint([el('b','',deskMessage('lead-handoff.return_to_previous_coordinator')),origin(),hint(deskMessage('start.to')),destination(v.target),
      hint(deskMessage('lead-handoff.restore_management_access_to_the_previous_chat')),effects()],
      action(deskMessage('activity.back'),load),primary(deskMessage('lead-handoff.confirm_return'),()=>accept(v)))
  }
  function cancel(r){
    paint([el('b','',deskMessage('lead-handoff.cancel_this_handoff')),
      hint(deskMessage('lead-handoff.the_current_coordinator_stays_in_charge_the'))],
      action(deskMessage('activity.back'),load),primary(deskMessage('context-window.cancel_handoff'),()=>request('cancel',{serial:r.serial},()=>{notes='';setTimeout(load,0)})))
  }
  function review(r){
    const ready=r.state==='ready',running=r.state==='running'
    const label=ready?deskMessage('lead-handoff.review_ready_for_your_confirmation'):
      running?deskMessage('lead-handoff.review_in_progress'):r.state==='declined'?deskMessage('lead-handoff.successor_has_not_accepted'):
        deskMessage('lead-handoff.check_handoff_status')
    paint([el('b','',label),origin(),hint(deskMessage('start.to')),r.target?destination(r.target):hint(r.title),
      ready?effects():hint(deskMessage('lead-handoff.the_current_coordinator_stays_in_charge_reopen')),
      r.answer?summary(r.answer):null,r.reason?hint(deskContext.systemText(r.reason)):null],
      action(deskMessage('context-window.cancel_handoff'),()=>cancel(r)),
      ready?primary(deskMessage('lead-handoff.transfer_authority'),()=>accept(r)):action(deskMessage('environment.refresh'),load))
    if(running)timer=setTimeout(load,1800)
  }
  function accept(r){
    request('accept',{ticket:r.ticket},result=>{
      retired=true;turn++;connected=false;key='';data=null;signature='';checkChat=null;stack=[];views.clear()
      try{localStorage.removeItem(storageKey);sessionStorage.removeItem(storageKey)}catch{}
      for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close()
      document.body.replaceChildren(el('div','blank',icon('check'),el('strong','',deskMessage('lead-handoff.coordinator_transferred')),
        hint(deskMessage('lead-handoff.the_old_panel_is_inactive_ask_the')),
        hint(deskMessage('backups.new_owner')),
        link(result.coordinator,deskMessage('lead-handoff.open_the_new_coordinator'),'action')))
    })
  }
  function load(){
    if(box.open)request('status',{},r=>r.state==='idle'?start(r):review(r))
  }
  function open(){
    if(!data?.settings?.canEdit||projectLocked()||box.open)return
    paint([]);box.showModal();load()
  }
  return {open,close}
})()
