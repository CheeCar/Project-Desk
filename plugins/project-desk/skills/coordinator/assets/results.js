'use strict'

// Read the validated board projection. No chat text or file paths are parsed
// to infer a relationship between a review and a task with the same number.
window.deskResults=(()=>{
  let heading=deskMessage('results.recent_results')
  const list=el('div','rs-list'),tabs=el('div','rs-tabs'),note=el('div','small rs-note')
  const search=el('input','rs-search'),warning=el('div','rs-warning')
  search.type='search';search.placeholder=deskMessage('work.results_search')
  search.setAttribute('aria-label',search.placeholder)
  search.oninput=()=>{list.scrollTop=0;sync()}
  warning.setAttribute('role','status')
  const box=el('dialog','',el('div','line rs-heading',el('strong','',heading),grow(),
    compactIcon('refresh',deskMessage('work.recheck'),()=>refresh(false,true,true)),
    compactIcon('close',deskMessage('results.close_recent_results'),close)),search,tabs,warning,list,note)
  box.id='desk-results'
  deskOnLanguage(changed=>{
    heading=deskMessage('results.recent_results')
    box.setAttribute('aria-label',heading)
    if(!changed)return
    box.querySelector('strong').textContent=heading
    search.placeholder=deskMessage('work.results_search')
    search.setAttribute('aria-label',search.placeholder)
    const buttons=box.querySelectorAll('.rs-heading button')
    deskButtonTitle(buttons[0],'work.recheck')
    deskButtonTitle(buttons[1],'results.close_recent_results')
  })
  box.onkeydown=e=>e.stopPropagation()
  box.oncancel=e=>{e.preventDefault();close()}
  document.body.append(box)
  let mode='all',stamp='',generation=0,opened='',selected=null
  const expanded=new Set()
  const editor=()=>data?.settings?.canEdit===true
  const worker=id=>id&&data.workers.find(w=>w.id===id&&!w.archived&&!w.nativeArchived&&!w.unavailable)
  const rows=()=>data?.results?.items||[]
  const scope=()=>[data.root,data.coordinator,data.away?.scope,editor()]
  const dates=utc=>utc?time(utc).title:deskMessage('results.time_not_recorded')
  function resolve(r){
    if(!r.ref)return
    if(r.kind==='task'&&['approved','done'].includes(r.outcome)){
      const task=data.tasks.find(t=>t.id===r.id&&t.state==='done'&&t.revision===r.revision&&t.thread===r.thread)
      if(!task)return
      const ids=new Set(r.files||[])
      const files=data.files.filter(f=>f.task===task.id&&ids.has(f.id))
      const decision=editor()&&r.decision&&data.messages?.find(m=>m.id===r.decision&&m.task===task.id&&
        m.kind==='decision'&&m.replyTo===r.submission&&m.sender===data.coordinator&&m.recipient===r.thread)
      return {r,task,files,decision,w:worker(task.thread)}
    }
    if(!editor()||data.unverified||r.kind!=='review'||r.outcome!=='approved')return
    const w=worker(r.thread)
    const review=data.reviews?.find(v=>v.id===r.id&&v.sender===r.thread&&v.state==='approved'&&v.decided===r.utc)
    if(w&&review)return {r,w,review}
  }
  function identity(x){
    return JSON.stringify([scope(),x.r,x.task?.title,x.task?.note,x.task?.archived,x.w?.revision,x.w?.label,x.review,x.files,x.decision])
  }
  function remember(x){
    return {key:identity(x),ref:x.r.ref,kind:x.r.kind,id:x.r.id,utc:x.r.utc,
      title:x.task?.title||x.review?.text||''}
  }
  function resume(view){
    if(!connected||!data?.results||data.setup||view.owner!==JSON.stringify(scope())||box.open)return
    mode=view.mode;search.value=view.query;selected=view.selected
    for(const ref of view.expanded)expanded.add(ref)
    expanded.add(selected.ref)
    open(true)
    list.scrollTop=view.y
    const row=[...list.children].find(n=>n.dataset.resultRef===selected.ref&&n.dataset.resultKind===selected.kind)
    const target=row?.querySelector('summary')||search
    target.focus?.({preventScroll:true})
  }
  function entry(x){
    const {r,w,review,task,files,decision}=x
    const key=identity(x),cycle=generation
    const valid=()=>{
      if(!box.open||!connected||!data||cycle!==generation)return false
      const row=rows().find(v=>v.ref===r.ref&&v.kind===r.kind&&v.id===r.id)
      const now=row&&resolve(row)
      return !!now&&identity(now)===key
    }
    const jump=(text,fn,destination)=>btn('link',()=>{
      if(!valid())return sync()
      const view={owner:opened,mode,query:search.value,y:list.scrollTop,expanded:[...expanded],selected:remember(x)}
      close()
      if(destination&&typeof visitResult==='function')return visitResult(destination,()=>resume(view))
      fn()
    },text,icon('next'))
    const kind=review?deskMessage('collab.thread_review'):deskMessage('collab.task')
    const outcome=r.outcome==='approved'?deskMessage('results.approved'):deskMessage('failure.completed')
    const title=review?review.text:task.title
    const row=el('details','rs-item',el('summary','',
      el('span','line rs-kind',kind+r.id,task?.archived?deskMessage('results.archived'):null,grow(),
        el('span','rs-outcome',outcome)),
      el('b','rs-title',title),el('span','rs-meta',
        r.utc?(review?deskMessage('results.approved_2'):deskMessage('results.completed')):null,dates(r.utc),
        w?(review?' · ':deskMessage('results.linked_to'))+w.label+' · '+w.id.slice(-6):null)))
    row.dataset.resultRef=r.ref;row.dataset.resultKind=r.kind
    row.open=expanded.has(r.ref)
    row.ontoggle=()=>{
      if(!row.isConnected||!valid())return
      if(row.open){expanded.add(r.ref);selected=remember(x)}
      else{expanded.delete(r.ref);if(selected?.ref===r.ref)selected=null}
    }
    const actions=el('div','line rs-actions')
    if(review){
      row.append(el('div','rs-meta',deskMessage('results.submitted')+dates(review.utc)),
        el('p','rs-text',review.text),el('div','rs-meta',deskMessage('results.review_decision')+dates(review.decided)),
        el('p','rs-text',review.reply))
      actions.append(jump(deskMessage('results.view_review'),()=>coordinationUI.open({thread:w.id,review:r.id})))
    }else{
      row.append(el('div','rs-meta',r.outcome==='approved'?deskMessage('results.task_approval'):
        deskMessage('results.marked_complete_on_the_board_no_separate')))
      // An approval message is authored text, even if it matches the board's default note.
      const marked=r.outcome==='done'&&task.note===sourceText('native.results.entry')
      if(task.note)row.append(el('p','rs-text',marked?deskMessage('results.board_complete'):task.note))
      actions.append(jump(deskMessage('results.view_task'),()=>{switchTo('tasks',true);visit({task:r.id})},{task:r.id}))
      if(decision)actions.append(jump(deskMessage('results.view_approval_message'),
        ()=>coordinationUI.open({task:r.id,message:decision.id})))
    }
    if(w)actions.append(jump(review?deskMessage('results.view_source_thread'):deskMessage('results.view_linked_thread'),
      ()=>{switchTo('threads',true);visit({thread:w.id})},{thread:w.id}))
    else row.append(el('div','rs-meta',deskMessage('work.no_source')))
    if(task&&r.files?.length>files.length)row.append(el('div','rs-meta',deskMessage('work.missing_file')))
    row.append(actions)
    if(task&&editor()&&r.delivery){
      const body=el('div','rs-document')
      const open=btn('link rs-file',async()=>{
        if(!valid()||open.disabled)return
        open.disabled=true
        body.textContent=deskMessage('results.verifying_file')
        try{
          const doc=await api('result-preview',{task:r.id,ref:r.delivery.ref})
          if(!valid())return
          if(doc.task!==r.id||doc.ref!==r.delivery.ref||doc.name!==r.delivery.name)throw Error()
          body.replaceChildren(deskDocument.render(doc))
        }catch{
          if(valid())body.textContent=deskMessage('results.the_file_changed_is_unavailable_or_cannot')
        }finally{open.disabled=false}
      },icon('file'),deskMessage('results.verify_submitted_file')+r.delivery.name)
      row.append(open,body)
    }
    if(files?.length){
      row.append(el('div','rs-meta',deskMessage('results.linked_task_files_check_versions_in_context')))
      for(const f of files)row.append(jump(f.path,()=>deskLibrary.fromTask(f),{file:f}))
    }
    return row
  }
  function close(){
    generation++
    if(box.open)box.close()
    list.replaceChildren();tabs.replaceChildren()
    expanded.clear();stamp='';opened='';selected=null;search.value='';warning.replaceChildren();note.replaceChildren()
  }
  function sync(){
    if(!box.open)return
    if(!connected||!data?.results||data.setup)return close()
    if(opened!==JSON.stringify(scope())){
      opened=JSON.stringify(scope());expanded.clear();selected=null
      search.value='';warning.replaceChildren();list.scrollTop=0
    }
    if(mode==='review'&&!editor())mode='all'
    if(data.unverified&&selected?.kind==='review'){expanded.delete(selected.ref);selected=null;warning.replaceChildren()}
    const all=rows().map(resolve).filter(Boolean)
    const q=search.value.trim().toLocaleLowerCase()
    const next=JSON.stringify([mode,scope(),q,data.results.partial,data.results.more,data.unverified,all.map(identity)])
    if(next===stamp)return
    stamp=next;generation++
    warning.replaceChildren()
    if(selected&&!all.some(x=>x.r.ref===selected.ref&&identity(x)===selected.key)){
      expanded.delete(selected.ref)
      warning.append(el('strong','',deskMessage('work.stale_result')),el('div','',deskMessage(selected.kind==='review'?
        'collab.thread_review':'collab.task')+selected.id+' · '+dates(selected.utc)),el('div','rs-stale-title',selected.title))
    }
    const labels={all:deskMessage('shell.all'),task:deskMessage('results.completed_tasks')}
    if(editor())labels.review=deskMessage('results.thread_deliveries')
    tabs.replaceChildren(...Object.entries(labels).map(([kind,name])=>{
      const b=btn('',()=>{mode=kind;list.scrollTop=0;sync()},name)
      b.setAttribute('aria-pressed',String(mode===kind))
      return b
    }))
    const shown=all.filter(x=>(mode==='all'||x.r.kind===mode)&&(!q||['#'+x.r.id,x.task?.title,x.task?.note,
      x.review?.text,x.w?.label,x.w?.id].join(' ').toLocaleLowerCase().includes(q)))
    const y=list.scrollTop
    list.replaceChildren(...shown.map(entry))
    if(!shown.length)list.append(el('p','empty',deskMessage(q?'work.no_results':'results.no_verified_results_yet')))
    list.scrollTop=y
    note.textContent=[data.results.partial?deskMessage('results.some_sources_could_not_be_verified'):null,
      data.results.more?deskMessage('results.latest',{n:data.results.limit}):null,
      shown.length>1?deskMessage('results.sorted_by_approval_or_completion_time'):null].filter(Boolean).join(' ')
  }
  function open(returning=false){
    if(!connected||!data?.results||data.setup)return
    if(returning!==true){mode='all';list.scrollTop=0;search.value='';selected=null}
    opened=JSON.stringify(scope())
    if(!box.open)box.showModal()
    sync()
  }
  function button(){
    const b=btn('rs-launch',open,icon('done'),heading,icon('next'))
    b.setAttribute('aria-haspopup','dialog')
    return b
  }
  return {button,open,sync,close,isOpen:()=>box.open}
})()
