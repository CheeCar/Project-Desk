'use strict'

const runControls=(()=>{
  const canManage=()=>data?.settings?.canEdit===true&&!projectLocked()
  const info=t=>el('p','run-info',t)
  let stateLabel,itemLabel
  deskOnLanguage(()=>{
    stateLabel={save:deskMessage('runs.save_only'),first:deskMessage('runs.run_the_first_task'),all:deskMessage('runs.start_in_order'),paused:deskMessage('environment.paused')}
    itemLabel={queued:deskMessage('runs.queued'),starting:deskMessage('runs.starting'),started:deskMessage('runs.dispatched'),unknown:deskMessage('attention.unverified'),changed:deskMessage('runs.changed')}
  })
  const expanded=new Map()
  function deliveryNote(w){
    if(!w.note)return ''
    const sent=data.messages?.find(m=>m.reminder==='sent'&&w.note.includes(sourceText('runs.message')+m.id+' · '))
    if(!sent)return w.note
    const labels={read:deskMessage('runs.read_awaiting_reply'),received:deskMessage('runs.read'),answered:deskMessage('collab.replied'),cancelled:deskMessage('collab.recalled'),
      accepted:deskMessage('collab.accepted'),submitted:deskMessage('collab.submitted'),approved:deskMessage('collab.approved'),returned:deskMessage('collab.returned'),declined:deskMessage('chat.declined')}
    const reply=data.messages.find(m=>m.replyTo===sent.id)
    const current=reply?deskMessage('runs.replied')+reply.id:labels[sent.state]
    return current?w.note.replace(sourceText('native.runs.deliveryNote'),deskMessage('runs.worker_woken')+current):w.note
  }
  async function finish(message){
    dialog.close()
    await refresh(false,true,true)
    notice(message)
  }
  let wakeTitle,roles,wakeNotes
  deskOnLanguage(()=>{
    wakeTitle=deskMessage('activity.background_wake')
    roles={leadWake:deskMessage('activity.coordinator'),wake:deskMessage('context-window.workers'),pairWake:deskMessage('pair.title'),reportWake:deskMessage('report.tab')}
    wakeNotes=new Map([
      [sourceText('runs.listening_for_new_messages'),deskMessage('runs.listening_for_new_messages')],
      [sourceText('runs.some_threads_changed_and_were_skipped_select'),deskMessage('runs.some_threads_changed_and_were_skipped_select')],
      [sourceText('runs.off_existing_turns_continue'),deskMessage('runs.off_existing_turns_continue')],
      [sourceText('runs.waiting_for_the_current_turn_to_finish'),deskMessage('runs.waiting_for_the_current_turn_to_finish')],
      [sourceText('runs.the_last_turn_did_not_finish_normally'),deskMessage('runs.the_last_turn_did_not_finish_normally')],
      [sourceText('runs.no_idle_live_chat_available_nothing_queued'),deskMessage('runs.no_idle_live_chat_available_nothing_queued')],
      [sourceText('runs.worker_woken_awaiting_receipt'),deskMessage('runs.worker_woken_awaiting_receipt')],
      [sourceText('runs.the_desktop_app_controls_this_chat_will'),deskMessage('runs.the_desktop_app_controls_this_chat_will')],
      [sourceText('runs.delivery_unverified_no_automatic_retry'),deskMessage('runs.delivery_unverified_no_automatic_retry')],
      [sourceText('runs.not_yet_eligible_will_check_again'),deskMessage('runs.not_yet_eligible_will_check_again')],
      [sourceText('runs.listening_for_new_review_and_decision_requests'),deskMessage('runs.listening_for_new_review_and_decision_requests')],
      [sourceText('runs.reviews_only_decision_reminders_are_off'),deskMessage('runs.reviews_only_decision_reminders_are_off')],
      [sourceText('runs.wake_settings_or_attempt_records_are_unavailable'),deskMessage('runs.wake_settings_or_attempt_records_are_unavailable')],
      [sourceText('runs.off_queued_reminders_can_still_run'),deskMessage('runs.off_queued_reminders_can_still_run')],
      [sourceText('runs.expired'),deskMessage('runs.expired')],[sourceText('runs.limit_reached'),deskMessage('runs.limit_reached')],
      [sourceText('runs.the_coordinator_is_busy_or_has_queued'),deskMessage('runs.the_coordinator_is_busy_or_has_queued')],
      [sourceText('runs.waiting_for_an_available_project_slot'),deskMessage('runs.waiting_for_an_available_project_slot')],
      [sourceText('runs.the_local_chat_could_not_be_verified'),deskMessage('runs.the_local_chat_could_not_be_verified')],
      [sourceText('runs.reminder_queued_neither_the_turn_nor_the'),deskMessage('runs.reminder_queued_neither_the_turn_nor_the')],
      [sourceText('runs.check_started_with_existing_permissions_confirm_the'),deskMessage('runs.check_started_with_existing_permissions_confirm_the')],
      [sourceText('runs.check_status_unknown_check_the_inbox_manually'),deskMessage('runs.check_status_unknown_check_the_inbox_manually')],
      [sourceText('runs.queue_delivery_is_uncertain_check_the_inbox'),deskMessage('runs.queue_delivery_is_uncertain_check_the_inbox')]
    ])
  })
  function wakeNote(key){
    const w=data?.[key]
    if(!w?.note)return ''
    const text=key==='wake'?deliveryNote(w):w.note
    return text.split(' · ').map(s=>wakeNotes.has(s)?wakeNotes.get(s):s.replace(new RegExp("^"+escapeWords(sourceText('native.runs.wakeNote'))+" #"),deskMessage('runs.message')).replace(new RegExp("^"+escapeWords(sourceText('settings.notifications'))+" #"),deskMessage('collab.notice'))).join(' · ')
  }
  const mode=w=>w?.always?'always':w?.active?'enable':'stop'
  const reviewsOnly=w=>w?.always===true&&w.decisions===false
  function usageAt(w){
    const at=new Date(w.until*1000)
    const expires=Number.isFinite(w.until)&&Number.isFinite(at.valueOf())?
      at.toLocaleString(deskFormat(),{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',timeZoneName:'shortOffset'}):
      deskMessage('attention.time_unknown')
    const verified=Number.isSafeInteger(w.used)&&Number.isSafeInteger(w.budget)&&w.used>=0&&w.used<=w.budget
    return deskMessage('runs.expires')+expires+' · '+(verified?w.used+' / '+w.budget+
      ' · '+deskMessage('run.remaining',{n:w.budget-w.used}):deskMessage('attention.unverified'))
  }
  let oldScope,modes
  deskOnLanguage(()=>{
    oldScope=deskMessage('runs.reviews_only_decision_reminders_are_off')
    modes={stop:deskMessage('context-window.off'),enable:deskMessage('runs.temporary'),always:deskMessage('runs.always_on')}
  })
  const enabled=()=>Object.keys(roles).filter(key=>key==='pairWake'||key==='reportWake'?data[key]?.enabled:mode(data[key])!=='stop')
  let suspended
  deskOnLanguage(()=>{
    suspended=deskMessage('runs.suspended')
  })
  const state=w=>w?.spent?deskMessage('report.spent'):w?.enabled&&w.until&&w.until*1000<=Date.now()?deskMessage('runs.expired'):
    w?.enabled&&!w.active?suspended:w?.always?modes.always+(w.suspended?' · '+suspended:''):w?.active?deskMessage('runs.on'):deskMessage('runs.off')
  const allowed=()=>data?.settings?.canEdit===true&&(enabled().length>0||!projectLocked()&&!dispatchOff())
  function summary(){
    const active=enabled()
    return active.length?active.map(key=>roles[key]+(key==='pairWake'||key==='reportWake'?' · '+state(data[key]):data[key].always?' · '+state(data[key])+(reviewsOnly(data[key])?' · '+deskMessage('runs.reviews_only'):''):
      deskMessage('runs.used')+data[key].used+'/'+data[key].budget)).join(' / '):
      deskMessage('runs.off_configure_coordinator_and_worker_wake_ups')
  }
  function wakeButton(){
    const active=enabled()
    const label=active.length?wakeTitle+' · '+(active.some(k=>data[k].active)?deskMessage('runs.on_2'):
      active.length===1&&active[0]==='reportWake'?state(data.reportWake):suspended):wakeTitle
    const b=btn('wake-button'+(active.length?' on':''),()=>settings(),icon('bell'),el('span','',label))
    b.setAttribute('aria-label',wakeTitle+(active.length?' · '+summary():''))
    b.title=[summary(),...active.map(wakeNote)].filter(Boolean).join('\n')
    b.disabled=!allowed()
    return b
  }
  let saveLabel,changed,unconfirmed
  deskOnLanguage(()=>{
    saveLabel=deskMessage('runs.save_wake_settings')
    changed=deskMessage('runs.settings_changed_select_the_role_again_and')
    unconfirmed=deskMessage('runs.no_receipt_recheck_the_wake_up_settings')
  })
  // Both surfaces use the same selection, concurrency token and receipt check.
  function leadEditor(save){
    const owner=data.coordinator,initial=data.leadWake,original=mode(initial)
    if(initial.rebind)return reportEditor(save,true)
    const status=el('b','wake-usage'),note=info(''),rule=info('')
    const modesRow=el('div','wake-modes')
    modesRow.setAttribute('role','group')
    modesRow.setAttribute('aria-label',deskMessage('runs.coordinator_background_wake'))
    status.setAttribute('role','status')
    const legacy=reviewsOnly(initial)
    let selected=original,busy=false,edited=false,extend=false
    const buttons=Object.entries(modes).map(([id,label])=>{
      const b=btn('',()=>{
        if(b.disabled)return
        if(selected!==id)extend=false
        selected=id;edited=true;update()
      },label)
      modesRow.append(b)
      return [id,b]
    })
    const duration=el('select',''),limit=el('input','')
    for(const n of [15,60,120])duration.add(new Option(n+deskMessage('runs.min'),String(n)))
    Object.assign(limit,{type:'number',min:'1',max:'12',step:'1',value:String(initial.budget||3),required:true})
    duration.onchange=limit.oninput=()=>{edited=true;update()}
    const limits=el('div','run-pair',el('label','',deskMessage('runs.duration'),duration),
      el('label','',deskMessage('runs.limit_1_12'),limit))
    const addDecisions=legacy?btn('action',()=>{
      if(addDecisions.disabled||selected!=='always'||stale())return
      extend=!extend
      update()
    }):null
    const scope=info('')
    const terms=el('div','wake-terms',info(deskMessage('runs.reminders_wait_for_an_idle_coordinator_and')),
      el('p','run-info wake-permissions',deskMessage('runs.existing_coordinator_permissions_apply_the_reminder_asks')))
    const node=el('div','lead-wake-options',status,modesRow,limits,scope,addDecisions,note,terms,rule)
    const stale=()=>data?.settings?.canEdit!==true||owner!==data.coordinator||data.leadWake?.serial!==initial.serial||
      mode(data.leadWake)!==original||reviewsOnly(data.leadWake)!==legacy
    const blocked=()=>projectLocked()||dispatchOff()
    function update(){
      const w=data?.leadWake,invalid=stale()
      status.textContent=deskMessage('runs.current')+(w?.active&&!w.always?
        modes.enable+' · '+usageAt(w):state(w))
      if(reviewsOnly(w))status.textContent+=' · '+oldScope
      if(addDecisions){
        addDecisions.hidden=selected!=='always'||invalid
        addDecisions.disabled=busy||invalid||blocked()||!!w?.suspended||addDecisions.hidden
        addDecisions.textContent=extend?deskMessage('runs.cancel_change'):deskMessage('runs.enable_decision_reminders')
      }
      scope.hidden=invalid||selected==='stop'
      terms.hidden=invalid||selected==='stop'
      scope.textContent=legacy&&selected==='always'?
        (extend?deskMessage('runs.save_to_include_only_future_decision_requests'):
          deskMessage('runs.add_decision_reminders_without_turning_off_review')):
        deskMessage('runs.receive_new_review_and_decision_requests_if')
      for(const [id,b] of buttons){
        b.setAttribute('aria-pressed',String(selected===id))
        b.disabled=busy||invalid||(id!=='stop'&&blocked())
      }
      limits.hidden=selected!=='enable'
      limit.disabled=duration.disabled=limits.hidden||busy||invalid||blocked()
      const latest=wakeNote('leadWake')
      note.textContent=[latest===oldScope?'':latest,invalid?changed:''].filter(Boolean).join(' · ')
      note.hidden=!note.textContent
      rule.textContent=selected==='always'?deskMessage('runs.no_time_or_count_limit_for_this'):
        selected==='enable'?deskMessage('runs.temporary_wake_ups_end_on_pause_restart'):
        deskMessage('runs.turning_off_stops_new_reminders_queued_reminders')
      save.disabled=busy||invalid||(selected!=='stop'&&blocked())||(extend&&addDecisions.disabled)||
        (selected===original&&!extend&&!(edited&&selected==='enable'))
    }
    async function apply(){
      update()
      if(save.disabled)throw Error(changed)
      const request={action:extend?'enable-decisions':selected,serial:initial.serial}
      if(selected==='enable'){
        const minutes=+duration.value,budget=+limit.value
        if(![15,60,120].includes(minutes)||!Number.isInteger(budget)||budget<1||budget>12)
          throw Error(deskMessage('runs.select_a_duration_and_set_a_limit'))
        Object.assign(request,{minutes,budget})
      }
      busy=true;update()
      try{
        let result
        try{result=await api('lead-wake',request)}
        catch(e){
          if(!e.httpStatus){await refresh(false,true,true);throw Error(unconfirmed)}
          if((e.original||e.message)===sourceText('native.runs.apply'))throw Error(changed)
          if((e.original||e.message)===sourceText('native.runs.apply_2'))throw Error(deskMessage('runs.handoff_required'))
          throw e
        }
        await refresh(false,true,true)
        if(!Number.isSafeInteger(result?.serial)||result.serial<=initial.serial||result.serial!==data?.leadWake?.serial||
           owner!==data.coordinator||mode(result)!==selected||mode(data.leadWake)!==selected||
           (extend&&(result.decisions!==true||data.leadWake.decisions!==true)))
          throw Error(unconfirmed)
        return deskMessage('runs.coordinator_wake_settings_saved')
      }finally{busy=false;update()}
    }
    return {node,apply,update,get busy(){return busy}}
  }
  function reportEditor(save,renew=false){
    const owner=data.coordinator,key=renew?'leadWake':'reportWake',initial=data[key]
    const ref=w=>renew?w?.rebind?.ref:w?.ref
    const valid=w=>w&&!w.resolved&&!w.archived&&!w.nativeArchived&&!w.unavailable&&!w.transferring
    const workers=data.workers.filter(valid).map(w=>({id:w.id,label:w.label,revision:w.revision}))
    const current=el('b','wake-usage'),options=el('div','wake-modes'),scope=info(''),error=info('')
    const select=el('select','')
    select.add(new Option(deskMessage('report.choose'),''))
    for(const w of workers)select.add(new Option(w.label+' · '+w.id.slice(-6),w.id))
    const picker=el('label','report-worker',deskMessage('report.worker'),select)
    const choices=renew?{stop:deskMessage('report.discard'),rebind:deskMessage('report.rebind_button')}:
      {stop:modes.stop,once:deskMessage('report.once'),always:modes.always}
    const original=renew?null:initial.enabled?(initial.always?'always':'once'):'stop'
    let selected=original,busy=false
    const buttons=Object.entries(choices).map(([id,label])=>{
      const b=btn('',()=>{if(!b.disabled){selected=id;update()}},label)
      options.append(b)
      return [id,b]
    })
    const terms=info(deskMessage('report.wait'))
    const node=el('div','lead-wake-options report-wake-options',current,options,picker,scope,terms,error)
    const stale=()=>data?.settings?.canEdit!==true||owner!==data.coordinator||!ref(initial)||
      ref(data[key])!==ref(initial)||(renew&&initial.serial!==data[key]?.serial)
    const chosen=()=>workers.find(w=>w.id===select.value&&data.workers.some(t=>t.id===w.id&&valid(t)&&t.revision===w.revision))
    select.onchange=()=>update()
    function update(){
      const blocked=projectLocked()||dispatchOff(),invalid=stale(),w=data?.[key]
      const who=w?.thread&&workers.find(t=>t.id===w.thread)
      current.textContent=renew?deskMessage('report.rebind'):w?.reconfirm?deskMessage('report.reconfirm'):
        [deskMessage('runs.current')+state(w),who?who.label+' · '+who.id.slice(-6):'',
        w?.until&&!w.spent?new Date(w.until*1000).toLocaleString(deskFormat(),{hour:'2-digit',minute:'2-digit'}):''].filter(Boolean).join(' · ')
      for(const [id,b] of buttons){
        b.setAttribute('aria-pressed',String(selected===id))
        b.disabled=busy||invalid||(id!=='stop'&&(blocked||(!renew&&initial.enabled)))
      }
      picker.hidden=selected!=='once'||initial.enabled===true
      select.disabled=picker.hidden||busy||invalid||blocked
      scope.textContent=selected==='stop'?(renew?deskMessage('runs.turning_off_stops_new_reminders_queued_reminders'):
        initial.enabled?deskMessage('report.stop'):deskMessage('report.off')):
        renew?deskMessage(initial.rebind.decisions?'report.rebind_both':'report.rebind_review'):
        deskMessage(selected==='once'?'report.once_limit':'report.always_limit')
      terms.hidden=selected==='stop'
      error.textContent=invalid?changed:''
      error.hidden=!invalid
      save.disabled=busy||invalid||!selected||selected===original||selected!=='stop'&&blocked||
        selected==='once'&&!chosen()
    }
    async function apply(){
      update()
      if(save.disabled)throw Error(changed)
      const request={action:selected}
      if(renew)request.serial=initial.serial
      if(!renew||selected==='rebind')request.ref=ref(initial)
      if(selected==='once')Object.assign(request,{thread:chosen().id,revision:chosen().revision})
      busy=true;update()
      try{
        let result
        try{result=await api(renew?'lead-wake':'report-wake',request)}
        catch(e){
          if(!e.httpStatus){await refresh(false,true,true);throw Error(unconfirmed)}
          throw e
        }
        await refresh(false,true,true)
        const now=data?.[key]
        if(!now||!result||owner!==data.coordinator||data.settings?.canEdit!==true)throw Error(unconfirmed)
        if(renew){
          if(result.serial!==initial.serial+1||now.serial!==result.serial||now.rebind||
             [result,now].some(w=>w.always!==(selected==='rebind')||w.decisions!==(selected==='rebind'&&initial.rebind.decisions)))
            throw Error(unconfirmed)
          return deskMessage('runs.coordinator_wake_settings_saved')
        }
        if(!result.ref||result.ref===request.ref||result.ref!==now.ref||
           [result,now].some(w=>w.enabled!==(selected!=='stop')||w.always!==(selected==='always')||
             selected==='once'&&w.thread!==request.thread))throw Error(unconfirmed)
        return deskMessage('report.saved')
      }finally{busy=false;update()}
    }
    return {node,apply,update,get busy(){return busy}}
  }
  let wakeView,inlineView,reportView
  function leadSection(report=false){
    const section=el('section',report?'ps-group report-wake-section':'ps-group lead-wake-section')
    const response=el('div','ps-hint')
    response.setAttribute('role','status')
    function draw(){
      const save=btn('primary',async()=>{
        if(save.disabled||!section.isConnected||(report?reportView:inlineView)!==view)return
        response.textContent=''
        try{
          response.textContent=await view.apply()
          if(section.isConnected&&(report?reportView:inlineView)===view)draw()
        }catch(e){response.textContent=e.message}
      },saveLabel)
      const view=report?reportEditor(save):leadEditor(save)
      if(report)reportView=view
      else inlineView=view
      section.replaceChildren(el('div','ps-title',deskMessage(report?'report.title':'runs.coordinator_background_wake')),
        view.node,el('div','lead-wake-save',response,save))
      view.update()
    }
    draw()
    return section
  }
  function sync(){
    if(reportView){
      if(!reportView.node.isConnected)reportView=null
      else reportView.update()
    }
    if(inlineView){
      if(!inlineView.node.isConnected)inlineView=null
      else inlineView.update()
    }
    if(!wakeView)return
    if(!dialog.open||$('form').onsubmit!==wakeView.handler){wakeView=null;return}
    if(data?.settings?.canEdit!==true){dialog.close();wakeView=null;return}
    wakeView.update()
  }
  function pairEditor(select,badges,w,owner){
    const available=t=>!t.resolved&&!t.archived&&!t.nativeArchived&&!t.unavailable&&!t.transferring
    const rows=data.workers.filter(available).map(t=>({id:t.id,label:t.label,revision:t.revision}))
    const targets=el('div','run-targets pair-targets'),boxes=[]
    for(const t of rows){
      const tail=el('small','',t.id.slice(-6))
      if(w.enabled){
        if(w.threads.includes(t.id))targets.append(el('div','line',icon('chat'),el('span','',t.label),tail))
      }else{
        const check=el('input','')
        check.type='checkbox';check.value=t.id
        check.onchange=()=>update()
        boxes.push({check,t})
        targets.append(el('label','run-target',check,el('span','',t.label),tail))
      }
    }
    const selected=()=>boxes.filter(b=>b.check.checked).map(b=>b.t)
    const stale=()=>!allowed()||owner!==data.coordinator||w.ref!==data.pairWake?.ref||
      w.enabled!==data.pairWake?.enabled||!w.enabled&&(projectLocked()||dispatchOff()||data.unverified||
      selected().some(t=>!data.workers.some(v=>v.id===t.id&&v.revision===t.revision&&v.label===t.label&&available(v))))
    const note=info('')
    note.setAttribute('role','status')
    const view={update,busy:false}
    function update(){
      badges()
      const count=selected().length,invalid=stale()
      for(const {check} of boxes)check.disabled=view.busy||!check.checked&&count>=2
      note.textContent=invalid?changed:w.enabled?deskMessage(data.pairWake.active?'pair.on':data.pairWake.reconfirm?'pair.reconfirm':'pair.suspended'):
        rows.length<2?deskMessage('pair.unavailable'):deskMessage('pair.count',{n:count})
      $('submit').disabled=invalid||view.busy||!w.enabled&&count!==2
    }
    form(wakeTitle,[select,el('b','wake-usage',deskMessage('pair.heading')),note,targets,info(deskMessage('pair.scope')),
      info(deskMessage('pair.boundary'))],deskMessage('pair.cost'),deskMessage(w.enabled?'pair.disable':'pair.enable'),async()=>{
      if(wakeView!==view||view.busy||!dialog.open||$('form').onsubmit!==view.handler||stale())throw Error(changed)
      const chosen=selected()
      if(!w.enabled&&chosen.length!==2)throw Error(changed)
      const request={action:w.enabled?'stop':'enable',ref:w.ref}
      if(!w.enabled)Object.assign(request,{threads:chosen.map(t=>t.id),revisions:chosen.map(t=>t.revision)})
      view.busy=true;update()
      try{
        const response=await api('pair-wake',request)
        if(response.enabled!==!w.enabled||!response.ref||response.ref===w.ref)throw Error()
        if(dialog.open&&$('form').onsubmit===view.handler)dialog.close()
        await refresh(false,true,true)
        if(owner===data.coordinator)notice(response.enabled?deskMessage('pair.on'):deskMessage('pair.off'))
      }catch(e){
        if(!e.httpStatus)await refresh(false,true,true)
        throw Error(e.httpStatus?e.message:unconfirmed)
      }finally{view.busy=false}
    })
    view.handler=$('form').onsubmit
    wakeView=view
    update()
  }
  function settings(key){
    if(!allowed())return
    if(!Object.hasOwn(roles,key)||!data[key])key=enabled()[0]||(data.leadWake?'leadWake':'wake')
    const w=data[key]
    if(!w)return
    const owner=data.coordinator,lead=key==='leadWake'
    const select=el('div','wake-roles')
    select.setAttribute('role','group')
    select.setAttribute('aria-label',deskMessage('runs.choose_who_to_wake'))
    const tabs=[]
    for(const [id,name] of Object.entries(roles)){
      if(!data[id])continue
      const badge=el('small','')
      const b=btn('',()=>{if(!wakeView?.busy)settings(id)},name,badge)
      b.setAttribute('aria-pressed',String(id===key))
      select.append(b)
      tabs.push({id,badge})
    }
    function badges(){
      for(const {id,badge} of tabs){
        badge.className=data[id]?.active?'done':''
        badge.textContent=state(data[id])
      }
    }
    if(key==='pairWake')return pairEditor(select,badges,w,owner)
    if(lead||key==='reportWake'){
      const editor=lead?leadEditor($('submit')):reportEditor($('submit'))
      const view={get busy(){return editor.busy},update(){badges();editor.update()}}
      form(wakeTitle,[select,editor.node],'',saveLabel,async()=>{
        if(!dialog.open||$('form').onsubmit!==view.handler||wakeView!==view)throw Error(changed)
        const feedback=await editor.apply()
        if(dialog.open&&$('form').onsubmit===view.handler)dialog.close()
        notice(feedback)
      },()=>{if(wakeView===view)view.update()})
      view.handler=$('form').onsubmit
      wakeView=view
      view.update()
      return
    }
    const note=info(''),usage=el('b','wake-usage')
    note.setAttribute('role','status')
    const rule=info(deskMessage('runs.only_workers_whose_previous_turn_ended_normally'))
    const contents=[select,usage,note,rule]
    const eligible=data.workers.filter(t=>!t.resolved&&!t.archived&&!t.nativeArchived&&!t.unavailable&&!t.transferring)
    const unavailable=!w.active&&(projectLocked()||dispatchOff()||!eligible.length)
    const stale=()=>!allowed()||owner!==data.coordinator||data[key]?.serial!==w.serial||data[key]?.active!==w.active||
      (!w.active&&(projectLocked()||dispatchOff()))
    let hint,submit,request,feedback
    if(w.active){
      contents.push(el('div','run-targets',...eligible.filter(t=>w.threads.includes(t.id)).map(t=>el('div','line',icon('chat'),t.label+' · '+t.id.slice(-6)))))
      hint=deskMessage('runs.turning_this_off_stops_new_worker_wake')
      submit=deskMessage('runs.turn_off')
      request=()=>({action:'stop',serial:w.serial})
      feedback=roles[key]+deskMessage('runs.wake_ups_turned_off')
    }else if(unavailable){
      hint=!eligible.length?deskMessage('runs.link_an_available_worker_first'):deskMessage('runs.resume_the_project_and_enable_local_dispatch')
      submit=deskMessage('library.got_it')
    }else{
      const boxes=[]
      const targets=el('div','run-targets')
      for(const t of eligible){
        const check=el('input','')
        check.type='checkbox';check.value=t.id;boxes.push(check)
        targets.append(el('label','run-target',check,el('span','',t.label),el('small','',t.id.slice(-6))))
      }
      contents.push(el('b','',deskMessage('runs.select_workers')),targets)
      const limit=el('input','')
      Object.assign(limit,{type:'number',min:'1',max:'12',step:'1',value:'3',required:true})
      const duration=el('select','')
      for(const n of [15,60,120])duration.add(new Option(n+deskMessage('runs.min'),String(n)))
      contents.push(el('div','run-pair',el('label','',deskMessage('runs.duration'),duration),el('label','',deskMessage('runs.limit_1_12'),limit)),
        info(deskMessage('runs.only_new_assignments_questions_handoffs_and_related')))
      hint=deskMessage('runs.each_wake_up_may_start_a_codex')
      submit=deskMessage('runs.enable_temporarily')
      request=()=>{
        const minutes=+duration.value,budget=+limit.value
        if(![15,60,120].includes(minutes)||!Number.isInteger(budget)||budget<1||budget>12)throw Error(deskMessage('runs.select_a_duration_and_set_a_limit'))
        const payload={action:'enable',minutes,budget,serial:w.serial}
        payload.threads=boxes.filter(x=>x.checked).map(x=>x.value)
        if(!payload.threads.length||payload.threads.length>12)throw Error(deskMessage('runs.select_1_12_workers'))
        return payload
      }
      feedback=roles[key]+deskMessage('runs.temporary_wake_ups_enabled')
    }
    function update(){
      badges()
      const current=data[key]
      const invalid=stale()
      note.textContent=[wakeNote(key),invalid?changed:''].filter(Boolean).join(' · ')
      note.hidden=!note.textContent
      usage.hidden=!current?.active
      if(current?.active)usage.textContent=usageAt(current)
      if(request&&!view.busy)$('submit').disabled=invalid
    }
    const view={update}
    form(wakeTitle,contents,hint,submit,request?async()=>{
      if(!dialog.open||$('form').onsubmit!==view.handler||stale()||wakeView!==view)throw Error(changed)
      const payload=request()
      view.busy=true
      try{
        await api('wake',payload)
        if(dialog.open&&$('form').onsubmit===view.handler)dialog.close()
        await refresh(false,true,true)
        notice(feedback)
      }catch(e){
        if(!e.httpStatus){
          await refresh(false,true,true)
          throw Error(deskMessage('runs.no_receipt_recheck_the_wake_up_settings'))
        }
        if((e.original||e.message)===sourceText('native.runs.apply'))throw Error(changed)
        if((e.original||e.message)===sourceText('native.runs.apply_2'))throw Error(deskMessage('runs.handoff_required'))
        throw e
      }finally{view.busy=false}
    }:null)
    view.handler=$('form').onsubmit
    wakeView=view
    update()
  }
  function control(batch,action){
    if(!canManage()||action!=='pause'&&dispatchOff())return
    const workerDefault=data.workerDefault
    const pause=action==='pause', first=action==='first'
    const pending=batch.items.filter(i=>i.state==='queued')
    const items=first?pending.slice(0,1):pending
    const title=pause?deskMessage('runs.pause_batch'):first?deskMessage('runs.run_the_first_task'):deskMessage('runs.start_remaining_tasks')
    const contents=[info(deskMessage('runs.batch')+batch.id+deskMessage('runs.in_progress_task_limit')+batch.limit+deskMessage('runs.tasks')),
      info(deskMessage('runs.includes_other_in_progress_tasks_in_the'))]
    if(!pause)contents.push(info(modelSummary(workerDefault)),
      info(deskMessage('runs.batch_tasks_without_declared_write_paths_run')))
    if(!pause)for(const i of items)contents.push(el('details','run-prompt',
      el('summary','','#'+i.task+' · '+i.key+deskMessage('runs.view_instructions')),el('pre','',i.prompt)))
    form(title,contents,pause?deskMessage('runs.pause_new_assignments_active_threads_keep_running'):
      deskMessage('runs.when_ready_codex_will_start_a_new')+items.length+deskMessage('runs.tasks_this_uses_your_quota'),title,async()=>{
      await api('batch-control',{id:batch.id,action,workerDefault})
      await finish(pause?deskMessage('runs.new_assignments_paused'):deskMessage('runs.scheduled_track_progress_in_tasks'))
    })
  }
  function batches(){
    const out=el('section','run-batches',canManage()?el('div','line',btn('link',()=>startProject('batch'),icon('plan'),deskMessage('runs.plan_first_tasks'))):null)
    const tasks=new Map(data.tasks.map(t=>[t.id,t]))
    for(const b of data.batches||[]){
      const todo=b.items.filter(i=>i.state==='queued')
      const running=['first','all'].includes(b.mode)
      const done=b.items.filter(i=>tasks.get(i.task)?.state==='done').length
      const alert=b.items.some(i=>['unknown','changed'].includes(i.state))
      const state=alert?deskMessage('runs.check_required'):done===b.items.length?deskMessage('failure.completed'):!todo.length?deskMessage('runs.dispatched'):stateLabel[b.mode]
      const block=el('details','run-batch',el('summary','',
        deskMessage('runs.batch')+b.id+' · '+state,el('small','',done+'/'+b.items.length+deskMessage('runs.done'))))
      block.open=expanded.get(b.id)??(done!==b.items.length)
      block.ontoggle=()=>{if(block.isConnected)expanded.set(b.id,block.open)}
      for(const i of b.items){
        const task=tasks.get(i.task)
        const label=i.state==='started'&&task?names[task.state]:itemLabel[i.state]
        const row=btn('run-task',()=>visit({task:i.task}),el('span','','#'+i.task+' · '+(task?.title||i.key)),el('small','',label),icon('next'))
        row.disabled=!task
        block.append(row)
        if(i.note)block.append(el('div','run-note',deskContext.systemText(i.note)))
      }
      const ops=el('div','run-options')
      if(canManage()&&running)ops.append(btn('action',()=>control(b,'pause'),icon('stop'),deskMessage('runs.pause_dispatch')))
      else if(canManage()&&!dispatchOff()&&todo.length&&!alert&&!b.items.some(i=>i.state==='starting')){
        if(b.items[0].state==='queued')ops.append(btn('action',()=>control(b,'first'),deskMessage('runs.run_the_first_task')))
        if(todo.length>1||b.items[0].state!=='queued')ops.append(btn('action',()=>control(b,'all'),deskMessage('runs.start_remaining')+todo.length+deskMessage('runs.tasks')))
      }
      if(ops.children.length)block.append(ops)
      out.append(block)
    }
    return out
  }
  return {wakeButton,settings,batches,sync,summary,leadSection}
})()
