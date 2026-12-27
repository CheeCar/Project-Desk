'use strict'

// The catalog belongs to a single open conversation. Only per-thread drafts
// and attachments survive rebuilding a chat in this tab.
const deskComposer=(()=>{
  const images=['image/png','image/jpeg','image/webp']
  const formatsByExt=new Map([['jpg','image/jpeg'],['jpeg','image/jpeg'],['png','image/png'],['webp','image/webp']])
  let idleOnly
  deskOnLanguage(()=>{
    idleOnly=deskMessage('composer.attachments_and_model_options_require_an_idle')
  })
  const maxBytes=512*1024*1024,maxMetadata=200*1024
  let overSize,overMetadata,inaccessible,efforts,errors
  deskOnLanguage(()=>{
    overSize=deskMessage('composer.attachments_exceed_512_mib_send_smaller_batches')
    overMetadata=deskMessage('composer.message_and_attachment_metadata_exceed_200_kib')
    inaccessible=deskMessage('composer.cannot_read_an_attachment_check_the_file')
    efforts=new Map([
      ['none',deskMessage('composer.none')],['minimal',deskMessage('composer.minimal')],['low',deskMessage('composer.low')],
      ['medium',deskMessage('composer.medium')],['high',deskMessage('composer.high')],['xhigh',deskMessage('composer.extra_high')],
      ['max','Max'],['ultra','Ultra'],['persistent','Persistent']
    ])
    errors=new Map([
      [sourceText('composer.keep_manual'),deskMessage('composer.keep_manual')],
      [sourceText('composer.the_attachment_contents_or_length_changed_select'),deskMessage('composer.the_attachment_contents_or_length_changed_select')],
      [sourceText('composer.the_local_attachment_folder_or_files_changed'),deskMessage('composer.the_local_attachment_folder_or_files_changed')],
      [sourceText('composer.choose_a_plain_filename_without_hidden_characters'),deskMessage('composer.choose_a_plain_filename_without_hidden_characters')],
      [sourceText('composer.not_enough_local_space_the_attachments_were'),deskMessage('composer.not_enough_local_space_the_attachments_were')],
      [sourceText('composer.other_uploads_are_in_progress_try_again'),deskMessage('composer.other_uploads_are_in_progress_try_again')],
      [sourceText('composer.attachments_exceed_512_mib_send_smaller_batches_2'),deskMessage('composer.attachments_exceed_512_mib_send_smaller_batches_2')],
      [sourceText('composer.the_desktop_controls_this_thread_the_review'),deskMessage('composer.the_desktop_controls_this_thread_the_review')],
      [sourceText('composer.this_thread_does_not_support_live_approval'),deskMessage('composer.this_thread_does_not_support_live_approval')],
      [sourceText('composer.this_thread_cannot_switch_approval_modes_nothing'),deskMessage('composer.this_thread_cannot_switch_approval_modes_nothing')],
      [sourceText('composer.the_desktop_controls_this_thread_nothing_was'),deskMessage('composer.the_desktop_controls_this_thread_nothing_was')],
      [sourceText('composer.live_options_are_unavailable_nothing_was_queued'),deskMessage('composer.live_options_are_unavailable_nothing_was_queued')],
      [sourceText('composer.choose_an_image_capable_model_or_remove_2'),deskMessage('composer.choose_an_image_capable_model_or_remove_2')],
      [sourceText('context_window.select_a_reasoning_effort_supported_by_this'),deskMessage('composer.choose_a_reasoning_effort_supported_by_this')],
      [sourceText('context_window.refresh_the_catalog_and_select_an_available'),deskMessage('composer.could_not_verify_the_thread_model_refresh')],
      [sourceText('composer.could_not_verify_the_thread_s_provider'),deskMessage('composer.could_not_verify_the_thread_s_provider')],
      [sourceText('composer.the_provider_changed_refresh_and_select_again'),deskMessage('composer.the_provider_changed_refresh_and_select_again')],
      [sourceText('composer.refresh_the_thread_s_models_and_select'),deskMessage('composer.refresh_the_thread_s_models_and_select')],
      [sourceText('composer.invalid_image_format_or_dimensions_check_the'),deskMessage('composer.invalid_image_format_or_dimensions_check_the')],
      [sourceText('composer.images_must_be_at_most_24_mp'),deskMessage('composer.images_must_be_at_most_24_mp')],
      [sourceText('composer.the_thread_or_queue_changed_refresh_and'),deskMessage('composer.the_thread_or_queue_changed_refresh_and')]
    ])
  })
  function failure(message){
    const en=[overSize,overMetadata,inaccessible].includes(message)?message:errors.get(message)||deskMessage('composer.check_before_resending')
    return deskMessage('composer.draft_kept',{reason:en})
  }

  function fileInfo(file){
    const name=file.name
    const plain=typeof name==='string'?name.normalize('NFKC'):''
    if(!plain||plain!==plain.trim()||[...name].length>255||plain==='.'||plain==='..'||/[\/\\:\p{Cc}\p{Cs}\p{Cf}\p{Zl}\p{Zp}]/u.test(plain))
      throw Error(deskMessage('composer.use_a_plain_filename_without_paths_or'))
    if(!Number.isSafeInteger(file.size)||file.size<0)throw Error(inaccessible)
    const mime=(file.type||'').toLowerCase()
    const ext=name.includes('.')?name.split('.').at(-1).toLowerCase():''
    const text=mime.startsWith('text/')||/^application\/(?:[\w.+-]+\+)?(?:json|xml|javascript|yaml|toml|x-sh|x-python-code)$/.test(mime)||
      /^(txt|md|csv|tsv|jsonl?|ya?ml|toml|xml|html|css|jsx?|tsx?|py|log)$/.test(ext)
    const document=/^(pdf|docx?|xlsx?|pptx?|od[tps]|pages|numbers|key|zip|7z|rar|tar|gz|bz2|xz)$/.test(ext)
    const type=document?'file':images.includes(mime)?mime:formatsByExt.get(ext)||(text?'text':'file')
    if(!file.size&&images.includes(type))throw Error(deskMessage('composer.the_image_is_empty_choose_another_image'))
    return {name,type,size:file.size,file}
  }
  const descriptor=({name,type,size})=>({name,type,size})
  const sizeOf=files=>files.reduce((n,f)=>n+f.size,0)
  const binary=files=>files.some(f=>f.data===undefined)
  // These thresholds only select the old inline format. A mixed batch uses
  // a single binary request with the original File objects in selection order.
  function inline(files){
    return files.length<=4&&files.every(f=>f.type!=='file'&&f.size>0)&&sizeOf(files)<=3*1024*1024&&
      sizeOf(files.filter(f=>f.type==='text'))<=64*1024
  }
  function metadata(value){
    const bytes=new TextEncoder().encode(JSON.stringify(value))
    if(bytes.byteLength>maxMetadata)throw Error(overMetadata)
    return bytes
  }
  function uploadBody(request,files){
    const parts=request.composer?.attachments
    if(request.op!=='send'||!Array.isArray(parts)||!files.length||files.length!==parts.length||
       files.some((file,i)=>!(file instanceof Blob)||file.size!==parts[i].size||file.name!==parts[i].name))
      throw Error(inaccessible)
    if(sizeOf(files)>maxBytes)throw Error(overSize)
    const header=metadata({...request,composer:{...request.composer,attachments:parts.map(descriptor)}})
    const length=new Uint8Array(4)
    new DataView(length.buffer).setUint32(0,header.byteLength,false)
    return new Blob([length,header,...files],{type:'application/octet-stream'})
  }
  async function readFile(info){
    const {file}=info
    const bytes=new Uint8Array(await file.arrayBuffer())
    if(bytes.length!==info.size)throw Error()
    if(info.type==='text'){
      try{
        const content=new TextDecoder('utf-8',{fatal:true}).decode(bytes)
        if(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(content))return {...info,type:'file'}
      }catch{return {...info,type:'file'}}
    }
    // Encode in multiples of three, keeping each argument list small.
    let data=''
    for(let i=0;i<bytes.length;i+=24576)data+=btoa(String.fromCharCode(...bytes.subarray(i,i+24576)))
    return {...info,data}
  }
  // Only a deliberate star action writes a preference. The overview route
  // identifies the project. Never persist drafts, thread IDs, or credentials.
  const favoritesKey=provider=>'favorite-models:'+location.pathname+':'+provider
  function favorites(provider){
    try{
      const ids=JSON.parse(localStorage.getItem(favoritesKey(provider)))
      if(Array.isArray(ids))return new Set(ids.filter(id=>typeof id==='string'&&id))
    }catch{}
    return new Set()
  }
  function modelTools(w,state,controls){
    const readOnly=!!w.resolved&&!w.archived
    // History shows the thread's actual settings, never an unsent draft.
    if(readOnly)state={}
    let title,thinking,keep,keepLevel,unknown
    function labelsForLanguage(){
      title=deskMessage(readOnly?'composer.model_and_reasoning_effort':'composer.model_next')
      thinking=deskMessage('composer.thinking')
      keep=deskMessage('composer.keep_model');keepLevel=deskMessage('composer.keep_effort')
      unknown=deskMessage('composer.provider_unknown')
    }
    labelsForLanguage()
    const name=el('bdi','compose-name'),level=el('bdi','compose-level')
    const trigger=btn('compose-picker',()=>toggle(false),name,icon('down'))
    trigger.setAttribute('aria-haspopup','dialog')
    trigger.setAttribute('aria-expanded','false')
    const note=el('div','compose-note')
    const retry=btn('compose-retry',()=>{invalidate();controls();trigger.focus()},icon('refresh'),deskMessage('composer.retry_models'))
    const reset=btn('compose-reset',()=>choose(''),icon('composeUndo'),deskMessage('composer.keep_original_model_and_effort'))
    const recover=btn('compose-recover',()=>choose(''),icon('composeUndo'))
    recover.title=reset.textContent;recover.setAttribute('aria-label',recover.title)
    const currentValue=el('bdi','compose-current-value'),nextValue=el('bdi','compose-next-value')
    const follow=btn('compose-follow',()=>choose(''),icon('composeUndo'),deskMessage('composer.use_thread_settings'))
    const comparison=el('div','compose-comparison',
      el('span','',deskMessage('composer.thread'),currentValue),
      el('span','',deskMessage('composer.next_send'),nextValue),follow)
    comparison.setAttribute('aria-live','polite')
    const provider=el('bdi','compose-provider')
    const find=btn('compose-find',()=>startSearch(),icon('search'))
    find.title=deskMessage('composer.search_models')
    find.setAttribute('aria-label',find.title)
    const origin=el('span','compose-origin',deskMessage('composer.thread_provider'))
    const source=el('div','compose-source',origin,provider,find)
    source.title=deskMessage('composer.only_models_from_this_thread_s_provider')
    const more=btn('compose-thinking',()=>toggle(true),level,icon('down'))
    more.setAttribute('aria-expanded','false')
    more.setAttribute('aria-haspopup','dialog')
    const choices=el('div','compose-choices')
    const search=el('input','compose-search')
    search.type='search';search.autocomplete='off';search.spellcheck=false
    search.placeholder=deskMessage('composer.search_models')
    search.setAttribute('aria-label',search.placeholder)
    const clear=btn('compose-clear',()=>startSearch(),icon('close'))
    clear.title=deskMessage('composer.clear_search')
    clear.setAttribute('aria-label',clear.title)
    const filter=el('div','compose-filter',icon('search'),search,clear)
    const rows=el('div','compose-models',source,filter,choices,note,retry,reset)
    const setup=btn('link compose-setup',()=>{
      if(data.settings?.canEdit===true){close(true);deskEnvironment.conditions({thread:w.id,revision:w.revision})}
    },deskMessage('conditions.title'))
    if(typeof data!=='undefined'&&data.settings?.canEdit===true)rows.append(setup)
    const options=el('div','compose-options')
    const inherit=btn('compose-inherit',()=>setLevel(''),icon('composeUndo'))
    const availability=el('small','compose-availability',deskMessage('composer.effort_depends_on_plan_and_provider'))
    const sub=el('div','compose-sub',el('strong','compose-heading',thinking),options,inherit,availability)
    sub.setAttribute('role','group');sub.setAttribute('aria-label',thinking)
    const panel=el('div','compose-pop',rows,sub)
    panel.setAttribute('role','dialog');panel.setAttribute('aria-label',title)
    panel.hidden=sub.hidden=true
    let snapshot=null,catalog=null,loading=false,failed=false,sequence=0,previous='',steps=[]
    let labels=new Map(),modelButtons=[],effortButtons=[]
    let anchor=trigger
    function close(focus=false){
      panel.hidden=sub.hidden=true;rows.hidden=false
      trigger.setAttribute('aria-expanded','false')
      more.setAttribute('aria-expanded','false')
      if(focus)anchor.focus()
    }
    function align(){
      if(panel.hidden)return
      const area=trigger.parentElement.getBoundingClientRect()
      const width=panel.getBoundingClientRect().width
      const left=Math.max(0,Math.min(anchor.getBoundingClientRect().left-area.left,area.width-width))
      panel.style.left=left+'px'
      rows.style.maxHeight=sub.style.maxHeight=Math.max(0,Math.min(440,area.top-detail.getBoundingClientRect().top-14))+'px'
    }
    function dismiss(event){
      if(panel.hidden)return false
      if(event.key==='Escape'){
        if(!event.isComposing&&event.keyCode!==229)close(true)
        return true
      }
      if(!panel.contains(event.target)&&!anchor.contains(event.target))close()
      return false
    }
    function startSearch(text=''){
      if(choices.hidden||panel.hidden||rows.hidden)return
      filter.hidden=false;find.hidden=true
      search.value=text;renderModels();search.focus()
    }
    function toggle(levels){
      const target=levels?more:trigger
      if(target.disabled||target.hidden||trigger.disabled)return
      if(!panel.hidden&&target===anchor)return close(true)
      anchor=target
      rows.hidden=levels;sub.hidden=!levels;panel.hidden=false
      panel.setAttribute('aria-label',levels?thinking:title)
      trigger.setAttribute('aria-expanded',String(!levels))
      more.setAttribute('aria-expanded',String(levels))
      search.value=''
      filter.hidden=choices.hidden||labels.size<8
      find.hidden=choices.hidden||!filter.hidden
      renderModels()
      align()
      if(levels)(effortButtons.find(b=>b.getAttribute('aria-pressed')==='true')||effortButtons[0])?.focus()
      else if(!retry.hidden)retry.focus()
      else if(!filter.hidden)search.focus()
      else (modelButtons.find(b=>b.getAttribute('aria-pressed')==='true')||modelButtons[0])?.focus()
    }
    panel.onkeydown=e=>{
      if(e.isComposing||e.keyCode===229||e.ctrlKey||e.metaKey||e.altKey)return
      const key=e.key,inSub=sub.contains(e.target)
      if(e.target===search&&key==='Enter'){
        e.preventDefault()
        if(!e.repeat&&modelButtons.length)modelButtons[0].click()
        return
      }
      if(!inSub&&e.target!==search&&!choices.hidden&&key.length===1&&key!==' '){
        e.preventDefault();e.stopPropagation();startSearch(key==='/'?'':key);return
      }
      if(!['ArrowDown','ArrowUp','Home','End'].includes(key)||e.target===search&&['Home','End'].includes(key))return
      const nodes=(inSub?effortButtons:[...modelButtons,reset]).filter(n=>!n.hidden&&!n.disabled)
      if(!nodes.length)return
      e.preventDefault()
      const index=nodes.indexOf(e.target)
      const i=key==='Home'?0:key==='End'?nodes.length-1:key==='ArrowDown'?(index+1)%nodes.length:
        index<1?nodes.length-1:index-1
      nodes[i].focus()
    }
    function invalidate(settings=snapshot){
      snapshot=settings
      sequence++;previous=''
      catalog=null;failed=loading=false
      close()
    }
    async function fetchModels(){
      const id=++sequence
      loading=true
      try{
        const result=await api('composer-models',{thread:w.id,revision:w.revision})
        if(id!==sequence||!panel.isConnected)return
        if(!Array.isArray(result.models)||(result.thread!==undefined&&result.thread!==w.id)||
            (result.revision!==undefined&&result.revision!==w.revision))throw Error()
        const provider=typeof result.provider==='string'&&result.provider.trim()?result.provider:null
        const unique=new Map()
        if(provider)for(const model of result.models){
          if(!model?.id||!Array.isArray(model.efforts)||model.provider&&model.provider!==provider)throw Error()
          const existing=unique.get(model.id)
          if(existing&&(existing.name!==model.name||existing.image!==model.image||
            JSON.stringify(existing.efforts)!==JSON.stringify(model.efforts)))throw Error()
          unique.set(model.id,model)
        }
        catalog={...result,provider,models:[...unique.values()]}
      }catch{
        if(id===sequence)failed=true
      }finally{
        if(id===sequence){loading=false;if(panel.isConnected)controls()}
      }
    }
    function choose(id){
      if(readOnly||!trigger.isConnected||id&&(trigger.disabled||panel.hidden||rows.hidden||!labels.has(id)))return
      const prior=state.effort
      const supported=catalog?.models.find(m=>m.id===id)?.efforts||[]
      state.provider=id?catalog.provider:''
      state.model=id;state.effort=id&&supported.includes(prior)?prior:''
      controls()
      close(true)
      if(id&&prior&&!state.effort)notice(deskMessage('composer.effort_reset'))
    }
    function setLevel(value){
      if(readOnly||!more.isConnected||panel.hidden||sub.hidden||more.disabled||value&&!steps.includes(value)||!catalog?.provider)return
      state.provider=state.model||value?catalog.provider:''
      state.effort=value
      controls()
      close(true)
    }
    function option(cls,label,active,select){
      const button=btn(cls,select,el('span','',el('bdi','',label)),active?icon('composeCheck'):null)
      button.setAttribute('aria-pressed',String(active))
      button.title=label
      return button
    }
    function renderModels(focusId){
      let focusStar
      modelButtons=[]
      choices.replaceChildren()
      if(choices.hidden)return
      const {provider:id,currentModel}=catalog
      const groupName=provider.textContent
      const query=(search.value||'').trim().toLowerCase()
      const chosen=state.model||currentModel
      clear.hidden=!search.value
      const pinned=favorites(id)
      function group(title,ids){
        if(!ids.length)return
        const section=el('div','compose-group',title?el('div','compose-caption',title):null)
        for(const slug of ids){
          const model=labels.get(slug)
          const button=option('compose-choice',model,slug===chosen,()=>{
            if(button.isConnected&&catalog?.provider===id)choose(slug)
          })
          const active=pinned.has(slug)
          const star=btn('compose-star',()=>{
            if(trigger.disabled||panel.hidden||rows.hidden||!star.isConnected||catalog?.provider!==id)return
            const current=favorites(id)
            if(active)current.delete(slug)
            else current.add(slug)
            try{localStorage.setItem(favoritesKey(id),JSON.stringify([...current]))}
            catch{return notice(deskMessage('composer.favorite_failed'))}
            renderModels(slug)
          },icon('star'))
          star.title=deskMessage(active?'composer.favorite_remove':'composer.favorite_add',{model})
          star.setAttribute('aria-label',star.title);star.setAttribute('aria-pressed',String(active))
          modelButtons.push(button);section.append(el('div','compose-model-row',button,star))
          if(focusId===slug)focusStar=star
        }
        choices.append(section)
      }
      const matches=[...labels.keys()].filter(id=>[labels.get(id),id,groupName].some(x=>x.toLowerCase().includes(query)))
      const preferred=matches.filter(slug=>pinned.has(slug))
      group(deskMessage('composer.favorites'),preferred)
      group(preferred.length?deskMessage('composer.other_models'):'',matches.filter(slug=>!pinned.has(slug)))
      if(!matches.length)choices.append(el('div','compose-note',deskMessage('composer.no_matching_models')))
      choices.scrollTop=0
      focusStar?.focus()
    }
    search.oninput=()=>renderModels()
    function sync(idle,sending,readable){
      const inspect=readOnly&&readable
      if((idle||inspect)&&!catalog&&!loading&&!failed)fetchModels()
      // A desktop-owned turn has no live-send ticket. Its read-only settings
      // can still label the disabled picker without granting control.
      const source=catalog||snapshot
      const models=catalog?.models||[],id=source?.provider
      const current=source?.currentModel
      const custom=!!(state.model||state.effort)
      const drift=!!catalog&&custom&&state.provider!==id
      const selected=models.find(m=>m.id===(state.model||current))
      const available=selected?.efforts||[]
      const invalid=drift||!!(state.model&&!selected||state.effort&&!available.includes(state.effort))
      const changedModel=!!state.model&&state.model!==current
      const changed=!!catalog&&!invalid&&(changedModel||!!state.effort&&state.effort!==catalog.currentEffort)
      trigger.disabled=(!idle&&!inspect)||loading||invalid&&!failed
      more.disabled=trigger.disabled||readOnly||!available.length
      comparison.hidden=!changed
      follow.disabled=sending
      recover.hidden=!custom||sending||changed||idle&&!invalid
      if(trigger.disabled&&!panel.hidden)close()
      const key=JSON.stringify([sequence,loading,failed,!!catalog,state.provider,state.model,state.effort])
      if(key!==previous){
        previous=key
        const group=id||unknown
        const names=new Set(),duplicates=new Set()
        for(const m of models){if(names.has(m.name))duplicates.add(m.name);names.add(m.name)}
        labels=new Map(models.map(m=>[m.id,duplicates.has(m.name)?m.name+' · '+m.id:m.name]))
        const text=drift?state.model||keep:selected?labels.get(selected.id):state.model||current||(readOnly?deskMessage('composer.unknown_model'):keep)
        steps=drift?[]:available
        // Thread settings and an unsent override have different lifetimes.
        // Only an explicit effort applies to a different model.
        const reported=source?.currentEffort
        const actual=state.effort||(!changedModel&&reported)
        const effort=actual?efforts.get(actual)||actual:readOnly?deskMessage('composer.unknown_effort'):
          changedModel?deskMessage('composer.effort_default'):keepLevel
        name.textContent=text
        level.textContent=effort
        more.title=[thinking,deskMessage('composer.next_send_2'),effort].join(' · ')
        more.setAttribute('aria-label',more.title)
        inherit.hidden=!state.effort
        inherit.replaceChildren(icon('composeUndo'),deskMessage(changedModel?'context-window.model_default':'composer.use_inherited_effort'))
        if(changed){
          const original=labels.get(current)||current||deskMessage('composer.unknown_model')
          currentValue.textContent=[changedModel&&original,efforts.get(reported)||reported||deskMessage('composer.unknown_effort')].filter(Boolean).join(' · ')
          nextValue.textContent=[changedModel&&text,state.effort&&effort].filter(Boolean).join(' · ')
          currentValue.title=currentValue.textContent
          nextValue.title=nextValue.textContent
        }
        provider.textContent=id==='openai'?'OpenAI':group
        choices.hidden=readOnly||!models.length
        filter.hidden=choices.hidden||models.length<8
        find.hidden=choices.hidden||!filter.hidden
        reset.hidden=!custom;reset.disabled=readOnly||!custom
        more.hidden=readOnly||!steps.length
        retry.hidden=readOnly?!failed:!!models.length
        note.hidden=!readOnly&&!!steps.length
        note.textContent=readOnly?text+' · '+effort+deskMessage('composer.reopen_to_adjust'):
          failed?deskMessage('composer.models_unavailable_keeping_thread_settings'):
          !id?deskMessage('composer.unknown_provider_keeping_thread_settings'):
          !models.length?id+deskMessage('composer.has_no_model_list_keeping_thread_settings'):
          selected?deskMessage('composer.no_adjustable_effort'):deskMessage('composer.choose_a_model_to_see_its_effort')
        effortButtons=readOnly?[]:steps.map(value=>option('compose-effort',efforts.get(value)||value,actual===value,()=>setLevel(value)))
        options.replaceChildren(...effortButtons)
        renderModels()
        align()
      }
      const reason=loading?deskMessage('composer.loading_models'):!idle&&!inspect?idleOnly:
        drift?deskMessage('composer.provider_changed_reset_and_select_again'):invalid?deskMessage('composer.reset_and_select_a_supported_model_or'):''
      const description=[title,id||unknown,name.textContent,level.textContent,changed&&deskMessage('composer.thread')+currentValue.textContent,
        reason||(!note.hidden&&note.textContent)].filter(Boolean).join(' · ')
      trigger.title=description
      trigger.setAttribute('aria-label',description)
      return {selected,invalid,drift,ready:!!catalog,failed}
    }
    function localize(){
      labelsForLanguage()
      previous=''
      setup.textContent=deskMessage('conditions.title')
      deskButtonTitle(find,'composer.search_models')
      deskButtonTitle(clear,'composer.clear_search')
      deskButtonTitle(recover,'composer.keep_original_model_and_effort')
      origin.textContent=deskMessage('composer.thread_provider')
      source.title=deskMessage('composer.only_models_from_this_thread_s_provider')
      search.placeholder=find.title;search.setAttribute('aria-label',find.title)
      retry.lastChild.nodeValue=deskMessage('composer.retry_models')
      reset.lastChild.nodeValue=recover.title
      comparison.firstChild.firstChild.nodeValue=deskMessage('composer.thread')
      comparison.children[1].firstChild.nodeValue=deskMessage('composer.next_send')
      follow.lastChild.nodeValue=deskMessage('composer.use_thread_settings')
      sub.querySelector('strong').textContent=thinking
      sub.setAttribute('aria-label',thinking)
      panel.setAttribute('aria-label',sub.hidden?title:thinking)
      availability.textContent=deskMessage('composer.effort_depends_on_plan_and_provider')
    }
    return {trigger,more,panel,recover,comparison,sync,invalidate,dismiss,align,localize,provider:()=>catalog?.provider}
  }
  // This is a draft preference for the next live send. The server's reported
  // reviewer is informational and must never become a draft selection.
  function reviewTools(w,state,controls,canReview){
    const title=deskMessage('composer.approval_mode')
    const labels=new Map([['',deskMessage('composer.use_thread_settings_2')],['user',deskMessage('composer.ask_for_approval')],
      ['auto_review',deskMessage('composer.approve_for_me')]])
    const label=el('span','compose-review-label')
    const compact=el('span','compose-review-compact')
    const trigger=btn('compose-review',toggle,icon('shield'),label,compact,icon('down'))
    trigger.setAttribute('aria-haspopup','dialog')
    trigger.setAttribute('aria-expanded','false')
    const actual=el('small','compose-review-actual'),preference=el('small','compose-review-preference')
    const evidence=el('small','compose-review-evidence')
    const prior=el('span','compose-review-prior'),next=el('span','compose-review-next')
    const reset=btn('compose-follow compose-review-reset',()=>{
      if(reset.disabled||!state.reviewer)return
      state.reviewer='';close();controls();trigger.focus()
    },icon('composeUndo'),deskMessage('composer.use_thread_settings'))
    reset.setAttribute('aria-label',deskMessage('composer.use_thread_approval_settings'))
    const comparison=el('div','compose-comparison compose-review-comparison',prior,next,reset)
    comparison.setAttribute('aria-live','polite')
    const choices=new Map()
    for(const [value,name] of labels){
      const choice=btn('compose-review-choice',()=>{
        if(panel.hidden||trigger.disabled||!canReview())return
        state.reviewer=value
        close(true);controls()
      },name,icon('composeCheck'))
      choices.set(value,choice)
    }
    const restriction=el('div','compose-review-note',deskMessage('composer.this_thread_may_stay_read_only_changing'))
    const panel=el('div','compose-review-pop',
      el('strong','',title),actual,evidence,restriction,
      el('div','compose-review-note',deskMessage('composer.host_approval')),
      preference,...choices.values(),
      el('div','compose-review-access',deskMessage('composer.full_access'),
        link(w.id,deskMessage('composer.set_in_main_window'),'link')))
    panel.hidden=true
    panel.setAttribute('role','dialog')
    panel.setAttribute('aria-label',title)
    panel.onkeydown=e=>{
      if(e.isComposing||e.keyCode===229||e.ctrlKey||e.altKey||e.metaKey)return
      const buttons=[...choices.values()],i=buttons.indexOf(e.target)
      if(i<0||!['Home','End','ArrowUp','ArrowDown'].includes(e.key))return
      e.preventDefault()
      buttons[e.key==='Home'?0:e.key==='End'?buttons.length-1:
        (i+(e.key==='ArrowUp'?-1:1)+buttons.length)%buttons.length].focus()
    }
    function close(focus=false){
      panel.hidden=true;trigger.setAttribute('aria-expanded','false')
      if(focus)trigger.focus()
    }
    function align(){
      if(panel.hidden)return
      const area=trigger.parentElement.getBoundingClientRect()
      const left=trigger.getBoundingClientRect().left-area.left
      panel.style.left=Math.max(0,Math.min(left,area.width-panel.getBoundingClientRect().width))+'px'
      panel.style.maxHeight=Math.max(0,area.top-detail.getBoundingClientRect().top-14)+'px'
    }
    function toggle(){
      if(!panel.hidden)return close()
      if(trigger.disabled||!canReview())return
      panel.hidden=false;trigger.setAttribute('aria-expanded','true')
      align()
      choices.get(state.reviewer)?.focus()
    }
    function dismiss(event){
      if(panel.hidden)return false
      if(event.key==='Escape'){
        if(!event.isComposing&&event.keyCode!==229)close(true)
        return true
      }
      if(!panel.contains(event.target)&&!trigger.contains(event.target))close()
      return false
    }
    function sync(run,recorded,sending){
      const allowed=canReview()
      const reason=data?.settings?.canEdit!==true?
        deskMessage('composer.only_the_coordinator_can_change_the_approval'):
        deskMessage('composer.changing_the_approval_mode_requires_an_idle')
      trigger.disabled=!allowed
      if(!allowed&&!panel.hidden)close()
      const queued=recorded?.queued&&!run?.active
      const readOnly=run?.active?run.sandboxType==='readOnly':!queued&&
        (recorded?.readOnly||(!recorded?.reviewer&&run?.sandboxType==='readOnly'&&run.status!=='lost'))
      restriction.hidden=!readOnly
      trigger.classList.toggle('compose-review-limited',!!readOnly)
      const liveSetting=run?.active&&['resume','settings'].includes(run.reviewerSource)
      const value=queued?null:run?.active?run.reviewer:recorded?.reviewer||
        (!recorded?.readOnly&&!run?.reviewerSource&&run?.status!=='lost'?run?.reviewer:null)
      const reported=value==='user'||value==='auto_review'?labels.get(value):''
      const access=[readOnly&&deskMessage('composer.read_only'),reported].filter(Boolean).join(' · ')
      const observation=recorded?.evidence
      const heading=liveSetting?deskMessage(run.reviewerSource==='resume'?'composer.at_resume':'composer.at_update'):
        run?.active?deskMessage('composer.this_turn'):recorded?.incomplete?deskMessage('composer.recorded_turn'):deskMessage('composer.last_turn')
      actual.textContent=queued?deskMessage('composer.queue_mode'):heading+(access||deskMessage('composer.approval_unknown'))
      const route=observation?.route==='desktop-queue'?'composer.via_queue':
        observation?.route==='overview-live'?'composer.via_live':'composer.via_native'
      evidence.textContent=observation&&!queued&&!run?.active?[deskMessage(route),
        observation.utc?observation.utc+' UTC':''].filter(Boolean).join(' · '):''
      evidence.hidden=!evidence.textContent
      const choice=labels.get(state.reviewer)
      comparison.hidden=!state.reviewer
      reset.disabled=sending
      prior.textContent=actual.textContent
      prior.hidden=!access
      preference.textContent=deskMessage('composer.next_send_2')
      next.textContent=deskMessage('composer.next_send_3')+choice
      label.textContent=state.reviewer?choice:queued||access?actual.textContent:choice
      compact.textContent=state.reviewer==='user'?deskMessage('composer.manual_short'):
        state.reviewer==='auto_review'?deskMessage('composer.auto_short'):
        readOnly?deskMessage('composer.read_only'):deskMessage('composer.inherit')
      trigger.classList.toggle('compose-review-chosen',!!state.reviewer)
      trigger.title=[title,actual.textContent,evidence.textContent,next.textContent,!allowed&&reason].filter(Boolean).join(' · ')
      trigger.setAttribute('aria-label',trigger.title)
      for(const [value,button] of choices){
        button.disabled=!allowed
        button.setAttribute('aria-pressed',String(value===state.reviewer))
      }
      if(state.reviewer&&!allowed)return reason
      if(!choice)return deskMessage('composer.select_an_approval_mode_again')
      return ''
    }
    return {trigger,panel,comparison,sync,close,dismiss,align}
  }
  function create(w,state,inputBox,withdraw,stop,submit,controls,canReview){
    const tools=modelTools(w,state,controls)
    let review=reviewTools(w,state,controls,canReview)
    const files=el('div','compose-files')
    files.setAttribute('aria-live','polite')
    files.style.maxHeight='min(15dvh, 100px)'
    files.style.overflowY='auto'
    const upload=el('input','compose-upload')
    upload.type='file';upload.hidden=true;upload.multiple=true
    const plus=btn('compose-plus',()=>upload.click(),icon('plus'))
    const attach=deskMessage('composer.attach_files')
    plus.setAttribute('aria-label',attach)
    const actions=el('div','compose-actions',plus,upload,tools.trigger,tools.more,tools.panel,tools.recover,review.trigger,review.panel,grow(),withdraw,stop,submit)
    const row=el('div','compose-row',files,inputBox,tools.comparison,review.comparison,actions)
    let visibleFiles=null,filesDisabled=false
    function redraw(){
      if(row.isConnected)controls()
      else checkChat?.sync?.()
    }
    function showFiles(sending){
      if(visibleFiles===state.files&&filesDisabled===sending)return
      filesDisabled=sending
      if(visibleFiles!==state.files){
        visibleFiles=state.files
        files.replaceChildren(...state.files.map(file=>{
          const remove=btn('compose-remove',()=>{
            state.files=state.files.filter(f=>f!==file)
            controls()
          },icon('close'))
          remove.title=deskMessage('composer.remove')+file.name
          remove.setAttribute('aria-label',remove.title)
          const name=el('bdi','',file.name)
          const chip=el('span','compose-chip',icon(images.includes(file.type)?'composeImage':'file'),name,remove)
          chip.title=file.name+' · '+Math.ceil(file.size/1024)+' KiB'
          return chip
        }))
      }
      for(const b of files.querySelectorAll('button'))b.disabled=sending
    }
    async function add(items){
      if(!items.length)return
      if(plus.disabled)return notice(plus.title)
      let info
      try{
        info=Array.from(items,fileInfo)
        const all=state.files.concat(info)
        if(sizeOf(all)>maxBytes)throw Error(overSize)
        if(!inline(all)||binary(state.files)){
          metadata(all.map(descriptor))
          state.files=all;redraw()
          return
        }
      }catch(e){return notice(e.message)}
      state.reading=true;controls()
      try{
        const batch=await Promise.all(info.map(readFile))
        state.files=state.files.concat(batch)
      }catch{
        notice(inaccessible)
      }finally{state.reading=false;redraw()}
    }
    upload.onchange=()=>{const files=[...upload.files];upload.value='';return add(files)}
    row.ondragover=e=>{
      if(!e.dataTransfer.types.includes('Files'))return
      e.preventDefault()
      e.dataTransfer.dropEffect=plus.disabled?'none':'copy'
      row.classList.toggle('drop-ready',!plus.disabled)
    }
    row.ondragleave=e=>{if(!row.contains(e.relatedTarget))row.classList.remove('drop-ready')}
    row.ondrop=e=>{
      row.classList.remove('drop-ready')
      if(!e.dataTransfer.files.length)return
      e.preventDefault()
      return add(e.dataTransfer.files)
    }
    inputBox.onpaste=e=>{
      const data=e.clipboardData
      const files=data?.files?.length?data.files:Array.from(data?.items||[]).filter(i=>i.kind==='file').map(i=>i.getAsFile()).filter(Boolean)
      if(!files.length)return
      e.preventDefault()
      return add(files)
    }
    function payload(){
      const {model,effort,files}=state
      if(!model&&!effort&&!files.length)return null
      const options={}
      if(model||effort)options.provider=state.provider
      else if(tools.provider())options.provider=tools.provider()
      if(model)options.model=model
      if(effort)options.effort=effort
      const stream=binary(files)
      if(files.length)options.attachments=stream?files.map(descriptor):files.map(({name,type,data})=>({name,type,data}))
      return {composer:options,uploads:stream?files.map(f=>f.file):null}
    }
    function sync(idle,sending,legacy,readable,run,recorded){
      const {ready,failed,selected,invalid,drift}=tools.sync(idle,sending,readable)
      const reviewProblem=review.sync(run,recorded,sending)
      showFiles(sending||!!w.resolved)
      const extra=!!(state.model||state.effort||state.files.length)
      const unavailable=legacy?deskMessage('composer.this_thread_only_supports_queuing_plain_text'):idleOnly
      const hasImages=state.files.some(f=>images.includes(f.type))
      plus.disabled=!idle||state.reading
      plus.title=!idle?unavailable:state.reading?deskMessage('composer.reading'):deskMessage('composer.attach_files_drop_or_paste')
      let problem=''
      if(reviewProblem)problem=reviewProblem
      else if(state.reading)problem=deskMessage('composer.reading_files')
      else if(extra&&!idle)problem=unavailable
      else if(!ready&&(state.model||state.effort||hasImages))
        problem=failed?deskMessage('composer.reload_models_before_sending'):deskMessage('composer.loading_models')
      else if(drift)problem=deskMessage('composer.provider_changed_reset_and_select_again')
      else if(invalid)problem=deskMessage('composer.reset_and_select_a_supported_model_or')
      else if(!selected&&hasImages)
        problem=deskMessage('composer.image_support_unknown_choose_a_model_or')
      else if(selected&&!selected.image&&hasImages)
        problem=deskMessage('composer.choose_an_image_capable_model_or_remove')
      return {blocked:!!problem,hint:problem||(binary(state.files)?
        deskMessage('composer.enter_to_send_shift_enter_for_a'):
        extra||state.reviewer?deskMessage('composer.enter_to_send_live_shift_enter_for'):
        legacy&&!sending?chatSendHint+' · '+unavailable:'')}
    }
    function clear(){
      state.text=state.provider=state.model=state.effort=state.reviewer='';state.files=[]
    }
    return {row,sync,payload,clear,
      localize(){
        plus.setAttribute('aria-label',deskMessage('composer.attach_files'))
        visibleFiles=null
        tools.localize()
        // Rebuild the menu only. The approval choice stays on this draft.
        const next=reviewTools(w,state,controls,canReview)
        for(const key of ['trigger','panel','comparison'])review[key].replaceWith(next[key])
        review=next
      },
      invalidate(settings){tools.invalidate(settings);review.close()},
      dismiss:e=>review.dismiss(e)||tools.dismiss(e),
      align(){tools.align();review.align()}}
  }

  Object.assign(glyphs,{composeImage:'M4 3h16v18H4zM4 17l5-6 4 4 3-3 4 5M16 7a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
    composeCheck:'M5 12l5 5 9-10',composeUndo:'M4 4v6h6M4 10a8 8 0 1 1 2 8'})
  // The visible range must lie entirely inside one assistant message. Reading
  // the range itself also excludes link targets and Markdown hidden by rendering.
  function selection(w,body,inputBox,here,paint){
    let deferred=false
    function selected(){
      if(!here())return null
      const sel=window.getSelection()
      if(!sel||sel.rangeCount!==1||sel.isCollapsed)return null
      const range=sel.getRangeAt(0)
      const node=range.commonAncestorContainer
      const text=(node.nodeType===1?node:node.parentElement)?.closest('.bubble.assistant > .message-text')
      if(!text||!body.contains(text))return null
      const quote=range.toString()
      if(!quote.trim())return null
      return {range,quote,sel}
    }
    function use(side){
      if(side&&!canAsk())return
      const choice=selected()
      if(!choice||toolbar.hidden)return
      const {quote,sel}=choice
      if(!side){
        if(inputBox.disabled)return notice(deskMessage('composer.wait_until_the_draft_is_editable'))
        const draft=inputBox.value
        const value=draft+(draft?'\n\n':'')+quote.replace(/\r\n?/g,'\n').replace(/^/gm,'> ')+'\n\n'
        if(value.length>inputBox.maxLength)return notice(deskMessage('composer.shorten_the_selection_or_draft_to_fit'))
        inputBox.value=value
        inputBox.oninput()
      }
      sel.removeAllRanges()
      hide()
      if(side){
        if(typeof deskSideChat==='undefined')return notice(deskMessage('composer.side_chat_is_unavailable'))
        return deskSideChat.open(w,quote)
      }
      inputBox.focus()
      inputBox.setSelectionRange(inputBox.value.length,inputBox.value.length)
      inputBox.scrollTop=inputBox.scrollHeight
    }
    const canAsk=()=>data?.settings?.canEdit===true&&!projectLocked()&&!dispatchOff()&&!w.transferring
    const toolbar=el('div','quote-actions',
      btn('quote-add',()=>use(false),icon('plus'),deskMessage('composer.add_to_chat')),
      canAsk()?btn('quote-side',()=>use(true),icon('chat'),deskMessage('composer.ask_in_side_chat')):null)
    toolbar.setAttribute('role','group')
    toolbar.setAttribute('aria-label',deskMessage('composer.quote_selection'))
    toolbar.hidden=true
    toolbar.onmousedown=e=>e.preventDefault()
    detail.append(toolbar)
    function hide(){
      toolbar.hidden=true
      if(deferred&&here()){deferred=false;paint()}
    }
    function update(e){
      if(e?.key==='Escape'){
        if(!toolbar.hidden){
          e.stopPropagation()
          window.getSelection()?.removeAllRanges()
          hide()
        }
        return
      }
      const choice=selected()
      if(!choice){hide();return}
      const panel=detail.getBoundingClientRect()
      const viewport=body.getBoundingClientRect()
      const rects=Array.from(choice.range.getClientRects()).filter(r=>r.width&&r.bottom>viewport.top&&r.top<viewport.bottom)
      if(!rects.length){hide();return}
      toolbar.hidden=false
      const first=rects[0],last=rects.at(-1)
      const {width,height}=toolbar.getBoundingClientRect()
      const above=first.top-panel.top-height-7
      const left=(first.left+first.right-width)/2-panel.left
      toolbar.style.left=Math.max(4,Math.min(panel.width-width-4,left))+'px'
      toolbar.style.top=Math.max(4,above>=4?above:Math.min(panel.height-height-4,last.bottom-panel.top+7))+'px'
    }
    // Replacing all message nodes on each live delta would collapse the range
    // between pointer-down and click. Keep controls active and paint on release.
    update.localize=()=>{
      toolbar.setAttribute('aria-label',deskMessage('composer.quote_selection'))
      toolbar.firstElementChild.lastChild.nodeValue=deskMessage('composer.add_to_chat')
      if(toolbar.children[1])toolbar.children[1].lastChild.nodeValue=deskMessage('composer.ask_in_side_chat')
    }
    update.deferPaint=()=>{deferred=!toolbar.hidden&&!!selected();return deferred}
    body.addEventListener('scroll',update)
    return update
  }
  // checkChat is cleared by the panel when switching away from the thread.
  document.addEventListener('selectionchange',()=>checkChat?.selection?.())
  document.addEventListener('pointerdown',e=>checkChat?.dismissPicker?.(e),true)
  document.addEventListener('focusin',e=>checkChat?.dismissPicker?.(e),true)
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape'||e.isComposing||e.keyCode===229||e.repeat||e.target?.closest?.('dialog[open]'))return
    if(checkChat?.dismissPicker?.(e)){e.stopPropagation();return}
    checkChat?.selection?.(e)
  },true)
  window.addEventListener('resize',()=>{checkChat?.selection?.();checkChat?.alignPicker?.()})
  return {create,selection,failure,uploadBody,effortLabel:id=>efforts.get(id)||id}
})()
