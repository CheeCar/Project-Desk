'use strict'

// A check reads the original thread. Acknowledgement never resends a turn.
window.deskFailure=(()=>{
  let heading,advice,labels
  deskOnLanguage(()=>{
    heading=deskMessage('failure.review_incident')
    advice={
      unknown:deskMessage('failure.the_outcome_is_uncertain_check_the_last'),
      failed:deskMessage('failure.check_the_last_successful_step_in_the'),
      context:deskMessage('failure.the_context_window_is_full_check_for'),
      limit:deskMessage('failure.a_usage_or_session_limit_was_reached'),
      billing:deskMessage('failure.check_spending_limits_with_the_provider_before'),
      auth:deskMessage('failure.check_sign_in_and_access_for_the'),
      network:deskMessage('failure.the_connection_dropped_check_whether_the_request'),
      busy:deskMessage('failure.the_service_is_busy_or_throttled_check'),
      badRequest:deskMessage('failure.check_the_model_reasoning_effort_and_attachment'),
      server:deskMessage('failure.the_service_reported_an_error_check_whether')
    }
    labels={active:deskMessage('failure.running'),queued:deskMessage('failure.messages_queued'),
      completed:deskMessage('failure.completed'),interrupted:deskMessage('failure.stopped'),failed:deskMessage('failure.failed')}
  })
  function help(){
    const text=name=>deskMessage('guide.'+name)
    const version=deskBundles.productVersion
    const stamp=[version?'Project Desk '+version:deskMessage('attention.unverified'),
      deskMessage('guide.checked',{date:'2026-12-27 UTC'})].join(' · ')
    const group=el('details','desk-guide',el('summary','',text('title')),el('div','small',stamp))
    for(const [area,items] of [['cloud',['removed','startup']],['setup',['repo','access']],
      ['plans',['limit']],['threads',['context','client']],['scope',['device','routes']]]){
      const part=el('details','',el('summary','',text(area)))
      for(const id of items)part.append(el('p','',el('b','',text(id)),el('br',''),text(id+'Next')))
      group.append(part)
    }
    return group
  }
  const box=el('dialog','incident')
  deskOnLanguage(()=>box.setAttribute('aria-label',heading))
  box.oncancel=e=>{e.preventDefault();close()}
  box.addEventListener('keydown',e=>e.stopPropagation())
  document.body.append(box)
  let item=null,seq=0,signature='',loading=false,result=null,error=false
  function current(){
    return connected&&item&&data?.attention?.items.find(i=>i.kind==='failure'&&
      i.key===item.key&&i.thread===item.thread&&i.activity===item.activity)
  }
  function allowed(){return current()&&data.settings?.canEdit&&!projectLocked()}
  function close(){
    ++seq
    if(box.open)box.close()
    item=result=null
    signature=''
    loading=error=false
  }
  function back(){close();window.deskAttention.open()}
  function original(){
    if(!current()||!data.workers.some(w=>w.id===item.thread))return sync()
    const thread=item.thread
    close();switchTo('threads',true);visit({thread})
  }
  async function check(mark=false){
    if(loading||!allowed()||(mark&&!result?.ticket))return
    const request=++seq
    const args={thread:item.thread,activity:item.activity}
    if(mark)args.ticket=result.ticket
    error=false;result=null;loading=true;draw()
    try{
      const value=await api(mark?'failure-review':'failure-check',args)
      if(request!==seq)return
      if(mark){
        back()
        await refresh(false,true,true)
        return
      }
      if(allowed())result=value
    }catch(e){
      if(request===seq)error=true
    }finally{
      if(request===seq){loading=false;draw()}
    }
  }
  function draw(){
    if(!item)return
    const was=box.querySelector(':focus')?.dataset.action
    const verify=compactIcon('refresh',deskMessage('context-window.check_again'),()=>check())
    verify.disabled=loading||!allowed()
    verify.dataset.action='check'
    const head=el('div','line',compactIcon('back',deskMessage('failure.back_to_inbox'),back),
      el('strong','',heading),grow(),verify,compactIcon('close',deskMessage('shell.close'),close))
    const body=el('div','incident-body',el('b','',item.title),
      el('div','small',deskMessage('guide.activity',{n:item.activity}),item.utc?' · ':null,
        item.utc?time(item.utc):null,item.task?' · #'+item.task:null))
    const status=el('div','incident-status')
    status.setAttribute('role','status')
    if(!current())status.append(deskMessage('failure.the_incident_or_thread_changed_return_to'))
    else if(!allowed())status.append(deskMessage('failure.the_current_coordinator_can_check_this_when'))
    else if(loading)status.append(deskMessage('failure.checking_the_original_thread_and_queue'))
    else if(error)status.append(deskMessage('failure.could_not_confirm_the_latest_state_the'))
    else if(result){
      status.append(el('div','line',deskMessage('failure.latest_status'),grow(),el('b','',labels[result.status]||'—')),
        el('div','small',deskMessage('failure.checked_at'),time(result.utc)))
      if(result.sameTurn){
        const steps=result.commands
        status.append(el('div','',steps?deskMessage('guide.progress',{done:steps.completed,other:steps.other}):
          deskMessage('cloud.noSteps')))
      }
      if(!result.ticket)status.append(el('p','',deskMessage('failure.wait_until_the_thread_and_its_queue')))
      else if(!result.sameTurn)status.append(el('p','',deskMessage('failure.the_latest_turn_may_be_different_check')))
      if(result.changed)status.append(el('p','',deskMessage('failure.task_scope_or_project_settings_changed_check')))
    }
    body.append(el('p','',advice[item.code]||advice.failed),status,help())
    const actions=el('div','actions')
    if(current()&&data.workers.some(w=>w.id===item.thread)){
      const thread=btn('action',original,deskMessage('failure.open_original_thread'))
      thread.dataset.action='thread'
      actions.append(thread)
    }
    if(result?.ticket&&allowed()){
      body.append(el('div','small',deskMessage('failure.marking_this_reviewed_only_clears_the_incident')))
      actions.append(btn('primary',()=>check(true),deskMessage('failure.mark_reviewed')))
    }else if(error&&allowed())actions.append(btn('action',()=>check(),deskMessage('context-window.check_again')))
    if(!current())actions.append(btn('action',back,deskMessage('failure.back_to_inbox')))
    box.replaceChildren(head,body,actions)
    if(was)box.querySelector('[data-action="'+was+'"]')?.focus({preventScroll:true})
  }
  function sync(){
    if(!box.open)return
    if(!connected||!data||data.setup)return close()
    const stamp=JSON.stringify([current(),!!allowed()])
    if(stamp!==signature){
      signature=stamp
      if(!allowed()){++seq;loading=error=false;result=null}
      draw()
    }
  }
  function open(i){
    close()
    item=i
    draw()
    box.showModal()
    sync()
    check()
  }
  return {open,close,sync,help,isOpen:()=>box.open}
})()
