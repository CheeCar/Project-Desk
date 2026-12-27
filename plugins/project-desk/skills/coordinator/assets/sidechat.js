'use strict'

// The side conversation stays in this dialog. Never touch the thread draft,
// routing stack, durable storage or the worker's live conversation controls.
const deskSideChat=(()=>{
  const box=el('dialog','side-chat')
  let title
  deskOnLanguage(()=>{
    title=deskMessage('activity.temporary_side_chat')
    box.setAttribute('aria-label',title)
  })
  document.body.append(box)
  let session=null
  let messages
  deskOnLanguage(()=>{
    messages=new Map([
      [sourceText('sidechat.another_side_chat_is_still_running'),deskMessage('sidechat.another_side_chat_is_still_running')],
      [sourceText('sidechat.this_side_chat_has_expired'),deskMessage('sidechat.this_side_chat_has_expired')],
      [sourceText('sidechat.all_project_slots_are_occupied_try_again'),deskMessage('sidechat.all_project_slots_are_occupied_try_again')],
      [sourceText('sidechat.this_thread_changed_refresh_and_try_again'),deskMessage('sidechat.this_thread_changed_refresh_and_try_again')],
      [sourceText('sidechat.this_request_was_already_submitted'),deskMessage('sidechat.this_request_was_already_submitted')],
      [sourceText('sidechat.complete_or_cancel_the_handoff_first'),deskMessage('sidechat.complete_or_cancel_the_handoff_first')]
    ])
  })
  function open(w,quote){
    if(session||box.open)return
    const selected=typeof quote==='string'?quote.trim():''
    if(!selected||[...selected].length>6000){
      notice(deskMessage('sidechat.select_1_to_6_000_characters_from'))
      return
    }
    if(!w?.id||!data?.settings?.canEdit||w.archived||w.unavailable||projectLocked()||dispatchOff()){
      notice(deskMessage('sidechat.side_chat_requires_the_coordinator_panel_with'))
      return
    }
    const current=session={}
    let key=null,timeout,previous=null,stopping=false,partial=null
    let previousProof=null,needsReopen=false
    const heading=el('div','sc-head line',icon('chat'),el('strong','',title),grow(),
      compactIcon('close',deskMessage('sidechat.close_side_chat'),()=>leave()))
    const quoteBox=el('blockquote','sc-quote',selected)
    const transcript=el('div','sc-history')
    const origin=btn('sc-origin',()=>leave(),icon('back'),el('bdi','',deskMessage('sidechat.return_to',{name:w.label})),w.id.slice(-6))
    origin.title=w.label+' · '+w.id.slice(-6)
    const source=el('div','sc-source',origin,quoteBox)
    const body=el('div','sc-body',transcript)
    const input=el('textarea','sc-input')
    input.rows=3;input.maxLength=2000
    input.placeholder=deskMessage('sidechat.ask_about_this_selection')
    input.setAttribute('aria-label',deskMessage('sidechat.side_chat_question'))
    const hint=el('div','sc-caption',deskMessage('sidechat.only_the_selection_question_and_last_exchange'))
    const status=el('div','sc-status',chatSendHint)
    status.setAttribute('role','status')
    const ask=btn('primary',send,deskMessage('sidechat.ask'),icon('send'))
    const stop=btn('action',interrupt,icon('stop'),deskMessage('sidechat.stop'))
    const controls=el('div','sc-controls line',status,grow(),stop,ask)
    const composer=el('div','sc-compose',hint,input,controls)
    box.replaceChildren(heading,source,body,composer)
    function update(){
      ask.hidden=!!key;stop.hidden=!key;stop.disabled=stopping
      ask.disabled=!!key||needsReopen||!input.value.trim()||projectLocked()||dispatchOff()
      input.readOnly=!!key
    }
    function report(text,bad=false){
      status.textContent=text
      status.classList.toggle('sc-error',bad)
    }
    function isCurrent(id){return session===current&&key===id}
    function leave(){
      if(session!==current)return
      clearTimeout(timeout)
      if(key&&!stopping)api('sidechat-stop',{key}).catch(()=>{})
      key=null;session=null;previous=null;previousProof=null
      box.close();box.replaceChildren()
      box.oncancel=box.onkeydown=null
      window.removeEventListener('pagehide',leave)
    }
    async function interrupt(){
      if(stopping||!key)return
      const id=key
      stopping=true;update()
      report(deskMessage('chat.stopping_2'))
      try{await api('sidechat-stop',{key:id})}
      catch{
        if(!isCurrent(id))return
        stopping=false;update()
        report(deskMessage('sidechat.stop_unconfirmed_try_again'),true)
      }
    }
    function finish(text,bad){
      key=null;stopping=false;clearTimeout(timeout)
      report(text||(!needsReopen?chatSendHint:''),bad);update();input.focus()
    }
    function fail(error){
      const known=messages.get(error.message)
      const message=known?known:
        deskMessage('sidechat.side_chat_unconfirmed_no_automatic_retry')
      if(partial)partial.textContent=deskMessage('sidechat.incomplete')
      finish(message,true)
    }
    async function poll(id,question){
      if(!isCurrent(id))return
      try{
        const result=await api('sidechat-watch',{key:id})
        if(!isCurrent(id))return
        const follow=body.scrollHeight-body.scrollTop-body.clientHeight<65
        if(result.answer){
          partial.textContent=result.answer
          if(result.truncated)partial.append(el('div','sc-truncated',
            deskMessage('sidechat.answer_truncated_only_the_first_12_000')))
          if(follow)body.scrollTop=body.scrollHeight
        }
        if(['starting','running'].includes(result.state)){
          if(!stopping)report(result.state==='starting'?deskMessage('sidechat.starting'):deskMessage('sidechat.answering'))
          timeout=setTimeout(()=>poll(id,question),480)
        }else if(result.state==='completed'&&result.answer){
          const followUp=!result.truncated&&!!result.proof
          previous=followUp?{question,answer:result.answer}:null
          previousProof=followUp?result.proof:null
          input.value=''
          input.placeholder=followUp?deskMessage('sidechat.ask_a_follow_up'):deskMessage('sidechat.ask_about_the_selection_again')
          ask.replaceChildren(followUp?deskMessage('sidechat.follow_up'):deskMessage('sidechat.ask_again'),icon('send'))
          finish(followUp?'':deskMessage('sidechat.only_the_selection_and_new_question_will'),false)
        }else{
          needsReopen=result.state==='provider'
          const note={
            stopped:deskMessage('failure.stopped'),
            provider:deskMessage('sidechat.the_provider_changed_or_could_not_be'),
            blocked:deskMessage('sidechat.stopped_because_side_chat_cannot_use_tools'),
            timeout:deskMessage('sidechat.side_chat_timed_out')
          }[result.state]||deskMessage('sidechat.side_chat_failed_check_the_service')
          partial.textContent=note
          finish('',false)
        }
      }catch(error){if(isCurrent(id))fail(error)}
    }
    async function send(){
      if(key||!input.value.trim()||ask.disabled||session!==current)return
      const question=input.value.trim()
      const id=key=crypto.randomUUID()
      partial=null
      update();report(deskMessage('sidechat.checking_thread'))
      try{
        await api('sidechat-send',{thread:w.id,revision:w.revision,key:id,quote:selected,question,previous,previousProof})
        if(!isCurrent(id)){
          api('sidechat-stop',{key:id}).catch(()=>{})
          return
        }
        partial=el('div','sc-answer','…')
        transcript.append(el('div','sc-question',question),partial)
        while(transcript.childElementCount>20)transcript.firstElementChild.remove()
        body.scrollTop=body.scrollHeight
        await poll(id,question)
      }catch(error){if(isCurrent(id))fail(error)}
    }
    current.leave=leave
    input.oninput=update
    bindChatEnter(input,ask)
    box.onkeydown=e=>e.stopPropagation()
    box.oncancel=e=>{e.preventDefault();leave()}
    window.addEventListener('pagehide',leave)
    update();box.showModal();input.focus()
  }
  return {open,close:()=>session?.leave()}
})()
