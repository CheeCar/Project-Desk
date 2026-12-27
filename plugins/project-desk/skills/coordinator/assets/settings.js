'use strict'

const deskSettings=(()=>{
  Object.assign(glyphs,{
    flag:'M5 21V4q4-3 8 0t7 0v10q-3 3-7 0t-8 0',
    book:'M12 6q-5-4-10-1v14q5-3 10 1 5-4 10-1V5q-5-3-10 1v14',
    star:'M12 3l2.8 5.9L21 10l-4.5 4.6 1 6.4-5.5-3-5.5 3 1-6.4L3 10l6.2-1.1Z',
    gear:'M10 3h4l.6 2.2 2 .9 2-.9 2.4 3.6-1.5 1.8v2.8l1.5 1.8-2.4 3.6-2-.9-2 .9L14 21h-4l-.6-2.2-2-.9-2 .9L3 15.2l1.5-1.8v-2.8L3 8.8l2.4-3.6 2 .9 2-.9ZM15.3 12a3.3 3.3 0 1 1-6.6 0 3.3 3.3 0 1 1 6.6 0',
    cloud:'M7 18a5 5 0 0 1-1-9.9A6.5 6.5 0 0 1 18.6 10 4 4 0 1 1 19 18Z',
    models:'M12 3 2.5 8 12 13 21.5 8 12 3ZM2.5 12 12 17 21.5 12M2.5 16 12 21 21.5 16',
    usage:'M3 3v17h18M7 14l4-5 4 3 6-7',
    tools:'M14 5a6 6 0 0 0-4 7L3 19a2 2 0 0 0 3 3l7-7a6 6 0 0 0 7-8l-4 4-3-3 4-4Z'
  })
  const sectionLabels=()=>[
    ['general',deskMessage('settings.general'),general],['models',deskMessage('settings.models'),models],
    ['notifications',deskMessage('settings.notifications'),notifications],
    ['memory',deskMessage('settings.memory'),memory],['environment',deskMessage('settings.environment'),environment],
    ['context',deskMessage('settings.context_window'),context,deskMessage('context-window.context')],
    ['usage',deskMessage('settings.usage'),usage],['advanced',deskMessage('settings.advanced'),advanced]
  ]
  let sections=sectionLabels()
  const nav=el('nav','ps-nav'),main=el('div','ps-page'),actions=el('div','ps-actions')
  const status=el('div','ps-status'),question=el('div','ps-question'),warning=el('span','ps-dirty')
  const reload=compactIcon('refresh',deskMessage('settings.reload_project_settings'),()=>leave(()=>load(current)))
  const header=el('div','line ps-header',el('strong','',deskMessage('shell.project_settings')),grow(),warning,reload,
    compactIcon('close',deskMessage('settings.close_project_settings'),()=>close()))
  const shell=el('div','ps-shell',nav,el('div','ps-content',main,status,actions))
  const box=el('dialog','',header,shell,question)
  box.id='desk-settings';box.setAttribute('aria-label',deskMessage('shell.project_settings'))
  box.setAttribute('closedby','none')
  document.body.append(box)
  nav.setAttribute('role','tablist');nav.setAttribute('aria-label',deskMessage('settings.settings_categories'))
  main.id='ps-view';main.setAttribute('role','tabpanel');main.tabIndex=0
  status.setAttribute('role','status')
  question.setAttribute('role','alertdialog');question.hidden=true
  const memoryCount=el('small','ps-memory-count')
  const tabs=sections.map(([key,name,,label])=>{
    const tab=btn('',()=>{
      if(key===current&&!back&&settings)return tab.focus()
      leave(()=>{draw(key);tab.focus()})
    },el('span','ps-tab-label',label||name))
    if(key==='memory')tab.append(memoryCount)
    tab.id='ps-'+key;tab.setAttribute('role','tab');tab.setAttribute('aria-controls',main.id)
    nav.append(tab)
    return tab
  })
  let columns=4
  // Measure unwrapped text in the actual UI font. Labels sharing a column
  // only need the larger of their two widths. Never rebuild an open editor.
  function fitTabs(){
    const width=shell.clientWidth
    if(!width||!box.open)return
    nav.classList.add('ps-measure')
    const widths=tabs.map(tab=>Math.ceil(tab.getBoundingClientRect().width))
    const size=parseFloat(getComputedStyle(tabs[0]).fontSize)
    nav.classList.remove('ps-measure')
    const fits=n=>widths.slice(0,n).reduce((sum,x,i)=>sum+Math.max(x,widths[i+n]||0),12)<=Math.min(width,710)
    const side=width>=910*Math.max(1,size/13)&&Math.max(...widths)<=164
    const next=side?1:width>=480&&fits(8)?8:fits(4)?4:2
    if(shell.dataset.columns===String(next))return
    columns=next
    shell.dataset.columns=String(columns)
    nav.setAttribute('aria-orientation',side?'vertical':'horizontal')
  }
  if(typeof ResizeObserver!=='undefined'){
    // Reflow can resize the labels themselves. Finish notification delivery
    // before measuring and committing at most one layout per animation frame.
    let pending=false
    const observer=new ResizeObserver(()=>{
      if(!box.open||pending)return
      pending=true
      requestAnimationFrame(()=>{
        pending=false
        fitTabs()
        if(box.open&&nav.scrollHeight>nav.clientHeight&&tabs.includes(document.activeElement))
          document.activeElement.scrollIntoView({block:'nearest',inline:'nearest'})
      })
    })
    for(const element of [shell,...tabs.map(t=>t.firstElementChild),memoryCount])observer.observe(element)
  }
  let settings,current,back,session=0,busy=false,dirty,save,cancelQuestion
  let memoryTrace=null,latestAlert=null
  let usageView=null
  const editable=()=>settings?.canEdit===true&&!projectLocked()
  const hint=text=>el('div','ps-hint',text)
  const title=text=>el('div','ps-title',text)
  const line=(name,detail,control)=>el('div','ps-row',el('div','ps-label',title(name),detail?hint(detail):null),control)
  const shortcut=(label,open,detail='')=>{
    const control=btn('ps-entry ps-shortcut',open,
      el('span','ps-label',el('b','',label),detail?el('span','ps-hint',detail):null),icon('next'))
    if(detail){
      control.setAttribute('aria-label',label)
      control.setAttribute('aria-description',detail)
    }
    return control
  }
  const group=(name,...content)=>el('section','ps-group',name?title(name):null,...content)
  const record=(name,meta,...body)=>el('details','ps-record',el('summary','',name,meta?hint(meta):null),...body)
  const stamp=utc=>utc?time(utc).title:''
  const chars=n=>n.toLocaleString(deskFormat())
  // Browsers normalize textarea values. A CRLF-only difference must never
  // publish a workspace draft when the user changes the name or icon.
  const normalized=s=>s.replace(/\r\n?/g,'\n')
  function action(text,fn,cls='action'){
    const b=btn(cls,fn,text)
    b.disabled=!editable()
    return b
  }
  // Keep a complete draft. Native maxlength counts UTF-16 units before input events.
  const textFields=new Set()
  function points(x){
    let n=0
    for(const _ of x.value)n++
    return n
  }
  const over=x=>points(x)>x.pointLimit
  const invalid=x=>x.composing||over(x)
  function field(name,value,max,placeholder,rows=0){
    const x=input(rows?'textarea':'input',max,placeholder)
    x.removeAttribute?.('maxlength')
    x.pointLimit=max
    textFields.add(x)
    x.required=false;x.readOnly=!editable();x.value=value||''
    const validate=()=>{
      x.setAttribute('aria-invalid',String(over(x)))
      update()
    }
    x.addEventListener('compositionstart',()=>{x.composing=true;validate()})
    x.addEventListener('compositionend',()=>{x.composing=false;validate()})
    x.addEventListener('input',validate)
    x.setAttribute('aria-label',name)
    if(rows)x.rows=rows
    return x
  }
  function count(x){
    const counter=el('small','ps-counter')
    const drawCount=()=>{
      const n=points(x)
      counter.textContent=chars(n)+' / '+chars(x.pointLimit)
      counter.classList.toggle('ps-error',n>x.pointLimit)
    }
    x.addEventListener('input',drawCount)
    x.addEventListener('compositionend',drawCount)
    drawCount()
    return counter
  }
  function toggle(name,desc,value){
    const x=el('input','ps-switch')
    x.type='checkbox';x.checked=value;x.disabled=!editable()
    x.setAttribute('role','switch');x.setAttribute('aria-label',name)
    return {x,row:el('label','ps-row',el('span','ps-label',el('span','ps-title',name),desc?el('span','ps-hint',desc):null),x)}
  }
  function message(text,error=false){
    status.textContent=text;status.classList.toggle('ps-error',error)
  }
  function ask(text,yes,then,{destructive=false}={}){
    const focus=tabs.includes(document.activeElement)?tabs.find(t=>t.tabIndex===0):document.activeElement
    function finish(){
      question.hidden=true;question.replaceChildren()
      shell.inert=header.inert=false
      cancelQuestion=null
      if(focus?.isConnected)focus.focus()
    }
    const cancel=btn('action',finish,deskMessage('shell.cancel'))
    question.setAttribute('aria-label',text)
    const style=destructive?'primary danger':'primary'
    question.replaceChildren(el('div','',text),el('div','line',grow(),cancel,btn(style,()=>{finish();then()},yes)))
    shell.inert=header.inert=true;question.hidden=false
    cancelQuestion=finish;cancel.focus()
  }
  function leave(then){
    if(busy||cancelQuestion)return
    if(dirty?.())ask(deskMessage('settings.you_have_unsaved_changes_continuing_will_discard'),deskMessage('pulls.discard_changes_2'),then,{destructive:true})
    else then()
  }
  function close(force=false){
    function finish(){
      memoryTrace=null
      latestAlert=null
      session++;busy=false
      globalThis.deskSystemAlerts?.dismiss?.()
      cancelQuestion?.()
      box.close();main.replaceChildren();actions.replaceChildren()
      shell.inert=header.inert=false
      settings=dirty=back=save=null;memoryCount.textContent=''
    }
    if(force)finish()
    else leave(finish)
  }
  function exit(then){leave(()=>{close(true);then()})}
  box.oncancel=e=>{
    e.preventDefault()
    if(cancelQuestion)cancelQuestion()
    else if(back)leave(back)
    else close()
  }
  nav.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229||e.altKey||e.metaKey||e.ctrlKey)return
    const i=tabs.indexOf(e.target)
    const across=document.documentElement?.dir==='rtl'?-1:1
    const down=columns===tabs.length?1:columns
    const offset={ArrowLeft:-across,ArrowRight:across,ArrowUp:-down,ArrowDown:down}[e.key]
    if(i<0||(!offset&&!['Home','End'].includes(e.key)))return
    e.preventDefault()
    const tab=tabs[e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+offset+tabs.length)%tabs.length]
    tab.click()
  }
  box.onkeydown=e=>{
    if(!e.isComposing&&e.keyCode!==229&&(e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){
      e.preventDefault()
      if(!cancelQuestion&&!busy&&save&&!save.disabled)save.click()
    }
  }
  // All writes use the revision loaded into this editor. Never replace a draft
  // in response to the board's periodic snapshot refresh.
  async function request(op,payload,done,failed){
    if(busy)return
    const id=++session
    busy=main.inert=nav.inert=actions.inert=reload.disabled=true
    message(op==='settings-read'?deskMessage('settings.loading'):op==='settings-preview'?deskMessage('settings.comparing'):deskMessage('activity.saving'))
    try{
      const result=await api(op,payload)
      if(session!==id||!box.open)return
      message('')
      await done(result,id)
    }catch(e){
      if(session!==id||!box.open)return
      if(failed){message('');failed(e);return}
      if(op==='context-save'&&payload.nativeRevision&&!e.httpStatus){
        message(deskMessage('settings.save_unconfirmed_no_retry_was_sent_reload'),true)
        status.append(btn('link',()=>leave(()=>load(current)),deskMessage('context-window.reload'),icon('refresh')))
        return
      }
      const reviewing=op==='settings-memory'&&payload.action==='review'
      const error=op==='context-save'?deskContext.systemText(e.message):e.message
      message(error,true)
      if(reviewing||op==='settings-read'||op==='model-defaults-save'||new RegExp(escapeWords(sourceText('chat.changes'))+"|"+escapeWords(sourceText('native.library.batchError_3'))+"|"+escapeWords(sourceText('panel.update'))+"|"+escapeWords(sourceText('native.settings.request'))+"|"+escapeWords(sourceText('native.settings.request_2'))+"|"+escapeWords(sourceText('environment.refresh'))+"|"+escapeWords(sourceText('context-window.reload'))).test(e.original||e.message)){
        status.append(btn('link',()=>leave(()=>load(current)),deskMessage('context-window.reload'),icon('refresh')))
      }
    }finally{
      if(session===id)busy=main.inert=nav.inert=actions.inert=reload.disabled=false
    }
  }
  function write(op,payload,success){
    if(!editable())return
    if(op==='settings-memory'&&payload.action!=='configure')payload.proposalRevision=settings.memory.proposalRevision
    request(op,payload,async (result,id)=>{
      settings=result
      await refresh(false,true)
      if(session!==id||!box.open)return
      draw(current);message(success)
    })
  }
  function update(){
    const changed=!!dirty?.()
    const issue=[...textFields].find(x=>!x.readOnly&&invalid(x))
    warning.textContent=issue&&over(issue)?deskMessage('settings.over_limit',{n:chars(points(issue)-issue.pointLimit)}):
      changed?deskMessage('settings.unsaved'):''
    if(save)save.disabled=!!issue||!changed||!editable()||!save.readyToSave()
  }
  main.oninput=main.onchange=update
  function editing(changed,submit,name=deskMessage('settings.save_changes'),ready=()=>true){
    if(!editable())return
    dirty=changed
    save=btn('primary',()=>{if(![...textFields].some(x=>!x.readOnly&&invalid(x)))submit()},name)
    save.readyToSave=ready
    actions.append(btn('action',()=>leave(()=>draw(current)),deskMessage('pulls.discard_changes_2')),save)
    update()
  }
  function reset(name,returnTo=null){
    globalThis.deskSystemAlerts?.dismiss?.()
    memoryTrace=null
    latestAlert=null
    usageView=null
    textFields.clear()
    save=dirty=null;back=returnTo;message('');update()
    actions.replaceChildren()
    // The selected tab already names its panel. Only nested pages need a heading.
    main.replaceChildren()
    if(back)main.append(el('div','line ps-heading',compactIcon('back',deskMessage('activity.back'),()=>leave(back)),el('strong','',name)))
    if(!settings.canEdit&&current==='advanced')main.append(el('div','ps-role',
      el('strong','',deskMessage('panel.basic_collaboration')),
      projectLocked()?deskMessage('settings.basic_paused'):deskMessage('settings.basic_tools')))
    else if(!settings.canEdit)main.append(hint(projectLocked()?
      deskMessage('settings.basic_collaboration_this_project_is_paused_or'):
      deskMessage('settings.basic_collaboration_browse_the_project_continue_existing')))
    else if(projectLocked())main.append(hint(deskMessage('settings.this_project_is_paused_or_archived_settings')))
    main.scrollTop=0
  }
  function draw(key){
    if(!settings)return load(key)
    current=key
    const index=sections.findIndex(s=>s[0]===key)
    memoryCount.textContent=memoryQueue().length||''
    tabs.forEach((t,i)=>{t.tabIndex=i===index?0:-1;t.setAttribute('aria-selected',String(i===index))})
    main.setAttribute('aria-labelledby',tabs[index].id)
    reset(sections[index][1])
    sections[index][2]()
    tabs[index].scrollIntoView({block:'nearest',inline:'nearest'})
  }
  function load(key){
    current=key
    request('settings-read',{},result=>{settings=result;draw(key)}).then(()=>{
      if(box.open&&!busy&&settings&&current===key)tabs.find(t=>t.tabIndex===0)?.focus()
    })
  }
  function open(section='general'){
    if(!data||data.setup)return
    const key=sections.some(s=>s[0]===section)?section:'general'
    if(box.open)return leave(()=>draw(key))
    warning.textContent='';box.showModal();fitTabs();load(key)
  }
  function compare(text){
    const panel=el('div','ps-diff')
    const toggle=btn('link',()=>{
      if(panel.childElementCount){clear();return}
      if(invalid(text))return
      request('settings-preview',{revision:settings.revision,text:text.value},({diff})=>{
        const pre=el('pre','')
        const lines=diff.split('\n')
        if(lines.length>1500)pre.textContent=diff
        else for(const s of lines)pre.append(el('span',s.startsWith('+')?'ps-add':s.startsWith('-')?'ps-remove':'',s+'\n'))
        panel.replaceChildren(diff?pre:hint(deskMessage('settings.no_differences')))
        toggle.textContent=deskMessage('settings.hide_changes');toggle.setAttribute('aria-expanded','true')
        panel.scrollIntoView({block:'nearest'})
      })
    },deskMessage('settings.preview_changes'))
    function clear(){
      panel.replaceChildren();toggle.textContent=deskMessage('settings.preview_changes')
      toggle.setAttribute('aria-expanded','false')
      toggle.disabled=!editable()||invalid(text)||text.value===(settings.instructions.version?normalized(settings.instructions.text):'')
    }
    for(const event of ['input','compositionstart','compositionend'])text.addEventListener(event,clear)
    clear()
    return {toggle,panel}
  }
  // This file has its own revision. Never redraw General or publish its drafts
  // when updating the project's plugin preference.
  function pluginScope(){
    const allowed=()=>editable()&&data?.settings?.canEdit===true
    const paused=data?.lifecycle?.state==='paused'&&data?.settings?.canEdit===true&&settings?.canEdit===true
    if(!allowed()&&!paused)return
    const name='Project Desk'
    const scope=el('span','ps-scope-default')
    const drawer=el('div','ps-scope-drawer')
    drawer.hidden=true;drawer.id='ps-project-management'
    const manage=btn('ps-manage',()=>{
      drawer.hidden=!drawer.hidden
      manage.setAttribute('aria-expanded',String(!drawer.hidden))
    },deskMessage('settings.manage'),icon('next'))
    manage.setAttribute('aria-controls',drawer.id)
    manage.setAttribute('aria-expanded','false')
    const impact=deskMessage('settings.applies_to_new_sessions_in_this_project')
    const state=el('span','ps-scope-state'),controls=el('div','ps-scope-control')
    state.setAttribute('role','status')
    controls.setAttribute('role','group');controls.setAttribute('aria-label',name)
    const help=el('details','ps-scope-help',
      el('summary','',deskMessage('settings.how_do_i_re_enable_it_outside')),
      hint(deskMessage('settings.say_enable_project_desk_in_the_project')),
      hint(deskMessage('settings.update_this_setting_in_the_trusted_project')),
      el('pre','','[plugins."project-desk@desk-local"]\nenabled = true'))
    main.append(group(null,line(el('span','ps-scope-heading',name,state),el('div','',scope,
      paused?null:el('div','',deskMessage('settings.plugin_scope'))),manage),drawer))
    if(!paused)drawer.append(line(deskMessage('settings.load_in_new_chats'),
      deskMessage('settings.disabling_keeps_the_board_threads_and_history'),controls))
    if(data.lifecycle)drawer.append(line(deskMessage('settings.project_activity'),
      paused?deskMessage('settings.resume_to_allow_dispatch_resume_paused_schedules'):
        deskMessage('settings.pausing_blocks_new_messages_dispatch_and_scheduled'),deskLifecycle.pauseControl()))
    if(paused){state.textContent=deskMessage('lifecycle.project_paused');return}
    drawer.append(help)
    function unavailable(error){
      state.dataset.on='';scope.textContent=''
      const detail=error?.original||error?.message||''
      state.textContent=/\b(changed|updated)\b/i.test(detail)?deskMessage('settings.project_config_changed_read_it_again'):
        detail.includes(sourceText('native.settings.unavailable'))?deskMessage('settings.check_the_path_contents_and_permissions_of'):
        detail.includes(sourceText('native.settings.unavailable_2'))?deskMessage('settings.check_the_coordinator_and_project_trust_settings'):
        deskMessage('settings.project_setting_unverified')
      controls.replaceChildren(btn('link',read,deskMessage('settings.retry'),icon('refresh')))
    }
    function show(info,saved){
      if(typeof info?.revision!=='string'||!info.revision||![null,true,false].includes(info.enabled)||
          saved!==undefined&&info.enabled!==saved)return unavailable()
      if(saved!==undefined)message(deskMessage('settings.plugin_setting_saved_for_this_project'))
      state.textContent=info.enabled===null?deskMessage('settings.inherited'):info.enabled?deskMessage('settings.enabled_for_this_project'):deskMessage('settings.disabled_for_this_project')
      state.dataset.on=String(info.enabled)
      scope.textContent=info.globalEnabled===false?deskMessage('settings.global_default_off'):
        info.globalEnabled===true?deskMessage('settings.global_default_on'):deskMessage('settings.global_default_not_specified')
      function choice(enabled,label){
        const select=btn('',()=>{
          if(!allowed()||busy||cancelQuestion||!select.isConnected||enabled===info.enabled)return
          const prompt=enabled?deskMessage('settings.enable_project_desk_for_this_project'):
            deskMessage('settings.disable_project_desk_here_the_board_and')
          ask(prompt+' '+deskMessage('settings.only_this_project_s_codex_config_toml')+impact,label,()=>{
            if(!allowed()||!select.isConnected)return
            request('plugin-scope-save',{revision:info.revision,enabled},result=>show(result,enabled),unavailable)
          })
        },label)
        select.hidden=info.enabled===enabled
        select.setAttribute('aria-pressed',String(info.enabled===enabled))
        return select
      }
      controls.replaceChildren(choice(true,deskMessage('settings.enable')),choice(false,deskMessage('settings.disable')))
    }
    async function read(){
      if(!allowed()||!controls.isConnected)return
      state.textContent=deskMessage('library.loading');controls.replaceChildren()
      try{
        const info=await api('plugin-scope-read')
        if(controls.isConnected)show(info)
      }catch(e){if(controls.isConnected)unavailable(e)}
    }
    read()
  }
  // This control changes presentation only. Never submit a settings form,
  // reload the tab, or replace dirty project fields to apply a preference.
  function languagePicker(){
    if(deskLanguages.length<2)return
    const picker=el('select','ps-language')
    const label=deskMessage('locale.display')
    picker.setAttribute('aria-label',label)
    for(const item of deskLanguages)picker.add(new Option(item.name+' ('+item.id+')',item.id))
    picker.value=deskLocale
    picker.onchange=()=>{
      if(busy||cancelQuestion||current!=='general'||!box.open||dirty?.()||
          !deskLanguages.some(item=>item.id===picker.value)){
        picker.value=deskLocale
        if(dirty?.())message(deskMessage('settings.save_or_discard_your_changes_first'),true)
        return
      }
      if(picker.value===deskLocale)return
      const top=main.scrollTop
      const saved=chooseDeskLanguage(picker.value)
      sections=sectionLabels()
      tabs.forEach((tab,i)=>{tab.firstElementChild.textContent=sections[i][3]||sections[i][1]})
      header.firstElementChild.textContent=deskMessage('shell.project_settings')
      box.setAttribute('aria-label',deskMessage('shell.project_settings'))
      nav.setAttribute('aria-label',deskMessage('settings.settings_categories'))
      for(const [node,key] of [[reload,'settings.reload_project_settings'],[header.lastElementChild,'settings.close_project_settings']]){
        if(node){node.title=deskMessage(key);node.setAttribute('aria-label',node.title)}
      }
      if(typeof localizePanel==='function')localizePanel()
      draw('general');fitTabs()
      main.querySelector('.ps-language').focus({preventScroll:true})
      main.scrollTop=top
      if(!saved)message(deskMessage('locale.temporary'))
    }
    main.append(group(null,line(label,deskMessage('locale.personal'),picker)))
  }
  function general(draft){
    languagePicker()
    pluginScope()
    const {instructions:rules,proposals,deliveries,revision}=settings
    const name=field(deskMessage('settings.project_name'),settings.name,120,deskMessage('settings.project_name'))
    let selected=settings.icon
    const palette=el('div','ps-palette')
    palette.hidden=true
    const choose=action('',()=>{
      palette.hidden=!palette.hidden
      choose.setAttribute('aria-expanded',String(!palette.hidden))
    },'ps-icon')
    choose.setAttribute('aria-label',deskMessage('settings.change_project_icon'))
    choose.setAttribute('aria-expanded','false')
    choose.append(icon(selected),icon('down'))
    const icons={folder:deskMessage('settings.folder'),plan:deskMessage('settings.plan'),chat:deskMessage('attention.chat'),working:deskMessage('settings.progress'),chain:deskMessage('settings.link'),flag:deskMessage('settings.flag'),book:deskMessage('settings.book'),star:deskMessage('settings.star')}
    for(const [key,label] of Object.entries(icons)){
      const b=compactIcon(key,label,()=>{
        selected=key
        for(const other of palette.children)other.setAttribute('aria-pressed',String(other===b))
        choose.replaceChildren(icon(key),icon('down'))
        choose.click();choose.focus();update()
      })
      b.setAttribute('aria-pressed',String(key===selected))
      palette.append(b)
    }
    const baseline=normalized(rules.text)
    const initial=!rules.version&&rules.source==='AGENTS.md'
    const editor=field(deskMessage('library.project_instructions'),normalized(draft??rules.text),16000,deskMessage('settings.how_should_codex_work_on_this_project'),8)
    const diff=compare(editor)
    const controls=settings.controls
    const slots=el('select','ps-cap')
    slots.setAttribute('aria-label',deskMessage('settings.concurrent_turn_limit'))
    for(let n=1;n<=6;n++)slots.add(new Option(deskMessage('settings.text',{n:n}),String(n)))
    slots.value=String(controls.cap);slots.disabled=!editable()
    const resume=toggle(deskMessage('settings.continue_automatically_when_usage_limits_reset'),
      deskMessage('settings.applies_to_live_tasks_that_run_out'),controls.auto)
    const changes=()=>{
      const patch={}
      if(Number(slots.value)!==controls.cap||resume.x.checked!==controls.auto)
        patch.controls={cap:Number(slots.value),auto:resume.x.checked,revision:controls.revision}
      if(name.value!==settings.name)patch.name=name.value.trim()
      if(selected!==settings.icon)patch.icon=selected
      if(editor.value!==baseline)patch.text=editor.value
      return patch
    }
    const origin=rules.version?deskMessage('settings.version')+rules.version:initial?deskMessage('settings.unpublished_draft'):
      !rules.source||rules.source===sourceText('settings.unpublished')?deskMessage('settings.unpublished'):rules.source
    const note=rules.version?deskMessage('settings.only_the_coordinator_can_publish_live_sends'):initial?deskMessage('settings.initial_draft_from_agents_md_publishing_keeps'):deskMessage('settings.publish_working_rules_for_this_project_here')
    const publish=initial&&editable()?action(deskMessage('settings.publish_initial_draft'),()=>{
      if(dirty())return message(deskMessage('settings.save_or_discard_your_changes_first'),true)
      ask(deskMessage('settings.publish_this_agents_md_draft_as_the'),deskMessage('settings.publish'),
        ()=>write('settings-save',{revision,text:editor.value},deskMessage('settings.initial_version_published')))
    },'link'):null
    if(publish){
      const sync=()=>{publish.hidden=invalid(editor)||editor.value!==baseline}
      for(const event of ['input','compositionstart','compositionend'])editor.addEventListener(event,sync)
      sync()
    }
    main.append(group(deskMessage('settings.name_and_icon'),el('div','ps-name',choose,name),palette),
      group(null,el('div','line',title(deskMessage('library.project_instructions')),grow(),el('small','',origin)),hint(note),editor,
        el('div','line',diff.toggle,publish,grow(),count(editor)),diff.panel),
      group(null,editable()?shortcut(deskMessage('settings.model_settings'),()=>leave(()=>draw('models'))):null,
        line(deskMessage('settings.concurrent_turn_limit'),deskMessage('settings.live_and_queued_turns_temporary_side_chats'),slots),
        resume.row,shortcut(deskMessage('activity.runs_and_recovery'),()=>exit(()=>deskActivity.open('running')))))
    if(!editable()){main.append(deskLifecycle.general());return}
    const pending=proposals.filter(p=>p.status==='pending')
    const inbox=el('details','ps-fold',el('summary','',deskMessage('settings.thread_suggestions')+pending.length+deskMessage('collab.pending')))
    inbox.open=pending.length>0
    if(!proposals.length)inbox.append(hint(deskMessage('settings.no_suggestions_yet')))
    for(const p of proposals){
      const state={accepted:deskMessage('settings.accepted'),rejected:deskMessage('settings.rejected'),pending:deskMessage('settings.pending')}[p.status]
      inbox.append(line(p.author+' · '+state,stamp(p.utc),btn('link',()=>leave(()=>review(p)),deskMessage('settings.view_suggestion'),icon('next'))))
    }
    const history=el('details','ps-fold',el('summary','',deskMessage('settings.version_history')+rules.history.length))
    if(!rules.history.length)history.append(hint(deskMessage('settings.history_will_appear_here_after_the_first')))
    for(const v of rules.history){
      const row=record(deskMessage('settings.version')+v.version+(v.version===rules.version?deskMessage('settings.current'):''),[v.author,stamp(v.utc)].filter(Boolean).join(' · '))
      row.ontoggle=()=>{
        if(!row.open||row.childElementCount>1)return
        row.append(el('pre','',v.text||deskMessage('settings.empty')))
        if(v.text!==rules.text)row.append(action(deskMessage('settings.restore_this_version'),()=>leave(()=>ask(
          deskMessage('settings.publish_version')+v.version+deskMessage('settings.as_a_new_version_previous_versions_will'),deskMessage('settings.restore'),
          ()=>write('settings-save',{revision,text:v.text},deskMessage('settings.project_instructions_restored_and_published'))))))
      }
      history.append(row)
    }
    const log=el('details','ps-fold',el('summary','',deskMessage('settings.delivery_history')+deliveries.length))
    log.append(hint(deskMessage('settings.shows_the_last_sync_a_legacy_queue')))
    if(!deliveries.length)log.append(hint(deskMessage('settings.no_deliveries_yet')))
    for(const d of deliveries)log.append(line(d.label,stamp(d.utc),el('small','',(d.queued?deskMessage('settings.legacy_queue'):deskMessage('settings.sent'))+' · v'+d.version)))
    main.append(inbox,history,log,deskLifecycle.general())
    editing(()=>Object.keys(changes()).length>0,()=>{
      if(!name.value.trim()){name.focus();return message(deskMessage('settings.enter_a_project_name'),true)}
      const patch=changes()
      if(initial&&patch.text==='')return message(deskMessage('settings.no_published_instructions_yet_enter_instructions_or'),true)
      const submit=()=>write('settings-save',{revision,...patch},'text' in patch?deskMessage('settings.new_version_published'):deskMessage('settings.project_settings_saved'))
      if(rules.version&&'text' in patch&&!patch.text.trim()){
        ask(deskMessage('settings.clear_project_instructions_you_can_restore_them'),deskMessage('settings.clear_and_publish'),submit,{destructive:true})
      }else submit()
    })
    if(draft!==undefined){editor.focus();message(deskMessage('settings.copied_to_editor_review_the_changes_and'))}
  }
  function review(p){
    reset(deskMessage('settings.thread_suggestion'),()=>draw('general'))
    const stale=p.base!==settings.instructions.version,pending=p.status==='pending'
    const candidate=field(deskMessage('settings.suggested_instructions'),p.text,16000,'',8)
    candidate.readOnly=true
    const diff=compare(candidate)
    main.append(group(p.author,hint(stamp(p.utc)+deskMessage('settings.based_on_version')+p.base),el('p','',p.reason),candidate,
      el('div','line',diff.toggle,count(candidate),grow(),action(deskMessage('settings.copy_to_editor'),()=>leave(()=>{reset(deskMessage('settings.general'));general(p.text)}),'link')),diff.panel))
    if(!pending){
      main.append(group(p.status==='accepted'?deskMessage('settings.accepted'):deskMessage('settings.rejected'),el('p','',p.reply)))
      return
    }
    if(stale)main.append(hint(deskMessage('settings.this_suggestion_refers_to_an_older_version')))
    if(!editable())return
    const reply=field(deskMessage('settings.reason'),'',2000,deskMessage('settings.explain_why_you_accept_or_reject_this'),3)
    main.append(group(deskMessage('settings.reason'),reply,count(reply)))
    dirty=()=>!!reply.value
    function decide(accept){
      if(invalid(reply)||accept&&invalid(candidate))return
      if(!accept&&!reply.value.trim()){reply.focus();return message(deskMessage('settings.enter_a_reason_for_rejection'),true)}
      const send=()=>write('settings-review',{revision:settings.revision,id:p.id,accept,reply:reply.value.trim()},
        accept?deskMessage('settings.suggestion_accepted_and_published'):deskMessage('settings.suggestion_rejected'))
      if(accept)ask(deskMessage('settings.publish_the_entire_suggestion_as_the_project'),deskMessage('settings.accept'),send)
      else send()
    }
    const accept=btn('primary',()=>decide(true),deskMessage('settings.accept_and_publish'))
    const reject=btn('action',()=>decide(false),deskMessage('settings.reject_suggestion'))
    const check=()=>{reject.disabled=invalid(reply);accept.disabled=stale||reject.disabled||over(candidate)}
    for(const event of ['input','compositionstart','compositionend'])reply.addEventListener(event,check)
    check()
    actions.append(reject,accept)
  }
  async function models(){
    if(!editable()){
      main.append(hint(deskMessage('settings.open_overview_from_the_coordinator_while_the')))
      return
    }
    // The catalog may take longer than the rest of settings. Do not block
    // navigation or apply a late response to a different page or draft.
    const host=el('div','ps-models',hint(deskMessage('settings.loading_models')))
    main.append(host)
    try{
      const info=await api('model-defaults-read')
      if(host.isConnected)modelForm(host,info)
    }catch(e){
      if(host.isConnected)host.replaceChildren(hint(e.message),btn('action',()=>draw('models'),deskMessage('environment.retry')))
    }
  }
  function modelForm(host,info){
    const level=deskComposer.effortLabel
    const draft={coordinator:info.coordinator,worker:info.worker}
    const changed=key=>['provider','model','effort'].some(k=>draft[key]?.[k]!==info[key]?.[k])
    const batch=el('div','ps-batch-note',deskMessage('settings.saving_pauses_unfinished_automatic_batches_review_them'))
    const schedule=el('div','ps-batch-note ps-schedule-note',deskMessage('settings.saving_pauses_future_runs_of_schedules_that'))
    batch.hidden=true
    function role(key,name,base,inherit,detail){
      const worker=key==='worker'
      const ids=worker&&info.providerAccess==='multiple'&&Array.isArray(info.workerProviders)?
        [...new Set(info.workerProviders.filter(Boolean))]:base?[base]:[]
      const catalogs=new Map(ids.map(id=>[id,new Map()]))
      for(const catalog of info.catalogs||[]){
        const list=catalogs.get(catalog.provider)
        if(!list)continue
        for(const m of catalog.models||[]){
          if(!m?.id||m.provider&&m.provider!==catalog.provider)continue
          if(!list.has(m.id))list.set(m.id,m)
        }
      }
      const duplicates=new Set()
      const caption=m=>duplicates.has(m.name)?m.name+' · '+m.id:m.name
      const model=el('select','ps-model'),effort=el('select','ps-effort'),note=hint('')
      const picker=el('select','ps-provider')
      note.setAttribute('role','status')
      const field=(label,x)=>{
        x.setAttribute('aria-label',name+' · '+label)
        return el('label','',label,x)
      }
      const unavailable=deskMessage('lifecycle.unverified')
      const saved=info[key]
      let provider=catalogs.has(saved?.provider)?saved.provider:base
      let list
      const fallback=btn('link',()=>{
        draft[key]=null;provider=base;populate();sync();update();model.focus()
      },deskMessage('settings.reset'))
      fallback.setAttribute('aria-label',name+' · '+deskMessage('settings.reset_to_default'))
      for(const id of ids){
        const label=id==='openai'?'OpenAI':id
        const option=new Option(label+(catalogs.get(id).size?'':' · '+unavailable),id)
        option.disabled=!catalogs.get(id).size
        picker.add(option)
      }
      if(!ids.length)picker.add(new Option(unavailable,''))
      picker.disabled=!editable()||ids.length<2||!ids.some(id=>id!==provider&&catalogs.get(id).size)
      const explanation=!worker?'handoff':!ids.length?'unavailable':
        ids.length>1?ids.some(id=>!catalogs.get(id).size)?'limited':'multiple':
        ['locked','legacy','limited'].includes(info.providerAccess)?info.providerAccess:'single'
      const reason=hint(deskMessage('models.provider_'+explanation))
      function populate(){
        const selected=draft[key]
        picker.value=provider||''
        picker.title=provider||unavailable
        list=catalogs.get(provider)||new Map()
        duplicates.clear()
        const names=new Set()
        for(const m of list.values()){if(names.has(m.name))duplicates.add(m.name);names.add(m.name)}
        const empty=new Option(provider===base?inherit:deskMessage('models.choose_model'),'')
        empty.disabled=provider!==base
        model.replaceChildren(empty)
        for(const m of list.values())model.add(new Option(caption(m),m.id))
        if(selected?.model&&(selected.provider!==provider||!list.has(selected.model))){
          const stale=new Option(selected.provider+' · '+selected.model+' · '+unavailable,' ')
          stale.disabled=true;model.add(stale);model.value=stale.value
        }else model.value=selected?.model||''
        model.disabled=!editable()||(!list.size&&!selected)
      }
      function sync(resetEffort=false){
        const choice=draft[key]
        const selected=choice?.provider===provider&&list.get(choice?.model)
        const steps=selected?.efforts||[]
        const invalid=choice&&(!selected||choice.effort&&!steps.includes(choice.effort))
        fallback.hidden=!choice||!editable()
        model.title=selected?caption(selected):choice?.model||inherit
        effort.replaceChildren(new Option(deskMessage('context-window.model_default'),''))
        for(const step of steps)effort.add(new Option(level(step),step))
        if(invalid&&choice.effort){
          const stale=new Option(level(choice.effort)+' · '+unavailable,choice.effort)
          stale.disabled=true;effort.add(stale)
        }
        effort.value=choice?.effort||''
        effort.disabled=!editable()||!selected||(!steps.length&&!choice.effort)
        note.textContent=choice&&!choice.model?deskMessage('models.pick_before_save'):
          invalid?[choice.provider,choice.model,level(choice.effort)].filter(Boolean).join(' · ')+
            deskMessage('settings.could_not_be_verified_choose_again_or'):
          resetEffort?deskMessage('composer.effort_reset'):
          !list.size?deskMessage('settings.model_list_unavailable_refresh_later'):
          selected&&!steps.length?deskMessage('settings.this_model_has_no_adjustable_effort'):''
        note.hidden=!note.textContent
        batch.hidden=!changed('worker')||!data.batches?.some(b=>['all','first'].includes(b.mode))
        schedule.hidden=!changed('worker')||!data.operations?.jobs?.some(j=>j.mode==='new'&&(j.enabled||j.state==='pending'))
      }
      picker.onchange=()=>{
        if(picker.disabled||!editable()||!catalogs.get(picker.value)?.size||picker.value===provider)return
        provider=picker.value
        // Even identical slugs can mean different models across providers.
        draft[key]={provider,model:'',effort:''}
        populate();sync();update()
      }
      model.onchange=()=>{
        if(!editable()||(model.value?!list.has(model.value):provider!==base))return
        const prior=draft[key]?.provider===provider&&draft[key].effort
        const effort=prior&&list.get(model.value)?.efforts?.includes(prior)?prior:''
        draft[key]=model.value?{provider,model:model.value,effort}:null
        sync(!!(model.value&&prior&&!effort));update()
      }
      effort.onchange=()=>{
        if(effort.disabled||!editable()||!draft[key]?.model)return
        draft[key]={...draft[key],effort:effort.value}
        sync();update()
      }
      populate();sync()
      const section=group(null,el('div','ps-model-heading',title(name),grow(),fallback),hint(detail),
        el('div','ps-model-fields',field(deskMessage('models.provider'),picker),
          field(deskMessage('settings.default_model'),model),field(deskMessage('settings.reasoning_effort'),effort)),reason,note)
      section.setAttribute('data-model-role',key)
      return section
    }
    const current=info.current
    const live=[current.model,level(current.effort)].filter(Boolean).join(' · ')
    host.replaceChildren(hint(deskMessage('settings.applies_only_to_new_chats_created_in')),
      role('worker',deskMessage('settings.work_threads'),info.workerProvider,deskMessage('settings.use_codex_default'),
        deskMessage('settings.applies_to_new_threads_started_directly_or')),
      batch,schedule,
      role('coordinator',deskMessage('settings.next_coordinator'),current.provider,deskMessage('settings.keep_current_model'),
        deskMessage('settings.used_for_the_successor_s_review_during')+(live?deskMessage('settings.current_chat')+live:'')),
      hint(deskMessage('settings.available_effort_levels_depend_on_your_plan')))
    actions.replaceChildren()
    const ready=()=>!draft.worker||!!draft.worker.model
    editing(()=>changed('coordinator')||changed('worker'),()=>{
      if(!editable()||!ready())return
      request('model-defaults-save',{revision:info.revision,...draft},result=>{
        data.workerDefault=result.worker
        modelForm(host,result)
        message(deskMessage('settings.default_models_and_reasoning_effort_saved'))
        refresh(false,true)
      })
    },deskMessage('settings.save_changes'),ready)
  }
  function syncNotifications(){
    if(!latestAlert||!box.open||current!=='notifications')return
    const latest=typeof deskActivity!=='undefined'&&deskActivity.latest?.()
    const text=latest?deskMessage('prefs.last',{time:stamp(latest)}):deskMessage('prefs.no_alert')
    // Update only the time. The switches, dirty flag and focus belong to the editor.
    if(latestAlert.textContent!==text)latestAlert.textContent=text
  }
  function notifications(){
    const prefs=settings.notifications,inputs={}
    if(globalThis.deskSystemAlerts)main.append(globalThis.deskSystemAlerts.section())
    latestAlert=hint('')
    syncNotifications()
    const updates=group(deskMessage('prefs.communication')),runs=group(deskMessage('prefs.execution'))
    main.append(group(null,line(deskMessage('shell.project_notifications'),deskMessage('settings.the_local_service_retains_the_latest_200'),
      btn('action',()=>exit(()=>deskActivity.open('messages')),deskMessage('settings.view_notifications'))),
      latestAlert,
      hint(deskMessage('prefs.in_app'))),updates,runs)
    for(const [key,name] of [
      ['messages',deskMessage('prefs.messages')],
      ['requests',deskMessage('prefs.requests')],
      ['tasks',deskMessage('prefs.tasks')],
      ['finished',deskMessage('prefs.finished')],
      ['errors',deskMessage('prefs.errors')],
      ['schedule',deskMessage('prefs.schedule')],
      ['quota',deskMessage('prefs.quota')]
    ]){
      const {x,row}=toggle(name,'',prefs[key]??true)
      inputs[key]=x
      const section=['messages','requests','tasks'].includes(key)?updates:runs
      section.append(row)
    }
    editing(()=>Object.keys(inputs).some(k=>inputs[k].checked!==(prefs[k]??true)),()=>{
      const notifications=Object.fromEntries(Object.entries(inputs).map(([key,x])=>[key,x.checked]))
      write('settings-save',{revision:settings.revision,notifications},deskMessage('settings.notification_preferences_saved'))
    })
  }
  function memoryQueue(){
    return editable()&&settings.memory?.enabled?settings.memoryProposals||[]:[]
  }
  function proposalAuthor(p){
    return p.author==='Coordinator'?deskMessage('activity.coordinator'):p.author===sourceText('settings.former_project_member')?deskMessage('settings.former_project_member'):p.author
  }
  function memoryImpact(target,except){
    if(target==null||!editable())return ''
    const n=memoryQueue().filter(p=>p.target===target&&p.id!==except).length
    return n?deskPlural('settings.removes',n):''
  }
  function memoryAction(p){
    if(p.action==='remember')return deskMessage('settings.new_topic')
    if(p.action==='correct')return deskMessage('settings.correct_memory')
    return p.target===0?deskMessage('settings.clear_index'):deskMessage('settings.forget_topic')
  }
  function reviewMemory(p){
    if(!memoryQueue().includes(p))return
    const m=settings.memory,note=m.notes.find(n=>n.id===p.target)
    const stale=p.stale||(p.action!=='remember'&&!note)
    const forget=p.action==='forget',impact=memoryImpact(p.target,p.id)
    const label=memoryAction(p)
    reset(label,()=>draw('memory'))
    main.append(group('#'+p.id+' · '+proposalAuthor(p),hint(stamp(p.utc)+deskMessage('settings.based_on_memory_version')+p.base),
      p.reason?el('p','',p.reason):null))
    if(note)main.append(group(deskMessage('settings.current_2')+note.name,
      el('pre','',note.text||deskMessage('settings.empty'))))
    if(!forget)main.append(group(deskMessage('settings.proposed')+p.name,el('pre','',p.text)))
    if(stale)main.append(hint(deskMessage('settings.this_suggestion_is_out_of_date_review')))
    else{
      main.append(hint(deskMessage('settings.accepted_changes_sync_on_the_next_live')))
      if(impact)main.append(hint(impact))
    }
    function decide(accept){
      if(!memoryQueue().includes(p)||accept&&stale)return
      const send=()=>write('settings-memory',{action:'review',revision:m.revision,id:p.id,accept},
        !accept?deskMessage('settings.memory_suggestion_rejected'):!forget?deskMessage('settings.memory_suggestion_accepted'):
        p.target===0?deskMessage('settings.index_cleared'):deskMessage('settings.topic_forgotten'))
      if(accept&&forget){
        const prompt=p.target===0?deskMessage('settings.clear_the_contents_of_memory_md_and'):
          deskMessage('settings.forget_named',{name:note.name})
        ask([prompt,deskMessage('settings.this_cannot_be_undone_project_decisions_and'),impact].filter(Boolean).join(' '),label,send,{destructive:true})
      }else if(accept&&impact)ask(impact,deskMessage('settings.confirm_correction'),send)
      else send()
    }
    const accept=btn(forget?'primary danger':'primary',()=>decide(true),forget?label:deskMessage('settings.accept_suggestion'))
    accept.disabled=stale
    actions.append(btn('action',()=>decide(false),deskMessage('settings.reject_suggestion')),accept)
  }
  function memory(){
    if(settings.canEdit&&globalThis.window?.deskKeep)main.append(window.deskKeep.entry())
    const m=settings.memory
    const pending=memoryQueue()
    const recent=m.enabled?m.notes.filter(n=>n.active&&n.utc).map(n=>n.utc).sort().at(-1):null
    main.append(group(null,line(deskMessage('settings.memory_version_v')+m.revision,
      recent?deskMessage('prefs.last_note',{time:stamp(recent)}):deskMessage('prefs.saved_source'),
      el('small',m.enabled?'ps-on':'',deskMessage(m.enabled?'settings.active':'settings.loading_paused')))))
    if(pending.length){
      const inbox=el('details','ps-fold',el('summary','',deskMessage('settings.memory_suggestions')+pending.length+deskMessage('settings.pending_2')))
      inbox.open=true
      for(const p of pending)inbox.append(btn('ps-entry ps-proposal',()=>leave(()=>reviewMemory(p)),icon('file'),
        el('span','ps-label',el('b','',memoryAction(p)+' · '+p.name),
          el('small','',['#'+p.id,proposalAuthor(p),stamp(p.utc)].filter(Boolean).join(' · '))),
        p.stale?el('small','waiting',deskMessage('settings.out_of_date')):null,icon('next')))
      main.append(inbox,el('h3','ps-section-heading',deskMessage('prefs.saved_memory')))
    }
    const goal=field(deskMessage('settings.initial_goal'),normalized(m.goal),8000,deskMessage('settings.describe_what_this_project_set_out_to'),4)
    const auto=toggle(deskMessage('settings.auto_memory'),deskMessage('settings.new_decisions_become_inactive_memory_topics_turning'),m.enabled)
    main.append(group(deskMessage('settings.initial_goal'),hint(deskMessage('settings.edit_working_rules_in_general')),goal,count(goal)),group(null,auto.row))
    if(editable()&&m.enabled){
      const log=el('details','ps-fold',el('summary','',deskMessage('prefs.memory_deliveries')))
      log.append(hint(deskMessage('settings.shows_the_last_synced_version_and_legacy')))
      const deliveries=(settings.deliveries||[]).filter(d=>Number.isInteger(d.memoryRevision))
      for(const d of deliveries){
        const version=d.memoryEnabled===false||d.memoryRevision===0?deskMessage('settings.off_at_send_time'):
          'v'+d.memoryRevision+(d.memoryEnabled===true?'':deskMessage('settings.loading_status_unknown'))
        log.append(line(d.label,stamp(d.utc),el('small','',
          (d.queued?deskMessage('settings.legacy_queue'):deskMessage('settings.sent'))+' · '+version)))
      }
      if(!deliveries.length)log.append(hint(deskMessage('settings.no_deliveries_yet')))
      main.append(log)
    }
    const notes=m.notes.filter(n=>n.id!==0)
    const add=action(deskMessage('settings.new_topic'),()=>leave(()=>editNote()),'link')
    if(notes.length>=64)add.disabled=true
    function entry(n){
      const source=[m.enabled&&n.active&&n.source?deskMessage('settings.source_note')+n.source:'',stamp(n.utc)].filter(Boolean).join(' · ')
      const state=!n.active?deskMessage('settings.inactive'):m.enabled?deskMessage('settings.active'):deskMessage('settings.loading_paused')
      return btn('ps-entry',()=>leave(()=>editNote(n)),icon('file'),
        el('span','ps-label',el('b','',n.name),el('small','',source||deskMessage('settings.no_content'))),
        el('small',n.active&&m.enabled?'ps-on':'',state),icon('next'))
    }
    const index=m.notes.find(n=>n.id===0)
    if(index)main.append(group(deskMessage('settings.memory_index'),hint(deskMessage('settings.when_auto_memory_is_on_the_index')),entry(index)))
    const topics=group(null,el('div','line',title(deskMessage('settings.memory_topics')+notes.length),grow(),add),
      notes.length?hint(deskMessage('settings.threads_can_read_active_topics_as_needed')):null,...notes.map(entry))
    main.append(topics,group(null,shortcut(deskMessage('settings.project_decisions')+' · '+data.decisions.length,()=>exit(deskLibrary.decisions))))
    editing(()=>goal.value!==normalized(m.goal)||auto.x.checked!==m.enabled,()=>write('settings-memory',{
      revision:m.revision,action:'configure',goal:goal.value,enabled:auto.x.checked
    },deskMessage('settings.memory_preferences_saved')))
  }
  function syncMemory(){
    usageView?.syncAccess?.()
    if(memoryTrace&&!memoryTrace.valid())memoryTrace.stale()
  }
  function historyPanel(note){
    const m=settings.memory,revision=m.revision,owner=data.coordinator,id=note.id
    if(id===null||!settings.canEdit)return null
    if(!m.enabled||!note.active)return hint(deskMessage('settings.source_history_is_hidden_while_memory_is'))
    if(!note.text.trim())return null
    const list=el('div','ps-provenance')
    list.setAttribute('role','status')
    const button=btn('link',()=>load(),deskMessage('settings.view_source_and_corrections'))
    const board=data.away?.scope
    let members=[],roster='[]',entries=[]
    const signature=()=>JSON.stringify(members.map(id=>{
      const w=data.workers?.find(row=>row.id===id)
      return w&&[w.id,w.revision,w.label,!!w.unavailable,!!w.archived]
    }))
    const valid=()=>memoryTrace===state&&box.open&&data?.coordinator===owner&&data.settings?.canEdit===true&&
      settings?.canEdit&&settings.memory===m&&m.enabled&&note.active&&data.settings.memoryRevision===revision&&
      board===data.away?.scope&&signature()===roster
    const stale=()=>{
      button.disabled=true
      list.replaceChildren(hint(deskMessage('settings.memory_or_its_source_changed_reload_settings')))
    }
    const state=memoryTrace={valid,stale}
    const labels={remember:deskMessage('settings.suggestion_accepted'),correct:deskMessage('settings.correction_accepted'),
      decision:deskMessage('settings.captured_from_a_project_decision'),manual:deskMessage('settings.recorded_manually'),
      edit:deskMessage('settings.edited_manually')}
    const changed={text:deskMessage('settings.content'),name:deskMessage('settings.name'),source:deskMessage('settings.source_note_2'),active:deskMessage('settings.active_status')}
    const missing=deskMessage('settings.no_verified_source_record_is_available_the')
    function render(row){
      const from=()=>row.thread&&data.workers?.find(w=>w.id===row.thread&&!w.archived&&!w.unavailable)
      const w=from()
      const block=el('div','ps-history-step',
        el('b','',labels[row.action]+(row.proposal?' #'+row.proposal:'')),
        hint('v'+row.revision+' · '+stamp(row.utc)))
      if(row.proposal)block.append(hint(deskMessage('settings.suggested')+stamp(row.suggested)+
        deskMessage('settings.based_on_v')+row.base))
      if(row.role==='lead')block.append(hint(deskMessage('settings.coordinator_at_the_time')))
      else if(w)block.append(btn('link',()=>{if(!valid())return stale();exit(()=>{
        const target=from()
        if(data?.coordinator===owner&&data.settings?.canEdit===true&&data.settings.memoryRevision===revision&&
            target&&target.revision===w.revision){
          switchTo('threads',true);visit({thread:target.id})
        }
      })},icon('chat'),w.label+' · '+w.id.slice(-6),icon('next')))
      else block.append(hint(deskMessage('settings.the_original_worker_cannot_be_verified')))
      if(row.changed.length)block.append(hint(deskMessage('settings.changed')+row.changed.map(k=>changed[k]).join(', ')))
      return block
    }
    async function load(before){
      if(button.disabled)return
      if(!valid())return stale()
      button.disabled=true
      list.replaceChildren(hint(deskMessage('settings.checking_source')))
      try{
        const result=await api('memory-history',{id,revision,...(before?{before}:{})})
        if(!valid()||result.id!==id||result.revision!==revision)return stale()
        if(before&&(before!==entries.at(-1)?.revision||result.items.some(r=>r.revision>=before)))return stale()
        entries=before?entries.concat(result.items):result.items
        members=[...new Set(entries.map(r=>r.thread).filter(Boolean))]
        roster=signature()
        list.replaceChildren(...entries.map(render))
        if(!entries.length)list.append(hint(missing))
        else if(result.earlier)list.append(btn('link',()=>load(result.earlier),deskMessage('settings.show_earlier_changes')))
        else if(!result.complete)list.append(hint(deskMessage('settings.earlier_history_is_incomplete_only_verified_records')))
      }catch{
        if(!valid())return stale()
        list.replaceChildren(hint(deskMessage('settings.could_not_verify_the_source_reload_settings')))
      }finally{if(valid())button.disabled=false}
    }
    return el('div','ps-history',hint(deskMessage('settings.the_source_note_is_editable_history_covers')),button,list)
  }
  function editNote(note={id:null,name:'',text:'',active:false,source:''}){
    const {id}=note,index=id===0,revision=settings.memory.revision,impact=memoryImpact(id)
    reset(index?'MEMORY.md':id===null?deskMessage('settings.new_topic'):deskMessage('settings.memory_topic'),()=>draw('memory'))
    const name=field(deskMessage('settings.topic_name'),note.name,120,deskMessage('settings.topic_name'))
    const source=field(deskMessage('settings.source_note_3'),note.source,200,deskMessage('settings.manual_entry'))
    const text=field(deskMessage('settings.memory_content'),normalized(note.text),index?8000:16000,deskMessage('settings.what_should_this_project_remember'),9)
    const active=toggle(deskMessage('settings.enable_this_memory'),index?deskMessage('settings.syncs_as_needed_when_auto_memory_is'):deskMessage('settings.available_on_demand_when_auto_memory_is'),note.active)
    main.append(hint(deskMessage('settings.memory_version_v')+revision))
    if(!index)main.append(group(deskMessage('settings.topic_name'),name))
    main.append(group(deskMessage('settings.content_2'),note.utc?hint(deskMessage('settings.last_updated')+stamp(note.utc)):null,text,count(text)),
      group(deskMessage('settings.source_and_corrections'),source,historyPanel(note)),group(null,active.row))
    if(impact)main.append(hint(impact))
    if(id!==null&&(!index||note.utc)){
      const label=index?deskMessage('settings.clear_index'):deskMessage('settings.forget_topic')
      main.append(group(null,action(label,()=>ask(
        deskMessage('lifecycle.confirm')+label+' “'+note.name+deskMessage('settings.this_permanently_removes_the_content_and_current')+' '+impact,label,
        ()=>write('settings-memory',{revision,action:'forget',id},index?deskMessage('settings.index_cleared'):deskMessage('settings.topic_forgotten')),
        {destructive:true}),'action danger-text')))
    }
    const draft=()=>({id,name:name.value,source:source.value,text:text.value,active:active.x.checked})
    const original=draft()
    editing(()=>Object.entries(draft()).some(([key,value])=>value!==original[key]),()=>{
      if(!index&&!name.value.trim()){name.focus();return message(deskMessage('settings.enter_a_topic_name'),true)}
      if(!index&&!text.value.trim()){text.focus();return message(deskMessage('settings.enter_memory_content'),true)}
      const send=()=>write('settings-memory',{revision,action:'save',...draft()},deskMessage('settings.memory_saved'))
      if(impact)ask(impact,deskMessage('settings.save_changes_2'),send)
      else send()
    })
  }
  function environment(){
    main.append(deskEnvironment.section(),deskPulls.environment())
    const roots=el('div','ps-roots',hint(deskMessage('settings.checking_folders')))
    const context=btn('action',()=>exit(()=>switchTo('context',true)),deskMessage('settings.open_context'),icon('next'))
    const folders=el('details','ps-fold',el('summary','',deskMessage('library.local_folders')),
      hint(deskMessage('settings.context_opens_linked_originals_read_only_linking')),roots)
    context.title=deskMessage('settings.link_or_unlink_folders_in_context')
    context.setAttribute('aria-description',context.title)
    main.append(folders,group(null,el('div','ps-row',context)))
    const scope=()=>JSON.stringify([session,data?.root,data?.coordinator,data?.away?.scope,data?.settings?.canEdit])
    const owner=scope(),valid=()=>roots.isConnected&&folders.open&&owner===scope()
    let attempt=0
    folders.ontoggle=loadFolders
    async function loadFolders(){
      const id=++attempt
      roots.replaceChildren(hint(deskMessage('settings.checking_folders')))
      if(!valid())return
      try{
        const result=await api('library-list')
        if(!valid()||id!==attempt)return
        roots.replaceChildren(...result.roots.map(r=>el('div','ps-row',icon('folder'),
          el('div','ps-label',title(r.name),hint(r.path)),
          el('small',r.online?'ps-on':'waiting',!r.online?deskMessage('library.offline'):r.id===0?deskMessage('settings.default'):r.external?deskMessage('settings.external_read_only'):deskMessage('settings.linked')))))
      }catch(e){
        if(valid()&&id===attempt)roots.replaceChildren(hint(e.message),btn('action',loadFolders,deskMessage('environment.retry')))
      }
    }
  }
  function usage(){
    const lib=data.library,files=lib.items.filter(f=>!f.trashed&&!f.folder)
    const intake=data.intake?.files||[],attachments=data.files
    const resolved=data.workers.filter(w=>w.resolved).length
    const completed=data.tasks.filter(t=>t.state==='done').length
    const bytes=n=>deskLibrary.bytes(n)
    const metric=(value,text)=>el('div','',el('b','',String(value)),el('small','',text))
    const amount=(name,n)=>line(name,'',el('span','',String(n)))
    const copies=intake.filter(f=>f.mode==='copy').reduce((sum,f)=>sum+f.size,0)
    main.append(usageView=deskUsage(),group(deskMessage('settings.project_activity_2'),el('div','ps-metrics',
      metric(data.workers.length,deskMessage('settings.project_threads')),metric(completed,deskMessage('results.completed_tasks')),metric(files.length+intake.length+attachments.length,deskMessage('settings.context_files'))),
      hint(deskMessage('settings.threads_include_resolved_chats_and_chats_without'))),
      group(deskMessage('settings.threads_and_tasks'),amount(deskMessage('settings.resolved_threads'),resolved),amount(deskMessage('settings.archived_threads'),data.archivedWorkers.length),
        amount(deskMessage('settings.open_tasks'),data.counts.pending),amount(deskMessage('settings.task_batches'),data.batches.length)),
      group(deskMessage('settings.library_storage'),el('div','ps-storage',bytes(lib.bytes)),
        hint(deskMessage('settings.library_files_and_snapshots_share_storage_including')+bytes(copies)+'.'),
        amount(deskMessage('library.project_library'),files.length),amount(deskMessage('settings.task_attachments'),attachments.length),amount(deskMessage('settings.imported_context'),intake.length)))
  }
  function context(){
    const form=deskContext.preferences(update)
    main.append(group(null,form.node),deskContext.section())
    if(editable())form.checkNative()
    if(settings.canEdit){
      const pass=deskContext.leadButton()
      const open=pass.onclick
      pass.onclick=()=>exit(open)
      main.append(group(null,el('div','ps-row',el('div','ps-label',
        deskMessage('settings.review_the_successor_before_confirming_the_transfer')),pass)))
    }
    editing(form.dirty,()=>{
      if(!form.validate()){
        if(form.sync())message(deskMessage('settings.check_the_values_and_native_project_configuration'),true)
        return
      }
      const draft=form.draft()
      const submit=()=>request('context-save',draft,async (result,id)=>{
        await refresh(false,true)
        if(session!==id||!box.open)return
        if(data?.contextInfo?.revision!==result.revision||draft.nativeRevision&&!result.native?.effective){
          message(deskMessage('settings.submitted_reload_to_check_the_current_settings'),true)
          return
        }
        draw(current)
        message(draft.nativeRevision?deskMessage('settings.saved_and_read_back_from_codex_reload'):
          deskMessage('settings.project_context_settings_saved'))
      })
      if(form.sync())ask(form.confirmation(),deskMessage('settings.save_and_sync'),submit)
      else submit()
    })
  }
  function advanced(){
    main.append(el('h3','ps-section-heading',deskMessage('prefs.operations')),deskLifecycle.work())
    const w=data.wake
    if(globalThis.deskServiceHealth)main.append(globalThis.deskServiceHealth.section())
    const schedules=btn('action',()=>exit(()=>deskCalendar.open()),editable()?deskMessage('settings.manage_schedules'):deskMessage('settings.view_schedules'))
    schedules.title=deskMessage('settings.review_one_time_and_recurring_schedules_and')
    schedules.setAttribute('aria-description',schedules.title)
    main.append(group(null,el('div','ps-row',schedules)))
    if(globalThis.deskFailure?.help)main.append(globalThis.deskFailure.help())
    if(!settings.canEdit){
      main.append(record(deskMessage('settings.coordinator_tools'),'',hint(deskMessage('settings.coordinator_tools_help')),
        data.coordinator?link(data.coordinator,deskMessage('settings.open_coordinator')):null))
      return
    }
    if(data.leadWake)main.append(runControls.leadSection())
    if(data.reportWake)main.append(runControls.leadSection(true))
    if(data.pairWake&&(data.pairWake.enabled||editable()&&!dispatchOff()))main.append(group(null,
      line(deskMessage('pair.heading'),deskMessage(data.pairWake.active?'pair.on':data.pairWake.reconfirm?'pair.reconfirm':data.pairWake.enabled?'pair.suspended':'pair.intro'),
        btn('action',()=>exit(()=>runControls.settings('pairWake')),deskMessage('pair.manage')))))
    if(editable()&&w&&(w.active||data.environment?.enabled!==false))main.append(group(null,line(deskMessage('settings.worker_background_wake'),
      w.active?deskMessage('context-window.used')+w.used+'/'+w.budget:deskMessage('runs.off'),
      action(deskMessage('settings.manage_wake_ups'),()=>exit(()=>runControls.settings('wake'))))))
    if(editable())main.append(group(null,
      shortcut(deskMessage('shell.get_started'),()=>exit(()=>startProject()),deskMessage('settings.add_handoff_details_or_link_a_chat')),
      shortcut(deskMessage('settings.plan_tasks'),()=>exit(()=>startProject('batch')),deskMessage('settings.preview_the_full_instructions_before_saving_or'))))
    main.append(deskLifecycle.advanced())
  }
  return {open,close,syncMemory,syncNotifications,leaveLifecycle:leave,isOpen:()=>box.open,openSchedule:id=>exit(()=>deskCalendar.open(id))}
})()

function openScheduleFromSettings(id){deskSettings.openSchedule(id)}
