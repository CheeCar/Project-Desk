'use strict'

// Merge public board events into the visible transcript only. No inbox reads,
// delivery receipts, model prompts or writes to the original Codex thread.
const deskTimeline=(()=>{
  const expanded=new Set(),collapsed=new Set()
  let scope
  const utc=s=>Date.parse(s.replace(' ','T')+'Z')
  function merge(lines,id,board){
    const seen=new Set(),events=[],wakes=new Map()
    const current=JSON.stringify([board.root,board.coordinator,board.away?.scope,board.settings?.canEdit])
    if(current!==scope){expanded.clear();collapsed.clear();scope=current}
    for(const m of board.messages||[]){
      if((m.sender!==id&&m.recipient!==id)||seen.has(m.id))continue
      seen.add(m.id)
      const sent=m.sender===id,peer=sent?m.recipient:m.sender
      const label=sent?m.recipientName:m.senderName
      const name=peer&&peer===board.coordinator?deskMessage('activity.coordinator'):
        !label||label===sourceText('timeline.former_member')?deskMessage('timeline.former_member'):label
      events.push({type:'exchange',at:utc(m.utc),order:m.id,peer,name,sent,message:m})
    }
    if(board.settings?.canEdit===true){
      for(const m of [...(board.threadQuestions||[]),...(board.decisionRequests||[])]){
        if(!['ask','decision'].includes(m.kind)||!m.ref||seen.has(m.ref)||![m.sender,m.recipient].includes(id))continue
        seen.add(m.ref)
        const sent=m.sender===id,peer=sent?m.recipient:m.sender
        const name=peer===board.coordinator?deskMessage('activity.coordinator'):sent?m.recipientName:m.senderName
        const q={type:'exchange',direct:true,at:utc(m.utc),order:m.id,peer,name,sent,message:m}
        if(m.kind==='ask'){
          const turn=sent?m.answerWakeTurn:m.wakeTurn
          const ref=sent?m.answerRef:m.ref,number=sent?m.answerId:m.id
          if(turn&&ref&&number&&['sent','processed'].includes(sent?m.answerDelivery:m.delivery))
            wakes.set(turn,{number,ref,question:m.text,answer:m.answer,sent})
        }
        events.push(q)
        if(m.answerId&&m.answered)events.push({...q,reply:true,sent:!sent,at:utc(m.answered),order:m.answerId})
      }
    }
    for(const item of board.github?.repos||[]){
      if(item.added&&item.task&&board.tasks.some(t=>t.id===item.task&&t.thread===id))
        events.push({type:'repository',slug:item.slug,at:utc(item.added),order:0})
    }
    events.sort((a,b)=>a.at-b.at||a.order-b.order)
    const rows=[]
    let pos=0
    function insert(until){
      while(pos<events.length&&(until===Infinity||events[pos].at<=until)){
        const e=events[pos++],last=rows.at(-1)
        if(e.type==='repository'){rows.push(e);continue}
        if(e.direct)rows.push({type:'exchange',key:id+'/notice/'+e.message.ref+'/'+e.order,name:e.name,peer:e.peer,entries:[e]})
        else if(last?.type==='exchange'&&!last.entries[0].direct&&last.peer===e.peer&&(e.peer||last.entries[0].message.task===e.message.task))
          last.entries.push(e)
        else rows.push({type:e.type,key:id+'/'+e.order,name:e.name,peer:e.peer,entries:[e]})
      }
    }
    for(const line of lines){
      // Only suppress a verified wake instruction or an exact duplicate
      // within its own turn. Never match on message text alone.
      const wake=line.turn&&!line.pending&&line.phase!=='steer'&&wakes.get(line.turn)
      if(wake&&line.text&&!line.truncated){
        if(line.role==='user'&&line.text.startsWith('Project Desk thread '+(wake.sent?'answer':'question')+'. ')&&
            line.text.includes(' notify show '+wake.number+' --ref '+wake.ref+' '))continue
        if(line.role==='assistant'&&(line.text===wake.question||line.text===wake.answer))continue
      }
      if(line.pending)insert(Infinity)
      else if(Number.isFinite(line.at)){
        const at=line.at<1e12?line.at*1000:line.at
        // Board timestamps use whole seconds. Keep the initial prompt first on ties.
        insert(line.role==='user'?Math.floor(at/1000)*1000-1:at)
      }
      if(line.text||line.type==='progress')rows.push(line)
    }
    insert(Infinity)
    return rows
  }
  const direction=e=>(e.sent?deskMessage('timeline.sent_to'):deskMessage('timeline.from'))+e.name
  function result(e){
    const m=e.message
    if(m.kind==='decision')return m.response==='pending'?deskMessage('timeline.awaiting_choice'):
      m.response==='selected'?deskMessage('collab.selected'):deskMessage('chat.declined')
    return !m.answerId?deskMessage('timeline.awaiting_reply'):(e.sent===!!e.reply?deskMessage('collab.replied'):deskMessage('timeline.reply_received'))
  }
  function toggle(box,key,open){
    const memory=open?collapsed:expanded
    box.open=open!==memory.has(key)
    box.ontoggle=()=>{
      if(!box.isConnected)return
      if(box.open===open)memory.delete(key)
      else memory.add(key)
    }
  }
  function content(key,value){
    const text=el('div','exchange-text',value)
    if(value.length<=360&&value.split('\n').length<=6)return text
    const summary=el('summary','',el('span','exchange-preview',Array.from(value).slice(0,120).join('')+'…'),
      el('span','exchange-more',deskMessage('timeline.full_message')),el('span','exchange-less',deskMessage('timeline.less')))
    const box=el('details','exchange-long',summary,text)
    toggle(box,key+'/text',false)
    return box
  }
  function deliveryLabel(e){
    const m=e.message,wake=data.wake,delivery=e.reply?m.answerDelivery:m.delivery
    if(delivery==='unknown'&&data.pairWake?.waiting?.[e.order]==='checking')return deskMessage('timeline.checking_delivery')
    if(delivery==='unknown')return deskMessage('timeline.wake_unconfirmed_no_automatic_retry')
    if(delivery==='queued')return deskMessage('timeline.desktop_queued')
    if(delivery==='processed')return deskMessage('timeline.desktop_processed')
    if(delivery==='sent')return deskMessage('timeline.wake_sent')
    if(!e.reply&&m.answerId)return deskMessage('timeline.answered_without_wake')
    const to=e.reply?m.sender:m.recipient
    const pair=data.pairWake
    const paired=pair?.enabled&&Number.isSafeInteger(pair.after)&&m.id>pair.after&&
      pair.threads?.includes(m.sender)&&pair.threads.includes(m.recipient)
    const timed=wake?.active&&wake.threads?.includes(to)&&Number.isSafeInteger(wake.directAfter)&&e.order>wake.directAfter
    if(paired&&!pair.active&&!timed)return deskMessage('timeline.wake_paused')
    if(!paired&&!timed)
      return deskMessage('timeline.no_wake')
    if(data.backgroundError||data.unverified||data.environment?.enabled===false||
        data.lifecycle&&data.lifecycle.state!=='active'||data.workers.some(w=>
          [m.sender,m.recipient].includes(w.id)&&(w.unavailable||w.resolved||w.transferring)))
      return deskMessage('timeline.wake_paused')
    if(paired){
      const reason=pair.waiting?.[e.order]
      if(reason==='desktop')return deskMessage('timeline.desktop_retry')
      if(reason==='busy')return deskMessage('timeline.desktop_busy')
      if(reason==='access')return deskMessage('timeline.desktop_access')
      if(reason==='check')return deskMessage('timeline.desktop_check')
    }
    return deskMessage('timeline.wake_waiting')
  }
  function renderQuestion(row,e,openPeer){
    const m=e.message,title=direction(e),reply=e.reply
    const number=reply?deskMessage('timeline.reply_to',{reply:m.answerId,question:m.id}):deskMessage('timeline.question')+m.id
    const delivery=reply?m.answerDelivery:m.delivery,receipt=reply?m.answerReceived:m.received
    const name=el('span','exchange-name',title)
    const available=data.workers.some(w=>w.id===row.peer&&!w.archived&&!w.unavailable&&!w.resolved)
    const box=el('details','thread-exchange thread-direct')
    box.dataset.exchange=reply?m.answerRef||'':m.ref
    const peer=available?btn('link exchange-peer',()=>openPeer({thread:row.peer,exchange:box.dataset.exchange||m.ref}),
      name,icon('next')):name
    peer.title=title+' · '+row.peer.slice(-6)
    if(available)peer.setAttribute('aria-label',title+' · '+deskMessage('timeline.view')+row.name)
    const label=deliveryLabel(e)
    const info=el('div','exchange-facts',el('span','',number),el('span','',result(e)),el('span','',label),
      el('span','',receipt?deskMessage('collab.acknowledged'):deskMessage('timeline.not_acknowledged')),receipt?time(receipt):null)
    const key=row.key+'/facts'
    info.hidden=!expanded.has(key)
    const more=btn('link exchange-details',()=>{
      box.open=true
      info.hidden=!info.hidden
      if(info.hidden)expanded.delete(key)
      else expanded.add(key)
      more.setAttribute('aria-expanded',String(!info.hidden))
    },icon('more'))
    more.title=deskMessage('timeline.details')+' · '+number
    more.setAttribute('aria-label',more.title)
    more.setAttribute('aria-expanded',String(!info.hidden))
    const source=reply?btn('link exchange-reference',()=>jump(box.parentElement,m.ref),'↩ #'+m.id):null
    if(source){
      source.title=number
      source.setAttribute('aria-label',number)
    }
    const heading=el('summary','exchange-head',peer,source,time(reply?m.answered:m.utc),more,icon('down'))
    heading.setAttribute('aria-label',title+' · '+number+' · '+result(e))
    box.append(heading,content(row.key,reply?m.answer:m.text))
    const flags=[]
    if(!m.answerId)flags.push(result(e))
    if(['queued','unknown'].includes(delivery)||!m.answerId&&delivery==='processed'||!delivery&&(reply||!m.answerId)){
      flags.push(label===deskMessage('timeline.no_wake')?deskMessage('timeline.no_wake_short'):label)
    }
    if(flags.length)box.append(el('div','exchange-delivery',flags.join(' · ')))
    box.append(info)
    toggle(box,row.key,true)
    return box
  }
  function render(row,openPeer=visit){
    if(row.type==='repository')return el('div','thread-join',el('span','',deskMessage('timeline.added'),el('code','',row.slug),deskMessage('timeline.to_this_thread')))
    const title=Array.from(new Set(row.entries.map(direction))).join(', ')
    const first=row.entries[0]
    if(first.direct&&first.message.kind==='ask')return renderQuestion(row,first,typeof openPeer==='function'?openPeer:visit)
    const heading=el('summary','',el('span','',title),first.direct?el('span','exchange-status',result(first)):null,icon('down'))
    const box=el('details','thread-exchange',heading)
    if(first.direct&&!first.reply)box.dataset.exchange=first.message.ref
    toggle(box,row.key,false)
    for(const e of row.entries){
      const m=e.message
      if(e.direct){
        const receipt=e.reply?m.answerReceived:m.received
        const delivery=e.reply?m.answerDelivery:m.delivery
        const label=el('span','',deskMessage('timeline.decision')+m.id)
        const section=el('section','',el('div','exchange-meta',label,grow(),
          el('span','',receipt?deskMessage('collab.acknowledged'):deskMessage('timeline.not_acknowledged')),time(e.reply?m.answered:m.utc)))
        if(m.summary)section.append(el('div','small',m.summary))
        if(e.reply)section.append(el('blockquote','exchange-source',m.text))
        section.append(messageText({role:'coordination',text:e.reply?
          m.choice?m.options[m.choice-1].label:deskMessage('chat.declined'):m.text}))
        if(delivery==='unknown')section.append(el('div','small',deskMessage('timeline.wake_unconfirmed_no_automatic_retry')))
        box.append(section)
        continue
      }
      const meta=el('div','exchange-meta',el('span','',direction(e)),grow(),
        el('span','',coordinationUI.kinds[m.kind]||deskMessage('timeline.coordination'),' · ',coordinationUI.states[m.state]||''),time(m.utc))
      const section=el('section','',meta,messageText({role:'coordination',text:m.text}))
      if(m.file){
        const file=data.files.find(f=>f.task===m.task&&f.path===m.file)
        section.append(file?fileRow(file):el('div','small',icon('file'),' ',m.file))
      }
      box.append(section)
    }
    const links=el('div','exchange-links')
    if(row.peer&&row.peer===data.coordinator)links.append(link(row.peer,deskMessage('timeline.view_coordinator')))
    else if(row.peer&&data.workers.some(w=>w.id===row.peer&&!w.archived&&!w.unavailable))
      links.append(btn('link',()=>visit({thread:row.peer}),deskMessage('timeline.view')+row.name,icon('next')))
    const task=row.entries.at(-1).message.task
    if(first.direct&&first.message.kind==='decision')
      links.append(btn('link',()=>coordinationUI.open({decision:first.message.id}),deskMessage('collab.view_decision')))
    if(task&&data.tasks.some(t=>t.id===task))links.append(btn('link',()=>coordinationUI.open({task}),deskMessage('timeline.task',{id:task})))
    box.append(links)
    return box
  }
  function jump(body,ref){
    const records=Array.from(body.querySelectorAll('.thread-exchange'))
    const box=ref?records.find(n=>n.dataset.exchange===ref):records.at(-1)
    if(!box)return
    box.open=true
    box.querySelector('summary').focus({preventScroll:true})
    box.scrollIntoView({block:'start'})
  }
  // A bounded, read-only history separate from the global inbox snapshot.
  // Do not reuse a page after a board, membership or viewer change.
  function browse(ref,here){
    const host=el('div','exchange-history'),scope=pageScope()
    const roster=()=>JSON.stringify(data.workers.map(w=>[w.id,w.revision,w.resolved,w.unavailable,w.archived,w.nativeArchived]))
    const members=roster(),thread=ref.thread
    const valid=()=>here()&&pageScope()===scope&&data.settings?.canEdit===true&&roster()===members&&
      data.workers.some(w=>w.id===thread&&w.revision===ref.revision&&!w.unavailable&&!w.resolved&&!w.archived&&!w.nativeArchived)
    const current=()=>dialog.open&&host.isConnected&&valid()
    if(!valid()||dialog.open)return
    form(deskMessage('timeline.all'),[host],'',deskMessage('shell.close'),null)
    const pages=[{}]
    async function read(){
      if(!current())return
      host.replaceChildren(el('p','small',deskMessage('chat.loading_thread')))
      try{
        const page=await api('thread-exchanges',{...ref,...pages.at(-1)})
        if(!current())return
        if(page.thread!==thread||!Array.isArray(page.questions)||page.questions.some(q=>q.kind!=='ask'||
          ![q.sender,q.recipient].includes(thread)||![q.sender,q.recipient].every(id=>
            data.workers.some(w=>w.id===id&&!w.archived&&!w.resolved&&!w.unavailable&&!w.nativeArchived))))throw Error()
        const rows=merge([],thread,{...data,messages:[],github:null,decisionRequests:[],threadQuestions:page.questions})
        const links=el('div','line')
        if(pages.length>1)links.append(btn('link',()=>{pages.pop();read()},deskMessage('timeline.newer')))
        const last=page.questions.at(-1)
        if(page.more&&last)links.append(btn('link',()=>{
          pages.push({before:last.id,ref:last.ref});read()
        },deskMessage('timeline.older')))
        host.replaceChildren(links)
        if(!rows.length)host.append(el('p','small',deskMessage('timeline.end')))
        for(const row of rows)host.append(render({...row,key:'archive/'+row.key},target=>{
          if(current()){dialog.close();visit(target)}
        }))
        host.scrollIntoView({block:'start'})
      }catch(e){if(current())host.replaceChildren(el('p','small',deskMessage('timeline.stale')))}
    }
    read()
    return dismiss=>{if(dialog.open&&host.isConnected&&(dismiss||!valid()))dialog.close()}
  }
  return {merge,render,jump,browse}
})()
