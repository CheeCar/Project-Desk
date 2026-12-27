'use strict'

const deskEnvironment=(()=>{
  const t=(name,values)=>deskMessage('device.'+name,values)
  const scope=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,data?.settings?.name])
  const canRead=()=>!!data?.environment&&data.settings?.canEdit===true&&!data.setup
  const canWrite=()=>canRead()&&!projectLocked()
  let stateName
  deskOnLanguage(()=>{
    stateName={active:deskMessage('environment.running'),paused:deskMessage('environment.paused'),archived:deskMessage('shell.archived')}
  })
  const action=(name,fn,cls='action')=>btn(cls,fn,name)
  const primary=(name,fn)=>action(name,fn,'primary')
  const hint=text=>el('div','env-hint',text)
  const block=(...children)=>el('section','env-block',...children)
  const tag=(text,level='')=>el('span','env-tag '+level,text)
  const fold=(title,...children)=>el('details','env-fold',el('summary','',title),...children)
  const source=r=>el('div','env-row',el('b','',r.project),tag(deskMessage('environment.source_project')+stateName[r.sourceState]))
  function row(name,detail,...controls){
    return el('div','ps-row',el('div','ps-label',el('div','ps-title',name),detail?el('div','ps-hint',detail):null),
      controls.length?el('div','env-controls',...controls):null)
  }
  // A lookup hint for the last interrupted import in this tab. No ticket,
  // task text, or authority to write. The receiving board supplies the proof.
  let pending=null
  const code=value=>typeof value==='string'&&/^[a-f0-9]{24}$/.test(value)
  const lookupKey=()=>canRead()&&/^[a-f0-9]{32}$/.test(data.away?.scope)?
    'desk-import:'+data.away.scope:null
  function lastImport(){
    const key=lookupKey()
    if(!key)return null
    if(pending?.key===key)return pending.value
    let value
    try{value=JSON.parse(sessionStorage.getItem(key))}catch{}
    if(code(value?.reference)&&code(value.target)&&Array.isArray(value.positions)&&value.positions.length&&
       value.positions.length<=100&&value.positions.every(n=>Number.isInteger(n)&&n>=0&&n<100)&&
       new Set(value.positions).size===value.positions.length)return value
    return null
  }
  function remember(value){
    const key=lookupKey()
    if(!key)return
    pending={key,value}
    try{
      if(value)sessionStorage.setItem(key,JSON.stringify(value))
      else sessionStorage.removeItem(key)
    }catch{} // The in-memory hint still survives a service disconnect.
  }
  function section(){
    const area=el('section','ps-group env-settings')
    draw(area)
    return area
  }
  let cloudNotes
  deskOnLanguage(()=>{
    cloudNotes={
      missing:[deskMessage('environment.no_snapshot'),
        deskMessage('environment.ask_the_coordinator_to_check_the_cloud')],
      invalid:[deskMessage('environment.invalid_snapshot'),
        deskMessage('environment.check_the_device_clock_and_collect_fresh')],
      stale:[deskMessage('environment.snapshot_at_least_24_hours_old_historical'),
        deskMessage('environment.recheck_the_cloud_list_and_task_status')],
      empty:[deskMessage('environment.no_environments_in_the_snapshot'),
        deskMessage('environment.check_your_account_workspace_and_list_filters')],
      unrunnable:[deskMessage('environment.no_runnable_environments_in_the_snapshot'),
        deskMessage('environment.check_the_target_environment_s_status_startup')],
      unlinked:[deskMessage('environment.no_repository_links_recorded'),
        deskMessage('environment.check_repository_links_and_permissions_for_the')],
      partial:[deskMessage('environment.some_environments_lack_a_runnable_status_or'),
        deskMessage('environment.runnable_and_linked_counts_are_independent_check')],
      listed:[deskMessage('environment.all_listed_environments_are_runnable_and_linked'),
        deskMessage('environment.check_the_exact_repository_linked_to_the')]
    }
  })
  function cloudInfo(){
    if(!canRead()||data.environment.cloudState==='hidden')return null
    const {cloudState,cloud}=data.environment
    const known=Object.hasOwn(cloudNotes,cloudState)
    const [title,advice]=known?cloudNotes[cloudState]:cloudNotes.invalid
    const counts=known&&cloud?.utc&&cloudState!=='invalid'&&cloudState!=='missing'?
      deskMessage('environment.total')+cloud.total+deskMessage('environment.runnable')+cloud.runnable+deskMessage('environment.linked')+cloud.linked+' · '+time(cloud.utc).title:''
    return {title,advice,counts}
  }
  function draw(area){
    const env=data?.environment
    area.hidden=!env
    if(!env){area.replaceChildren();delete area.dataset.stamp;return}
    const cloud=cloudInfo()
    const previous=lastImport()
    const stamp=JSON.stringify([env.enabled,env.locked,cloud,canRead(),canWrite()])
    const alert=previous?t('unconfirmed'):''
    if(area.recovery&&area.recovery.textContent!==alert)area.recovery.textContent=alert
    if(stamp===area.dataset.stamp)return
    area.dataset.stamp=stamp
    const enabled=env.enabled===true,unknown=typeof env.enabled!=='boolean'
    const toggle=el('input','ps-switch')
    toggle.type='checkbox';toggle.checked=enabled;toggle.indeterminate=unknown;toggle.disabled=unknown||!canWrite()||env.locked
    toggle.setAttribute('role','switch');toggle.setAttribute('aria-label',deskMessage('environment.local_dispatch'))
    toggle.onchange=()=>{
      toggle.checked=enabled
      if(!unknown&&canWrite()&&!env.locked)mode(!enabled)
    }
    const summary=cloud?cloud.title:
      deskMessage('environment.only_the_coordinator_can_view_cloud_snapshots')
    const inspect=action(deskMessage('environment.check_environment'),()=>report('inspect'))
    const compat=action(deskMessage('environment.upgrade_preview'),()=>report('compat'))
    const send=action(deskMessage('environment.export_tasks'),()=>report('choices'))
    const receive=action(deskMessage('environment.import_tasks'),()=>report('receiver'))
    const history=action(t('records'),()=>records(lastImport()?.reference))
    history.disabled=!canRead()
    inspect.disabled=compat.disabled=send.disabled=!canRead()
    receive.disabled=!canWrite()
    const recovery=area.recovery=el('div','env-recovery',alert)
    const details=el('details','ps-fold',el('summary','',deskMessage('prefs.tools')),
      el('div','env-tools',inspect,compat))
    details.open=!!area.querySelector?.('details')?.open
    const state=deskMessage(unknown?'attention.unverified':enabled?'prefs.enabled':'runs.off')
    area.replaceChildren(
      row(deskMessage('environment.local_dispatch')+' · '+state,unknown?deskMessage('prefs.unavailable'):env.locked?deskMessage('environment.dispatch_is_restricted_at_startup_you_can'):enabled?deskMessage('environment.worker_threads_run_on_this_computer_turning'):
        deskMessage('environment.off_you_can_manage_existing_records_resume'),toggle),
      row(deskMessage('environment.cloud_environment_read_only'),summary,
        ...(cloud?[action(c('title'),cloudBack),action(deskMessage('environment.verification_guide'),cloudGuide)]:[])),
      recovery,row(deskMessage('environment.device_handoff'),null,send,receive,history),
      details)
    if(!canRead())area.append(hint(deskMessage('environment.ask_the_project_coordinator_to_check_the')))
    else if(!canWrite())area.append(hint(deskMessage('environment.this_project_is_read_only_resume_it')))
  }

  const heading=el('strong',''),body=el('div','env-body'),status=el('div','env-status'),bar=el('div','env-actions')
  const dismiss=compactIcon('close',deskMessage('environment.close_environment'),()=>{if(!applying)close()})
  deskOnLanguage(changed=>{if(changed)deskButtonTitle(dismiss,'environment.close_environment')})
  const head=el('div','line env-head',heading,grow(),dismiss)
  const box=el('dialog','',head,body,status,bar)
  box.id='desk-environment';status.setAttribute('role','status')
  body.tabIndex=0;document.body.append(box)
  let epoch=0,busy=false,applying=false,editing=false,goBack=null,guideStamp=null
  let sessionScope='',previewTicket=null,conditionView=null
  function conditionsKey(ref){
    const w=ref.thread&&data.workers?.find(x=>x.id===ref.thread)
    const task=ref.task&&data.tasks?.find(x=>x.id===ref.task)
    if(!canRead()||data.unverified||ref.thread&&(!w||w.revision!==ref.revision||w.unavailable||
      w.resolved||w.nativeArchived||w.archived)||ref.task&&(!task||task.revision!==ref.revision||task.thread||task.archived))return ''
    return JSON.stringify([scope(),data.settings.revision,data.settings.version,data.github?.revision,
      data.environment.enabled,projectLocked(),w?.rules,w?.transferring,
      ref.thread?data.tasks?.filter(t=>t.thread===ref.thread).map(t=>[t.id,t.revision]):null])
  }
  function conditions(ref={},inspect=false){
    if(!canRead()||busy)return
    const stamp=conditionsKey(ref)
    const changed=deskMessage('conditions.changed')
    const title=deskMessage('conditions.title')
    const buttons=[action(deskMessage('shell.close'),close),
      action(deskMessage('conditions.refresh'),()=>conditions(ref,true))]
    if(!stamp)return page(title,block(changed),buttons)
    page(title,block(deskMessage('environment.checking')),buttons)
    conditionView={ref,stamp}
    return request('conditions',{...ref,inspect},deskMessage('environment.checking'),r=>{
      if(conditionsKey(ref)!==stamp||r.runner!=='local'||r.thread!==(ref.thread??null)||
        r.task!==(ref.task??null)||r.revision!==(ref.revision??null)||
        r.settingsRevision!==data.settings.revision||r.gitRevision!==data.github?.revision||
        r.rules!==data.settings.version||r.enabled!==(data.environment.enabled===true&&!projectLocked()))
        return page(title,block(changed),buttons)
      const text=name=>deskMessage('conditions.'+name)
      const list=items=>items.length?items.join(', '):deskMessage('composer.none')
      const line=(label,value)=>el('div','env-row',el('b','',label),value)
      const project=block(line(text('project'),tag(r.enabled?text('local'):text('off'),r.enabled?'':'warn')),
        line(text('rules'),'v'+r.rules),line(text('repos'),list(r.project)))
      const content=el('div','',project)
      for(const row of r.tasks)content.append(block(line(deskMessage('collab.task')+row.id,list(row.repos)),
        row.working.length?line(text('working'),list(row.working)):null,row.stale?tag(text('expired'),'warn'):null))
      const prev=r.receipt
      if(ref.thread){
        const state=prev?.rulesMatch===false||prev?.repoMatch===false?'changedContext':
          prev?.pending?'waiting':prev?.rulesMatch===true&&prev.repoMatch===true?'match':'missing'
        content.append(block(line(text('thread')+' · '+ref.thread.slice(-6),tag(text(state),state==='match'?'':'warn')),
          prev?.version!=null?line(text('last'),'v'+prev.version+(prev.utc?' · '+time(prev.utc).title:'')):null,
          prev?.pending&&state!=='waiting'?tag(text('waiting'),'warn'):null,line(text('reference'),text(r.reference?'planned':'none')),
          hint(text('unknown'))))
      }else content.append(block(text('new')))
      const runtime=block(line(text('host'),time(r.utc).title),hint(text('limited')))
      if(!r.checks)runtime.append(tag(deskMessage('attention.unverified')))
      else for(const check of r.checks){
        const summary=el('span','env-check',text(check.id),tag(deskDisplay(check,'status'),check.level))
        runtime.append(fold(summary,hint(deskDisplay(check,'detail'))))
      }
      content.append(runtime)
      page(title,content,buttons)
      conditionView={ref,stamp}
    })
  }
  function release(ticket){
    if(ticket&&canWrite()&&sessionScope===scope())api('environment-cancel',{ticket}).catch(()=>{})
  }
  function sync(){
    for(const area of document.querySelectorAll('#desk-settings .env-settings'))draw(area)
    if(box.open&&(!canRead()||sessionScope!==scope()||(editing&&!canWrite())))close()
    else if(box.open&&conditionView&&conditionsKey(conditionView.ref)!==conditionView.stamp){
      const {ref}=conditionView
      loading(false)
      page(deskMessage('conditions.title'),block(deskMessage('conditions.changed')),
        [action(deskMessage('shell.close'),close),action(deskMessage('conditions.refresh'),()=>conditions(ref,true))])
    }
    else if(box.open&&guideStamp&&guideStamp!==JSON.stringify([cloudInfo(),canWrite()]))cloudGuide()
  }
  function tell(text,error=false){
    status.textContent=text;status.classList.toggle('env-error',error)
  }
  function loading(on){
    head.inert=applying
    busy=body.inert=bar.inert=on
    body.setAttribute('aria-busy',String(on))
  }
  function close(){
    release(previewTicket);previewTicket=null
    epoch++;applying=editing=false;goBack=guideStamp=conditionView=null
    box.close();loading(false);tell('')
    body.replaceChildren();bar.replaceChildren()
  }
  box.oncancel=e=>{
    e.preventDefault()
    if(applying)return
    if(goBack&&!busy)goBack()
    else close()
  }
  function page(name,content,buttons=[],back=null,write=false){
    if(!canRead()||(write&&!canWrite()))return close()
    release(previewTicket);previewTicket=null
    sessionScope=scope()
    epoch++;goBack=back;editing=write;guideStamp=conditionView=null
    heading.textContent=name;box.setAttribute('aria-label',name)
    body.replaceChildren(content);body.scrollTop=0
    bar.replaceChildren(...buttons);tell('')
    if(!box.open)box.showModal()
    body.focus({preventScroll:true})
  }
  async function request(op,fields,message,done,selection=null){
    if(busy||!box.open||sessionScope!==scope()||!canRead()||(editing&&!canWrite()))return
    const cloudWrite=op==='cloud-confirm',write=op==='apply'||cloudWrite,original=sessionScope
    if(write){
      if(!previewTicket||fields.ticket!==previewTicket)return
      previewTicket=null
      if(selection)remember(selection)
    }
    const id=++epoch
    applying=write;loading(true);tell(message)
    try{
      const result=await api('environment-'+op,fields)
      if(selection&&(result?.reference!==selection.reference||result.target!==selection.target||
          !Array.isArray(result.tasks)||result.tasks.length!==selection.positions.length||
          result.created!==result.tasks.length||new Set(result.tasks).size!==result.created||
          !result.tasks.every(n=>Number.isSafeInteger(n)&&n>0)))throw Error()
      if(cloudWrite&&result?.reference!==fields.reference)throw Error()
      if(write&&!cloudWrite)await refresh(false,true)
      if(id!==epoch||!box.open||scope()!==original||!canRead()){
        if(original===scope()&&result?.ticket)release(result.ticket)
        if(id===epoch&&box.open)close()
        return
      }
      applying=false;loading(false);tell('')
      if(selection){remember(null);sync()}
      done(result)
    }catch(e){
      if(id!==epoch||!box.open)return
      if(original!==scope()||!canRead())return close()
      applying=false;loading(false)
      if(cloudWrite){
        page(c('title'),block(cloudField('request',fields.reference),hint(c('uncertain'))),
          [action(c('back'),cloudBack),primary(c('refresh'),()=>cloudShow(fields.reference))],cloudBack)
        tell(e.httpStatus?e.message:c('lost'),true)
        return
      }
      if(write){
        // Never resubmit a failed or ambiguous one-time ticket.
        bar.replaceChildren(action(deskMessage('shell.close'),()=>close()))
        if(selection){
          if(e.httpStatus===400)remember(null)
          sync()
          bar.append(primary(t('check'),()=>records(selection.reference)))
        }
        goBack=null
        refresh(false,true)
      }
      tell(write&&!e.httpStatus?deskMessage('environment.no_confirmation_received_check_the_board_before'):e.message,true)
    }
  }
  function confirmation(title,content,verb,ticket,back,selection=null){
    const cancel=action(deskMessage('shell.cancel'),back)
    const confirm=primary(verb,()=>request('apply',{ticket},deskMessage('environment.applying'),r=>{
      if(selection){
        page(t('received'),block(el('b','',t('newItems',{ids:r.tasks.map(n=>'#'+n).join(', ')})),hint(deskDisplay(r,'notice')),
          field('reference',r.reference)),[action(deskMessage('shell.close'),close),primary(t('check'),()=>records(r.reference))])
      }else page(deskMessage('environment.updated'),block(deskDisplay(r,'notice')),[primary(deskMessage('environment.done'),()=>close())])
    },selection))
    confirm.disabled=!ticket
    page(title,content,[cancel,confirm],back,true)
    previewTicket=ticket
    cancel.focus()
  }
  function mode(enabled){
    const title=enabled?deskMessage('environment.enable_local_dispatch'):deskMessage('environment.disable_local_dispatch')
    page(title,block(deskMessage('environment.checking_dispatch_scope')),[action(deskMessage('shell.cancel'),()=>close())],null,true)
    request('mode',{enabled},deskMessage('environment.preparing_preview'),r=>{
      confirmation(title,block(deskDisplay(r,'notice')),enabled?deskMessage('environment.confirm_enabling'):deskMessage('environment.confirm_disabling'),r.ticket,()=>close())
    })
  }

  function textArea(label,value=''){
    const x=el('textarea','')
    x.setAttribute('aria-label',label)
    x.spellcheck=false;x.autocomplete='off';x.autocapitalize='off'
    x.value=value;x.rows=10
    return x
  }
  function copy(label,text,existing){
    return btn('action',async ()=>{
      if(!box.open||!canRead()||(existing&&!body.contains(existing)))return
      const id=epoch
      try{
        await navigator.clipboard.writeText(text)
        if(id===epoch)tell(deskMessage('environment.copied'))
      }catch{
        if(id!==epoch)return
        tell(deskMessage('environment.copy_the_selected_text_manually'))
        const x=existing||textArea(label,text)
        if(!existing){x.readOnly=true;status.append(x)}
        x.select()
      }
    },icon('copy'),label)
  }
  const c=(name,values)=>deskMessage('cloud.'+name,values)
  const allowed=()=>canWrite()&&data.environment.enabled===true
  function cloudState(item){
    if(item.fileCount){
      if(item.evidence!=='manual')return c(item.state)+' · '+c('fileCount',{n:item.fileCount})
      return c('reported',{state:c(item.state)})+' · '+c(item.readCount===item.fileCount?'reportMatch':'notAllRead')
    }
    if(item.evidence==='manual')return c('reported',{state:c(item.state)})
    if(item.state==='completed')return c(item.errors?'commandIssue':item.commands?'completed':'noCommand')
    return c(item.state)
  }
  const destination=id=>id==='default'?c('default'):id
  const cloudTitle=r=>r.taskId?'#'+r.taskId+' '+r.title:r.title
  const cloudField=(key,value)=>el('div','env-detail',el('span','env-hint',c(key)),el('code','',value))
  const cloudBack=()=>cloudHome()
  const cloudRead=(op,params,done)=>request('cloud-'+op,params,deskMessage('environment.checking'),done)
  function cloudHome(before){
    if(busy||!canRead())return
    page(c('title'),block(deskMessage('environment.checking')),[action(deskMessage('shell.close'),close)])
    cloudRead('list',before?{before}:{},r=>{
      const list=el('div','',hint(c(r.direct?'available':'unavailable')))
      if(!r.items.length)list.append(block(c('empty')))
      for(const item of r.items){
        const jump=action(cloudTitle(item),()=>cloudShow(item.reference),'link env-jump')
        list.append(block(el('div','env-row',jump,tag(cloudState(item))),
          hint([destination(item.target),item.reference.slice(-8),new Date(item.updated*1000).toLocaleString()].join(' · '))))
      }
      if(r.before)list.append(action(c('more'),()=>cloudHome(r.before)))
      const start=primary(c('new'),()=>request('choices',{},deskMessage('environment.checking'),pool=>{
        if(pool.origin!==r.site)return tell(c('lost'),true)
        cloudChoose(r,pool)
      }))
      start.disabled=!allowed()
      page(c('title'),list,[action(before?c('back'):c('refresh'),cloudBack),start],before?cloudBack:null)
    })
  }
  // Compute fingerprints locally. Send the byte count, digest, and type to the local board.
  function filePicker(label,accept){
    const input=el('input','')
    input.type='file';input.multiple=true;input.hidden=true
    let reading=false
    const button=action(label,()=>{if(!busy&&!reading&&allowed())input.click()})
    input.onchange=async()=>{
      const files=Array.from(input.files||[]),id=epoch
      input.value=''
      if(!files.length||busy||reading||!allowed()||!body.contains(input))return
      const current=()=>id===epoch&&allowed()&&body.contains(input)&&sessionScope===scope()
      const local=[]
      reading=button.disabled=true
      loading(true)
      tell(c('reading'))
      try{
        if(files.length>32||files.reduce((n,f)=>n+f.size,0)>64*1024*1024)throw Error()
        for(const file of files){
          const bytes=await file.arrayBuffer()
          if(!current())return
          if(bytes.byteLength!==file.size)throw Error()
          const hash=await crypto.subtle.digest('SHA-256',bytes)
          if(!current())return
          const sha256=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')
          const kind=/\.(txt|md|json|csv|tsv|log)$/i.test(file.name)?'text':'file'
          local.push({name:file.name,size:file.size,sha256,kind,blob:new Blob([bytes])})
        }
        loading(false);tell('')
        accept(local)
      }catch{
        if(current())tell(c('fileError'),true)
      }finally{
        if(id===epoch)loading(false)
        reading=button.disabled=false
      }
    }
    return el('div','env-row',input,button)
  }
  function sameFiles(record,local){
    return Array.isArray(record.files)&&!!local?.length&&record.files.length===local.length&&
      record.files.every((f,i)=>/^pd-[a-f0-9]{12}-[0-9]{2}\.(txt|bin)$/.test(f.name)&&
        f.size===local[i].size&&f.sha256===local[i].sha256)
  }
  function fileRows(record,local,save=false){
    const section=block(el('b','',c('fileCount',{n:record.files.length})))
    if(!sameFiles(record,local))local=null
    record.files.forEach((f,i)=>{
      const seen=record.observed?.[i]?.status
      const row=el('div','env-row env-file-row',el('code','env-task',f.name),tag(c('bytes',{n:f.size.toLocaleString()})))
      if(seen)row.append(tag(c(seen==='read'?'matched':seen==='missing'?'missing':'unreadable'),
        seen==='read'?'':'warn'))
      if(save&&local){
        const download=action(c('download'),()=>{
          if(busy||!body.contains(row)||!allowed()||sessionScope!==scope())return
          cloudRead('show',{reference:record.reference},fresh=>{
            if(fresh.reference!==record.reference||fresh.run!==record.run||fresh.target!==record.target||
               !fresh.current||!allowed()||fresh.state!=='prepared'||!sameFiles(fresh,local)||
               fresh.files[i].name!==f.name)return tell(c('lost'),true)
            const url=URL.createObjectURL(local[i].blob)
            const anchor=document.createElement('a')
            anchor.download=f.name;anchor.href=url
            try{anchor.click()}finally{setTimeout(()=>URL.revokeObjectURL(url),30000)}
          })
        })
        download.setAttribute('aria-label',c('download')+' · '+f.name)
        row.append(download)
      }
      if(local)section.append(el('b','env-local-name',local[i].name))
      section.append(row,fold(c('fileHash'),el('code','',f.sha256)))
    })
    if(record.fileCount){
      const state=!record.observed?.length?'noRead':record.readCount===record.fileCount?'reportMatch':'notAllRead'
      section.append(el('div','env-impact',c(state)))
      if(record.observed?.length)section.append(cloudField('commandExit',
        Number.isInteger(record.exitCode)?String(record.exitCode):c('noExit')))
    }
    return section
  }
  function cloudChoose(options,pool,draft={}){
    const select=(key,items,value)=>{
      const node=el('select','env-code')
      node.setAttribute('aria-label',c(key))
      for(const [v,label] of items){
        const opt=el('option','',label);opt.value=v;node.append(opt)
      }
      node.value=value;return node
    }
    const route=select('title',[...(options.direct?[['direct',c('direct')]]:[]),['manual',c('manual')],['files',c('manualFiles')]],
      draft.route||(options.direct?'direct':'manual'))
    const mode=select('desk',[['default',c('default')],['named',c('named')]],draft.mode||'default')
    const input=el('input','env-code')
    input.setAttribute('aria-label',c('named'));input.placeholder=c('named');input.value=draft.id||''
    input.autocomplete='off';input.spellcheck=false
    const task=select('choose',[['',c('choose')],...pool.items.map(x=>[String(x.id),'#'+x.id+' '+x.title])],draft.task||'')
    const more=action(t('more'),()=>request('choices',{after:pool.after},deskMessage('environment.checking'),r=>{
      if(r.origin!==pool.origin||r.project!==pool.project)return tell(c('lost'),true)
      pool.after=r.after;pool.skipped+=r.skipped;pool.items.push(...r.items)
      cloudChoose(options,pool,values())
    }))
    more.hidden=!pool.after
    const sample=textArea(c('material'),draft.material||'')
    sample.rows=3;sample.maxLength=8192
    const file=el('input','')
    file.type='file';file.hidden=true;file.accept='.txt,.csv,.md,.json,.tsv'
    const pick=action(c('file'),()=>file.click())
    pick.disabled=!!sample.value
    sample.oninput=()=>{pick.disabled=!!sample.value}
    file.onchange=async()=>{
      const source=file.files?.[0],id=epoch
      file.value=''
      if(!source||sample.value||busy)return
      try{
        if(!/\.(txt|csv|md|json|tsv)$/i.test(source.name)||source.size>8192||!source.size)throw Error()
        const text=new TextDecoder('utf-8',{fatal:true}).decode(await source.arrayBuffer())
        if(!text.trim()||text.includes('\0'))throw Error()
        if(id!==epoch||busy||!allowed()||!body.contains(file)||sample.value)return
        sample.value=text;sample.oninput();tell('');sample.focus()
      }catch{if(id===epoch)tell(c('badFile'),true)}
    }
    let local=draft.local||[]
    const run=el('input','env-code')
    run.value=draft.run||'';run.autocomplete='off';run.spellcheck=false;run.maxLength=96
    run.setAttribute('aria-label',c('optionalRun'))
    const selected=el('div','')
    const drawFiles=()=>{
      selected.replaceChildren()
      if(!local.length)return
      selected.append(el('b','',c('fileCount',{n:local.length})))
      local.forEach((file,i)=>{
        selected.append(el('div','env-row env-file-row',el('bdi','env-task',file.name),tag(c('bytes',{n:file.size.toLocaleString()})),
          action(c('remove'),()=>{local=local.filter((_,j)=>j!==i);drawFiles();update()})))
      })
    }
    const originals=block(el('strong','env-impact',c('fileScope')),el('label','env-destination',c('optionalRun'),run),
      filePicker(c('chooseFiles'),files=>{local=files;drawFiles();update()}),selected)
    const textBlock=block(el('label','env-destination',c('material'),hint(c('sampleScope')),sample),file,pick)
    drawFiles()
    const values=()=>({task:task.value,id:input.value,mode:mode.value,route:route.value,material:sample.value,local,run:run.value})
    const describe=el('div','env-acceptance')
    const next=primary(c('preview'),()=>{
      const x=pool.items.find(x=>String(x.id)===task.value)
      if(!x||next.disabled)return
      const chosen=values(),target=mode.value==='default'?'default':input.value.trim()
      const originals=chosen.route==='files'
      const params={selected:{id:x.id,ref:x.ref},route:originals?'manual':chosen.route,target,
        material:originals?'':chosen.material}
      if(originals){
        params.files=chosen.local.map(({size,sha256,kind})=>({size,sha256,kind}))
        if(chosen.run.trim())params.run=chosen.run.trim()
      }
      cloudRead('preview',params,r=>{
        if(r.route!==params.route||r.target!==target||r.taskId!==undefined&&r.taskId!==x.id||
           (originals?(r.taskId!==x.id||r.run!==(params.run||null)||!sameFiles(r,chosen.local)):!!r.files)){
          release(r.ticket);return tell(c('lost'),true)
        }
        cloudReview(r,()=>cloudChoose(options,pool,chosen),'preview',originals?chosen.local:null)
      })
    })
    function update(){
      const x=pool.items.find(x=>String(x.id)===task.value)
      describe.textContent=x?.acceptance||''
      input.hidden=mode.value==='default'
      const unsupported=!input.hidden&&route.value==='direct'&&!options.named
      originals.hidden=route.value!=='files';textBlock.hidden=!originals.hidden
      next.disabled=!allowed()||!x||unsupported||!input.hidden&&(!input.value.trim()||input.value.trim()==='default')||
        !originals.hidden&&!local.length
      tell(unsupported?c('unavailable'):'',unsupported)
    }
    route.onchange=task.onchange=mode.onchange=input.oninput=run.oninput=update
    const form=el('div','',block(route,mode,input),block(task,describe,more,
      pool.skipped?hint(t('omitted',{n:pool.skipped})):null),
      textBlock,originals)
    page(c('new'),form,[action(deskMessage('shell.cancel'),cloudBack),next],cloudBack,true)
    update()
  }
  function previous(r,preview=false){
    const note=r.recovery
    const summary=block(el('div','env-row',el('b','',c('original')),destination(note.target),
      note.run||note.parent.slice(-8)),tag(c('reason.'+note.reason)),hint(c('confirmedByUser')),
      el('div','env-acceptance',note.done))
    if(!preview){
      summary.append(el('b','',c('remaining')),el('div','env-acceptance',note.next),
        action(c('viewOriginal'),()=>cloudShow(note.parent),'link env-jump'))
    }
    return summary
  }
  function cloudContinue(r,draft={}){
    if(!allowed()||busy||!r.canContinue||!r.current)return
    const reason=el('select','env-code')
    const reasons=r.state==='notStarted'?['launch']:['choose','removed','startup','limit','other']
    for(const key of reasons){
      const option=el('option','',c('reason.'+key))
      option.value=key;reason.append(option)
    }
    reason.value=draft.reason||reasons[0]
    const id=el('input','env-code')
    id.value=draft.id||'';id.autocomplete='off';id.spellcheck=false;id.maxLength=96
    const target=el('label','env-destination',c('replacement'),id)
    const done=textArea(c('verified'),draft.done||''),next=textArea(c('remaining'),draft.next||'')
    done.rows=next.rows=3;done.maxLength=1000;next.maxLength=2000
    const back=()=>cloudShow(r.reference)
    const review=primary(c('preview'),()=>{
      if(review.disabled||!allowed())return
      const note={reason:reason.value,done:done.value.trim(),next:next.value.trim()}
      const chosen=note.reason==='removed'?id.value.trim():r.target
      const params={route:r.route,target:chosen,recovery:{...note,parent:r.reference}}
      cloudRead('preview',params,result=>{
        const copy=result.recovery
        if(!copy||result.taskId!==r.taskId||result.route!==r.route||result.target!==chosen||
          result.reference===r.reference||copy.parent!==r.reference||copy.run!==r.run||copy.target!==r.target||
          copy.reason!==note.reason||copy.done!==note.done||copy.next!==note.next){
          release(result.ticket);return tell(c('lost'),true)
        }
        cloudReview(result,()=>cloudContinue(r,{...note,id:id.value}),'preview')
      })
    })
    function update(){
      target.hidden=reason.value!=='removed'
      review.disabled=reason.value==='choose'||!done.value.trim()||!next.value.trim()||!target.hidden&&
        (!id.value.trim()||['default','local',r.target.toLowerCase()].includes(id.value.trim().toLowerCase()))
    }
    reason.onchange=id.oninput=done.oninput=next.oninput=update
    const original=block(el('b','',cloudTitle(r)),cloudField('desk',destination(r.target)),
      cloudField(r.run?'run':'request',r.run||r.reference),tag(cloudState(r)))
    const fields=block(el('label','env-destination',c('reason'),reason),target,
      el('label','env-destination',c('verified'),done),el('label','env-destination',c('remaining'),next),
      hint(c('continuationScope')))
    page(c('continue'),el('div','',original,fields),[action(deskMessage('shell.cancel'),back),review],back,true)
    update()
  }
  function cloudReview(r,back,op,local=null){
    const send=op==='preview'&&r.route==='direct'
    const text=el('div','',block(el('b','',cloudTitle(r)),cloudField('desk',destination(r.target)),
      cloudField('request',r.reference),r.run?cloudField('run',r.run):null))
    if(r.recovery)text.append(previous(r,true))
    if(op==='preview'){
      const snapshot=cloudInfo()
      text.append(block(hint(snapshot?.title||deskMessage('attention.unverified')),
        deskMessage('conditions.cloud')))
    }
    if(r.files&&op==='preview')text.append(el('strong','env-impact',c('fileWarning')))
    if(r.files)text.append(fileRows(r,local))
    if(op==='preview')text.append(block(r.files?null:el('strong','env-impact',c(send?'warning':'local')),el('code','',r.prompt)))
    else if(op==='check')text.append(block(tag(cloudState(r)),hint(c('manualNote')),el('code','',r.result)))
    else text.append(block(c(op==='retire'?'retireNote':'closeNote')))
    const requiresCheck=op==='preview'||op==='retire'
    const check=el('input','');check.type='checkbox'
    if(requiresCheck)text.append(el('label','env-choice',check,el('span','',c(op==='retire'?'retireConfirm':'confirm'))))
    const ok=primary(c(op==='check'?'save':op==='retire'?'retire':op==='close'?'close':send?'send':'prepare'),()=>{
      if(ok.disabled||!allowed()||r.ticket!==previewTicket)return
      request('cloud-confirm',{ticket:r.ticket,reference:r.reference,checked:!requiresCheck||check.checked},deskMessage('environment.applying'),result=>cloudDetail(result,local))
    })
    check.onchange=()=>{ok.disabled=!check.checked}
    ok.disabled=requiresCheck
    const cancel=action(deskMessage('shell.cancel'),back)
    page(c(op==='preview'?'review':op==='check'?'check':op==='retire'?'retire':'close'),text,[cancel,ok],back,true)
    previewTicket=r.ticket
    cancel.focus()
  }
  function cloudShow(reference){
    cloudRead('show',{reference},r=>{
      if(r.reference!==reference)return tell(c('lost'),true)
      cloudDetail(r)
    })
  }
  function cloudDetail(r,local=null,draft=null){
    const reload=()=>cloudRead('show',{reference:r.reference},fresh=>{
      if(fresh.reference!==r.reference)return tell(c('lost'),true)
      cloudDetail(fresh,local)
    })
    const content=el('div','',block(el('div','env-row',el('b','',cloudTitle(r)),tag(cloudState(r))),
      cloudField('desk',destination(r.target)),cloudField('request',r.reference),
      r.run?cloudField('run',r.run):null,r.turn?cloudField('turn',r.turn):null,
      hint(new Date(r.updated*1000).toLocaleString())))
    if(r.recovery)content.append(previous(r))
    if(r.continuation)content.append(action(c('viewNext'),()=>cloudShow(r.continuation),'link env-jump'))
    if(!r.current)content.append(hint(c('historical')))
    if(r.state==='failed'||r.state==='notStarted'||r.state==='unknown'||r.errors>0){
      content.append(block(el('b','',c('step')),tag(c(r.state==='unknown'?'uncertainStep':
        r.state==='notStarted'?'reason.launch':r.errors?'commandIssue':'failedStep'),'warn'),
        hint(r.evidence==='cli'?c('cli',{ok:r.commands,bad:r.errors}):c('noSteps'))))
    }
    if(r.files){
      const canSave=allowed()&&r.current&&r.state==='prepared'
      if(canSave)content.append(el('strong','env-impact',c('transfer')))
      content.append(fileRows(r,local,canSave))
      if(canSave&&!sameFiles(r,local))content.append(filePicker(c('reselect'),files=>{
        if(!sameFiles(r,files))return tell(c('different'),true)
        cloudDetail(r,files)
      }))
    }
    if(r.route==='direct'){
      if(r.evidence==='cli'&&typeof r.run==='string'&&r.run.length===36&&
        /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(r.run))
        content.append(link(r.run,deskMessage('chat.open_in_main_window'),'link env-jump'))
      if(r.evidence==='cli'&&r.state==='completed'&&!r.errors)content.append(hint(c('cli',{ok:r.commands,bad:r.errors})))
      content.append(hint(c(r.state==='unknown'?'uncertain':r.state==='notStarted'?'beforeInput':'cliNote')))
    }else if(r.evidence==='manual')content.append(hint(c('manualNote')))
    if(r.result){
      const output=textArea(c('result'),r.result);output.readOnly=true
      content.append(block(el('b','',c('result')),output,copy(c('copy'),r.result,output),
        r.digest?fold(c('details'),cloudField('digest',r.digest)):null))
    }
    const actions=[action(c('back'),cloudBack),action(c('refresh'),reload)]
    if(r.canContinue&&r.current&&allowed()&&['notStarted','failed','completed'].includes(r.state))
      content.append(action(c('continue'),()=>cloudContinue(r)))
    if(r.route==='manual'&&allowed()){
      if(r.state==='prepared'){
        if(r.current&&r.prompt){
          const x=textArea(c('request'),r.prompt);x.readOnly=true
          content.append(block(x,copy(c('export'),r.prompt,x)))
        }
        content.append(action(c('close'),()=>cloudRead('close',{reference:r.reference},v=>cloudReview(v,reload,'close'))))
      }
      if(r.canRetire===true&&r.run&&['queued','running'].includes(r.state)){
        content.append(block(hint(c('expired')),action(c('retire'),()=>{
          cloudRead('retire',{reference:r.reference,run:r.run},v=>{
            if(v.reference!==r.reference||v.run!==r.run||v.target!==r.target||v.route!=='manual'||v.state!=='closed'){
              release(v.ticket);return tell(c('lost'),true)
            }
            cloudReview(v,reload,'retire')
          })
        })))
      }
      if(r.current&&['prepared','queued','running'].includes(r.state)){
        const run=el('input','env-code');run.value=r.run||draft?.run||'';run.readOnly=!!r.run
        run.setAttribute('aria-label',c(r.files&&!r.run?'bindRun':'run'));run.autocomplete='off'
        const receipt=textArea(c('receipt'),draft?.text||'');receipt.rows=5
        content.append(block(fold(c(r.files?'reader':'format'),hint(c(r.files?'readerHow':'template')),el('code','',r.generator),
          copy(c('generator'),r.generator)),
          el('label','env-destination',c(r.files&&!r.run?'bindRun':'run'),run),el('label','env-destination',c('receipt'),receipt)))
        const check=primary(c('check'),()=>{
          if(check.disabled||!allowed())return
          const fields={reference:r.reference,run:run.value.trim(),text:receipt.value}
          cloudRead('check',fields,v=>{
            if(v.reference!==r.reference||v.run!==fields.run||v.target!==r.target||v.route!=='manual'){
              release(v.ticket);return tell(c('lost'),true)
            }
            cloudReview(v,()=>cloudDetail(r,local,fields),'check',local)
          })
        })
        run.oninput=receipt.oninput=()=>{check.disabled=!run.value.trim()||!receipt.value.trim()}
        run.oninput()
        actions.push(check)
      }
    }
    page(c('title'),content,actions,cloudBack)
  }
  function cloudGuide(){
    if(busy)return
    const cloud=cloudInfo()
    if(!cloud){if(guideStamp)close();return}
    const text=canWrite()?
      deskMessage('environment.check_cloud_environments_and_target_repository_permissions'):
      deskMessage('environment.check_cloud_environments_and_target_repository_permissions_2')
    const request=textArea(deskMessage('environment.verification_request_for_the_coordinator'),text)
    request.className='env-cloud-request';request.rows=4;request.readOnly=true
    const content=el('div','',
      block(el('b','',cloud.title),cloud.counts?hint(cloud.counts):null,el('div','env-advice',cloud.advice)),
      block(deskMessage('environment.counts_cannot_confirm_access_to_a_specific')),
      block(el('b','',deskMessage('environment.ask_the_coordinator')),request))
    page(deskMessage('environment.cloud_verification_guide'),content,[
      action(deskMessage('shell.close'),close),copy(deskMessage('environment.copy_request'),text,request)])
    guideStamp=JSON.stringify([cloud,canWrite()])
  }
  function report(kind){
    const [name,show]={
      inspect:[deskMessage('environment.environment_check'),inspection],compat:[deskMessage('environment.board_upgrade_preview'),compatibility],
      choices:[deskMessage('environment.export_tasks')],receiver:[deskMessage('environment.import_tasks')]
    }[kind]
    const retry=action(deskMessage('environment.retry'),()=>report(kind))
    page(name,block(deskMessage('environment.checking_local_information_only_no_worker_threads')),[retry])
    request(kind,{},deskMessage('environment.checking'),r=>{
      if(kind==='receiver')return paste(r)
      if(kind==='choices')return selectExport(r)
      const {content,buttons}=show(r)
      page(name,content,[action(deskMessage('environment.refresh'),()=>report(kind)),...buttons])
    })
  }
  function inspection(r){
    const passed=r.checks.filter(c=>c.level==='ok').length
    const content=el('div','',block(el('div','env-row',
      el('b','',passed+' / '+r.checks.length+deskMessage('environment.checks_passed')),time(r.utc).title)))
    if(r.verification){
      const v=r.verification
      content.append(block(el('div','env-row',el('b','',t('dispatch')),tag(t(v.dispatch),v.dispatch==='available'?'ok':'warn')),
        hint(t('project.'+v.project)),v.site?field('site',v.site):null,
        hint(t('dispatch.'+(v.reason||v.dispatch)))),fold(t('remote'),t('remoteHint')))
    }
    for(const c of r.checks){
      if(c.id==='hooks'&&c.status===sourceText('native.environment.inspection')){
        content.append(block(el('div','env-row',el('b','',deskMessage('environment.project_hooks')),tag(deskMessage('environment.hooks_unavailable'),c.level)),
          hint(deskMessage('environment.hooks_check')),
          el('div','env-advice',deskMessage('environment.hooks_review'))))
        continue
      }
      const check=fold(el('span','env-check',deskDisplay(c,'title'),tag(deskDisplay(c,'status'),c.level)),
        hint(deskDisplay(c,'detail')),c.advice?el('div','env-advice',deskDisplay(c,'advice')):null)
      check.open=c.level!=='ok'
      content.append(check)
    }
    const v=r.verification
    const summary=v?[t('project.'+v.project),t('dispatch')+' · '+t(v.dispatch),t('dispatch.'+(v.reason||v.dispatch)),t('remoteHint')].join('\n')+'\n':''
    return {content,buttons:[copy(deskMessage('environment.copy_redacted_report'),summary+r.report)]}
  }
  function compatibility(r){
    const content=el('div','',block(el('b','',deskDisplay(r,'summary')),hint(deskMessage('environment.current_format')+deskDisplay(r,'version')),
      r.version!==r.target?hint(deskMessage('environment.target_format')+deskDisplay(r,'target')):null))
    for(const [title,items] of [[deskMessage('environment.included'),deskDisplay(r,'keep')],[deskMessage('environment.skipped'),deskDisplay(r,'skip')],[deskMessage('environment.considerations'),deskDisplay(r,'risks')]]){
      if(items.length)content.append(block(el('b','',title),...items.map(hint)))
    }
    content.append(block(el('b','',r.backup?deskMessage('environment.backup_and_recovery'):deskMessage('environment.recovery_instructions')),r.backup?el('code','',r.backup):null,hint(deskDisplay(r,'recovery'))))
    return {content,buttons:[]}
  }
  function field(name,value){
    return el('div','env-detail',el('span','env-hint',t(name)),el('code','',value))
  }
  function route(r){
    return block(source(r),r.origin?field('origin',r.origin):null,
      r.target?field('destination',r.target):null,field('reference',r.reference),
      r.issued?hint(t('issued',{time:new Date(r.issued*1000).toLocaleString(deskLocale)})):null,
      el('div','env-advice',t(r.origin&&r.target?'compare':'legacyHint')))
  }
  function selectExport(r,selected=new Map(),code='',legacy=false){
    const target=el('input','env-code')
    target.type='text';target.spellcheck=false;target.autocomplete='off'
    target.setAttribute('aria-label',t('destination'));target.value=code
    const old=el('input','')
    old.type='checkbox';old.checked=legacy
    const hintCode=hint('')
    const options=block(source(r),field('origin',r.origin),
      el('label','env-destination',t('destination'),target),hintCode,
      el('label','env-choice',old,t('legacy')))
    const list=el('div','',options),entries=el('div','')
    const next=primary(t('build',{n:0}),()=>{
      const dest=old.checked?null:target.value.trim().toLowerCase()
      const args={target:dest,selected:[...selected].map(([id,ref])=>({id,ref}))}
      request('export',args,deskMessage('environment.preparing_handoff'),out=>{
        const text=textArea(deskMessage('environment.handoff_json'),out.text)
        text.readOnly=true
        const back=()=>selectExport(r,selected,target.value,old.checked)
        const review=el('div','',route(out),block(el('b','',t('ready',{n:out.count})),hint(deskDisplay(out,'notice')),text))
        const track=action(progress('track'),()=>progressRequest('track',{selected:args.selected,target:dest,text:out.text},saved=>{
          if(saved.reference!==out.reference)return tell(t('changed'),true)
          track.disabled=true;track.textContent=progress('tracked')
        }))
        page(deskMessage('environment.export_tasks'),review,[action(t('back'),back),...(dest&&canWrite()?[track]:[]),
          copy(deskMessage('environment.copy_handoff'),out.text,text)],back)
      })
    })
    function update(){
      target.disabled=old.checked
      const code=target.value.trim().toLowerCase()
      const valid=/^[a-f0-9]{24}$/.test(code)&&code!==r.origin
      hintCode.textContent=t(old.checked?'legacyHint':code&&!valid?'wrongCode':'where')
      next.disabled=!selected.size||selected.size>100||!old.checked&&!valid
      next.textContent=t('build',{n:selected.size})
    }
    target.oninput=old.onchange=update
    const summary=hint('')
    const more=action(t('more'),()=>request('choices',{after:r.after},deskMessage('environment.checking'),batch=>{
      if(batch.origin!==r.origin||batch.sourceState!==r.sourceState||batch.project!==r.project)
        return tell(t('changed'),true)
      r.after=batch.after;r.skipped+=batch.skipped;r.items.push(...batch.items)
      const first=entries.querySelectorAll('input').length
      append(batch.items)
      const focus=entries.querySelectorAll('input')[first]||(!more.hidden?more:body)
      focus.focus()
    }))
    function append(items){
      for(const item of items){
        const x=el('input','')
        x.type='checkbox';x.checked=selected.has(item.id);x.setAttribute('aria-label',item.title)
        x.onchange=()=>{
          if(x.checked&&selected.size>=100){x.checked=false;tell(t('limit'),true);return}
          if(x.checked)selected.set(item.id,item.ref)
          else selected.delete(item.id)
          tell('');update()
        }
        entries.append(el('label','env-block env-choice',x,taskInfo(item)))
      }
      summary.textContent=t('pool',{n:r.items.length})+(r.skipped?' '+t('omitted',{n:r.skipped}):'')
      more.hidden=!r.after
    }
    append(r.items);update()
    list.append(summary,entries,more)
    page(deskMessage('environment.export_tasks'),list,
      [action(deskMessage('shell.cancel'),close),next])
  }

  const progress=(key,values)=>deskMessage('progress.'+key,values)
  const progressRequest=(op,fields,done)=>request('progress-'+op,fields,deskMessage('environment.checking'),done)
  function progressItem(item){
    return block(el('div','env-row',el('b','',item.task?'#'+item.task+' · '+item.title:progress('old')),
      tag(item.state?progress(item.state):progress('wait'))),
      item.reported?hint(progress('revision',{n:item.version})+' · '+new Date(item.reported*1000).toLocaleString()):null,
      fold(t('destination')+' · '+item.target.slice(-6),field('reference',item.reference),field('destination',item.target)))
  }
  function progressList(before,raw=''){
    const back=()=>records()
    progressRequest('list',before?{before}:{},r=>{
      const input=textArea(progress('paste'),raw);input.rows=4
      const check=primary(progress('review'),()=>{
        const text=input.value,again=()=>progressList(before,text)
        progressRequest('preview',{text},v=>{
          const save=primary(progress('save'),()=>progressRequest('save',{text,proof:v.proof},()=>progressList(before)))
          page(progress('review'),el('div','',hint(progress('manual')),
            progressItem({...v.previous,state:v.state,reported:v.reported,version:v.version})),
            [action(deskMessage('shell.cancel'),again),save],again,true)
        })
      })
      input.oninput=()=>{check.disabled=!input.value.trim()};input.oninput()
      const content=el('div','',block(el('label','',progress('paste'),input),hint(progress('manual'))),
        ...r.items.map(progressItem),r.items.length?null:hint(progress('none')),
        r.before?action(t('more'),()=>progressList(r.before,input.value)):null)
      page(progress('title'),content,[action(t('back'),back),check],back,true)
    })
  }
  function progressEditor(row,back){
    const binding={package:row.reference,position:row.position}
    function draw(r){
      const choices=el('select','env-code')
      choices.setAttribute('aria-label',progress('status'))
      for(const key of ['','queued','running','blocked','failed','completed']){
        const option=el('option','',progress(key||'status'));option.value=key;choices.append(option)
      }
      const generate=primary(progress('generate'),()=>progressRequest('publish',
        {...binding,version:r.version,state:choices.value},draw))
      choices.onchange=()=>{generate.disabled=!choices.value||r.state===choices.value}
      choices.onchange()
      const content=el('div','',block(el('b','',r.title),field('origin',row.origin),hint(progress('manual'))))
      if(r.text){
        const raw=textArea(progress('latest'),r.text);raw.readOnly=true;raw.rows=4
        content.append(block(tag(progress(r.state)),hint(progress('revision',{n:r.version})),raw,copy(progress('copy'),r.text,raw)))
      }
      const actions=[action(t('back'),back)]
      if(r.state!=='completed'){content.append(block(choices));actions.push(generate)}
      page(progress('update'),content,actions,back,true)
    }
    progressRequest('report',binding,draw)
  }
  function records(reference=null,task=null){
    const reload=()=>records(reference,task)
    page(t('records'),block(deskMessage('environment.checking')),
      [action(deskMessage('environment.retry'),reload)])
    const fields={}
    if(reference)fields.reference=reference
    if(task)fields.task=task
    request('records',fields,deskMessage('environment.checking'),r=>{
      const content=el('div','')
      const lookup=el('input','env-code')
      lookup.setAttribute('aria-label',t('reference'))
      lookup.placeholder=t('reference')
      lookup.autocomplete='off';lookup.spellcheck=false
      if(reference)lookup.value=reference
      const find=action(t('lookup'),()=>{
        const value=lookup.value.trim().toLowerCase()
        if(!/^[a-f0-9]{24}$/.test(value))return tell(t('invalidRef'),true)
        records(value)
      })
      lookup.onkeydown=e=>{
        if(e.key==='Enter'&&!e.isComposing&&e.keyCode!==229&&!e.repeat){e.preventDefault();find.click()}
      }
      content.append(el('div','env-row env-search',lookup,find))
      if(canWrite())content.append(action(progress('title'),()=>progressList()))
      const previous=lastImport()
      if(previous&&reference===previous.reference){
        // Earlier selections can share this reference. Only match the exact
        // receiving board and every position from the interrupted submission.
        const matches=previous.positions.map(position=>r.imports.find(row=>
          row.reference===reference&&row.position===position&&row.target===previous.target&&row.task))
        if(r.site===previous.target&&matches.every(Boolean)){
          content.append(block(el('b','',t('received')+' · '+matches.map(row=>'#'+row.task.id).join(', '))))
          remember(null)
          sync()
        }else if(r.imports.length)content.append(block(tag(t('unknown'),'warn'),hint(t('incomplete'))))
      }
      content.append(fold(t('asOf',{time:time(r.utc).title}),field('site',r.site),hint(t('localHint'))))
      function taskLink(item){
        if(!item)return hint(t('unlinked'))
        const label='#'+item.id+' · '+item.title
        if(item.archived)return hint(label+' · '+deskMessage('shell.archived'))
        return action(label,async()=>{
          const at=epoch
          await refresh(false,true,true)
          if(at!==epoch||!box.open||!canRead()||sessionScope!==scope())return
          if(!data.tasks.some(x=>x.id===item.id&&x.revision===item.revision&&x.title===item.title&&!x.archived))
            return tell(t('changed'),true)
          close();deskSettings.close();switchTo('tasks',true);visit({task:item.id})
        },'link env-jump')
      }
      const receipts=el('details','env-list',el('summary','',t('receivedCount',
        {n:r.imports.length+(r.moreImports?'+':'')})))
      receipts.open=!!reference&&!task
      for(const row of r.imports){
        const codes=fold(time(row.utc).title,field('reference',row.reference),
          row.origin?field('origin',row.origin):hint(t('legacy')),row.target?field('destination',row.target):null)
        const item=block(row.task?null:tag(t('unverifiedReceipt'),'warn'),taskLink(row.task),codes)
        if(!row.task)codes.open=true
        if(row.task)item.append(action(t('attemptsFor',{n:row.task.id}),()=>records(row.reference,row.task.id),'link'))
        if(row.task&&row.origin&&canWrite())item.append(action(progress('update'),()=>progressEditor(row,reload)))
        receipts.append(item)
      }
      if(r.imports.length)content.append(receipts)
      else content.append(hint(t(reference?'noReceipt':'noImports')))
      if(reference&&!r.imports.length){
        page(t('records'),content,[action(t('all'),()=>records()),primary(deskMessage('environment.refresh'),reload)],()=>records())
        return
      }
      content.append(el('h3','env-title',task?t('attemptsFor',{n:task}):t('attempts')))
      for(const p of r.pending)content.append(block(el('div','env-row',el('b','',t('launch',{n:p.id})),
        tag(t('unknown'),'warn')),hint(time(p.utc).title),p.task?taskLink(p.task):null,hint(t('state.unknown'))))
      for(const item of r.attempts){
        const worker=item.thread&&data.workers?.find(w=>w.id===item.thread)
        const label=item.state==='completed'?'ok':['unknown','failed','interrupted'].includes(item.state)?'warn':''
        const name=t('attempt',{n:item.id})+' · '+t(item.route)
        const details=fold(time(item.utc).title,t(item.verified?'here':'unverified'),
          worker?hint(worker.label+' · '+worker.id.slice(-6)):null,
          hint(t('state.'+(item.reason||item.state))))
        details.open=label==='warn'
        content.append(block(el('div','env-row',el('b','',name),tag(t('status.'+item.state),label)),
          item.task?taskLink(item.task):null,details))
      }
      if(r.moreAttempts)content.append(hint(t('recent',{n:r.attempts.length})))
      if(!r.attempts.length&&!r.pending.length)content.append(hint(t('noRun')))
      const back=reference?()=>records():close
      page(t('records'),content,[action(reference?t('all'):deskMessage('shell.close'),back),
        primary(deskMessage('environment.refresh'),reload)],back)
    })
  }

  // The receiving board code is for comparison only. Never infer an account,
  // a sender's identity or a dispatch authorization from pasted content.
  function paste(receiver,value=''){
    const text=textArea(deskMessage('environment.handoff_json'),value)
    text.placeholder=deskMessage('environment.paste_the_full_json_exported_from_your')
    const count=hint('')
    const next=primary(deskMessage('environment.preview_tasks'),()=>{
      const raw=text.value
      request('preview',{text:raw,selected:[],receiver:receiver.target},deskMessage('environment.checking_tasks'),r=>choose(raw,r))
    })
    text.oninput=()=>{
      const bytes=new TextEncoder().encode(text.value).length
      next.disabled=!text.value.trim()||bytes>65536
      count.textContent=bytes>65536?deskMessage('environment.over_64_kib_shorten_the_content_and'):deskMessage('environment.up_to_100_tasks_64_kib')
      count.classList.toggle('env-error',bytes>65536)
    }
    text.oninput()
    const content=el('div','',block(el('b','',receiver.project),field('destination',receiver.target),
      hint(t('shareCode')),copy(t('copyCode'),receiver.target)),block(text,count))
    page(deskMessage('environment.import_tasks'),content,
      [action(deskMessage('shell.cancel'),close),next],null,true)
  }
  function taskInfo(item){
    return el('div','env-task',el('div','env-row',el('b','',item.title),tag(names[item.state])),
      el('div','env-acceptance',item.acceptance),item.reason?hint(item.reason):null,
      item.received?hint(t('prior',{n:item.received,time:time(item.receivedAt).title})):null)
  }
  function choose(raw,r){
    const selected=new Set(r.selected)
    const content=el('div','',route(r),block(hint(deskDisplay(r,'notice')),
      hint(t('counts',{count:r.items.length,available:r.available}))))
    if(r.items.some(item=>item.received))content.append(action(t('check'),()=>records(r.reference)))
    const back=()=>paste(r,raw)
    const next=primary(deskMessage('environment.review_selection'),()=>{
      const indexes=[...selected].sort((a,b)=>a-b)
      request('preview',{text:raw,selected:indexes,receiver:r.target},deskMessage('environment.rechecking_selection'),result=>{
        if(result.target!==r.target||result.reference!==r.reference||
            JSON.stringify(result.selected)!==JSON.stringify(indexes)){
          release(result.ticket)
          return tell(t('changed'),true)
        }
        const chosen=result.items.filter(t=>result.selected.includes(t.index))
        const title=t('confirm',{n:chosen.length})
        const detail=el('div','',route(result),hint(deskDisplay(result,'notice')),hint(t('expires')),...chosen.map(item=>block(taskInfo(item))))
        confirmation(title,detail,deskMessage('environment.confirm_import'),result.ticket,()=>choose(raw,result),
          {reference:result.reference,target:result.target,positions:result.selected})
      })
    })
    function update(){
      next.disabled=!selected.size
      next.textContent=deskMessage('environment.review_selection_2')+selected.size+')'
    }
    for(const item of r.items){
      const x=el('input','')
      x.type='checkbox';x.checked=selected.has(item.index);x.disabled=!item.eligible
      x.setAttribute('aria-label',item.title)
      x.onchange=()=>{
        if(x.checked)selected.add(item.index)
        else selected.delete(item.index)
        update()
      }
      content.append(el('label','env-block env-choice',x,taskInfo(item)))
    }
    update()
    page(deskMessage('environment.select_tasks_to_transfer'),content,[action(deskMessage('context-window.back_to_edit'),back),next],back,true)
  }
  return {section,sync,close,cloudGuide,conditions,isOpen:()=>box.open}
})()
