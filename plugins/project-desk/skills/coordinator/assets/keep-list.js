'use strict'

// The browser can inspect a worker but never impersonate one. Private drafts
// live only in this tab and are rebound only after a fresh membership check.
window.deskKeep=(()=>{
  const fields=['objective','next','decisions','constraints','progress','pending','references','completed']
  const sizes=[4,8,16,32],encoder=new TextEncoder(),savedDrafts=new Map()
  const t=(k,args)=>deskMessage('keep.'+k,args)
  const number=n=>n.toLocaleString(deskLocale)
  const bytes=values=>fields.reduce((total,k)=>total+encoder.encode(values[k]).length,0)
  const note=text=>el('div','kl-note',text)
  const head=el('div','kl-head line'),page=el('div','kl-body'),foot=el('div','kl-foot')
  const status=el('div','kl-status'),confirm=el('div','kl-confirm')
  const panel=el('div','kl-panel',head,page,status,foot)
  const box=el('dialog','',panel,confirm)
  box.id='desk-keep'
  box.setAttribute('closedby','none')
  status.setAttribute('role','status')
  confirm.hidden=true
  confirm.setAttribute('role','alertdialog')
  document.body.append(box)
  let scope='',generation=0,thread='',record=null,origin=null,back=null,busy=false,stay=null,loadingGuard=''
  const access=()=>data?.settings?.canEdit===true&&!data.setup
  const identity=()=>JSON.stringify([data?.root,data?.away?.scope,data?.coordinator,access()])
  const member=id=>id===data?.coordinator?{id,revision:0,label:deskMessage('activity.coordinator')}:
    data?.workers.find(w=>w.id===id&&!w.archived&&!w.unavailable&&!w.nativeArchived)
  const tag=w=>data.workers.some(other=>other.id!==w.id&&other.id.slice(-6)===w.id.slice(-6))||
    (w.id!==data.coordinator&&w.id.slice(-6)===data.coordinator.slice(-6))?w.id:w.id.slice(-6)
  const caption=w=>w.label+' · '+tag(w)
  const canEdit=()=>record?.editable&&thread===data?.coordinator
  const writable=()=>access()&&!projectLocked()&&!dispatchOff()&&!member(thread)?.resolved&&!member(thread)?.transferring
  const pending=()=>savedDrafts.get(thread)
  const dirty=d=>d&&(d.limit!==d.base.limit||d.restoredFrom||fields.some(k=>d.values[k]!==d.base.values[k]))
  function sync(){
    const next=identity()
    if(scope!==next){disconnect();savedDrafts.clear();scope=next}
    if(!data?.unverified&&!data?.missingWorkers)
      for(const id of savedDrafts.keys())if(!member(id))savedDrafts.delete(id)
    if(!box.open)return
    if(!member(thread)||(!access()&&(record||loadingGuard)))return disconnect()
    if((record&&record.guard!==guard())||(loadingGuard&&loadingGuard!==guard()))disconnect()
  }
  function guard(){
    const w=member(thread)
    return JSON.stringify([identity(),thread,w?.revision,w?.label,writable()])
  }
  function disconnect(){
    generation++;busy=false;loadingGuard='';stay=back=origin=record=null
    panel.inert=false;confirm.hidden=true
    if(box.open)box.close()
    for(const n of [head,page,foot,status,confirm])n.replaceChildren()
    thread=''
  }
  function prompt(text,buttons){
    if(stay||busy)return
    const focus=document.activeElement
    function close(){
      panel.inert=false;stay=null;confirm.hidden=true;confirm.replaceChildren()
      if(focus?.isConnected)focus.focus()
    }
    stay=close
    const cancel=btn('action',close,deskMessage('shell.cancel'))
    const items=buttons.map(([label,fn,cls])=>btn(cls||'primary',()=>{close();fn()},label))
    confirm.setAttribute('aria-label',text)
    confirm.replaceChildren(el('strong','',text),el('div','actions',cancel,...items))
    panel.inert=true;confirm.hidden=false;cancel.focus()
  }
  function leave(to=disconnect){
    if(busy||stay)return
    const d=pending()
    if(!dirty(d)){savedDrafts.delete(thread);return to()}
    prompt(t('unsaved'),[[t('keepDraft'),to,'action'],[deskMessage('context-window.discard'),()=>{
      savedDrafts.delete(thread);to()
    },'primary danger']])
  }
  function escape(){if(stay)stay();else if(back)back();else leave()}
  box.oncancel=e=>{e.preventDefault();escape()}
  box.onkeydown=e=>{
    if(e.key!=='Escape'||e.isComposing||e.keyCode===229)return
    e.preventDefault();e.stopPropagation()
    if(!e.repeat)escape()
  }
  function view(title,previous){
    generation++;back=previous;busy=false;loadingGuard='';page.inert=foot.inert=false
    const close=compactIcon('close',deskMessage('shell.close'),()=>leave())
    const first=back?compactIcon('back',deskMessage('activity.back'),back):null
    head.replaceChildren(...(first?[first]:[]),el('strong','',title),grow(),close)
    box.setAttribute('aria-label',title)
    page.replaceChildren();foot.replaceChildren();status.replaceChildren()
    page.scrollTop=0
    if(!box.open)box.showModal()
    ;(first||close).focus()
  }
  function action(label,fn,cls='action'){
    return btn(cls,()=>{if(!busy&&!stay)fn()},label)
  }
  function details(w,links){
    if(!data||!member(w.id)||box.open)return
    sync();thread=w.id
    origin=()=>member(w.id)?.revision===w.revision?detailsPage(w,links):disconnect()
    origin()
  }
  function detailsPage(w,links){
    record=null;thread=w.id
    view(t('details'))
    page.append(el('h3','',caption(w)))
    const list=el('div','project-tools')
    for(const [label,glyph,fn] of links){
      if(fn)list.append(btn('',()=>{disconnect();fn()},icon(glyph),label))
    }
    if(access())list.prepend(btn('kl-open',()=>read(w.id),icon('book'),t('title'),grow(),icon('next')))
    page.append(list)
    list.querySelector('button')?.focus()
  }
  function entry(){
    return el('section','ps-group',btn('ps-entry kl-open',()=>open(data.coordinator),
      icon('book'),el('span','ps-label',el('b','',t('title')),el('small','',t('memory'))),icon('next')))
  }
  function open(id){
    if(!access()||!member(id)||box.open)return
    sync();origin=null;read(id)
  }
  function picker(){
    const select=el('select','kl-picker')
    select.setAttribute('aria-label',t('thread'))
    const members=[member(data.coordinator),...data.workers.filter(w=>!w.archived&&!w.unavailable&&!w.nativeArchived)]
    const counts=new Map()
    for(const w of members)counts.set(w.id.slice(-6),(counts.get(w.id.slice(-6))||0)+1)
    for(const w of members){
      const suffix=w.id.slice(-6)
      select.add(new Option((counts.get(suffix)>1?w.id:suffix)+' · '+w.label,w.id))
    }
    select.value=thread;select.title=caption(member(thread))
    select.onchange=()=>{
      const id=select.value
      select.value=thread
      if((busy&&record)||!select.isConnected||!member(id)||id===thread)return
      if(!dirty(pending()))savedDrafts.delete(thread)
      read(id)
    }
    return select
  }
  function label(row){
    const source=row.source?t(row.source):t('empty')
    return ['v'+row.revision,source,row.utc?time(row.utc).title:'',row.restoredFrom?t('from',{n:row.restoredFrom}):''].filter(Boolean).join(' · ')
  }
  function valid(row){
    return row&&Number.isSafeInteger(row.revision)&&row.revision>=0&&sizes.includes(row.limit)&&
      fields.every(k=>typeof row.values?.[k]==='string')&&bytes(row.values)===row.used&&row.used<=1000*row.limit
  }
  async function request(op,extra,done){
    if(busy||stay||!access()||!member(thread)||!box.open)return
    const id=++generation,target=thread,snapshot=guard(),saving=op==='keep-save'
    const current=()=>box.open&&generation===id&&member(target)&&snapshot===guard()
    busy=true;loadingGuard=snapshot;foot.inert=true;page.inert=saving
    status.textContent=saving?deskMessage('activity.saving'):deskMessage('settings.loading')
    try{
      const r=await api(op,{thread:target,revision:member(target).revision,...extra})
      if(!current())return
      if(r.thread!==target||!r.ref||(!saving&&extra.ref&&extra.ref!==r.ref))throw Error()
      status.replaceChildren();done(r)
    }catch(err){
      if(!current())return
      status.replaceChildren(saving&&!err.httpStatus?t('unknown'):(err.original||err.message)==='This draft exceeds the Keep List limit.'?
        t('exceeds'):(err.original||err.message)==='Invalid Keep List request.'?t('invalid'):t('stale'),
        btn('link',()=>read(target),deskMessage('context-window.reload')))
      if(saving&&pending()){
        pending().check=true
        for(const b of foot.querySelectorAll('.kl-save'))b.disabled=true
      }
    }finally{
      if(generation===id){loadingGuard='';busy=page.inert=foot.inert=false}
    }
  }
  function read(id){
    if(!member(id)||!access())return disconnect()
    thread=id;record=null
    view(t('title'),origin?()=>leave(origin):null)
    page.append(picker())
    request('keep-read',{},r=>{
      if(!valid(r)||!r.binding)throw Error()
      if(pending()?.base.binding!==r.binding)savedDrafts.delete(thread)
      if(pending())pending().check=false
      record={...r,guard:guard()}
      show()
    })
  }
  function draft(){
    if(!pending())savedDrafts.set(thread,{base:record,limit:record.limit,values:{...record.values}})
    return pending()
  }
  function notes(row){
    const list=el('dl','kl-notes')
    for(const k of fields){
      if(!row.values[k])continue
      if(k==='completed')list.append(el('details','kl-completed',el('summary','',t(k)),el('div','',row.values[k])))
      else list.append(el('dt','',t(k)),el('dd','',row.values[k]))
    }
    return list.childElementCount?list:note(t('empty'))
  }
  function meter(row){
    const used=bytes(row.values),limit=row.limit*1000,near=used>=limit*.75
    const bar=el('progress','')
    bar.max=limit;bar.value=Math.min(limit,used)
    const text=t('bytes',{n:number(used),max:number(limit)})
    bar.setAttribute('aria-label',text)
    return el('div','kl-meter'+(near?' kl-near':''),el('div','line',el('b','',text),grow(),
      el('small','',t('remind',{n:number(limit*.75)}))),bar,
      used>limit?el('div','kl-over',t('over',{n:number(used-limit)})):near?el('div','',t('review')):null)
  }
  function show(){
    if(!record||!access()||!member(thread)||record.guard!==guard())return disconnect()
    const d=pending(),row=d||record,conflict=d&&d.base.ref!==record.ref
    const edit=!!(canEdit()&&writable()),manage=writable()&&record.canLimit
    view(t('title'),origin?()=>leave(origin):null)
    const select=picker()
    const versions=action(t('history'),()=>history(), 'link')
    versions.disabled=!record.revision
    page.append(el('div','line kl-switch',select,versions))
    if(record.revision)page.append(note(label(record)))
    const cap=el('div','kl-limits')
    cap.setAttribute('role','group');cap.setAttribute('aria-label',t('capacity'))
    for(const n of sizes){
      const b=action(n+' KB',()=>{
        if(!manage||!b.isConnected||!writable())return
        draft().limit=n;show()
        page.querySelector('[aria-pressed=true]')?.focus()
      },'')
      b.disabled=!manage||!!conflict
      b.setAttribute('aria-pressed',String(n===row.limit));cap.append(b)
    }
    const stats=el('div','kl-stats')
    stats.setAttribute('role','status')
    page.append(cap,stats)
    const save=action(deskMessage('shell.save'),saveDraft,'primary kl-save')
    const cleanup=action(t('cleanup'),reviewCleanup,'link')
    if(d&&d.archived)page.append(note(t('archiving')))
    if(d?.restoredFrom)page.append(note(t('from',{n:d.restoredFrom})))
    if(conflict){
      const current=el('details','kl-conflict',el('summary','',t('newer')),note(label(record)),meter(record),notes(record))
      current.open=true
      page.append(current,note(t('conflict')))
      if(edit||manage)page.append(action(t('compare'),()=>{
        prompt(t('replace'),[[t('rebase'),()=>{
          if(!edit)d.values={...record.values}
          if(d.limit===d.base.limit)d.limit=record.limit
          d.base=record;d.restoredFrom=null;d.archived=false;show()
        }]])
      }))
    }
    const counter=el('small','kl-counter')
    const update=()=>{
      stats.replaceChildren(meter(row))
      counter.textContent=number(bytes(row.values))+' / '+number(row.limit*1000)+' B'
      save.disabled=!dirty(d)||!!conflict||d?.check||!writable()||bytes(row.values)>row.limit*1000
      cleanup.hidden=!edit||!!conflict||!row.values.completed||row.values.completed!==record.values.completed
    }
    if(!edit)page.append(note(!writable()?t('locked'):t('ownOnly')))
    if(d&&edit){
      page.append(el('b','kl-draft',t('draft')),note(t('separate')))
      for(const k of fields){
        const x=el('textarea','')
        x.rows=2;x.value=d.values[k];x.dir='auto'
        x.setAttribute('aria-label',t(k))
        x.oninput=()=>{
          if(!x.isConnected||d!==pending()||busy)return
          d.values[k]=x.value;d.restoredFrom=null;update()
        }
        page.append(el('label','kl-field',t(k),x))
      }
    }else page.append(notes(row))
    if(d){
      const discard=()=>{savedDrafts.delete(thread);show()}
      foot.append(counter,action(deskMessage('pulls.discard_changes_2'),()=>dirty(d)?
        prompt(t('unsaved'),[[deskMessage('context-window.discard'),discard,'primary danger']]):discard(),'link'))
      if(edit||manage)foot.append(save)
    }else{
      foot.append(action(t('recovery'),()=>inspect(record,true)))
      if(edit)foot.append(action(t('edit'),()=>{draft();show();page.querySelector('textarea')?.focus()},'primary'))
    }
    page.append(cleanup)
    update();select.focus()
  }
  function reviewCleanup(){
    if(!canEdit()||!record.values.completed)return
    const row=pending()||record
    if(row.values.completed!==record.values.completed)return
    view(t('cleanup'),show)
    const clean={...row,values:{...row.values,completed:''}}
    page.append(note(t('cleanupHelp')),meter(clean),el('pre','',row.values.completed))
    foot.append(action(deskMessage('shell.cancel'),show),action(t('move'),()=>{
      Object.assign(draft(),{values:clean.values,archived:true,restoredFrom:null})
      show()
    },'primary'))
  }
  function history(before){
    view(t('history'),show)
    page.append(note(caption(member(thread))))
    request('keep-history',{ref:record.ref,...(before?{before}:{})},r=>{
      for(const v of r.items){
        const b=action(label(v),()=>version(v.revision,before),'kl-version')
        b.append(el('small','',t('bytes',{n:number(v.used),max:number(v.limit*1000)})),icon('next'))
        page.append(b)
      }
      if(before)foot.append(action(t('latest'),()=>history()))
      if(r.before)foot.append(action(t('older'),()=>history(r.before)))
    })
  }
  function version(n,before){
    request('keep-version',{ref:record.ref,version:n},r=>{
      if(!valid(r.version)||r.version.revision!==n)throw Error()
      inspect(r.version,false,before)
    })
  }
  function inspect(row,recovery,before){
    const previous=recovery?show:()=>history(before)
    view(recovery?t('recovery'):t('history'),previous)
    page.append(note(caption(member(thread))),note(label(row)),meter(row))
    if(recovery)page.append(el('div','kl-info',t('resume')))
    page.append(notes(row))
    if(!recovery&&canEdit()&&writable()&&row.revision<record.revision){
      const restore=()=>{
        savedDrafts.set(thread,{base:record,limit:record.limit,values:{...row.values},restoredFrom:row.revision})
        show()
      }
      foot.append(action(t('restore'),()=>dirty(pending())?
        prompt(t('replaceDraft'),[[t('restore'),restore]]):restore()))
    }
  }
  function saveDraft(){
    const d=pending()
    if(!dirty(d)||d.check||d.base.ref!==record.ref||!writable()||record.guard!==guard())return
    if(bytes(d.values)>d.limit*1000)return
    const req={base:record.revision,ref:record.ref}
    if(d.limit!==record.limit&&record.canLimit)req.limit=d.limit
    if(canEdit()&&(d.restoredFrom||fields.some(k=>d.values[k]!==record.values[k])))req.values=d.values
    if(d.restoredFrom)req.restoredFrom=d.restoredFrom
    request('keep-save',req,r=>{
      if(!valid(r)||r.binding!==record.binding||r.revision!==req.base+1||r.limit!==d.limit||
        fields.some(k=>r.values[k]!==d.values[k]))throw Error()
      savedDrafts.delete(thread);record={...r,guard:guard()}
      show();status.textContent=t('saved')
    })
  }
  return {entry,details,open,sync,disconnect,hasDraft:()=>[...savedDrafts.values()].some(dirty)}
})()
