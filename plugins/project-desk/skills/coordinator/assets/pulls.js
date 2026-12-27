'use strict'

const deskPulls=(()=>{
  Object.assign(glyphs,{
    prRepo:'M6 3h13v18H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3ZM3 18a3 3 0 0 1 3-3h13M8 7h6M8 10h3',
    prBranch:'M6 3v12m3 3a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM21 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM18 9q0 6-9 8',
    prPull:'M5 9v6m3-9a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm0 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm14 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM19 15v-5q0-4-4-4h-3m3-3-3 3 3 3',
    prMerge:'M6 9v6m3-9a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm0 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm12 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM15 18Q6 17 6 9',
    prDiff:'M3 4h18v16H3zM6 9h5m-2.5-2.5v5M13 15h5'
  })
  let stateText,verbs,methods
  deskOnLanguage(()=>{
    stateText={branch:deskMessage('panel.isolated_branch'),draft:deskMessage('pulls.draft'),review:deskMessage('pulls.ready_for_review'),waiting:deskMessage('pulls.needs_attention'),landing:deskMessage('pulls.landing'),merged:deskMessage('pulls.merged'),closed:deskMessage('pulls.closed')}
    verbs={connect:deskMessage('pulls.add_repository'),disconnect:deskMessage('pulls.unlink'),branch:deskMessage('pulls.create_branch'),push:deskMessage('pulls.push_commits'),create:deskMessage('pulls.push_and_create_pr'),
      link:deskMessage('pulls.link_pr'),review:deskMessage('pulls.submit_review'),watch:deskMessage('pulls.update_watch_settings'),merge:deskMessage('pulls.merge_pr'),fix:deskMessage('pulls.fix_and_push')}
    methods={squash:deskMessage('pulls.squash_and_merge'),merge:deskMessage('pulls.create_a_merge_commit'),rebase:deskMessage('pulls.rebase_and_merge')}
  })
  const service=()=>data?.github
  const edit=()=>!!service()&&data.settings.canEdit===true&&!projectLocked()
  const task=id=>data.tasks.find(t=>t.id===id)
  const item=id=>service().items.find(it=>it.task===id)
  const titleOf=t=>'#'+t.id+' · '+t.title
  const taskName=id=>task(id)?titleOf(task(id)):deskMessage('collab.task')+id
  const available=t=>t?.thread&&!t.archived&&!t.unavailable&&t.state!=='done'&&data.workers.some(w=>w.id===t.thread&&!w.resolved&&!w.archived)
  const reposFor=id=>service().repos.filter(r=>r.task===id||
    (!r.task&&!service().repos.some(s=>s.task===id&&s.slug===r.slug)))
  const scope=r=>r.task?deskMessage('pulls.only_task')+r.task:deskMessage('pulls.project_default')
  const short=sha=>sha?sha.slice(0,9):deskMessage('pulls.not_pushed')
  const limited=()=>projectLocked()?deskMessage('pulls.this_project_is_paused_or_archived_you'):deskMessage('pulls.read_only_the_project_coordinator_manages_github')
  const hint=(...children)=>el('div','pr-hint',...children)
  let fixNotices
  deskOnLanguage(()=>{
    fixNotices=new Map([
      [sourceText('pulls.auto_fix_was_interrupted_watching_stopped_check'),deskMessage('pulls.auto_fix_was_interrupted_watching_stopped_check')],
      [sourceText('pulls.the_auto_fix_push_is_unconfirmed_check'),deskMessage('pulls.the_auto_fix_push_is_unconfirmed_check')],
      [sourceText('pulls.the_auto_fix_commit_was_verified_watching'),deskMessage('pulls.the_auto_fix_commit_was_verified_watching')],
      [sourceText('pulls.the_remote_branch_differs_from_the_auto'),deskMessage('pulls.the_remote_branch_differs_from_the_auto')]
    ])
  })
  const fixText=text=>fixNotices.has(text)?fixNotices.get(text):text
  function alertText(text){
    // Only localize the exact envelope and fixed text emitted by gitdesk.alerts.
    const match=new RegExp("^"+escapeWords(sourceText('shell.tasks'))+" #(\\d+) · ([\\w-]+\\/[\\w.-]+) · (.+)$").exec(text)
    if(!match||!fixNotices.has(match[3]))return text
    return deskMessage('collab.task')+match[1]+' · '+match[2]+' · '+fixText(match[3])
  }
  const heading=(name,...tools)=>el('div','line pr-title',el('b','',name),grow(),...tools)
  const block=(...children)=>el('section','pr-block',...children)
  const fact=(name,value)=>el('div','pr-fact',el('span','',name),el('div','',value))
  const pill=(text,kind='')=>el('span','pr-tag '+kind,text)
  const warning=(...children)=>el('div','pr-warning',...children)
  const txt=text=>el('div','pr-text',text)
  const label=(name,control)=>el('label','pr-label',name,control)
  const command=(text,fn,shape,style='action')=>btn(style,fn,shape?icon(shape):null,text)
  const secondary=(text,fn,shape)=>command(text,fn,shape,'link')
  const primary=(text,fn,shape)=>command(text,fn,shape,'primary')
  function sourceLink(slug,number){
    if(!/^[\w.-]+\/[\w.-]+$/.test(slug)||slug.split('/').some(s=>s==='.'||s==='..'))return el('span','',slug)
    const pr=Number.isSafeInteger(number)&&number>0
    const a=el('a','pr-link',pr?'#'+number:slug,icon('out'))
    a.href='https://github.com/'+slug+(pr?'/pull/'+number:'')
    a.rel='noopener noreferrer';a.target='_blank'
    return a
  }
  function select(options,value){
    const x=el('select','')
    for(const [key,name] of options){
      const o=el('option','',name)
      o.value=String(key);x.append(o)
    }
    if(value!=null)x.value=String(value)
    return x
  }
  function field(value,max,placeholder,lines=0){
    const x=el(lines?'textarea':'input','')
    x.autocomplete='off';x.maxLength=max;x.value=value||'';x.placeholder=placeholder
    if(lines)x.rows=lines
    return x
  }
  function check(name,note,checked=false){
    const x=el('input','');x.type='checkbox';x.checked=checked
    x.setAttribute('aria-label',name)
    return {x,row:el('label','pr-check',x,el('span','',el('b','',name),note?hint(note):null))}
  }
  function state(it){
    const kind=it.state==='merged'?'pr-purple':it.state==='waiting'?'pr-warn':it.state==='review'?'pr-green':''
    if(it.pushPending)return pill(deskMessage('pulls.push_unconfirmed'))
    return it.busy?pill(deskMessage('pulls.in_progress'),'pr-blue'):pill(stateText[it.state]||deskMessage('attention.unverified'),kind)
  }

  const main=el('div','pr-panel'),overlay=el('div','pr-panel')
  const box=el('dialog','',main,overlay)
  box.id='desk-pulls';overlay.hidden=true
  document.body.append(box)
  let view,preview,busy=false,epoch=0
  const backButton=fn=>compactIcon('back',deskMessage('activity.back'),()=>leave(fn))
  function close(force=false){
    function finish(){
      view?.stopRead?.()
      epoch++;busy=false;preview=view=null
      box.close();main.replaceChildren();overlay.replaceChildren()
      overlay.hidden=true;main.hidden=false;main.inert=overlay.inert=false
    }
    if(force===true)finish()
    else leave(finish)
  }
  function back(){
    if(busy)return
    if(preview)cancel()
    else if(view?.back)leave(view.back)
    else close()
  }
  box.oncancel=e=>{e.preventDefault();back()}
  function leave(fn){
    if(busy||preview)return
    if(!view?.dirty)return fn()
    confirm(deskMessage('pulls.discard_changes'),txt(deskMessage('pulls.your_changes_haven_t_been_submitted')), deskMessage('pulls.discard_changes_2'),()=>{cancel();fn()},deskMessage('context-window.keep_editing'))
  }
  function page(title,body,{back,tools=[],buttons=[],form=false,update,key}={}){
    view?.stopRead?.()
    const head=el('div','line pr-header',back?backButton(back):icon('prPull'),el('strong','',title),
      grow(),...tools,compactIcon('close',deskMessage('pulls.close_github'),()=>close()))
    const content=el('div','pr-body',body)
    const status=el('div','pr-status')
    status.setAttribute('role','status')
    const bar=el('div','pr-buttons',...buttons)
    view={title,content,status,back,update,key,stamp:key?.(),dirty:false}
    if(form)body.oninput=()=>{view.dirty=true}
    main.replaceChildren(head,content,status,bar)
    box.setAttribute('aria-label',title)
    if(!box.open)box.showModal()
    else head.querySelector('button')?.focus({preventScroll:true})
  }
  function confirm(title,content,verb,submit,no=deskMessage('shell.cancel')){
    view?.stopRead?.()
    const undo=command(no,cancel)
    const apply=primary(verb,submit)
    const status=el('div','pr-status')
    status.setAttribute('role','status')
    preview={focus:document.activeElement,status,apply}
    overlay.replaceChildren(el('div','line pr-header',icon('shield'),el('strong','',title)),
      el('div','pr-body',content),status,el('div','pr-buttons',undo,apply))
    main.hidden=true;overlay.hidden=false;box.setAttribute('aria-label',title);undo.focus()
  }
  function cancel(){
    if(!preview||busy)return
    const {focus}=preview;preview=null
    overlay.hidden=true;overlay.replaceChildren();main.hidden=false
    box.setAttribute('aria-label',view.title)
    if(focus?.isConnected)focus.focus({preventScroll:true})
  }
  function tell(message,error=false){
    const target=(preview||view)?.status
    if(!target)return
    target.classList.toggle('pr-error',error);target.textContent=message
  }
  function loading(flag){
    busy=flag
    const pane=preview?overlay:main
    pane.setAttribute('aria-busy',String(flag))
    for(const n of pane.querySelectorAll('.pr-header,.pr-body,.pr-buttons'))n.inert=flag
  }
  async function request(message,op,fields,done,writing=false){
    if(busy)return
    const id=++epoch
    loading(true);tell(message)
    try{
      const result=await api(op,fields)
      if(writing||(op==='git-detail'&&result.revision!==service()?.revision))await refresh(false,true)
      if(id!==epoch||!box.open)return
      loading(false);tell('')
      done(result)
    }catch(e){
      if(id!==epoch||!box.open)return
      loading(false)
      if(writing&&preview)preview.apply.disabled=true
      const info=writing&&!e.httpStatus?deskMessage('pulls.no_confirmation_received_check_github_before_trying'):e.message
      tell(info,true)
      if(op==='git-detail'&&linkedRepository(fields.task)){
        view.status.append(command(deskMessage('pulls.view_repository'),()=>{
          const repo=linkedRepository(fields.task)
          if(repo)openRepository(repo.slug,repo.task)
          else tell(deskMessage('pulls.the_link_changed_check_the_repository_list'),true)
        },'prRepo'))
      }
      if(writing)refresh(false,true)
    }
  }
  function saved(result,target){
    cancel()
    const n=result.task||target
    if(n&&item(n))return overview(n,deskDisplay(result,'notice')||deskMessage('pulls.updated'))
    else if(n&&available(task(n))&&reposFor(n).length)branch(n)
    else home()
    if(!busy)tell(deskDisplay(result,'notice')||deskMessage('pulls.updated'))
  }
  // Translate the server's fixed link prompts only. Keep identifiers and
  // unfamiliar confirmation details exactly as the server returned them.
  let linkLabels
  deskOnLanguage(()=>{
    linkLabels=new Map([
      [sourceText('pulls.link_github_repository'),deskMessage('pulls.link_github_repository')],
      [sourceText('pulls.new_threads_will_receive_the_default_repository'),deskMessage('pulls.new_threads_will_receive_the_default_repository')],
      [sourceText('pulls.no_commits_yet_linking_won_t_initialize'),deskMessage('pulls.no_commits_yet_linking_won_t_initialize')],
      [sourceText('pulls.push_access_allowed'),deskMessage('pulls.push_access_allowed')],
      [sourceText('pulls.read_only_access_branch_creation_and_pushes'),deskMessage('pulls.read_only_access_branch_creation_and_pushes')],
      [sourceText('pulls.checked_via_the_codex_github_plugin_local'),deskMessage('pulls.checked_via_the_codex_github_plugin_local')]
    ])
  })
  function linkPrompt(text){
    if(linkLabels.has(text))return linkLabels.get(text)
    const scope=new RegExp("^"+escapeWords(sourceText('native.pulls.linkPrompt'))+" #(\\d+)$").exec(text)
    if(scope)return deskMessage('pulls.task_only',{id:scope[1]})
    const account=new RegExp("^"+escapeWords(sourceText('native.pulls.linkPrompt_2'))+" ([\\w-]+) · (?:"+escapeWords(sourceText('pulls.empty_repository'))+"|"+escapeWords(sourceText('pulls.default_branch'))+" (.+))$").exec(text)
    return account?deskMessage(account[2]?'pulls.account_branch':'pulls.account_empty',{account:account[1],branch:account[2]}):text
  }
  function plan(action,id,fields={},extra=null){
    if(!edit())return tell(limited(),true)
    const revision=service().revision
    request(deskMessage('pulls.checking_what_will_change'),'git-plan',{action,task:id,revision,...fields},p=>{
      const display=action==='connect'?linkPrompt:s=>s
      const facts=el('div','',el('ul','pr-details',...p.details.map(s=>el('li','',display(s)))),extra,
        p.blockers.length?warning(...p.blockers.map(txt)):null)
      confirm(display(p.title),facts,deskMessage('lifecycle.confirm')+verbs[action],()=>{
        if(!edit()||revision!==service().revision)return tell(deskMessage('pulls.the_project_or_pr_changed_cancel_and'),true)
        request(deskMessage('lifecycle.in_progress')+verbs[action]+'…','git-apply',{ticket:p.ticket},result=>saved(result,id),true)
      })
      if(p.blockers.length||!p.ticket)preview.apply.disabled=true
    })
  }
  async function copyText(value){
    const target=view.status
    try{await navigator.clipboard.writeText(value);if(target===view?.status)tell(deskMessage('environment.copied'))}
    catch{
      if(target!==view?.status)return
      const x=field(value,value.length,'',3)
      x.readOnly=true;target.replaceChildren(deskMessage('pulls.copy_manually'),x);x.select()
    }
  }
  const copy=(name,value)=>compactIcon('copy',name,()=>copyText(value))

  const viaPlugin=r=>r.source==='codex-github'
  let emptyRepo,localLogin,pluginHelp
  deskOnLanguage(()=>{
    emptyRepo=deskMessage('pulls.empty_repository_no_commits')
    localLogin=deskMessage('pulls.local_git_pushes_require_a_separate_github')
    pluginHelp=deskMessage('pulls.a_connected_codex_github_plugin_can_look')+localLogin
  })
  const role=r=>r.roleWrite===true?deskMessage('pulls.read_and_write'):r.roleWrite===false?deskMessage('pulls.read_only'):deskMessage('pulls.not_reported')
  const branchReady=r=>!!(r&&r.defaultBranch&&!r.empty&&!r.archived&&!viaPlugin(r)&&r.push&&(r.localVerified||service().auth.available))
  function auth(){
    const a=service().auth
    if(!a.available)return el('div','pr-inline-status',icon('shield'),edit()?pluginHelp:limited())
    const name=a.source==='gh'?deskMessage('pulls.github_cli_verify_sign_in'):deskMessage('pulls.local_credentials_detected')
    return el('div','pr-auth',el('div','line',icon('shield'),el('b','',name),
      a.source?pill(a.source):null),
      hint(deskMessage('pulls.adding_a_repository_checks_access_and_push')))
  }
  function permission(r){
    if(r.archived)return pill(deskMessage('shell.archived'))
    if(viaPlugin(r))return pill('Codex GitHub','pr-blue')
    if(r.empty)return pill(deskMessage('pulls.link_only'))
    if(!service().auth.available)return pill(deskMessage('pulls.unverified'))
    return r.push?pill(deskMessage('pulls.can_push'),'pr-green'):pill(deskMessage('pulls.read_only'),'pr-warn')
  }
  function repoRow(r,settings=false){
    const lock=[scope(r),r.private?deskMessage('pulls.private'):deskMessage('pulls.public'),r.empty?emptyRepo:r.defaultBranch].filter(Boolean).join(' · ')
    const title=el('div','pr-grow',el('b','',r.slug),hint(lock))
    const row=btn(settings?'pr-repo line':'pr-row',()=>openRepository(r.slug,r.task),icon('prRepo'),title,permission(r),icon('next'))
    row.title=deskMessage('pulls.view_saved_permissions_and_check_current_access')
    return row
  }
  function environment(){
    const area=el('section','ps-group pr-environment')
    renderEnvironment(area)
    return area
  }
  function renderEnvironment(area){
    const g=service()
    if(!g){area.hidden=true;return}
    const empty=!g.repos.length
    const stamp=JSON.stringify([edit(),g.auth,g.repos])
    if(area.dataset.stamp===stamp)return
    area.dataset.stamp=stamp
    area.replaceChildren(el('div','ps-row',el('div','ps-label',el('div','ps-title',deskMessage('pulls.github_repositories')),
      el('span','ps-hint',empty?deskMessage('pulls.add_a_repository_for_the_project_or'):deskMessage('pulls.work_in_isolated_directories_and_review_and'))),
      command(empty&&edit()?deskMessage('pulls.add'):deskMessage('pulls.manage_repositories'),()=>open(),empty&&edit()?'plus':'prPull')),
      ...g.repos.map(r=>repoRow(r,true)))
    if(!g.auth.available)area.append(auth())
  }
  function sync(){
    if(!service()||data.setup){if(box.open)close(true);return}
    for(const area of document.querySelectorAll('#desk-settings .pr-environment'))renderEnvironment(area)
    if(!box.open||busy||preview)return
    if(view.update&&view.stamp!==view.key()){
      const top=view.content.scrollTop
      view.update();view.content.scrollTop=top
    }
  }
  function open(id=0){
    if(!service()||data.setup)return
    leave(()=>{
      if(id&&item(id))overview(id)
      else if(id&&edit()&&available(task(id)))branch(id)
      else home()
    })
  }
  const signature=()=>JSON.stringify([data.coordinator,service(),edit(),data.tasks.map(t=>[t.id,t.title,!!available(t)])])
  function home(){
    const g=service()
    if(!g.repos.length&&!g.items.length&&edit())return add(0,null)
    const body=el('div','')
    if(!edit()&&g.auth.available)body.append(hint(limited()))
    const tasks=g.items.slice().sort((a,b)=>Number(['merged','closed'].includes(a.state))-Number(['merged','closed'].includes(b.state)))
    const targets=data.tasks.filter(t=>available(t)&&!item(t.id))
    body.append(block(heading(deskMessage('pulls.repositories')+g.repos.length,edit()?secondary(deskMessage('pulls.add'),()=>add(0,home),'plus'):null),
      ...g.repos.map(r=>repoRow(r)),g.repos.length?null:hint(deskMessage('pulls.no_repositories_yet')),auth()))
    const start=edit()&&targets.length&&g.repos.some(r=>!r.empty)?secondary(deskMessage('pulls.new_branch'),()=>branch(targets[0].id),'prBranch'):null
    const group=block(heading(deskMessage('pulls.branches_and_prs')+tasks.length,start))
    for(const it of tasks){
      const code=it.number?'#'+it.number+' · ':''
      const note=(it.watch?deskMessage('pulls.watching'):'')+(it.ci&&!['merged','closed'].includes(it.state)?it.ci+' · ':'')+it.slug+' · '+it.head
      group.append(btn('pr-row',()=>overview(it.task),icon(it.number?'prPull':'prBranch'),
        el('div','pr-grow',el('b','',it.title?code+it.title:taskName(it.task)),hint(note)),state(it),icon('next')))
    }
    if(!tasks.length)group.append(hint(g.repos.length&&g.repos.every(r=>r.empty)?firstCommit:targets.length?deskMessage('pulls.start_with_a_task_linked_to_a'):deskMessage('pulls.first_link_an_unfinished_task_to_an')))
    body.append(group)
    page('GitHub',body,{update:home,key:signature})
  }
  function add(id,back){
    const slug=field('',180,'owner/repository')
    slug.autocapitalize='off';slug.spellcheck=false
    const choices=[[0,deskMessage('pulls.project_default_available_for_any_task')],...data.tasks.filter(available).map(t=>[t.id,deskMessage('pulls.only_for_task')+titleOf(t)])]
    const target=select(choices,id)
    const login=block(auth())
    const body=el('div','pr-form',block(heading('GitHub.com'),label(deskMessage('pulls.repository'),slug),label(deskMessage('pulls.scope'),target),
      hint(deskMessage('pulls.this_only_checks_access_creating_a_working'))),login)
    const check=primary(deskMessage('pulls.check_access'),()=>{
      const name=slug.value.trim()
      if(!/^[a-zA-Z\d][a-zA-Z\d-]{0,38}\/[a-zA-Z\d._-]{1,100}$/.test(name)||/(?:\/\.{1,2}|\.git)$/.test(name)){
        slug.focus();return tell(deskMessage('pulls.enter_the_repository_as_owner_repository'),true)
      }
      const taskId=Number(target.value)
      request(deskMessage('pulls.checking_repository_access'),'git-check',{slug:name},r=>{
        const info=repoDetails(r)
        info.append(fact(deskMessage('pulls.scope'),taskId?deskMessage('pulls.only')+taskName(taskId):deskMessage('pulls.project_default')))
        if(r.archived){
          info.append(warning(deskMessage('pulls.this_repository_is_archived')))
          confirm(deskMessage('pulls.check_repository_access'),info,deskMessage('lifecycle.check_again'),()=>{cancel();check.click()})
          return
        }
        plan('connect',taskId,{slug:r.slug},info)
      })
    },'shield')
    const status=compactIcon('refresh',deskMessage('pulls.check_local_credentials_again'),async()=>{
      const active=view
      await refresh(false,true)
      if(active===view&&service())login.replaceChildren(auth())
    })
    page(back?deskMessage('pulls.add_repository'):deskMessage('pulls.connect_a_github_repository'),body,{back,form:true,tools:[status],buttons:[check]})
    slug.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();check.click()}}
  }
  let firstCommit
  deskOnLanguage(()=>{
    firstCommit=deskMessage('pulls.check_access_again_after_the_first_commit')
  })
  function repoDetails(r,saved=false){
    return block(heading(saved?deskMessage('pulls.permissions_when_linked'):deskMessage('pulls.repository_permissions'),permission(r)),fact(deskMessage('pulls.repository'),sourceLink(r.slug)),
      r.viewer?fact(deskMessage('pulls.github_account'),r.viewer):null,
      viaPlugin(r)?fact(deskMessage('pulls.account_role'),role(r)):null,
      fact(deskMessage('pulls.visibility'),r.private?deskMessage('pulls.private'):deskMessage('pulls.public')),fact(deskMessage('pulls.default_branch'),r.empty?emptyRepo:r.defaultBranch),
      saved&&r.empty?hint(firstCommit):null,
      saved&&viaPlugin(r)?hint(deskMessage('pulls.read_only_link_via_the_codex_github')+localLogin):null,
      r.methods?.length?fact(deskMessage('pulls.merge_method'),r.methods.join(' · ')):null)
  }
  let accessNotes
  deskOnLanguage(()=>{
    accessNotes={
      ok:deskMessage('pulls.the_account_s_repository_role_grants_read'),
      readonly:deskMessage('pulls.read_only_check_your_repository_role_and'),
      archived:deskMessage('pulls.repository_archived_ask_the_owner_to_unarchive'),
      signin:deskMessage('pulls.sign_in_failed_check_your_local_github'),
      sso:deskMessage('pulls.the_organization_requires_sso_authorize_your_credentials'),
      forbidden:deskMessage('pulls.access_denied_check_organization_policies_and_repository'),
      'not-found':deskMessage('pulls.repository_missing_or_not_visible_check_its'),
      'rate-limit':deskMessage('pulls.github_rate_limit_reached_check_again_manually'),
      unavailable:deskMessage('pulls.github_is_unavailable_check_the_network_and'),
      renamed:deskMessage('pulls.the_repository_may_have_moved_confirm_its'),
      replaced:deskMessage('pulls.a_different_repository_now_uses_this_address'),
      account:deskMessage('pulls.the_account_differs_from_the_one_used'),
      empty:emptyRepo+deskMessage('pulls.this_read_only_check_won_t_initialize')+firstCommit,
      unknown:deskMessage('pulls.permissions_unverified_check_your_local_credentials_and')
    }
  })
  function accessResult(result){
    const code=Object.hasOwn(accessNotes,result.code)?result.code:'unknown'
    const plugin=viaPlugin(result)
    const status=(name,v)=>pill(name+' · '+(v===true?deskMessage('pulls.yes'):v===false?deskMessage('pulls.no'):deskMessage('pulls.unknown')),
      v===true?'pr-green':v===false?'pr-warn':'')
    return el('div','pr-access-result',
      el('div','line',status(deskMessage('pulls.read'),result.read),status(plugin?deskMessage('pulls.local_write'):deskMessage('pulls.write'),plugin?null:result.write),
        typeof result.utc==='string'?hint(time(result.utc).title):null),
      plugin&&result.read?txt(deskMessage('pulls.codex_github_plugin_account_role')+role(result)):null,
      plugin&&(code==='ok'||code==='readonly')?null:txt(accessNotes[code]),
      result.defaultBranch&&result.read?hint(deskMessage('pulls.default_branch_2')+result.defaultBranch):null,
      plugin&&result.read?hint(localLogin):null,
      code==='empty'?null:hint(deskMessage('pulls.once_access_is_restored_return_to_the')))
  }
  function openRepository(slug,id=0){
    if(!service()||data.setup)return
    leave(()=>{
      const r=service().repos.find(row=>row.slug===slug&&row.task===id)
      if(r)return repository(r)
      page('GitHub',block(hint(deskMessage('pulls.this_link_is_no_longer_available_check'))),{back:home})
    })
  }
  function linkedRepository(id){
    const it=service()&&item(id)
    return Number.isSafeInteger(it?.repoId)&&it.repoId>0&&service().repos.find(r=>r.id===it.repoId&&r.task===it.scope&&r.slug===it.slug)
  }
  let collaborationCheck,notChecked
  deskOnLanguage(()=>{
    collaborationCheck=deskMessage('pulls.check_collaboration')
    notChecked=deskMessage('lifecycle.unverified')
  })
  function readinessResult(r,previous=null){
    const plugin=viaPlugin(r)
    const origin=plugin?deskMessage('pulls.codex_github_plugin'):deskMessage('pulls.local_github_sign_in')
    const ok=['verified','empty','archived','choose','default','missing'].includes(r.code)
    const skipped=deskMessage('pulls.verify_a_separate_test_branch_and_its')
    function reason(code){
      if(code==='opinions')return deskMessage('pulls.the_reviewer_commit_or_latest_opinion_is')
      if(code==='partial')return deskMessage('pulls.results_are_incomplete_check_the_remaining_records')
      if(code==='unsupported')return deskMessage('pulls.the_plugin_lacks_this_read_operation_check')
      if(code==='changed')return deskMessage('pulls.the_repository_branch_or_commit_did_not')
      if(Object.hasOwn(accessNotes,code)&&code!=='unknown')return accessNotes[code]
      return deskMessage('pulls.evidence_is_unavailable_verify_read_access_and')
    }
    const evidence=(title,state,explanation,detail=null,style='')=>el('div','pr-evidence',
      el('div','line',el('b','',title),grow(),pill(state,style)),detail,hint(explanation))
    const when=r.utc&&Number.isFinite(Date.parse(r.utc.replace(' ','T')+'Z'))?time(r.utc).title:deskMessage('attention.time_unknown')
    const boundary=fact(deskMessage('repo.actions'),deskMessage('repo.inspect_only'))
    const out=el('div','pr-readiness-result',fact(deskMessage('pulls.repository'),sourceLink(r.slug)),
      el('div','line pr-freshness',pill(origin),hint(deskMessage('repo.checked',{time:when}))))
    const tip={
      empty:[deskMessage('pulls.empty_repository'),deskMessage('pulls.no_commits_yet_obtain_permission_to_initialize')],
      archived:[deskMessage('shell.archived'),deskMessage('pulls.confirm_the_repository_status_with_its_owner')],
      choose:[deskMessage('pulls.not_selected'),deskMessage('pulls.enter_the_full_name_of_an_existing')],
      default:[deskMessage('pulls.default_branch_3'),deskMessage('pulls.choose_a_test_branch_other_than_the')],
      missing:[deskMessage('pulls.not_found'),deskMessage('pulls.no_exact_match_check_capitalization_and_branch')]
    }
    const verified=r.code==='verified'
    const branch=verified?[deskMessage('pulls.verified'),deskMessage('pulls.head_commit')+r.sha]:
      Object.hasOwn(tip,r.code)?tip[r.code]:[notChecked,reason(r.code)]
    if(r.number){
      if(!verified){
        out.append(evidence('PR #'+r.number,notChecked,branch[1]))
        out.append(fact(deskMessage('pulls.automated_checks'),notChecked),
          fact(deskMessage('pulls.independent_review'),notChecked),boundary)
        return out
      }
      const status=r.state==='open'?(r.draft?stateText.draft:deskMessage('pulls.open')):stateText[r.state]
      out.append(el('div','line pr-evidence',sourceLink(r.slug,r.number),pill(status),
        r.author?hint('@'+r.author):null),fact(deskMessage('pulls.base'),el('code','',r.base)),
        fact(deskMessage('pulls.head'),el('code','',r.head)),
        el('details','pr-shas',el('summary','',deskMessage('pulls.head_commit_2')+short(r.sha)),
          fact(deskMessage('pulls.head'),el('code','',r.sha)),fact(deskMessage('pulls.base'),el('code','',r.baseSha))),
        hint(deskMessage('pulls.default_branch_2')+(r.defaultBranch||notChecked)))
      if(previous&&(previous.head!==r.head||previous.base!==r.base||previous.baseSha!==r.baseSha||previous.sha!==r.sha))
        out.append(hint(deskMessage('pulls.refs_or_commits_changed_only_the_latest')))
      if(previous?.checks.state==='failed'&&r.checks.state==='passed'&&previous.head===r.head&&previous.base===r.base)
        out.append(hint(deskMessage('pulls.previously_failing_visible_checks_now_pass')))
      if(r.state!=='open'||r.draft||r.head===r.defaultBranch)
        out.append(warning(r.state!=='open'?deskMessage('pulls.this_pr_has_ended'):r.draft?
          deskMessage('pulls.this_pr_is_still_a_draft'):deskMessage('pulls.the_head_is_the_default_branch_verify')))
    }else out.append(evidence(deskMessage('pulls.test_branch'),...branch,
      r.defaultBranch?el('div','pr-check-ref',verified?el('code','',r.branch):null,
        hint(deskMessage('pulls.default_branch_2')+r.defaultBranch)):null,verified?'pr-green':''))
    const checks=verified&&r.checks
    const states={
      passed:[deskMessage('pulls.visible_checks_passed'),deskMessage('pulls.confirm_all_checks_required_by_branch_rules'),'pr-green'],
      failed:[deskMessage('pulls.failed_checks'),deskMessage('pulls.inspect_failed_checks_and_logs_on_github'),'pr-warn'],
      pending:[deskMessage('pulls.pending'),deskMessage('pulls.check_again_when_the_runs_finish')],
      none:[deskMessage('pulls.no_results'),deskMessage('pulls.no_results_for_this_commit_check_ci')],
      inconclusive:[deskMessage('pulls.skipped_or_neutral'),deskMessage('pulls.verify_which_checks_must_run')]
    }
    const ci=checks&&Object.hasOwn(states,checks.state)?states[checks.state]:
      [notChecked,checks?reason(checks.reason):skipped]
    const counts=checks?.total>0?hint([
      [checks.success,deskMessage('pulls.passed')],[checks.failure,deskMessage('pulls.failed')],[checks.pending,deskMessage('pulls.pending_2')],
      [checks.neutral,deskMessage('pulls.skipped_or_neutral_2')],[checks.unknown,notChecked]
    ].filter(([n])=>n>0).map(([n,label])=>n+' '+label).join(' · ')):null
    out.append(evidence(deskMessage('pulls.automated_checks'),ci[0],ci[1],counts,ci[2]))
    if(plugin&&verified){
      out.append(hint(deskMessage('pulls.plugin_scope_covers_visible_commit_statuses_and')))
      if(checks.reason&&checks.state==='failed')out.append(hint(reason(checks.reason)))
      if(checks.runs?.some(row=>row.filtered))out.append(hint(deskMessage('pulls.compact_runs_are_filtered_by_sha_and')))
      if(checks.runs?.length){
        const rows=el('details','pr-sources',el('summary','',deskMessage('pulls.visible_runs')+' · '+checks.runs.length))
        rows.open=checks.state==='failed'
        for(const run of checks.runs){
          const tag={success:deskMessage('pulls.passed_2'),failure:deskMessage('pulls.failed_2'),neutral:deskMessage('pulls.neutral_or_skipped'),pending:deskMessage('pulls.pending')}[run.state]||notChecked
          const link=el('a','pr-link',run.name||'Run',run.id?' #'+run.id:'')
          if(Number.isSafeInteger(run.id)&&run.id>0&&sourceLink(r.slug).href){
            link.href=sourceLink(r.slug).href+'/actions/runs/'+run.id
            link.target='_blank';link.rel='noopener noreferrer'
          }
          rows.append(el('div','line pr-check-row',link,hint(run.event),grow(),pill(tag,run.state==='failure'?'pr-warn':'')))
        }
        out.append(rows)
      }
    }
    const review=verified&&r.review
    const verdicts={
      reviewed:[deskMessage('pulls.independent_review_found'),deskMessage('pulls.excludes_the_pr_author_and_current_account')],
      changes:[deskMessage('pulls.changes_requested'),deskMessage('pulls.check_the_independent_reviewer_s_requested_changes'),'pr-warn'],
      none:[deskMessage('pulls.no_independent_opinion'),deskMessage('pulls.ask_another_person_to_review_this_commit')],
      'no-pr':[deskMessage('pulls.no_matching_pr'),deskMessage('pulls.check_for_an_open_pr_into_the')],
      'other-base':[deskMessage('pulls.non_default_base'),deskMessage('pulls.other_base',{base:review?.base})],
      draft:[deskMessage('pulls.draft_pr'),deskMessage('pulls.check_again_when_the_pr_is_ready')]
    }
    const verdict=review&&Object.hasOwn(verdicts,review.state)?verdicts[review.state]:
      [notChecked,review?reason(review.reason):skipped]
    const pr=review?.pr?hint('PR #'+review.pr+(review.count?' · '+deskPlural('pulls.reviewers_on_commit',review.count):'')):null
    out.append(evidence(deskMessage('pulls.independent_review'),verdict[0],verdict[1],pr,verdict[2]),boundary)
    if(r.number){
      out.append(hint(deskMessage('pulls.visible_evidence_only_branch_rules_are_not')))
      return out
    }
    out.append(evidence(deskMessage('pulls.local_capability'),ok&&!plugin?deskMessage('pulls.api_read_verified'):deskMessage('pulls.local_sign_in_unverified'),
      deskMessage('pulls.push_access_and_branch_protection_are_not'),
      hint(r.gitDetected?deskMessage('pulls.git_command_detected'):deskMessage('pulls.git_command_not_detected'))))
    return out
  }
  function readiness(r,revision,current){
    const branch=field('',200,deskMessage('pulls.exact_name_e_g_qa_test'))
    const report=el('div','pr-readiness-status')
    report.setAttribute('role','status')
    let serial=0
    const run=command(collaborationCheck,async()=>{
      if(!current()||busy||preview||run.disabled)return
      const seq=++serial
      const params={slug:r.slug,repoId:r.id,task:r.task,revision,branch:branch.value.trim()}
      run.disabled=true
      report.replaceChildren(hint(deskMessage('pulls.checking_read_only')))
      try{
        const result=await api('git-readiness',params)
        if(!current()||seq!==serial||branch.value.trim()!==params.branch)return
        if(!result||!Object.keys(params).every(k=>result[k]===params[k])||typeof result.utc!=='string'||
          !['local','codex-github'].includes(result.source)||result.code==='verified'&&
          (!params.branch||!result.defaultBranch||params.branch===result.defaultBranch||
            !/^[0-9a-f]{40}$/.test(result.sha)||result.sha==='0'.repeat(40)||
            !result.checks||!result.review))throw Error()
        report.replaceChildren(readinessResult(result))
      }catch{
        if(current()&&seq===serial)report.replaceChildren(hint(deskMessage('pulls.check_incomplete_verify_the_link_branch_name')))
      }finally{if(seq===serial)run.disabled=false}
    },'shield')
    branch.oninput=()=>{serial++;run.disabled=false;report.replaceChildren()}
    const area=block(heading(deskMessage('pulls.collaboration_readiness'),pill(deskMessage('pulls.read_only'))),
      hint(deskMessage('pulls.leave_blank_to_inspect_the_repository_this')),
      hint(deskMessage('pulls.this_check_grants_no_write_access_creating')),
      el('div','pr-readiness-form',label(deskMessage('pulls.existing_test_branch'),branch),run),report)
    return area
  }
  document.addEventListener?.('visibilitychange',()=>{if(document.hidden)view?.stopRead?.()})
  if(typeof window!=='undefined')window.addEventListener?.('pagehide',()=>view?.stopRead?.())
  function inspectPull(r,revision,current){
    const input=field('',10,deskMessage('pulls.e_g_42'))
    input.inputMode='numeric'
    const report=el('div','pr-observed')
    report.setAttribute('role','status')
    const refresh=command(deskMessage('pulls.check_pr'),()=>read())
    const track=command('',()=>tracking?stop():read(true))
    const number=()=>/^[1-9]\d{0,9}$/.test(input.value)&&Number(input.value)<2**31?Number(input.value):0
    const stamp=sha=>/^[0-9a-f]{40}$/.test(sha)&&sha!=='0'.repeat(40)
    let serial=0,tracking=false,loading=false,timer=null,last=null
    function controls(){
      refresh.disabled=loading||!number()
      refresh.textContent=last?deskMessage('pulls.refresh'):deskMessage('pulls.check_pr')
      track.textContent=tracking?deskMessage('pulls.stop_tracking'):deskMessage('pulls.start_read_only_tracking')
      track.disabled=!tracking&&(loading||!number())
    }
    function stop(){
      serial++
      if(timer!==null)clearTimeout(timer)
      timer=null;tracking=false
      if(loading)report.replaceChildren()
      loading=false;controls()
    }
    input.oninput=()=>{last=null;stop();report.replaceChildren()}
    async function read(start=false){
      if(!current()||busy||preview||document.hidden||loading||!number())return stop()
      if(timer!==null)clearTimeout(timer)
      timer=null
      tracking=tracking||start
      const id=++serial
      const params={slug:r.slug,repoId:r.id,number:number(),task:r.task,revision}
      loading=true;controls()
      report.replaceChildren(hint(deskMessage('pulls.checking_read_only_2')))
      try{
        const found=await api('git-pr-inspect',params)
        if(id!==serial)return
        if(!current()||document.hidden||number()!==params.number)return stop()
        if(!found||Object.keys(params).some(k=>params[k]!==found[k])||typeof found.utc!=='string'||
          !['local','codex-github'].includes(found.source)||found.code==='verified'&&
          (!found.base||!found.head||found.base===found.head||!stamp(found.sha)||!stamp(found.baseSha)||
           !['open','closed','merged'].includes(found.state)||typeof found.draft!=='boolean'||
           !found.checks||!found.review||found.review.pr!=null&&found.review.pr!==params.number))throw Error()
        report.replaceChildren(readinessResult(found,last))
        last=found.code==='verified'?found:null
        if(!last||last.state!=='open'||['signin','forbidden','rate-limit'].some(c=>[last.checks.reason,last.review.reason].includes(c)))tracking=false
        if(tracking)timer=setTimeout(()=>{
          if(serial!==id)return
          if(number()!==params.number)return stop()
          return read()
        },60000)
      }catch{
        if(id!==serial)return
        tracking=false;last=null
        if(current())report.replaceChildren(hint(deskMessage('pulls.check_incomplete_verify_the_repository_link_pr')))
      }finally{
        if(id===serial){loading=false;controls()}
      }
    }
    controls()
    const area=block(heading(deskMessage('pulls.existing_pr'),pill(deskMessage('pulls.read_only'))),
      hint(deskMessage('pulls.tracking_checks_once_a_minute_and_stops')),
      el('div','pr-readiness-form pr-observe',label(deskMessage('pulls.pr_number'),input),refresh,track),report)
    return {area,stop}
  }
  function repository(r){
    const facts=repoDetails(r,true)
    facts.append(fact(deskMessage('pulls.scope'),scope(r)))
    const audit=el('div','pr-access-status')
    audit.setAttribute('role','status')
    const revision=service().revision
    let verified=r
    const check=command(deskMessage('pulls.check_access_2'),async()=>{
      if(active!==view||check.disabled||!box.open||busy||preview||!edit())return
      if(active.stamp!==active.key())return sync()
      check.disabled=true
      verified={...r,push:false,unverified:true}
      renderTasks()
      audit.replaceChildren(hint(deskMessage('pulls.checking_access')))
      let result
      try{result=await api('git-access',{slug:r.slug,task:r.task,revision})}catch{}
      if(active!==view||!box.open)return
      check.disabled=false
      if(active.stamp!==active.key())return sync()
      if(!result){
        audit.replaceChildren(hint(deskMessage('pulls.check_incomplete_refresh_overview_and_verify_the')))
        return
      }
      // Apply the check only to a branch form opened from this view. The
      // saved repository and its watches are never modified by this query.
      const localVerified=!viaPlugin(result)&&result.code==='ok'&&result.write===true
      const empty=result.code==='empty'||result.empty===true||(r.empty&&!result.defaultBranch)
      verified={...r,source:result.source,localVerified,push:localVerified,unverified:result.write==null,
        empty,defaultBranch:empty?'':result.defaultBranch??r.defaultBranch,archived:result.code==='archived'}
      renderTasks()
      audit.replaceChildren(accessResult(result))
    },'shield')
    const access=block(heading(deskMessage('pulls.current_access'),edit()?check:null),
      hint(edit()?deskMessage('pulls.one_read_only_check_per_click_it'):limited()),audit)
    const group=block()
    const tasks=data.tasks.filter(t=>item(t.id)?linkedRepository(t.id)===r:available(t)&&reposFor(t.id).includes(r))
    function renderTasks(){
      group.replaceChildren(heading(deskMessage('pulls.related_tasks')))
      for(const t of tasks){
        const it=item(t.id)
        if(!it&&verified.empty)continue
        const action=branchReady(verified)?deskMessage('pulls.prepare_isolated_branch'):deskMessage('pulls.view_branch_requirements')
        const row=btn('pr-row',()=>it?overview(t.id):branch(t.id,verified),icon('prBranch'),
          el('div','pr-grow',el('b','',titleOf(t)),hint(it?.head||action)),it?state(it):null,icon('next'))
        row.disabled=!it&&!edit()
        group.append(row)
      }
      group.hidden=verified.empty&&!tasks.some(t=>item(t.id))
      if(!tasks.length&&!verified.empty)group.append(hint(deskMessage('pulls.no_eligible_tasks_link_a_worker_thread')))
    }
    renderTasks()
    const current=()=>active===view&&box.open&&edit()&&active.stamp===active.key()
    const conditions=edit()?readiness(r,revision,current):null
    const pull=edit()?inspectPull(r,revision,current):null
    const repoKey=()=>JSON.stringify([signature(),data.root,data.away?.scope,data.lifecycle?.revision,data.settings?.revision,
      r.task&&[task(r.task)?.revision,task(r.task)?.thread]])
    page(r.slug,el('div','',access,pull?.area,conditions,facts,group),{back:home,key:repoKey,
      update:()=>openRepository(r.slug,r.task),buttons:edit()?[
      command(deskMessage('pulls.unlink'),()=>plan('disconnect',r.task,{slug:r.slug}),'remove')]:[]})
    const active=view
    active.stopRead=pull?.stop
  }
  function branch(id,verified){
    const defaultSlug=verified?.slug
    const tasks=data.tasks.filter(t=>available(t)&&!item(t.id))
    if(!tasks.some(t=>t.id===id))return home()
    const target=select(tasks.map(t=>[t.id,titleOf(t)]),id)
    const repo=select([]),base=field('',180,deskMessage('pulls.default_branch'))
    const info=el('div','')
    const revision=service().revision
    const selected=()=>{
      const stored=reposFor(Number(target.value)).find(r=>r.slug===repo.value)
      return verified&&stored?.slug===defaultSlug&&stored.task===verified.task&&stored.id===verified.id?verified:stored
    }
    const submit=primary(deskMessage('pulls.preview_branch'),()=>{
      if(submit.disabled)return
      if(!edit()||service().revision!==revision||!branchReady(selected()))return tell(deskMessage('pulls.reopen_the_repository_and_check_access_again'),true)
      plan('branch',Number(target.value),{slug:repo.value,base:base.value.trim()})
    },'prBranch')
    const choose=()=>{
      const r=selected()
      base.value=r?.defaultBranch||''
      repo.disabled=!r
      base.disabled=submit.disabled=!branchReady(r)
      info.replaceChildren()
      if(!r)info.append(hint(deskMessage('pulls.no_repository_is_available_for_this_task')))
      else{
        if(r.empty)info.append(hint(emptyRepo+' · '+firstCommit))
        else if(!r.localVerified&&(!service().auth.available||viaPlugin(r)))info.append(hint(localLogin+deskMessage('pulls.then_open_the_repository_and_check_access')))
        else if(r.unverified||!r.defaultBranch)info.append(hint(deskMessage('pulls.write_access_is_unconfirmed_open_the_repository')))
        else if(!r.push||r.archived)info.append(hint(deskMessage('pulls.read_only_choose_a_repository_you_can')))
        info.append(secondary(deskMessage('pulls.view_repository'),()=>openRepository(r.slug,r.task),'prRepo'))
      }
      info.append(secondary(deskMessage('pulls.add_repository'),()=>leave(()=>add(Number(target.value),()=>branch(Number(target.value)))),'plus'))
    }
    const options=()=>{
      const rows=reposFor(Number(target.value))
      repo.replaceChildren()
      for(const r of rows){
        const opt=el('option','',r.slug+' · '+scope(r));opt.value=r.slug;repo.append(opt)
      }
      if(defaultSlug&&rows.some(r=>r.slug===defaultSlug))repo.value=defaultSlug
      choose()
    }
    options();target.onchange=options;repo.onchange=choose
    const form=el('div','pr-form',block(label(deskMessage('attention.task'),target),label(deskMessage('pulls.repository'),repo),info,label(deskMessage('pulls.base_branch'),base),
      hint(deskMessage('pulls.this_creates_a_separate_clone_without_pushing'))))
    page(deskMessage('pulls.new_working_branch'),form,{back:home,form:true,buttons:[submit]})
  }

  function overview(id,savedNotice=''){
    const it=item(id)
    if(!it)return home()
    const again=()=>overview(id)
    const inspect=compactIcon('refresh',deskMessage('pulls.check_branch_and_pr'),again)
    const head=el('div','')
    const projectKey=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,data?.settings?.canEdit])
    const owner=projectKey()
    const stamp=()=>JSON.stringify([projectKey(),item(id),linkedRepository(id),edit(),available(task(id))])
    function draw(local,pr,blockers=[],notice='',current=item(id)){
      if(!current)return home()
      const linked=linkedRepository(id)
      const canWrite=linked&&edit()&&available(task(id))&&!current.busy&&!current.pushPending&&!['merged','closed'].includes(current.state)
      const clean=!!local&&!local.dirty&&!local.behind&&local.ahead>0
      const path=local?.path||current.path
      const note=deskMessage('collab.task')+id+' · '+current.slug+deskMessage('pulls.verify_the_project_directory')+path+deskMessage('pulls.branch')+current.head+deskMessage('pulls.and_repository_agents_md_first_edit_verify')
      const top=block(heading(current.number?current.title||taskName(id):taskName(id),state(current)),
        el('div','line pr-links',sourceLink(current.slug),current.number?sourceLink(current.slug,current.number):null),
        el('div','pr-route',icon('prBranch'),el('code','',current.head),icon('next'),el('code','',current.base)),
        fact(deskMessage('pulls.head_commit_2'),el('code','',pr?.sha||current.remoteSha||notChecked)),
        hint(pr?deskMessage('repo.received',{time:new Date().toLocaleString(deskFormat())}):deskMessage('repo.saved')),
        current.number?hint(taskName(id)):null,savedNotice?hint(savedNotice):null,
        current.note&&current.note!==notice&&current.note!==savedNotice?hint(fixText(current.note)):null)
      if(notice&&notice!==savedNotice)top.append(hint(fixText(notice)))
      if(current.number&&!pr)top.append(fact(deskMessage('pulls.automated_checks'),notChecked),
        fact(deskMessage('pulls.independent_review'),notChecked),fact(deskMessage('repo.actions'),notChecked))
      if(!edit())top.append(hint(limited()))
      else if(!linked)top.append(hint(deskMessage('pulls.this_repository_was_unlinked_add_it_again')))
      else if(!available(task(id)))top.append(hint(deskMessage('pulls.this_task_or_worker_thread_no_longer')))
      const work=block(heading(deskMessage('pulls.isolated_working_directory'),canWrite?secondary(deskMessage('pulls.copy_work_instructions'),()=>copyText(note),'copy'):null),el('div','line pr-path',el('code','pr-grow',path),copy(deskMessage('pulls.copy_directory'),path)))
      const tools=el('div','actions pr-tools')
      if(local){
        work.append(fact(deskMessage('pulls.local_commit'),el('div','line',el('code','',short(local.sha)),copy(deskMessage('pulls.copy_local_commit_id'),local.sha))),
          fact(deskMessage('pulls.working_tree'),local.dirty?deskMessage('pulls.uncommitted_changes'):local.behind?deskMessage('pulls.check_the_base_branch'):deskMessage('pulls.commits_ahead_of_the_original_base')+deskMessage('pulls.text',{n:local.ahead})))
        if(local.dirty)work.append(hint(deskMessage('pulls.commit_in_the_isolated_directory_before_pushing')))
        tools.append(command(deskMessage('pulls.local_diff'),()=>showDiff(current,false,again,local.sha),'prDiff'))
        if(canWrite&&clean&&local.sha!==current.remoteSha)
          tools.append(command(deskMessage('pulls.push_commits'),()=>plan('push',id,{sha:local.sha}),'out'))
      }
      if(current.remoteSha)work.append(fact(deskMessage('pulls.remote_commit'),el('code','',short(current.remoteSha))))
      if(!current.number&&canWrite&&local){
        tools.append(command(deskMessage('pulls.link_existing_pr'),()=>linkExisting(current,again),'chain'))
        const create=primary(deskMessage('pulls.create_pr'),()=>createPR(current,local,again),'prPull')
        create.disabled=!clean;tools.append(create)
        if(!local.ahead)work.append(hint(deskMessage('pulls.create_a_pr_after_making_a_new')))
      }
      if(tools.childElementCount)work.append(tools)
      head.replaceChildren(top)
      if(pr)head.append(...prDetails(current,pr,blockers,canWrite,again))
      if(current.number&&(current.watch||current.busy||pr&&canWrite)){
        const stop=command(deskMessage('pulls.stop_watching'),()=>request(deskMessage('pulls.stopping_watch'),'git-stop',{task:id},res=>saved(res,id),true),'stop')
        const text=current.pushPending?deskMessage('pulls.check_the_push_result'):current.busy?deskMessage('pulls.generating_a_patch_stopping_will_discard_any'):current.watch?
          current.auto?deskMessage('pulls.auto_fix_on_attempts_left')+deskMessage('pulls.text_2',{n:current.remaining}):deskMessage('pulls.watching_checks_and_reviews_only'):deskMessage('pulls.watch_off')
        const controls=el('div','actions pr-tools')
        if(pr&&canWrite){
          controls.append(command(current.watch?deskMessage('pulls.edit_watch_settings'):deskMessage('pulls.watch'),()=>watchForm(current,pr,again),'bell'))
          if(!current.watch&&(pr.comments.length||pr.reviews.some(r=>r.body)||pr.reviewDecision==='CHANGES_REQUESTED'||pr.checks.some(c=>c.state==='failure')))
            controls.append(command(deskMessage('pulls.fix_once'),()=>plan('fix',id,pins(pr),warning(fixNote())),'refresh'))
        }
        if((current.watch||current.busy)&&data.settings.canEdit)controls.append(stop)
        head.append(block(heading(deskMessage('pulls.auto_fix')),hint(text),controls))
      }
      head.append(work)
    }
    const redraw=()=>{
      if(!item(id))return home()
      if(!edit()||!available(task(id)))return overview(id)
      view.stamp=stamp()
      draw()
      tell(deskMessage('pulls.the_branch_or_pr_changed_refresh_at'))
    }
    page(deskMessage('pulls.branches_and_prs_2'),head,{back:home,tools:edit()?[inspect]:[],update:redraw,key:stamp})
    draw()
    if(edit()&&available(task(id)))request(deskMessage('pulls.checking_the_local_branch_and_github'),'git-detail',{task:id},d=>{
      const g=service(),index=g.items.findIndex(i=>i.task===id)
      if(owner!==projectKey()||!edit()||!available(task(id))||index<0||d.item?.task!==id||d.revision<g.revision||
        d.item.slug!==it.slug||d.item.repoId!==it.repoId||d.item.base!==it.base||d.item.head!==it.head||
        d.pr&&(d.pr.number!==d.item.number||d.pr.head!==d.item.head||d.pr.base!==d.item.base||
          d.pr.repoId!==it.repoId||d.pr.sha!==d.item.remoteSha||
          d.pr.headSlug&&d.pr.headSlug.toLowerCase()!==d.item.slug.toLowerCase())){
        redraw();return
      }
      g.items[index]=d.item
      g.revision=d.revision
      draw(d.local,d.pr,d.mergeBlockers,d.notice,d.item)
      view.stamp=stamp()
    })
  }
  function showDiff(it,remote,back,sha){
    request(deskMessage('pulls.loading_committed_changes'),'git-diff',{task:it.task,remote},r=>{
      if(r.sha&&sha&&r.sha!==sha)return tell(deskMessage('pulls.the_commit_changed_check_again'),true)
      const code=el('pre','pr-diff')
      const lines=r.diff.split('\n')
      if(!r.diff)code.textContent=deskMessage('pulls.no_changes_to_show')
      else if(lines.length>2200)code.textContent=r.diff
      else for(const line of lines)code.append(el('span',line.startsWith('+')?'pr-add':line.startsWith('-')?'pr-del':line.startsWith('@@')?'pr-hunk':'',line+'\n'))
      page(remote?deskMessage('pulls.pr_diff'):deskMessage('pulls.local_diff'),el('div','',hint(it.slug+' · '+it.head+' → '+it.base+(r.sha?' · '+short(r.sha):'')),code),{back})
    })
  }
  const pins=pr=>({sha:pr.sha,baseSha:pr.baseSha})
  function prDetails(it,pr,blockers,canWrite,back){
    const decision={APPROVED:deskMessage('pulls.approved'),CHANGES_REQUESTED:deskMessage('pulls.changes_requested_2'),REVIEW_REQUIRED:deskMessage('pulls.review_required'),COMMENTED:deskMessage('pulls.comment'),DISMISSED:deskMessage('pulls.dismissed'),PENDING:deskMessage('pulls.pending_3')}
    const checkText={success:deskMessage('pulls.passed_2'),failure:deskMessage('chat.failed'),pending:deskMessage('chat.in_progress'),neutral:deskMessage('pulls.neutral'),unknown:deskMessage('lifecycle.unverified')}
    const checks=el('details','pr-fold',el('summary','',deskMessage('pulls.checks')+pr.checks.length))
    for(const c of pr.checks)checks.append(el('div','line pr-check-row',el('div','pr-grow',c.name,c.detail?hint(c.detail):null),
      pill(checkText[c.state]||c.state,c.state==='failure'?'pr-warn':c.state==='success'?'pr-green':'')))
    const failed=pr.checks.some(c=>c.state==='failure')
    checks.open=failed
    if(!pr.checks.length)checks.append(hint(deskMessage('pulls.no_checks_returned')))
    const review=el('details','pr-fold',el('summary','',deskMessage('pulls.reviews')+pr.reviews.length+deskMessage('pulls.unresolved_comments')+pr.comments.length))
    review.open=!!pr.comments.length||pr.reviewDecision==='CHANGES_REQUESTED'
    for(const c of [...pr.comments,...pr.reviews]){
      review.append(el('div','pr-comment',el('b','',c.author||'GitHub'),hint(c.path||decision[c.state]||c.state||deskMessage('pulls.review_comments')),txt(c.body||'')))
    }
    if(!pr.comments.length&&!pr.reviews.length)review.append(hint(deskMessage('pulls.no_review_comments_yet')))
    const ci=failed?deskMessage('pulls.failed_checks'):!pr.complete?notChecked:!pr.checks.length?deskMessage('pulls.no_results'):
      pr.checks.some(c=>c.state==='pending')?deskMessage('pulls.pending'):
        pr.checks.every(c=>c.state==='success')?deskMessage('pulls.visible_checks_passed'):notChecked
    const result=block(heading(deskMessage('pulls.pull_request'),pill('+'+pr.additions,'pr-green'),pill('−'+pr.deletions,'pr-warn')),
      fact(deskMessage('pulls.author'),pr.author),fact(deskMessage('pulls.automated_checks'),ci),
      fact(deskMessage('pulls.review_status'),decision[pr.reviewDecision]||notChecked),
      fact(deskMessage('pulls.independent_review'),deskMessage('repo.verify_independence')),
      fact(deskMessage('repo.actions'),canWrite?deskMessage('repo.preview'):deskMessage('pulls.read_only')),
      el('div','actions pr-tools',command(deskMessage('pulls.pr_diff'),()=>showDiff(it,true,back,pr.sha),'prDiff'),
        canWrite?command(deskMessage('pulls.submit_review'),()=>reviewForm(it,pr,back),'review'):null),checks,review)
    if(!pr.complete)result.append(warning(deskMessage('pulls.some_checks_or_reviews_are_missing_verify')))
    if(pr.state!=='open')return [result]
    const merge=block(heading(deskMessage('pulls.merge'),pr.landing?pill(deskMessage('pulls.queued_or_auto_merge_enabled'),'pr-blue'):null))
    if(blockers.length)merge.append(hint(blockers.join('.')))
    else if(canWrite){
      const r=reposFor(it.task).find(r=>r.slug===it.slug)
      const choices=(r?.methods||[]).filter(m=>methods[m]).map(m=>[m,methods[m]])
      if(!choices.length)merge.append(hint(deskMessage('pulls.no_merge_method_available')))
      else{
        const method=select(choices)
        method.setAttribute('aria-label',deskMessage('pulls.merge_method'))
        merge.append(el('div','line pr-method',method,primary(deskMessage('pulls.preview_merge'),()=>{
          plan('merge',it.task,{...pins(pr),method:method.value},fact(deskMessage('pulls.merge_method'),methods[method.value]))
        },'prMerge')))
      }
    }else merge.append(hint(deskMessage('repo.no_merge')))
    return [result,merge]
  }

  function fixNote(){
    return deskMessage('pulls.send_the_diff_ci_status_and_review')
  }
  function watchOptions(it,creating=false){
    const toggle=check(deskMessage('pulls.watch_this_pr'),deskMessage('pulls.track_ci_and_reviews_in_overview'),true)
    const auto=check(deskMessage('pulls.auto_fix_and_push'),fixNote(),false)
    const budget=select([[1,deskMessage('pulls.1_attempt')],[2,deskMessage('pulls.2_attempts')],[3,deskMessage('pulls.3_attempts')]])
    const limit=label(deskMessage('pulls.maximum_attempts'),budget)
    const body=el('div','',creating?toggle.row:null,auto.row,limit)
    function sync(){
      auto.row.hidden=!toggle.x.checked
      if(!toggle.x.checked)auto.x.checked=false
      limit.hidden=!auto.x.checked
    }
    toggle.x.onchange=auto.x.onchange=sync
    sync()
    if(!creating&&it.auto)body.append(hint(deskMessage('pulls.previously_authorized_attempts_left')+it.remaining+deskMessage('pulls.select_auto_fix_again_to_keep_it')))
    return {body,values:()=>({auto:auto.x.checked,budget:Number(budget.value),...(creating?{watch:toggle.x.checked}:{})})}
  }
  function summary(it,sha){
    return el('div','pr-summary',el('b','',it.slug+(it.number?' #'+it.number:'')),
      hint(it.head+' → '+it.base+(sha?' · '+short(sha):'')))
  }
  function createPR(it,local,back){
    const title=field(task(it.task)?.title,240,deskMessage('pulls.summarize_your_changes'))
    const description=field('',12000,deskMessage('pulls.describe_your_changes_and_verification_results'),5)
    const draft=check(deskMessage('pulls.create_as_draft'),deskMessage('pulls.mark_it_ready_for_review_on_github'))
    const watch=watchOptions(it,true)
    const body=el('div','pr-form',summary(it,local.sha),label(deskMessage('pulls.pr_title'),title),label(deskMessage('pulls.description'),description),draft.row,watch.body)
    const next=primary(deskMessage('pulls.preview_pr'),()=>{
      if(!title.value.trim())return tell(deskMessage('pulls.enter_a_pr_title'),true)
      const args={sha:local.sha,title:title.value.trim(),body:description.value.trim(),draft:draft.x.checked,...watch.values()}
      plan('create',it.task,args)
    })
    page(deskMessage('pulls.create_pr'),body,{back,form:true,buttons:[next]})
  }
  function linkExisting(it,back){
    const number=field('',10,deskMessage('pulls.enter_the_number'))
    number.inputMode='numeric'
    const body=el('div','pr-form',summary(it),label(deskMessage('pulls.pr_number'),number),hint(deskMessage('pulls.the_pr_must_match_this_repository_working')))
    page(deskMessage('pulls.link_existing_pr'),body,{back,form:true,buttons:[primary(deskMessage('pulls.preview_link'),()=>{
      if(!/^[1-9]\d*$/.test(number.value.trim()))return tell(deskMessage('pulls.enter_a_valid_pr_number'),true)
      plan('link',it.task,{number:Number(number.value)})
    })]})
  }
  function reviewForm(it,pr,back){
    const choice=select([['COMMENT',deskMessage('pulls.comment')],['REQUEST_CHANGES',deskMessage('pulls.changes_requested_2')],['APPROVE',deskMessage('pulls.approve')]])
    if(pr.viewer&&pr.viewer.toLowerCase()===pr.author?.toLowerCase()){
      choice.disabled=true
      for(const o of choice.options)o.disabled=o.value!=='COMMENT'
    }
    const comment=field('',12000,deskMessage('pulls.write_actionable_review_comments'),7)
    const body=el('div','pr-form',summary(it,pr.sha),hint(deskMessage('pulls.your_connected_account_will_post_this_on')),
      label(deskMessage('pulls.review_outcome'),choice),label(deskMessage('pulls.review_comments'),comment))
    page(deskMessage('pulls.submit_review'),body,{back,form:true,buttons:[primary(deskMessage('pulls.preview_review'),()=>{
      const text=comment.value.trim()
      if(choice.value!=='APPROVE'&&!text)return tell(deskMessage('pulls.write_a_review_comment'),true)
      plan('review',it.task,{...pins(pr),event:choice.value,body:text})
    })]})
  }
  function watchForm(it,pr,back){
    const watch=watchOptions(it)
    page(deskMessage('pulls.watch_and_auto_fix'),el('div','pr-form',summary(it,pr.sha),watch.body),{back,form:true,buttons:[
      primary(deskMessage('pulls.preview_watch_settings'),()=>plan('watch',it.task,{...pins(pr),...watch.values()}))]})
  }
  return {environment,open,openRepository,sync,close,alertText,isOpen:()=>box.open}
})()

