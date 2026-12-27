'use strict'

const projectStart=(()=>{
  const box=$('start')
  let modeName
  deskOnLanguage(()=>{
    modeName={new:deskMessage('start.new_project'),takeover:deskMessage('start.take_over_an_existing_project'),existing:deskMessage('library.add_handoff_materials')}
  })
  const info=text=>el('div','small st-info',text)
  const warning=text=>el('div','st-warning',icon('waiting'),text)
  const root=()=>el('div','st-root',icon('folder'),el('span','',data.root))
  const title=text=>el('div','st-title',text)
  const close=()=>box.close()
  const projectKey=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope,!!data?.setup])
  function currentReview(body,owner){
    if(frame?.body!==body||!box.open||frame.busy)return false
    if(data&&setupAllowed()&&owner===projectKey())return true
    error(deskMessage('start.open_the_active_project_from_its_current'))
    return false
  }
  function choice(symbol,name,desc,go){
    const button=btn('st-choice',go,icon(symbol),el('span','',el('b','',name),el('small','',desc)),icon('next'))
    button.setAttribute('aria-label',name)
    return button
  }
  const label=(text,field)=>el('label','st-field',text,field)
  function field(tag,max,hint,value=''){
    const x=input(tag,max,hint)
    x.value=value;x.required=false
    return x
  }
  function select(name,options){
    const x=el('select','')
    x.setAttribute('aria-label',name)
    for(const [value,text] of options)x.add(new Option(text,value))
    return x
  }
  let frame
  box.oncancel=e=>{
    if(frame.busy||frame.back){
      e.preventDefault()
      if(!frame.busy)frame.back()
    }
  }
  function show(name,body,back,...actions){
    const head=el('div','line st-head',back?compactIcon('back',deskMessage('start.back'),back):null,
      el('strong','',name),grow(),compactIcon('close',deskMessage('shell.close'),()=>frame.exit?frame.exit():close()))
    const message=el('div','st-message')
    message.setAttribute('role','status')
    const foot=el('div','st-foot',...actions)
    frame={head,body,back,message,foot}
    box.setAttribute('aria-label',name)
    box.replaceChildren(head,body,message,foot)
    if(!box.open)box.showModal()
    body.scrollTop=0
  }
  function error(text){frame.message.textContent=text;frame.message.classList.add('waiting')}
  async function run(text,request,done){
    const f=frame
    if(f.busy||!box.open)return
    f.busy=f.head.inert=f.body.inert=f.foot.inert=true
    f.message.classList.remove('waiting')
    f.message.textContent=text
    try{
      const result=await request()
      if(frame===f&&box.open&&data)await done(result)
    }catch(e){
      if(frame===f&&box.open)error(e.message)
    }finally{
      f.busy=f.head.inert=f.body.inert=f.foot.inert=false
    }
  }
  function home(){
    const body=el('div','st-content',root())
    if(data.setup)body.append(
      choice('plus',modeName.new,deskMessage('start.create_a_board_here_and_set_the'),()=>intake('new')),
      choice('folder',modeName.takeover,deskMessage('start.review_the_handoff_notes_and_existing_materials'),()=>intake('takeover')),
      info(deskMessage('start.create_a_board_in_this_folder_only')))
    else body.append(
      choice('file',modeName.existing,deskMessage('start.add_a_goal_notes_or_files_while'),()=>intake('existing')),
      choice('chat',handoffTitle,deskMessage('start.continue_an_independent_chat_in_this_project'),adopt),
      choice('queued',deskMessage('runs.plan_first_tasks'),deskMessage('start.edit_suggestions_and_review_the_full_instructions'),batch),
      el('details','st-instructions',el('summary','',deskMessage('start.how_do_i_start_or_take_over')),
        info(deskMessage('start.select_the_target_folder_in_codex_and'))))
    show(data.setup?deskMessage('start.welcome_to_project_desk'):data.goal,body)
  }
  let handoffTitle,historyTitle,takeoverMode,takeoverScope
  deskOnLanguage(()=>{
    handoffTitle=deskMessage('start.take_over_a_conversation')
    historyTitle=deskMessage('start.takeover_history')
    takeoverMode={link:deskMessage('start.continue_the_original'),fork:deskMessage('start.copy_to_a_new_thread'),summary:deskMessage('start.use_a_manual_summary')}
    takeoverScope={
      link:deskMessage('start.link_a_task_to_the_original_conversation'),
      fork:deskMessage('start.create_a_separate_thread_from_saved_history'),
      summary:deskMessage('start.create_a_pending_task_from_your_notes')}
  })
  const takeoverAllowed=()=>data?.settings?.canEdit===true&&!projectLocked()
  const setupAllowed=()=>data?.setup?data.canIntake===true:takeoverAllowed()
  let checkRecords
  deskOnLanguage(()=>{
    checkRecords=deskMessage('start.check_the_takeover_history_and_the_original')
  })
  function takeoverError(message){
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError'))+"|"+escapeWords(sourceText('usage.coordinator'))+"|"+escapeWords(sourceText('native.start.takeoverError_2'))).test(message))return deskMessage('start.takeover_open')
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError_3'))).test(message))return deskMessage('start.takeover_handoff')
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError_4'))).test(message))return deskMessage('start.takeover_project')
    if(new RegExp(escapeWords(sourceText('settings.out_of_date'))+"|"+escapeWords(sourceText('runs.changed'))).test(message))return deskMessage('start.takeover_expired')
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError_5'))+"|"+escapeWords(sourceText('native.start.takeoverError_6'))).test(message))return deskMessage('start.takeover_existing')
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError_7'))+"|"+escapeWords(sourceText('native.start.takeoverError_8'))).test(message))return deskMessage('start.takeover_active')
    if(new RegExp(escapeWords(sourceText('library.restore'))).test(message))return deskMessage('start.takeover_restore')
    if(new RegExp(escapeWords(sourceText('native.start.takeoverError_9'))).test(message))return deskMessage('start.takeover_manual')
    return checkRecords
  }
  function takeoverRun(text,op,request,done){
    if(!takeoverAllowed())return error(deskMessage('start.open_the_active_project_from_its_current'))
    run(text,async()=>{
      try{return await api(op,request)}
      catch(e){throw Error(takeoverError(e.original||e.message))}
    },done)
  }
  function showTask(id){
    close()
    switchTo('tasks',true)
    visit({task:id})
  }
  function adoptionHistory(back,leave=next=>next(),taskId){
    const body=el('div','st-content',root())
    const reload=()=>adoptionHistory(back,leave,taskId)
    show(historyTitle,body,back,btn('action',reload,icon('refresh'),deskMessage('start.refresh_history')))
    frame.exit=()=>leave(close)
    takeoverRun(deskMessage('start.checking_takeovers'),'takeover-history',{},({items})=>{
      frame.message.textContent=''
      if(!items.length)body.append(info(deskMessage('start.no_takeovers_yet')))
      const records=taskId?items.slice().sort((a,b)=>Number(b.id===taskId)-Number(a.id===taskId)):items
      for(const item of records){
        const card=el('div','st-card st-record')
        const heading=item.id?'#'+item.id+' · '+item.title:deskMessage('start.unverified_copy')
        card.append(el('b','',heading),info([takeoverMode[item.mode],item.utc?time(item.utc).title:''].filter(Boolean).join(' · ')))
        body.append(card)
        if(!item.id){
          card.append(warning(deskMessage('start.check_codex_for_an_existing_copy_before')))
          continue
        }
        const actions=el('div','actions',btn('link',()=>leave(()=>showTask(item.id)),deskMessage('results.view_task')))
        if(item.source)actions.append(link(item.source,deskMessage('start.open_original')))
        if(item.thread&&item.thread!==item.source)actions.append(link(item.thread,deskMessage('start.open_work_thread')))
        if(item.uncertain||item.archiveState==='unconfirmed')card.append(warning(checkRecords))
        else if(item.archiveState==='archived')card.append(info(item.canRestore?deskMessage('start.original_archived'):
          deskMessage('start.originally_archived_current_status_unverified')))
        else if(item.archiveState==='restored')card.append(info(item.source?deskMessage('start.original_restored'):
          deskMessage('start.previously_restored_current_status_unverified')))
        else if(!item.source&&item.mode!=='summary')card.append(info(deskMessage('start.original_unavailable_for_verification_check_codex')))
        if(item.canRestore&&!item.uncertain&&!item.source&&item.mode==='fork'&&item.archiveState==='archived')
          actions.append(btn('action',()=>restore(item,heading),deskMessage('start.restore_original')))
        card.append(actions)
      }
    })
    function restore(item,heading){
      const confirm=btn('primary',()=>{
        if(confirm.disabled||frame.busy)return
        confirm.disabled=true
        takeoverRun(deskMessage('start.restoring_the_original'),'takeover-restore',{id:item.id},async()=>{
          await refresh(false,true,true)
          if(box.open&&data)reload()
        })
      },deskMessage('start.confirm_restore'))
      show(deskMessage('start.restore_original'),el('div','st-content',root(),title(heading),
        info(deskMessage('start.restore_the_original_from_the_codex_archive'))),reload,
        btn('action',reload,deskMessage('start.back_to_history')),confirm)
      frame.exit=()=>leave(close)
    }
  }
  function adopt(){
    const body=el('div','st-content',root())
    show(handoffTitle,body,home)
    if(!takeoverAllowed())return error(deskMessage('start.only_the_current_coordinator_can_take_over'))
    run(deskMessage('start.verifying_project_conversations'),()=>api('takeover-candidates').catch(()=>null),candidates=>{
      const used=new Set([...data.workers,...(data.archivedWorkers||[])].map(t=>t.id))
      used.add(data.coordinator)
      const options=Object.entries(candidates||{}).filter(([id])=>!used.has(id))
      const sourceLabel=deskMessage('start.unlinked_project_conversations')
      const thread=select(sourceLabel,options.map(([id,s])=>[id,(s||deskMessage('start.untitled_conversation'))+' · '+id.slice(-6)]))
      const source=label(sourceLabel,thread)
      const fields=el('fieldset','st-modes',el('legend','',deskMessage('start.takeover_method')))
      const radios=[]
      const archive=el('input','')
      archive.type='checkbox'
      const move=el('label','st-move',archive,deskMessage('start.move_into_project_and_archive_the_original'))
      const name=field('input',120,deskMessage('start.task_to_continue'))
      const memo=field('textarea',2000,deskMessage('start.remaining_work_acceptance_criteria_and_notes'))
      const notes=label('',memo)
      const drafts=new Map()
      let mode=options.length?'link':'summary',previous
      const initial=id=>id?(candidates[id]||'').slice(0,120):''
      function change(){
        if(previous!==undefined)drafts.set(previous,[name.value,memo.value])
        mode=radios.find(r=>r.checked).value
        const summary=mode==='summary'
        source.hidden=thread.disabled=summary
        move.hidden=archive.disabled=mode!=='fork'
        archive.checked=false
        previous=summary?null:thread.value
        const draft=drafts.get(previous)
        name.value=draft?.[0]??initial(previous)
        memo.value=draft?.[1]??''
        notes.replaceChildren(summary?deskMessage('start.summary_and_acceptance_criteria'):deskMessage('start.handoff_requirements'),memo)
      }
      thread.onchange=change
      for(const key of Object.keys(takeoverMode)){
        const radio=el('input','')
        Object.assign(radio,{type:'radio',name:'takeover-mode',value:key,disabled:key!=='summary'&&!options.length,checked:key===mode,onchange:change})
        radios.push(radio)
        fields.append(el('label','',radio,el('span','',el('b','',takeoverMode[key]),el('small','',takeoverScope[key]))))
      }
      change()
      body.append(fields,source,move)
      if(!options.length)body.append(info(candidates?deskMessage('start.no_independent_conversations_available'):
        deskMessage('start.could_not_verify_the_conversation_list_you')))
      body.append(label(deskMessage('start.task_title'),name),notes,
        btn('link',()=>leave(()=>intake('existing')),icon('file'),modeName.existing))
      function leave(next){
        drafts.set(previous,[name.value,memo.value])
        if(!archive.checked&&![...drafts].some(([id,[s,m]])=>s!==initial(id)||m))return next()
        show(deskMessage('start.discard_takeover_draft'),el('div','st-content',info(deskMessage('start.you_will_lose_your_unsaved_edits'))),edit,
          btn('action',edit,deskMessage('context-window.keep_editing')),btn('primary',next,deskMessage('pulls.discard_changes_2')))
        frame.exit=edit
      }
      const records=()=>adoptionHistory(edit,leave)
      function edit(){
        show(handoffTitle,body,()=>leave(home),btn('link',records,icon('history'),historyTitle),grow(),
          btn('primary',preview,deskMessage('start.preview_takeover')))
        frame.exit=()=>leave(close)
      }
      function preview(){
        const owner=projectKey()
        const req={mode,thread:mode==='summary'?null:thread.value,title:name.value.trim(),acceptance:memo.value.trim(),archive:mode==='fork'&&archive.checked}
        if(!req.title||!req.acceptance)return error(deskMessage('start.enter_a_task_title_and_handoff_requirements'))
        takeoverRun(deskMessage('start.checking_takeover_scope'),'takeover-preview',req,plan=>{
          if(!plan.ticket||Object.keys(req).some(k=>plan[k]!==req[k])||!!plan.source!==(mode!=='summary'))return error(checkRecords)
          if(owner!==projectKey())return error(checkRecords)
          review(plan,owner)
        })
      }
      function review(plan,owner){
        const summary=el('div','st-content',root(),title(plan.title),info(takeoverMode[plan.mode]))
        const src=plan.source
        if(src){
          const details=[src.provider,src.model,src.updated?new Date(src.updated*1000).toLocaleString(deskLocale):'']
          summary.append(el('div','st-card',title(deskMessage('start.from')),el('b','',(src.label||deskMessage('start.untitled_conversation'))+' · '+plan.thread.slice(-6)),info(details.filter(Boolean).join(' · '))))
        }else summary.append(info(deskMessage('start.from')+' · '+takeoverMode.summary))
        summary.append(title(deskMessage('start.to')),info(takeoverScope[plan.mode]),info(deskMessage('start.permissions')))
        if(plan.mode==='link')summary.append(info(deskMessage('start.removing_this_thread_from_the_project_keeps')))
        if(plan.mode==='fork')summary.append(info(deskMessage('start.removing_the_copy_from_the_project_keeps')))
        if(plan.archive)summary.append(warning(deskMessage('start.after_the_new_thread_is_verified_the')))
        else if(plan.mode==='fork')summary.append(info(deskMessage('start.the_original_stays_available_later_messages_remain')))
        summary.append(info(deskMessage('start.no_messages_will_be_sent_and_no')),
          el('div','st-review',title(deskMessage('start.handoff_requirements')),el('p','st-preview',plan.acceptance)))
        const confirm=btn('primary',()=>{
          if(confirm.disabled||!currentReview(summary,owner))return
          confirm.disabled=true
          takeoverRun(deskMessage('start.taking_over'),'takeover-apply',{ticket:plan.ticket},async result=>{
            if(!Number.isSafeInteger(result.id)||result.id<=0)return error(checkRecords)
            await refresh(false,true,true)
            if(!box.open||!data)return
            showTask(result.id)
            notice(result.archiveState==='unconfirmed'?deskMessage('start.copy_created_check_whether_the_original_was'):
              deskMessage('start.task_created_no_messages_sent'))
          })
        },plan.archive?deskMessage('start.move_and_archive'):deskMessage('start.confirm_takeover'))
        if(plan.mode==='fork'&&!src.hasHistory){
          summary.append(warning(deskMessage('start.no_verified_history_to_copy_choose_another')))
          confirm.disabled=true
        }
        show(deskMessage('start.review_takeover'),summary,edit,btn('link',records,historyTitle),grow(),
          btn('action',edit,deskMessage('context-window.back_to_edit')),confirm)
        frame.exit=()=>leave(close)
      }
      edit()
    })
  }
  const fileLabel=file=>(file.mode==='copy'?deskMessage('start.snapshot'):deskMessage('start.reference'))+' · '+
    (file.size<1024?file.size+' B':(file.size/1024).toFixed(1)+' KiB')
  function fileRow(file,open){
    const parts=[icon(file.mode==='copy'?'copy':'chain'),el('span','',file.path),el('small','',fileLabel(file))]
    return open?btn('st-file',open,...parts,icon('next')):el('div','st-file',...parts)
  }
  function intake(mode){
    if(!setupAllowed())return
    const existing=mode==='existing'
    if(existing&&data.canIntake===false)return error(deskMessage('start.stop_the_panel_launched_from_the_terminal'))
    if(existing?data.setup:!data.setup)return home()
    const name=field('input',120,deskMessage('settings.project_name'),data.goal||'')
    name.required=true;name.readOnly=existing
    const goal=field('textarea',2000,existing?deskMessage('start.leave_blank_to_keep_the_current_goal'):deskMessage('start.what_should_the_project_deliver'))
    goal.rows=2
    const brief=field('textarea',8000,existing?deskMessage('start.leave_blank_to_keep_the_current_notes'):deskMessage('start.completed_work_known_constraints_and_open_questions'))
    brief.rows=3
    const rows=el('div','st-files')
    const add=btn('link',()=>addRow(true),icon('plus'),deskMessage('library.add_file'))
    const fields=new Map()
    function addRow(focus){
      if(fields.size>=32)return
      const path=field('input',512,deskMessage('start.e_g_docs_notes_md'))
      path.setAttribute('aria-label',deskMessage('start.project_relative_path'))
      const type=select(deskMessage('start.import_mode'),[['reference',deskMessage('start.reference')],['copy',deskMessage('start.copy')]])
      const row=el('div','st-file-input',path,type,compactIcon('close',deskMessage('start.remove_file'),()=>{
        fields.delete(row);row.remove();add.disabled=false
      }))
      fields.set(row,{path,type})
      rows.append(row);add.disabled=fields.size>=32
      if(focus)path.focus()
    }
    if(mode!=='new')addRow(false)
    const body=el('div','st-content',root(),label(deskMessage('settings.project_name'),name),label(deskMessage('start.goal_optional'),goal),label(deskMessage('start.handoff_notes_optional'),brief),
      el('div','st-subhead line',deskMessage('start.project_files'),grow(),add),rows,
      info(deskMessage('start.up_to_32_utf_8_text_files')),
      info(deskMessage('start.references_expire_when_their_source_changes_copies')))
    function edit(){show(modeName[mode],body,home,btn('primary',preview,deskMessage('backups.preview')))}
    function preview(){
      if(!name.value.trim()){name.focus();return error(deskMessage('settings.enter_a_project_name'))}
      const files=[...fields.values()].filter(f=>f.path.value.trim()).map(f=>({path:f.path.value.trim(),mode:f.type.value}))
      const payload={mode,name:name.value.trim(),goal:goal.value.trim(),brief:brief.value.trim(),files}
      if(existing&&!files.length&&!payload.goal&&!payload.brief)return error(deskMessage('start.add_a_goal_handoff_notes_or_files'))
      const owner=projectKey()
      run(deskMessage('start.checking_project_and_files'),()=>api('intake-preview',payload),plan=>{
        if(owner!==projectKey()||!plan.fingerprint)return error(deskMessage('start.check_preview'))
        const summary=el('div','st-content',root(),title(payload.name))
        const count=mode=>plan.files.filter(f=>f.mode===mode).length
        if(plan.files.length)summary.append(info(deskMessage('start.material_scope',{references:count('reference'),copies:count('copy')})))
        for(const [name,value] of [[deskMessage('start.project_goal'),payload.goal],[deskMessage('start.handoff_notes'),payload.brief]]){
          if(value)summary.append(info(name),el('p','',value))
        }
        if(plan.files.length)summary.append(title(deskMessage('start.materials')+plan.files.length),...plan.files.map(f=>fileRow(f)))
        summary.append(...plan.warnings.map(warning),info(existing?deskMessage('start.only_filled_fields_change_previously_imported_files'):deskMessage('start.create_the_board_in_this_folder_no')))
        function apply(){
          if(!currentReview(summary,owner))return
          run(deskMessage('activity.saving'),async()=>{
            await api('intake-apply',{...payload,fingerprint:plan.fingerprint})
            await refresh(false,true,true)
          },()=>{
            const body=el('div','st-content',root(),title(data.goal),info(deskMessage('start.edit_your_first_tasks_now_or_continue')))
            show(existing?deskMessage('start.handoff_materials_updated'):deskMessage('start.project_ready'),body,null,btn('action',close,deskMessage('start.later')),btn('action',adopt,deskMessage('start.take_over_a_conversation')),btn('primary',batch,deskMessage('runs.plan_first_tasks')))
          })
        }
        show(deskMessage('start.review_project_details'),summary,edit,btn('action',edit,deskMessage('context-window.back_to_edit')),btn('primary',apply,existing?deskMessage('start.confirm_save'):deskMessage('start.confirm_creation')))
      })
    }
    edit()
  }
  function read(file){
    const body=el('div','st-content',fileRow(file))
    show(deskMessage('start.preview_materials'),body,null)
    run(deskMessage('start.checking_files'),()=>api('intake-read',{id:file.id}),({preview})=>{
      frame.message.textContent=''
      body.append(el('pre','st-preview',preview||deskMessage('start.empty_file')))
    })
  }
  function undo(){
    if(!takeoverAllowed())return
    const {version}=data.intake
    const body=el('div','st-content',root(),el('p','',deskMessage('start.remove_the_latest_batch_of_imported_references')),
      info(deskMessage('start.the_board_tasks_and_original_files_are')))
    show(deskMessage('start.undo_the_latest_import'),body,null,btn('action',close,deskMessage('shell.cancel')),btn('primary danger',()=>{
      if(version!==data.intake?.version)return error(deskMessage('start.materials_changed_review_them_again_before_undoing'))
      run(deskMessage('start.undoing'),async()=>{
        await api('intake-undo',{version})
        await refresh(false,true,true)
      },()=>{close();notice(deskMessage('start.latest_import_undone'))})
    },deskMessage('start.confirm_undo')))
  }
  function section(){
    const {files=[],goal,brief}=data.intake||{}
    if(!files.length&&!goal&&!brief&&!takeoverAllowed())return el('p','small',deskMessage('start.no_handoff_materials'))
    if(!files.length&&!goal&&!brief)return el('div','line',btn('link',()=>startProject('intake'),icon('plus'),deskMessage('start.add_handoff_materials')))
    const body=el('section','st-intake',el('div','section line',deskMessage('library.handoff_materials'),el('small','',String(files.length)),grow(),
      takeoverAllowed()?btn('link',()=>intake('existing'),icon('plus'),deskMessage('start.add_more')):null))
    if(goal||brief)body.append(el('details','st-instructions',
      el('summary','',el('b','',goal?deskMessage('start.project_goal'):deskMessage('start.handoff_notes')),el('span','',goal||brief)),
      goal?el('p','',goal):null,brief?el('p','',brief):null))
    body.append(...files.map(file=>fileRow(file,()=>read(file))))
    if(takeoverAllowed())body.append(btn('link',undo,icon('history'),deskMessage('start.undo_latest_import')))
    body.append(el('hr',''))
    return body
  }
  // Select templates by context availability. Never copy imported text into task instructions.
  function suggestions(){
    const {goal,brief,files=[]}=data.intake||{}
    const hasContext=brief||files.length
    const tables=files.filter(f=>/\.(csv|tsv)$/i.test(f.path)).length
    return [
      [goal?deskMessage('start.define_project_goals_and_acceptance_criteria'):hasContext?deskMessage('start.review_handoff_materials_and_progress'):deskMessage('start.review_project_structure_and_status'),
        deskMessage('start.review_the_project_goal_deliverables_and_remaining')],
      tables?[deskMessage('start.cross_check_tables_against_the_project_brief'),
        deskMessage('start.review')+tables+deskMessage('start.tables_without_making_changes_check_columns_missing')]:
      [hasContext?deskMessage('start.cross_check_materials_against_project_status'):deskMessage('start.assess_risks_and_validation_options_independently'),
        deskMessage('start.review_project_files_independently_without_making_changes')],
      [deskMessage('start.summarize_initial_findings_and_next_steps'),
        deskMessage('start.compare_the_materials_and_prerequisite_results_without')]
    ]
  }
  const lines=field=>[...new Set(field.value.split('\n').map(s=>s.trim()).filter(Boolean))]
  function batch(){
    if(!takeoverAllowed())return
    if(data.setup)return home()
    const {goal,files=[]}=data.intake||{}
    const count=title(''),cards=el('div','st-cards')
    const limit=select(deskMessage('start.in_progress_task_limit'),[1,2,3].map(n=>[n,deskPlural('count.tasks',n)]))
    limit.value='2'
    const plus=btn('link',()=>add(),icon('plus'),deskMessage('start.add_task'))
    const submit=btn('primary',preview,deskMessage('start.preview_instructions'))
    const body=el('div','st-content',title(data.goal),goal?el('p','st-goal',goal):null,
      info((files.length?deskMessage('start.the')+files.length+deskMessage('start.imported_files_are_for_reference_only'):'')+deskMessage('start.suggested_tasks_are_read_only_by_default')),
      el('div','line st-limit',count,grow(),deskMessage('start.in_progress_task_limit'),limit),
      info(deskMessage('runs.includes_other_in_progress_tasks_in_the')),
      cards,el('div','line',plus,grow(),el('small','',deskMessage('start.up_to_12_tasks'))))
    let serial=0
    const rows=[]
    function selected(){return rows.filter(r=>r.check.checked)}
    function prior(row){return rows.slice(0,rows.indexOf(row)).filter(r=>r.check.checked)}
    function dependencies(row){return prior(row).filter(p=>row.depends.has(p.key)).map(p=>p.key)}
    function describe(r){
      const n=lines(r.paths).length,deps=dependencies(r).length
      r.summary.textContent=deskMessage('start.criteria_and_scope')+(n?n+deskMessage('start.writable_paths'):deskMessage('composer.read_only'))+(deps?' · '+deps+deskMessage('start.dependencies'):'')
    }
    function update(){
      const n=selected().length
      count.textContent=deskMessage('library.selected')+n+' / '+rows.length
      plus.disabled=rows.length>=12
      submit.disabled=!n
      rows.forEach((row,i)=>{
        row.check.setAttribute('aria-label',deskMessage('start.select_task')+deskMessage('library.text',{n:(i+1)}))
        row.name.setAttribute('aria-label',deskMessage('start.task')+(i+1)+deskMessage('start.name'))
        row.details.hidden=row.name.disabled=!row.check.checked
        const choices=prior(row)
        row.options.replaceChildren()
        if(choices.length)row.options.append(info(deskMessage('collab.dependencies')))
        for(const p of choices){
          const c=el('input','')
          c.type='checkbox';c.checked=row.depends.has(p.key)
          c.onchange=()=>{if(c.checked)row.depends.add(p.key);else row.depends.delete(p.key);describe(row)}
          row.options.append(el('label','line',c,p.name.value||deskMessage('start.task_2')+deskMessage('library.text',{n:(rows.indexOf(p)+1)})))
        }
        describe(row)
      })
    }
    function add(name='',acceptance='',needs=[]){
      if(rows.length>=12)return
      const row={key:'task'+(++serial),depends:new Set(needs),check:el('input',''),
        name:field('input',120,deskMessage('start.task_name'),name),summary:el('summary',''),
        acceptance:field('textarea',1000,deskMessage('start.how_will_you_verify_completion'),acceptance),
        paths:field('textarea',8208,deskMessage('start.leave_blank_for_read_only_with_no')),options:el('div','st-deps')}
      row.check.type='checkbox';row.check.checked=true
      row.acceptance.rows=3;row.paths.rows=2
      row.details=el('details','',row.summary,label(deskMessage('start.acceptance_criteria'),row.acceptance),label(deskMessage('start.write_scope'),row.paths),row.options)
      row.details.open=rows.length===0||!name
      const remove=compactIcon('trash',deskMessage('start.delete_suggestion'),()=>{
        rows.splice(rows.indexOf(row),1)
        node.remove()
        update()
      })
      const node=el('div','st-card',el('div','line',row.check,row.name,remove),row.details)
      row.check.onchange=row.name.oninput=update
      row.paths.oninput=()=>describe(row)
      rows.push(row);cards.append(node)
      if(!name){update();row.name.focus()}
    }
    suggestions().forEach(([name,acceptance],i)=>add(name,acceptance,i===2?rows.map(r=>r.key):[]))
    update()
    function edit(){show(deskMessage('runs.plan_first_tasks'),body,home,submit)}
    function preview(){
      const items=[]
      for(const row of selected()){
        const title=row.name.value.trim(),acceptance=row.acceptance.value.trim(),paths=lines(row.paths)
        if(!title){row.name.focus();return error(deskMessage('start.name_each_selected_task'))}
        if(!acceptance){row.details.open=true;row.acceptance.focus();return error(deskMessage('start.enter_acceptance_criteria'))}
        if(paths.length>16||paths.some(p=>p.length>512)){
          row.details.open=true;row.paths.focus()
          return error(deskMessage('start.up_to_16_writable_paths_per_task'))
        }
        items.push({key:row.key,title,acceptance,paths,depends:dependencies(row)})
      }
      const request={items,limit:Number(limit.value)}
      run(deskMessage('start.checking_dependencies_and_write_scope'),()=>api('batch-preview',request),plan=>review(request,plan,edit))
    }
    edit()
  }
  function review(request,plan,edit){
    const owner=projectKey()
    const {items,warnings,fingerprint}=plan
    const body=el('div','st-content',root(),title(items.length+deskMessage('start.tasks_in_progress_task_limit')+request.limit),
      info((data.instructions?deskMessage('start.agents_md_found'):deskMessage('start.no_agents_md_at_project_root'))+' · '+(data.repository?deskMessage('start.git_workspace'):deskMessage('start.local_folder'))),
      info(modelSummary(plan.workerDefault)),
      info(deskMessage('start.save_only_creates_pending_tasks_a_trial')),
      ...warnings.map(warning))
    for(const [index,item] of items.entries()){
      const names=item.depends.map(k=>items.find(t=>t.key===k)?.title||k)
      const summary=el('div','st-review',el('div','line',title((index+1)+'. '+item.title),grow(),el('small','',item.key)),
        info(item.paths.length?deskMessage('start.write_scope_2')+item.paths.join(', '):deskMessage('start.this_turn_and_quota_retries_are_read')),
        names.length?info(deskMessage('start.dependencies_2')+names.join(', ')):null,
        ...item.blocked.map(reason=>warning(deskContext.systemText(reason))),el('pre','st-preview',item.prompt))
      body.append(summary)
    }
    function create(launch){
      if(!currentReview(body,owner)||!takeoverAllowed()||launch!=='save'&&dispatchOff())return
      run(deskMessage('start.saving_plan'),()=>api('batch-create',{...request,fingerprint,launch}),async result=>{
        close()
        await refresh(false,true,true)
        if(!data)return
        switchTo('tasks',true)
        notice(deskMessage('start.saved')+result.tasks.length+deskMessage('environment.tasks')+({save:'',first:deskMessage('start.first_trial_scheduled'),all:deskMessage('start.scheduled_to_start')})[launch])
      })
    }
    show(deskMessage('start.review_full_instructions'),body,edit,btn('action',()=>create('save'),deskMessage('runs.save_only')),
      ...(dispatchOff()?[]:[btn('action',()=>create('first'),deskMessage('start.try_the_first_task')),btn('primary',()=>create('all'),deskMessage('start.start_all'))]))
  }
  return {section,history(taskId){if(takeoverAllowed()&&!box.open)adoptionHistory(close,undefined,taskId)},start(step){
    if(!setupAllowed()||box.open)return
    if(step==='batch'&&!data.setup)batch()
    else if(step==='intake'&&!data.setup&&data.canIntake!==false)intake('existing')
    else home()
  }}
})()
function startProject(step='home'){projectStart.start(step)}
function intakeSection(){return projectStart.section()}
