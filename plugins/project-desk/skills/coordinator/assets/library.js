// Context keeps its own navigation and scroll position, independent of thread drafts.
const deskLibrary=(()=>{
  const canManage=()=>data?.settings?.canEdit===true&&!projectLocked()
  Object.assign(glyphs,{
    linked:'M11 20H5a2 2 0 0 1-2-2V6q0-2 2-2h5l2 3h7q2 0 2 2v2M13 15h-1a3 3 0 0 0 0 6h2m5 0a3 3 0 0 0 0-6h-2m-4 3h5',
    filter:'M3 6h18M6 12h12M9 18h6', grid:'M3 4h18v16H3zM3 10h18M3 15h18M10 10v10',
    picture:'M3 4h18v16H3zM3 17l5-5 4 4 4-6 5 6M10 8a1 1 0 1 0-2 0 1 1 0 1 0 2 0',
    code:'M8 7l-5 5 5 5m8-10 5 5-5 5M14 4l-4 16', info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.2',
    upload:'M3 15v5h18v-5M12 16V3M7 8l5-5 5 5',folderAdd:'M3 6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2ZM9 14h6m-3-3v6'
  })
  const head=el('div','lib-head'),scroll=el('div','lib-scroll'),bottom=el('div','lib-storage')
  const menu=el('div','lib-menu')
  const floatingPin=el('div','lib-drop lib-floating-pin',icon('pin'),deskMessage('library.drop_here_to_pin_in_all_files'))
  menu.popover='auto'
  const query=el('input','')
  query.type='search';query.placeholder=deskMessage('library.search_files_folders_or_task_ids');query.maxLength=256
  query.setAttribute('aria-label',deskMessage('library.search_files_and_folders'))
  const searchBar=el('div','lib-search',icon('search'),query,compactIcon('close',deskMessage('library.close_file_search'),()=>search(false)))
  searchBar.hidden=true
  const bulk=el('div','lib-bulk-bar')
  bulk.hidden=true
  const shell=el('div','lib-shell',head,searchBar,scroll,bulk,bottom,menu,floatingPin)
  const home={kind:'home'},trash={kind:'trash'}
  const basename=s=>s.split('/').at(-1)
  const dirname=s=>s.split('/').slice(0,-1).join('/')
  const local=(root,path='')=>({kind:'local',root,path})
  const stored=f=>({...f,kind:'stored'})
  const attachment=f=>({...f,kind:'attachment',name:basename(f.path)})
  const imported=f=>({...f,kind:'intake',name:basename(f.path)})
  const ref=f=>f.kind==='local'?local(f.root,f.path):{kind:f.kind,id:f.id}
  const keyOf=f=>JSON.stringify(ref(f))
  const same=(a,b)=>keyOf(a)===keyOf(b)
  const isRoot=f=>f.kind==='local'&&!f.path
  const isPinned=f=>data.library.pins.some(p=>same(p,f))
  const files=()=>data.library.items.map(stored)
  const rootOf=f=>roots.find(r=>r.id===f.root)
  const pathOf=f=>[rootOf(f)?.path,f.path].filter(Boolean).join('/')
  const fold=s=>s.normalize('NFC').toLocaleLowerCase()
  function bytes(n){
    if(!Number.isFinite(n)||n<0)return '—'
    const units=['B','KiB','MiB','GiB','TiB','PiB','EiB']
    let unit=0
    while(n>=1024&&unit<units.length-1){n/=1024;unit++}
    return (unit?n.toFixed(1):String(n))+' '+units[unit]
  }
  const dates=s=>new Date(s.replace(' ','T')+'Z').toLocaleString(deskFormat())
  const byId=id=>data.library.items.find(f=>f.id===id)
  const category=f=>f.folder?'folder':/\.(png|jpe?g|webp|gif)$/i.test(f.name)?'picture':
    /\.(csv|tsv)$/i.test(f.name)?'grid':/\.(js|ts|jsx|tsx|json|py|css|html|swift|rs|sh|go|c|cpp|java|xml)$/i.test(f.name)?'code':'file'
  const shape=f=>isRoot(f)?'linked':category(f)
  const types={get all(){return deskMessage('library.all_types')},get folder(){return deskMessage('library.folders')},get file(){return deskMessage('library.documents')},get picture(){return deskMessage('document.images')},get grid(){return deskMessage('library.tables')},get code(){return deskMessage('library.code_and_data')}}
  const sources={get all(){return deskMessage('library.all_sources')},get local(){return deskMessage('library.local_folders')},get stored(){return deskMessage('library.project_library')},get attachment(){return deskMessage('library.task_outputs')},get intake(){return deskMessage('library.handoff_materials')}}
  let dir=home,roots=[],page={},preview=null,seq=0,timer,top=0,scrollBefore=0,drag=null,last='',returnTo=null
  let filter='all',type='all',sort='utc',direction=-1,focusKey='',busy=false,failure='',pendingJump=''
  const searching=()=>!!query.value.trim()
  const filtered=()=>filter!=='all'||type!=='all'
  let selection=null,saving=false,returnFocus=''
  const board=()=>JSON.stringify([data?.root,data?.away?.scope,data?.coordinator,data?.settings?.canEdit])
  const snapshot=f=>data?.files?.some(x=>x.id===f.id&&x.task===f.task&&x.path===f.path&&x.utc===f.utc)
  const selectable=f=>f.kind==='stored'&&(!f.trashed||f.trashedRoot)||f.kind==='local'&&!f.folder&&f.online!==false&&!!f.stamp
  function lineage(f){
    const tree=[]
    for(let item=f;item&&tree.length<=data.library.items.length;item=byId(item.parent))tree.unshift(stored(item))
    return tree
  }
  function trail(f){
    if(f===home)return []
    if(f===trash)return [trash]
    if(f.kind==='stored')return lineage(f)
    const tree=[{...local(f.root),name:rootOf(f)?.name||deskMessage('library.local_folders')}]
    if(f.path)for(const name of f.path.split('/')){
      tree.push({...local(f.root,[tree.at(-1).path,name].filter(Boolean).join('/')),name})
    }
    return tree
  }
  function label(f){
    if(f.kind==='attachment')return deskMessage('collab.task')+f.task+deskMessage('library.file_snapshot')
    if(f.kind==='intake')return deskMessage('library.handoff')+(f.mode==='copy'?deskMessage('library.copied'):deskMessage('library.local_reference'))
    if(f.kind==='local'){
      if(f.online===false){
        if(isRoot(f)&&rootOf(f)?.relative)return deskMessage('library.open_from_project_root_or_reconnect')
        return deskMessage('library.unavailable_check_local_folder')
      }
      if(!f.path){
        const duplicate=roots.filter(r=>fold(r.name)===fold(f.name)).length>1
        return duplicate?deskMessage('library.linked_folder')+dirname(pathOf(f)):deskMessage('library.linked_folder_2')
      }
      const loc=[deskMessage('files.original'),searching()?[rootOf(f)?.name,dirname(f.path)].filter(Boolean).join('/'):''].filter(Boolean).join(' · ')
      return f.folder?loc:loc+' · '+bytes(f.size)
    }
    if(f.trashed)return deskMessage('library.moved_to_trash')
    if(f.folder)return deskMessage('library.project_folder')
    return deskMessage('library.project_copy')+bytes(f.size)+(f.versions>1?' · '+f.versions+deskMessage('library.versions'):'')
  }
  function subtitle(f){
    if(f.kind==='local')return pathOf(f)
    if(f.kind==='stored')return [deskMessage('library.all_files'),...lineage(f).map(x=>x.name)].join(' / ')
    return f.path
  }
  function shortcutItems(){
    const all=[...links(),...files(),...data.files.map(attachment),...(data.intake.files||[]).map(imported),...(page.shortcuts||[])]
    const known=new Map(all.map(f=>[keyOf(f),f]))
    return data.library.pins.map(f=>known.get(keyOf(f))).filter(f=>f&&!f.trashed)
  }
  function links(){
    return roots.map(r=>({...local(r.id),name:r.name,folder:true,online:r.online}))
  }
  function items(){
    const q=fold(query.value.trim())
    const results=(page.items||[]).map(item=>({...local(item.root??dir.root),...item,via:dir.via}))
    let entries
    if(dir===trash)entries=files().filter(f=>f.trashedRoot)
    else if(dir.kind==='local')entries=results
    else if(dir.kind==='stored'){
      entries=files().filter(f=>!f.trashed&&(q?lineage(f).slice(0,-1).some(i=>i.id===dir.id):f.parent===dir.id))
    }else entries=[...links(),...files().filter(f=>!f.trashed&&(q||!f.parent)),
        ...(data.intake.files||[]).map(imported),...data.files.map(attachment),...results]
    const group=f=>isRoot(f)?0:f.folder?1:2
    const collator=new Intl.Collator(deskFormat(),{numeric:true,sensitivity:'base'})
    return entries.filter(f=>{
      if(filter!=='all'&&f.kind!==filter||type!=='all'&&category(f)!==type)return false
      if(!q||fold(f.name).includes(q))return true
      const task=f.task&&data.tasks.find(t=>t.id===f.task)
      return !!(task&&fold('#'+f.task+' '+task.title).includes(q))
    }).sort((a,b)=>{
      if(group(a)!==group(b))return group(a)-group(b)
      if(sort==='utc'&&a.utc!==b.utc)return !a.utc?1:!b.utc?-1:direction*a.utc.localeCompare(b.utc)
      return (sort==='name'?direction:1)*collator.compare(a.name,b.name)
    })
  }
  function menuItem(title,glyph,fn,selected=false){
    return btn('lib-option'+(selected?' lib-on':''),()=>{menu.hidePopover();fn()},icon(glyph),title)
  }
  function pop(anchor,...actions){
    if(menu.matches(':popover-open'))menu.hidePopover()
    menu.replaceChildren(...actions.filter(Boolean));menu.showPopover()
    const r=anchor.getBoundingClientRect()
    menu.style.left=Math.max(6,Math.min(innerWidth-menu.offsetWidth-6,r.right-menu.offsetWidth))+'px'
    menu.style.top=Math.max(6,r.bottom+menu.offsetHeight+6<innerHeight?r.bottom+4:r.top-menu.offsetHeight-4)+'px'
    menu.querySelector('button')?.focus({preventScroll:true})
  }
  function row(f,shortcut=false,grouped=false){
    const marker=keyOf(f)
    const selected=marker===focusKey&&!shortcut
    const text=el('span','lib-name',f.name)
    const title=el('span','lib-title',text)
    if(isRoot(f))title.append(el('span','lib-device',f.online===false?deskMessage('library.offline'):f.root?deskMessage('library.this_computer'):deskMessage('library.this_computer_default')))
    if(isPinned(f)&&!shortcut)title.append(icon('pin'))
    const detail=label(f)
    const simple=grouped&&isRoot(f)&&f.online!==false&&detail===deskMessage('library.linked_folder_2')
    const open=btn('lib-open',()=>openItem(f),icon(shape(f)),el('span','lib-desc',title,
      simple?null:el('span','lib-sub',detail)),f.utc?time(f.utc):null)
    open.title=subtitle(f)
    open.setAttribute('aria-label',[deskMessage('library.open')+f.name,detail,subtitle(f)].join(' · '))
    open.dataset.libKey=(shortcut?'pin/':'row/')+marker
    if(!selection){
      open.onclick=()=>{
        if(!open.isConnected)return
        if(f.kind==='attachment'&&!snapshot(f))return notice(deskMessage('files.none'))
        returnFocus=open.dataset.libKey;openItem(f)
      }
    }
    const more=compactIcon('more',deskMessage('library.file_actions')+f.name,e=>options(e.currentTarget,f))
    const entry=el('div','lib-row'+(selected?' lib-selected':'')+(f.online===false?' lib-offline':''),open,more)
    if(selection){
      const chosen=selection.files.has(marker)
      const enabled=selectable(f)&&(!selection.kind||selection.kind===f.kind)
      const toggle=()=>{
        if(!enabled||!selection||!canManage()||saving||!entry.isConnected)return
        if(chosen)selection.files.delete(marker)
        else selection.files.set(marker,f)
        selection.kind=selection.files.size?f.kind:null
        draw()
        scroll.querySelectorAll('.lib-check')[selection.keys.indexOf(marker)]?.focus({preventScroll:true})
      }
      const check=el('input','lib-check')
      check.type='checkbox';check.checked=chosen;check.disabled=!enabled
      check.setAttribute('aria-label',deskMessage('library.select')+f.name)
      check.onchange=toggle;open.onclick=toggle;open.disabled=!enabled
      entry.replaceChildren(el('label','lib-check-area',check),open)
      return entry
    }
    entry.oncontextmenu=e=>{e.preventDefault();options(more,f)}
    if(canManage()&&!f.trashed&&f.online!==false){
      entry.draggable=true
      entry.ondragstart=e=>{
        drag=f;e.dataTransfer.effectAllowed='copy';e.dataTransfer.setData('text/plain',f.name)
        const target=scroll.querySelector('.lib-pins')?.getBoundingClientRect()
        const view=scroll.getBoundingClientRect()
        shell.classList.add(target&&target.top>=view.top&&target.bottom<=view.bottom?'lib-dragging':'lib-show-pin')
      }
      entry.ondragend=endDrag
    }
    return entry
  }
  function endDrag(){
    drag=null
    shell.classList.remove('lib-dragging','lib-show-pin')
    floatingPin.classList.remove('lib-over')
  }
  function acceptPins(zone){
    zone.ondragover=e=>{if(drag){e.preventDefault();zone.classList.add('lib-over')}}
    zone.ondragleave=e=>{if(!zone.contains(e.relatedTarget))zone.classList.remove('lib-over')}
    zone.ondrop=e=>{
      if(!drag)return
      e.preventDefault();e.stopPropagation();zone.classList.remove('lib-over')
      const f=drag;endDrag();pin(f,true)
    }
  }
  acceptPins(floatingPin)
  function addPinned(area){
    const pinned=shortcutItems()
    if(!canManage()&&!pinned.length)return
    const zone=el('div','lib-pins',...pinned.map(f=>row(f,true)))
    const target=el('div','lib-drop',deskMessage('library.drop_a_file_or_folder_here_to'))
    if(pinned.length)target.classList.add('lib-extra')
    if(canManage()){zone.append(target);acceptPins(zone)}
    if(pinned.length)area.append(el('div','lib-pinned',deskMessage('chat.pinned'),el('span','',String(pinned.length))))
    area.append(zone)
  }
  function storage(){
    const total=bytes(data.library.bytes)
    const details=compactIcon('info',deskMessage('library.about_storage'),storageDetails)
    bottom.title=deskMessage('library.total')+' · '+total
    bottom.replaceChildren(el('strong','',deskMessage('settings.library_storage')),
      el('span','lib-amount','· '+total),details)
  }
  async function storageDetails(){
    const lib=data.library,scope=board()
    const area=el('div','lib-usage')
    const rows=el('div','lib-amounts')
    const hint=el('p','small',deskMessage('library.storage_explanation'))
    const actions=el('div','lib-usage-actions')
    function manage(label,open){
      return btn('action',()=>{
        if(!data||scope!==board())return
        dialog.close()
        open()
      },label)
    }
    actions.append(manage(deskMessage('library.project_library'),()=>go(home)),
      manage(deskMessage('library.trash'),()=>go(trash)))
    const editor=data.settings?.canEdit===true
    if(editor)actions.append(btn('action',health,icon('shield'),deskMessage('library.check_storage')),
      manage(deskMessage('lifecycle.manage_backups'),()=>deskLifecycle.backups()))
    area.append(rows,actions,hint)
    const handoff=(data.intake?.files||[]).reduce((sum,f)=>sum+(f.mode==='copy'?f.size:0),0)
    const handoffNote=handoff?el('p','small',deskMessage('library.handoff_copies_use_another')+
      bytes(handoff)+deskMessage('library.read_only_links_file_references_and_pins')):null
    if(handoffNote)area.append(handoffNote)
    function show(values){
      const line=(name,value,detail=false)=>el('div',detail?'lib-amount lib-subtotal':'lib-amount',
        el('span','',name),el('strong','',bytes(value)))
      rows.replaceChildren(line(deskMessage('library.current_files'),values.current),
        line(deskMessage('library.previous_versions'),values.history),
        line(deskMessage('library.trash'),values.trash),
        line(deskMessage('library.total'),values.bytes))
      if(!editor)return
      rows.append(line(deskMessage('library.storage_folder'),values.storageBytes))
      if(values.retainedBytes>0)rows.append(line(deskMessage('library.retained'),values.retainedBytes,true))
      if(values.unindexedCount>0||values.unindexedBytes>0){
        const n=values.unindexedCount
        const label=deskMessage('library.unindexed')+(Number.isSafeInteger(n)?' · '+n+(values.storageIncomplete?'+':''):'')
        rows.append(line(label,values.unindexedBytes,true))
      }
      if(values.storageIncomplete)rows.append(el('div','small',deskMessage('library.partial_storage')))
      if(values.indexMismatch)rows.append(el('div','lib-error',deskMessage('library.index_mismatch')))
      rows.append(line(deskMessage('library.backup_space'),values.backups),
        line(deskMessage('library.available_disk'),values.free))
      hint.textContent=deskMessage('library.storage_explanation')+' '+deskMessage('library.folder_explanation')
    }
    show({...lib.usage,bytes:lib.bytes})
    form(deskMessage('settings.library_storage'),[area],deskMessage('library.preview_limits'),deskMessage('library.got_it'))
    if(!editor)return
    rows.setAttribute('aria-live','polite')
    const current=()=>dialog.open&&area.isConnected&&data?.settings?.canEdit===true&&scope===board()
    let checking=false
    async function health(){
      if(!current()||checking)return
      checking=true
      const status=el('div','lib-health-status',deskMessage('library.checking_storage'))
      status.setAttribute('role','status')
      area.replaceChildren(status)
      const again=btn('action',health,deskMessage('lifecycle.check_again'))
      try{
        const r=await api('library-health')
        if(!current())return
        const ok=r?.status==='ok',complete=ok||r?.status==='attention'
        status.textContent=deskMessage(ok?(r.inline?'library.health_limited':'library.health_ok'):
          complete?'library.health_attention':'library.health_incomplete')
        const report=el('div','lib-health')
        const note=k=>report.append(el('div','small',deskMessage('library.health_'+k)))
        const count=(name,n)=>report.append(el('div','lib-amount',
          el('span','',deskMessage('library.health_'+name)),el('strong','',Number.isSafeInteger(n)?n.toLocaleString(deskFormat()):'—')))
        if(r.changed)note('changed')
        if(r.folderUnavailable)note('folder')
        if(r.indexMismatch)note('index')
        if(r.lowSpace)note('low')
        if(!r.changed&&!r.folderUnavailable&&!r.indexUnavailable){
          for(const k of ['verified','references','inline','unavailable','missing','damaged','sizeMismatch',
                          'retained','retainedMissing','retainedDamaged','unindexed','unverified']){
            if(r[k]||['verified','missing','damaged','retained','unindexed'].includes(k))count(k,r[k])
          }
        }
        report.append(el('div','lib-amount',el('span','',deskMessage('library.available_disk')),el('strong','',bytes(r.free))))
        note('scope')
        if(r.inline)note('legacy')
        if(!ok)note('advice')
        area.append(report)
      }catch{
        if(current())status.textContent=deskMessage('library.health_failed')
      }finally{
        checking=false
        if(current())area.append(el('div','lib-usage-actions',btn('action',()=>{
          area.replaceChildren(rows,actions,hint)
          if(handoffNote)area.append(handoffNote)
        },deskMessage('activity.back')),
          again,manage(deskMessage('lifecycle.manage_backups'),()=>deskLifecycle.backups())))
      }
    }
    try{
      const totals=await api('library-storage')
      if(current())show(totals)
    }catch(e){
      if(current())rows.append(el('p','lib-error',e.message))
    }
  }
  function toolbar(){
    if(selection){
      const n=selection.files.size
      head.replaceChildren(el('strong','',deskMessage('library.selected')+n),grow(),
        btn('link',()=>{selection=null;draw()},deskMessage('shell.cancel')))
      return
    }
    const add=compactIcon('plus',deskMessage('library.add_file_or_folder'),e=>addMenu(e.currentTarget))
    add.disabled=!canManage()
    const find=compactIcon('search',deskMessage('library.search_files'),()=>search(searchBar.hidden))
    const filters=compactIcon('filter',deskMessage('library.filter_files'),e=>pop(e.currentTarget,
      ...Object.keys(types).map(k=>menuItem(types[k],k===type?'check':k==='all'?'filter':k,()=>{type=k;draw(0)},k===type)),
      dir===home&&el('hr',''),...(dir===home?Object.keys(sources).map(k=>
        menuItem(sources[k],k===filter?'check':'file',()=>{filter=k;draw(0)},k===filter)):[])))
    filters.classList.toggle('lib-on',filtered())
    const crumbs=el('div','lib-trail')
    const trailItems=trail(dir)
    if(dir===home)crumbs.append(el('strong','',deskMessage('library.all_files')))
    else{
      crumbs.append(compactIcon('back',deskMessage('library.go_up'),up),btn('link',()=>go(home),deskMessage('library.all_files')))
      if(trailItems.length>1){
        const middle=btn('link lib-intermediate',e=>pop(e.currentTarget,...trailItems.slice(0,-1)
          .map(d=>menuItem(d.name,'folder',()=>go(d)))),'…')
        middle.title=trailItems.slice(0,-1).map(d=>d.name).join(' / ')
        middle.setAttribute('aria-label',deskMessage('files.path')+' · '+middle.title)
        crumbs.append(icon('next'),middle)
      }
      const last=trailItems.at(-1)
      const path=dir===trash?deskMessage('library.trash'):subtitle(dir)
      const current=btn('lib-current-folder',()=>form(deskMessage('files.show_path'),[el('div','lib-path',path)],'',
        deskMessage('shell.close')),last===trash?deskMessage('library.trash'):last.name)
      current.title=path;current.setAttribute('aria-label',deskMessage('files.path')+' · '+path)
      crumbs.append(icon('next'),current)
    }
    head.replaceChildren(crumbs,grow())
    if(dir!==trash)head.append(add)
    if(canManage())head.append(btn('link lib-select',()=>{
      if(!canManage()||busy||failure)return
      selection={files:new Map(),kind:null,batchRevision:data.library.batchRevision}
      draw()
    },deskMessage('library.select_2')))
    head.append(find,filters)
    if(filtered())head.append(compactIcon('close',deskMessage('library.clear_filters'),()=>{type=filter='all';draw(0)}))
  }
  function sortBy(k,name){
    const b=btn('lib-sort'+(sort===k?' lib-current':''),()=>{
      direction=sort===k?-direction:k==='name'?1:-1;sort=k;draw()
    },name,sort===k?(direction===1?'↑':'↓'):null)
    b.title=k==='utc'?deskMessage('library.sort_by_last_edit'):deskMessage('library.sort_by_name')
    return b
  }
  function draw(position=scroll.scrollTop){
    if(preview||!data?.library)return
    if(selection&&(!canManage()||selection.batchRevision!==data.library.batchRevision)){
      selection=null
      notice(deskMessage('library.files_or_permissions_changed_select_again'))
    }
    if(selection)searchBar.hidden=true
    else if(searching())searchBar.hidden=false
    toolbar();storage();bottom.hidden=!!selection
    bulk.replaceChildren();bulk.hidden=!selection
    const body=document.createDocumentFragment()
    const normal=!selection&&dir===home&&!searching()&&!filtered()
    if(normal){
      const rules=data.settings.version?data.settings:page.instructions
      if(rules){
        const excerpt=rules.excerpt.replace(/(^|\n)#+[^\n]+/g,' ').replace(/[\s'*\x60]+/g,' ').trim()
        body.append(btn('lib-instructions',()=>deskSettings.open(),
          el('span','lib-sheet',el('strong','line',deskMessage('library.instructions'),grow(),el('span','',rules.version?'v'+rules.version:deskMessage('library.agents_md_draft')),icon('next')),
          el('span','lib-excerpt',excerpt||rules.excerpt||deskMessage('library.no_project_instructions_yet')))))
      }else body.append(btn('action',()=>deskSettings.open(),icon('gear'),deskMessage('library.project_instructions')))
      addPinned(body)
    }
    const entries=items()
    if(selection){
      selection.keys=entries.map(keyOf)
      const choices=entries.filter(selectable)
      const actions=el('div','lib-bulk')
      for(const kind of new Set(choices.map(f=>f.kind))){
        if(selection.kind&&selection.kind!==kind)continue
        const subset=choices.filter(f=>f.kind===kind)
        const all=subset.length&&selection.files.size===subset.length
        actions.append(btn('link',()=>{
          selection.files=new Map(all?[]:subset.map(f=>[keyOf(f),f]))
          selection.kind=all?null:kind;draw()
        },all?deskMessage('library.clear_selection'):kind==='local'?deskMessage('library.select_local_files'):deskMessage('library.select_library_items')))
      }
      if(!choices.length)actions.append(el('span','small',deskMessage('library.select_regular_local_files_or_library_items')))
      if(selection.files.size){
        const show=action=>batchDialog(action,[...selection.files.values()])
        if(selection.kind==='local')actions.append(btn('action',()=>show('import'),deskMessage('library.import_to_library')))
        else if(dir===trash)actions.append(btn('action',()=>show('restore'),deskMessage('library.restore_to')))
        else actions.append(btn('action',()=>show('move'),deskMessage('library.move_to')),
          btn('action',()=>show('trash'),deskMessage('library.move_to_trash')))
      }
      bulk.append(el('div','lib-bulk-status',deskMessage('files.selection',{n:selection.files.size,
        eligible:choices.filter(f=>!selection.kind||selection.kind===f.kind).length})),actions,
        el('div','small',deskMessage(selection.files.size?'files.preview':'files.scope')))
    }
    body.append(el('div','lib-columns',sortBy('name',deskMessage('library.name')),grow(),sortBy('utc',deskMessage('library.edited'))))
    if(failure)body.append(el('div','lib-error',failure,btn('action',()=>reload(),deskMessage('environment.retry'))))
    else if(busy)body.append(el('div','small lib-tip',deskMessage('library.loading')))
    else if(!entries.length)body.append(el('div','empty',searching()||filtered()?deskMessage('library.no_matching_files_or_folders'):dir===trash?deskMessage('library.trash_is_empty'):deskMessage('library.this_folder_is_empty')))
    if(!failure&&dir===home&&filter==='all'&&!selection){
      const labels={local:deskMessage('files.link'),stored:sources.stored,intake:deskMessage('files.handoff'),attachment:deskMessage('files.snapshots')}
      for(const [kind,title] of Object.entries(labels)){
        const subset=entries.filter(f=>f.kind===kind)
        if(!subset.length)continue
        body.append(el('h3','lib-kind',kind==='local'&&searching()?sources.local:title,el('span','',String(subset.length))))
        for(const f of subset)body.append(row(f,false,true))
      }
    }else if(!failure)for(const f of entries)body.append(row(f))
    if(page.truncated||page.skipped)body.append(el('div','small lib-tip',
      page.truncated?deskMessage('library.showing_partial_results_narrow_your_search'):'',page.skipped?deskMessage('library.skipped')+page.skipped+deskMessage('library.hidden_restricted_or_unavailable_items'):''))
    if(normal){
      const bin=files().filter(f=>f.trashedRoot).length
      const log=el('details','lib-log',el('summary','',deskMessage('library.decisions')+data.decisions.length),
        canManage()?btn('link',()=>compose('decide'),icon('plus'),deskMessage('library.add_decision')):null,...data.decisions.slice().reverse().map(d=>
          el('div','decision',d.detail,el('div','',time(d.utc)))))
      if(pendingJump==='decisions')log.open=true
      body.append(el('div','lib-extras',btn('link',()=>go(trash),icon('trash'),deskMessage('library.trash_2')+bin),
        el('details','lib-intake',el('summary','',deskMessage('library.handoff_materials')),intakeSection()),log))
    }
    scroll.replaceChildren(body);scroll.scrollTop=position
    if(returnFocus&&!busy){
      const target=[...scroll.querySelectorAll('button')].find(n=>n.dataset?.libKey===returnFocus)
      target?.focus({preventScroll:true});returnFocus=''
    }
    const target=pendingJump==='decisions'?scroll.querySelector('.lib-log'):pendingJump&&scroll.querySelector('.lib-selected')
    if(target&&!busy){target.scrollIntoView({block:'center'});pendingJump=''}
  }
  function reload(position=scroll.scrollTop){
    if(!data?.library)return
    if(preview)return showPreview(preview.item,preview.version,preview.pages)
    clearTimeout(timer)
    const id=++seq
    failure=''
    if(dir.kind==='stored'){
      const current=byId(dir.id)
      dir=current&&!current.trashed?stored(current):home
    }
    if(dir!==home&&dir.kind!=='local'){
      page={};busy=false;draw(position);return
    }
    busy=true
    const request=dir===home?{}:{...ref(dir),...via(dir)}
    return api('library-list',{...request,query:query.value.trim()}).then(result=>{
      if(id!==seq||!data)return
      roots=result.roots;page=result;busy=false;draw(position)
    }).catch(err=>{
      if(id!==seq||!data)return
      failure=dir.via?recheck:err.message;page={};busy=false;draw(position)
    })
  }
  function go(f,select=null){
    const relative=roots.find(r=>r.id===dir.via)?.relative
    if(relative&&f.root===0&&(f.path===relative||f.path?.startsWith(relative+'/')))f={...f,via:dir.via}
    selection=null;preview=null;returnTo=null;dir=f
    query.value='';searchBar.hidden=true
    type=filter='all';focusKey=select?keyOf(select):''
    pendingJump=focusKey
    page={};busy=true;failure='';draw(0);reload(0)
  }
  function up(){go(trail(dir).at(-2)||home,dir===trash?null:dir)}
  function search(open){
    if(preview)return
    searchBar.hidden=!open
    if(open)query.focus()
    else{query.value='';reload(0)}
  }
  query.oninput=()=>{
    ++seq;clearTimeout(timer);timer=setTimeout(()=>reload(0),190)
  }
  function openItem(f){
    if(f.online===false)return isRoot(f)?offlineFolder(f):details(f)
    if(f.trashed&&f.folder)return edit(f,'restore')
    if(f.folder)return go(f)
    returnTo=null;scrollBefore=scroll.scrollTop;showPreview(f)
  }
  function locate(f){
    if(f.kind==='local'&&f.path)return go(local(f.root,dirname(f.path)),f)
    if(f.kind==='stored'&&f.trashed)return go(trash,f)
    if(f.kind==='stored'&&f.parent)return go(stored(byId(f.parent)),f)
    go(home,f)
  }
  function backPreview(){
    ++seq;preview=null
    searchBar.hidden=!query.value
    const target=returnTo;returnTo=null
    if(typeof target==='function'){draw(scrollBefore);target()}
    else if(target){draw(scrollBefore);switchTo(target)}
    else{draw(scrollBefore);reload(scrollBefore)}
  }
  function taskLinks(f){
    const files=f.kind==='attachment'?[f]:f.kind==='local'?data.files.filter(a=>data.root+'/'+a.path===pathOf(f)):[]
    const links=[]
    for(const item of files){
      const t=data.tasks.find(t=>t.id===item.task)
      if(!t)continue
      const jump=(name,dest)=>{if(dialog.open)dialog.close();switchTo(name,true);visit(dest)}
      const task=btn('link',()=>jump('tasks',{task:t.id}),icon('plan'),deskMessage('collab.task')+t.id+' · '+t.title)
      const worker=data.workers.find(w=>w.id===t.thread)
      const chat=worker?btn('link',()=>jump('threads',{thread:worker.id}),icon('chat'),deskMessage('library.linked_thread')+worker.label):
        el('span','small',t.nativeArchived?deskMessage('library.original_thread_archived'):deskMessage('library.no_accessible_linked_thread'))
      links.push(el('div','lib-related',task,chat))
    }
    return links
  }
  function origin(f,doc){
    const note=f.kind==='intake'?f.mode==='copy'?deskMessage('library.independent_copy_saved_at_handoff'):deskMessage('library.verified_local_reference'):f.kind==='local'?
      (f.online===false?deskMessage('library.linked_location_unavailable'):deskMessage('library.this_computer_read_only')):f.kind==='stored'?
      (doc?.origin?deskMessage('library.copy_saved_from_this_computer'):f.folder?deskMessage('library.project_folder'):deskMessage('library.added_locally_project_copy')):deskMessage('library.task_attachment_snapshot_when_saved')
    const section=el('div','lib-origin',el('strong','',note),el('div','lib-path',subtitle(f)))
    if(doc?.origin)section.append(el('div','lib-path',deskMessage('library.original_location')+doc.origin))
    const saved=doc?.versions.find(v=>v.version===doc.version)
    if(saved)section.append(el('div','small',deskMessage('library.saved_version_v')+saved.version+' · '+dates(saved.utc)+' · '+bytes(saved.size)))
    else if(f.utc)section.append(el('div','small',(f.kind==='attachment'?deskMessage('library.snapshot_updated'):deskMessage('library.last_edited'))+' · '+dates(f.utc)))
    if(doc?.original)section.append(btn('link',()=>{
      if(dialog.open)dialog.close()
      showPreview(doc.original)
    },icon('file'),deskMessage('library.view_current_local_original')))
    else if(doc&&['attachment','intake'].includes(f.kind))section.append(el('div','small',deskMessage('library.original_location_unavailable_or_restricted')))
    section.append(...taskLinks(f))
    return section
  }
  const via=f=>f.via?{via:f.via}:{}
  let recheck
  deskOnLanguage(()=>{
    recheck=deskMessage('library.location_or_permissions_changed_refresh_context_and')
  })
  function offlineFolder(f){
    const source=rootOf(f)
    if(!source||source.online||!source.id)return details(f)
    const {root,coordinator}=data
    const params={root:f.root,external:source.external,batchRevision:data.library.batchRevision}
    const current=()=>data?.root===root&&data.coordinator===coordinator&&tab==='context'&&
      params.batchRevision===data.library?.batchRevision&&rootOf(f)?.path===source.path
    const area=el('div','lib-relink',el('b','',source.name),el('div','lib-path',source.path))
    const open=source.relative&&!source.external
    if(open)area.append(btn('action',()=>{
      if(!current())$('hint').textContent=recheck
      else{
        dialog.close()
        go({...local(0,source.relative),via:source.id})
      }
    },icon('folder'),deskMessage('library.open_from_project_root')))
    const explain=open?deskMessage('library.browse_and_preview_without_changing_the_link'):
      source.external?deskMessage('library.reselect_the_original_external_folder_in_the'):
      deskMessage('library.original_folder_unverified_check_location_and_permissions')
    const allowed=canManage()&&(open||source.external)
    if(!allowed)return form(deskMessage('library.offline_folder'),[area],explain,deskMessage('shell.close'))
    const verify=async()=>{
      if(!current()||!canManage())throw Error(recheck)
      const handler=$('form').onsubmit
      let proof
      try{proof=await api('library-reconnect-preview',params)}
      catch{
        throw Error(source.external?deskMessage('library.no_selection_or_original_folder_unverified_link'):recheck)
      }
      if(!dialog.open||handler!==$('form').onsubmit)return
      if(!canManage()||!current()||!proof?.ticket||proof.path!==source.path||proof.id!==source.id||proof.external!==source.external)
        throw Error(recheck)
      const contents=el('div','lib-relink',el('b','',source.name),el('div','lib-path',source.path),
        el('p','',deskMessage('library.path_inode_and_creation_time_match_the')),
        el('div','small',deskMessage('library.keep_link')+source.id+deskMessage('library.pins')+proof.pins))
      let submitted=false
      form(deskMessage('library.reconnect_in_place'),[contents],
        deskMessage('library.updates_only_this_project_s_link_originals'),
        deskMessage('library.reconnect'),async()=>{
          if(submitted||!current()||!canManage())throw Error(recheck)
          submitted=true
          try{
            await changeLibrary('reconnect',{...params,ticket:proof.ticket},deskMessage('library.original_folder_reconnected'),
              r=>{if(r.id===source.id&&data.root===root&&data.coordinator===coordinator)go(home,local(r.id))})
          }catch{
            throw Error(deskMessage('library.reconnect_unconfirmed_close_and_refresh_context_to'))
          }
        })
    }
    form(deskMessage('library.offline_folder'),[area],explain,source.external?deskMessage('library.reselect_folder'):deskMessage('library.check_link'),verify)
  }
  function details(f){
    form(deskMessage('library.view_source'),[el('b','',f.name),origin(f,preview?.doc)],f.folder?deskMessage('library.folders'):bytes(f.size),deskMessage('shell.close'))
  }
  async function showPreview(f,version,pages=[0]){
    clearTimeout(timer)
    const id=++seq
    preview={item:f,version,pages}
    searchBar.hidden=true;bottom.hidden=true
    bulk.hidden=true
    const backLabel=typeof returnTo==='function'?deskMessage('work.back_results'):
      returnTo==='threads'?deskMessage('library.back_to_thread'):returnTo==='tasks'?deskMessage('context-window.back_to_task'):deskMessage('library.back_to_files')
    const name=el('strong','lib-name',f.name);name.title=f.name
    const bar=el('div','lib-preview-title',compactIcon('back',backLabel,backPreview),icon(shape(f)),name,grow())
    if(canManage()&&!f.trashed)bar.append(pinButton(f))
    bar.append(compactIcon('more',deskMessage('library.file_actions')+f.name,e=>options(e.currentTarget,f)))
    head.replaceChildren(bar)
    const section=el('div','lib-preview'),scope=board()
    if(typeof returnTo==='function')section.append(btn('link lib-result-back',backPreview,icon('back'),backLabel))
    if(f.kind==='attachment'&&!snapshot(f)){
      section.append(el('div','lib-error',deskMessage('files.none')))
      scroll.replaceChildren(section);return
    }
    const source=el('details','lib-source',el('summary','',deskMessage('library.file_source')+label(f)),origin(f))
    const tools=el('div','lib-tools',btn('link',()=>locate(f),icon('folder'),deskMessage('library.show_in_context')),grow())
    const content=el('div','lib-content',el('p','small',deskMessage('library.loading_file')))
    section.append(source,tools,content)
    scroll.replaceChildren(section);scroll.scrollTop=0
    try{
      const doc=await api('library-preview',{...ref(f),...via(f),stamp:f.stamp,version,offset:pages.at(-1)})
      if(seq!==id||!data||scope!==board()||f.kind==='attachment'&&!snapshot(f))return
      preview.doc=doc
      source.lastElementChild.replaceWith(origin(f,doc))
      if(doc.versions.length>1||doc.versions.length&&doc.version==null){
        const select=el('select','lib-version')
        select.setAttribute('aria-label',deskMessage('library.view_saved_version'))
        if(doc.version==null)select.add(new Option(deskMessage('library.latest_no_content'),''))
        for(const v of doc.versions){
          const option=new Option('v'+v.version+' · '+when(v.utc)+' · '+bytes(v.size),v.version)
          option.title=dates(v.utc);select.add(option)
        }
        select.value=doc.version??''
        select.onchange=()=>showPreview(f,+select.value||undefined)
        tools.append(select)
      }else if(typeof doc.size==='number')tools.append(el('span','small',bytes(doc.size)))
      if(doc.end!=null){
        const back=btn('action',()=>showPreview(f,doc.version,pages.slice(0,-1)),deskMessage('library.previous_section'))
        const next=btn('action',()=>showPreview(f,doc.version,[...pages,doc.nextOffset]),deskMessage('library.next_section'))
        back.disabled=pages.length<2
        next.disabled=doc.nextOffset==null
        const at=el('div','small',deskMessage('library.text_section',{start:doc.offset+1,end:doc.end,total:doc.size}))
        at.setAttribute('role','status')
        const nav=el('div','lib-page',at,back,next)
        content.replaceChildren(nav,deskDocument.render({...doc,name:'section.txt'}))
        if(pages.length>1)(next.disabled?back:next).focus()
      }else content.replaceChildren(deskDocument.render(doc))
    }catch(e){
      if(seq===id)content.replaceChildren(el('div','lib-error',f.via?recheck:e.message,btn('action',()=>locate(f),deskMessage('library.show_location'))))
    }
  }
  function pinButton(f){
    const on=isPinned(f)
    const b=compactIcon('pin',on?deskMessage('actions.unpin'):deskMessage('actions.pin'),()=>pin(f,!on))
    b.classList.toggle('lib-on',on);return b
  }
  async function changeLibrary(action,payload,message,then){
    if(!canManage())return
    const wasDialog=dialog.open,handler=$('form').onsubmit
    try{
      const result=await api('library-'+action,payload)
      if(wasDialog&&dialog.open&&handler===$('form').onsubmit)dialog.close()
      await refresh(false,true)
      if(!data)return
      if(tab==='context'&&then)then(result)
      notice(message)
    }catch(e){
      if(wasDialog&&dialog.open&&handler===$('form').onsubmit)throw e
      notice(e.message)
    }
  }
  function pin(f,wanted){
    return changeLibrary('pin',{...ref(f),pinned:wanted},wanted?deskMessage('library.pinned_to_all_files'):deskMessage('chat.unpinned'))
  }
  function options(anchor,f){
    if(!canManage())return pop(anchor,menuItem(deskMessage('library.view_source'),'info',()=>details(f)))
    const active=!f.trashed&&f.online!==false
    const editable=f.kind==='stored'&&active
    const pinned=isPinned(f)
    pop(anchor,
      isRoot(f)&&f.online===false&&menuItem(deskMessage('library.check_link'),'linked',()=>offlineFolder(f)),
      (active||pinned)&&menuItem(pinned?deskMessage('actions.unpin'):deskMessage('actions.pin'),'pin',()=>pin(f,!pinned)),
      menuItem(deskMessage('library.view_source'),'info',()=>details(f)),
      active&&menuItem(deskMessage('library.show_in_context'),'folder',()=>locate(f)),
      active&&f.kind==='local'&&!f.folder&&menuItem(deskMessage('library.save_project_copy'),'copy',()=>edit(f,'save')),
      active&&f.kind==='local'&&f.folder&&!isRoot(f)&&!f.root&&menuItem(deskMessage('library.link_to_all_files'),'linked',()=>linkFolder(f.path)),
      isRoot(f)&&f.root!==0&&menuItem(deskMessage('library.unlink'),'remove',()=>form(deskMessage('library.unlink_folder'),
        [el('p','lib-path',pathOf(f))],deskMessage('library.this_removes_the_shortcut_and_its_pins'),deskMessage('library.unlink'),
        ()=>changeLibrary('unlink',{root:f.root},deskMessage('library.unlinked_originals_kept'),()=>go(home)))),
      editable&&!f.folder&&menuItem(deskMessage('library.upload_new_version'),'upload',()=>upload(f)),
      editable&&menuItem(deskMessage('library.rename_or_move'),'folder',()=>edit(f,'edit')),
      editable&&menuItem(deskMessage('library.move_to_trash_2'),'trash',()=>form(deskMessage('library.move_to_trash_3'),
        [el('p','lib-path',subtitle(f)),el('p','work-impact',deskMessage(f.folder?'files.trash_folder':'library.restore_from_trash_to_recover_files_previous'))],
        '',deskMessage('library.move_to_trash_2'),
        ()=>changeLibrary('update',{id:f.id,revision:f.revision,trashed:true},deskMessage('library.moved_to_trash'),()=>go(dir)))),
      f.trashedRoot&&menuItem(deskMessage('library.restore'),'history',()=>edit(f,'restore')))
  }
  function destination(parent,exclude){
    const field=el('select','')
    field.add(new Option(deskMessage('library.all_files'),'0'))
    const blocked=exclude instanceof Set?exclude:new Set([exclude])
    for(const f of files().filter(f=>f.folder&&!f.trashed&&!lineage(f).some(a=>blocked.has(a.id)))){
      field.add(new Option(subtitle(f),f.id))
    }
    field.value=parent||0
    if(field.selectedIndex<0)field.selectedIndex=0
    return field
  }
  function edit(f,mode){
    const revision=data.library.batchRevision
    const input=el('input','')
    input.required=true;input.maxLength=255;input.value=f?.name||'';input.placeholder=deskMessage('library.folder_name')
    const dest=destination(f?.parent??(dir.kind==='stored'?dir.id:0),f?.id)
    const save=mode==='save',create=mode==='create',restore=mode==='restore'
    const title={save:deskMessage('library.save_project_copy'),create:deskMessage('library.new_folder'),edit:deskMessage('library.rename_or_move'),restore:deskMessage('library.restore_to_library')}[mode]
    form(title,[f?el('p','lib-path',subtitle(f)):null,save?null:el('label','',deskMessage('library.name'),input),
      el('label','',deskMessage('library.location'),dest)],
      save?deskMessage('library.save_in_this_project_s_library_the'):create?'':deskMessage('files.keep_versions'),
      restore?deskMessage('library.restore'):deskMessage('shell.save'),()=>{
        const body={parent:+dest.value}
        if(save)Object.assign(body,ref(f),{stamp:f.stamp,batchRevision:revision})
        else{
          body.name=input.value
          if(!create)Object.assign(body,{id:f.id,revision:f.revision})
          if(restore)body.trashed=false
        }
        return changeLibrary(save?'save':create?'create':'update',body,restore?deskMessage('library.restored'):deskMessage('library.saved'),result=>locate(stored(result)))
      })
  }
  function linkFolder(path=''){
    const input=el('input','')
    input.placeholder=deskMessage('library.e_g_docs_or_materials_reference');input.value=path;input.required=true
    form(deskMessage('library.link_local_folder'),[
      el('p','small',deskMessage('library.search_preview_and_pin_files_unlinking_keeps')),
      btn('action',async e=>{
        const b=e.currentTarget;b.disabled=true
        $('hint').textContent=deskMessage('library.use_the_system_dialog_to_link_a')
        try{await changeLibrary('pick',{},deskMessage('library.local_folder_linked'),r=>go(home,local(r.id)))}
        catch(err){$('hint').textContent=err.message}
        finally{b.disabled=false}
      },icon('folder'),deskMessage('library.choose_folder_on_mac')),
      el('label','',deskMessage('library.or_enter_a_folder_in_this_project'),input)
    ],deskMessage('library.paths_must_be_inside_this_project_use'),deskMessage('library.link'),()=>
      changeLibrary('link',{path:input.value},deskMessage('library.local_folder_linked'),r=>go(home,local(r.id))))
  }
  function uploadBody(request,files){
    const header=new TextEncoder().encode(JSON.stringify(request))
    if(!['upload','replace'].includes(request.action)||header.length>204800||!files.length||request.items.length!==files.length||
       files.some((f,i)=>!(f instanceof Blob)||f.size!==request.items[i].size||f.name!==request.items[i].name))
      throw Object.assign(Error(deskMessage('library.select_fewer_files_or_choose_them_again')),{httpStatus:400})
    const prefix=new Uint8Array(4)
    new DataView(prefix.buffer).setUint32(0,header.length)
    return new Blob([prefix,header,...files],{type:'application/x-project-desk-library'})
  }
  function batchError(error,files){
    const m=/^#(\d+) (.*)$/.exec(error.original||error.message)
    const msg=m?m[2]:error.original||error.message
    const name=m&&files[+m[1]-1]?.name
    const reason=/disk space|disk is full/i.test(msg)?deskMessage('library.disk_full'):
      new RegExp(escapeWords(sourceText('native.library.batchError'))).test(msg)?deskMessage('library.batch_exists'):
      new RegExp(escapeWords(sourceText('native.library.batchError_2'))).test(msg)?deskMessage('library.batch_unchanged'):
      new RegExp(escapeWords(sourceText('native.library.batchError_3'))+"|"+escapeWords(sourceText('panel.update'))+"|"+escapeWords(sourceText('native.library.batchError_4'))).test(msg)?deskMessage('library.batch_stale'):
      new RegExp(escapeWords(sourceText('native.library.batchError_5'))+"|"+escapeWords(sourceText('native.library.batchError_6'))).test(msg)?deskMessage('library.batch_overlapping'):
      new RegExp(escapeWords(sourceText('native.library.batchError_7'))+"|"+escapeWords(sourceText('native.library.batchError_8'))+"|MiB|KiB|storage full|"+escapeWords(sourceText('native.library.batchError_9')),"i").test(msg)?deskMessage('library.check_transfer'):
      new RegExp(escapeWords(sourceText('native.library.batchError_10'))+"|"+escapeWords(sourceText('library.name'))+"|"+escapeWords(sourceText('native.library.batchError_11'))).test(msg)?deskMessage('library.batch_restricted'):
      new RegExp(escapeWords(sourceText('document.images'))+"|"+escapeWords(sourceText('native.library.batchError_12'))+"|"+escapeWords(sourceText('native.library.batchError_13'))).test(msg)?deskMessage('library.batch_invalid'):
      deskMessage('library.batch_check')
    return (name?name+' · ':'')+reason+deskMessage('library.nothing_in_this_batch_was_saved')
  }
  function batchDialog(action,initial=[],folder=false){
    if(!canManage()||saving)return
    const revision=data.library.batchRevision,owner=data.coordinator,root=data.root
    const uploading=action==='upload',copy=uploading||action==='import'
    const labels={upload:deskMessage('library.import_files'),import:deskMessage('library.import_to_library_2'),move:deskMessage('library.move'),
      trash:deskMessage('library.move_to_trash_2'),restore:deskMessage('library.restore')}
    const input=el('input','')
    input.type='file';input.multiple=true;input.required=true
    if(folder)input.webkitdirectory=true
    const choose=uploading&&!initial.length
    const area=el('div','lib-batch-list'),summary=el('strong','lib-batch-count'),target=el('div','lib-path')
    const impact=el('div','work-impact lib-impact')
    impact.setAttribute('role','status')
    const batchScope=board()
    const dest=action==='trash'?null:destination(dir.kind==='stored'?dir.id:0,new Set(copy?[]:initial.map(f=>f.id)))
    const fields=choose?[el('label','',folder?deskMessage('library.import_folder'):deskMessage('library.choose_one_or_more_files'),input)]:[]
    const localSource=action==='import'
    const sameDir=localSource&&initial.every(f=>f.root===initial[0].root&&dirname(f.path)===dirname(initial[0].path))
    if(localSource){
      const first=initial[0]
      const origin=sameDir?[rootOf(first)?.name,dirname(first.path)].filter(Boolean).join('/'):''
      fields.push(el('details','lib-batch-source',el('summary','',
        origin?deskMessage('library.source')+origin:deskMessage('library.show_full_paths')),
        ...(sameDir?[dirname(pathOf(first))]:initial.map(pathOf)).map(path=>el('div','lib-path',path))))
    }
    fields.push(summary,area)
    if(dest)fields.push(el('label','',deskMessage('library.destination'),dest))
    fields.push(target,impact)
    const stale=deskMessage('library.project_files_or_permissions_changed_refresh_and')
    const scopeNote=copy?deskMessage('library.originals_stay_intact_utf_8_text_up'):
      deskMessage(action==='trash'?'files.trash_batch':'library.includes_folder_contents_versions_are_kept_a')
    const chosen=()=>choose?Array.from(input.files):initial
    const skipped=selected=>action==='move'?selected.filter(f=>f.parent===+dest.value).length:0
    const moved=(n,skip)=>deskMessage('library.move_2')+n+deskMessage('library.skip')+deskMessage('library.text',{n:skip})
    function check(){
      const selected=chosen(),parent=dest?+dest.value:null
      const names=new Set(),moving=new Set(copy?[]:initial.map(f=>f.id))
      const normalize=s=>s.normalize('NFKC').toLowerCase()
      const existing=new Set(files().filter(f=>f.parent===parent&&!f.trashed&&!moving.has(f.id)).map(f=>normalize(f.name)))
      const issues=[],total=selected.reduce((n,f)=>n+(f.size||0),0)
      const skip=skipped(selected)
      summary.textContent=deskMessage('library.selected')+selected.length+(copy?' · '+bytes(total):'')
      target.textContent=dest?dest.options[dest.selectedIndex]?.textContent||'':deskMessage('library.destination_trash')
      target.hidden=!!dest&&!parent
      if(!canManage()||batchScope!==board()||owner!==data.coordinator||root!==data.root||!revision||revision!==data.library.batchRevision)issues.push(stale)
      if(selected.length>500)issues.push(deskMessage('library.select_up_to_500_items_per_batch'))
      if(skip&&skip===selected.length)issues.push(deskMessage('library.all_selected_items_are_already_here_choose'))
      let conflicts=0
      area.replaceChildren(...selected.slice(0,500).map(f=>{
        const relative=folder?f.webkitRelativePath||f.name:f.name
        if(folder&&(!f.webkitRelativePath||relative.split('/').length>9))issues.push(deskMessage('library.folder_depth'))
        const key=normalize(relative)
        const issue=dest&&(names.has(key)||existing.has(key.split('/')[0]))?deskMessage('library.name_conflict'):
          !copy&&lineage(f).slice(0,-1).some(p=>moving.has(p.id))?deskMessage('library.parent_is_also_selected'):''
        names.add(key)
        if(issue){issues.push(f.name+' · '+issue);conflicts++}
        const already=action==='move'&&f.parent===parent
        const label=localSource||uploading?relative:subtitle(f)
        const line=el('div',issue?'lib-error':'',label,issue?' · '+issue:already?deskMessage('library.skip_2'):'')
        if(localSource&&!sameDir)line.append(el('small','', [rootOf(f)?.name,dirname(f.path)].filter(Boolean).join('/')))
        if(localSource)line.title=pathOf(f)
        return line
      }))
      const n=issues.length?0:selected.length-skip
      impact.replaceChildren(...(action==='move'?[el('strong','',moved(n,skip))]:
        issues.length?[el('strong','',deskMessage('files.summary',{n,skip}))]:[]),
        ...(conflicts?[el('div','lib-error',deskMessage('files.issues',{n:conflicts}))]:[]),
        el('div','',scopeNote))
      $('hint').textContent=issues[0]||''
      $('submit').disabled=!!issues.length||!selected.length
      return !issues.length&&selected.length>0
    }
    input.onchange=check
    if(dest)dest.onchange=check
    const block=e=>e.preventDefault()
    let submitted=false
    const unknown=deskMessage('library.batch_unconfirmed_refresh_the_library_and_verify')
    form(folder?deskMessage('library.import_folder'):labels[action],fields,'',labels[action],async()=>{
      if(submitted||saving)return
      if(!check())throw Error($('hint').textContent)
      const selected=chosen()
      const payload={action,batchRevision:revision,items:selected.map(f=>uploading?{name:f.name,size:f.size,
        ...(folder?{folders:f.webkitRelativePath.split('/').slice(0,-1)}:{})}:
        copy?{root:f.root,path:f.path,stamp:f.stamp}:{id:f.id,revision:f.revision})}
      if(dest)payload.parent=+dest.value
      const handler=$('form').onsubmit
      const current=()=>dialog.open&&handler===$('form').onsubmit
      saving=submitted=true
      $('dismiss').disabled=$('cancel').disabled=$('content').inert=true
      dialog.addEventListener('cancel',block)
      $('hint').textContent=deskMessage('library.checking_and_saving_the_entire_batch')
      try{
        const out=await api('library-batch',payload,undefined,uploading?selected:null)
        if(batchScope!==board()){if(current())dialog.close();return}
        if(out.action!==action||out.selected!==selected.length||out.skipped!==skipped(selected)||
          out.count!==selected.length-out.skipped||out.parent!==(payload.parent??null)||
          !Array.isArray(out.ids)||out.ids.length!==out.count||new Set(out.ids).size!==out.count)throw Error(unknown)
        selection=null
        if(current())dialog.close()
        await refresh(false,true)
        if(batchScope!==board()||!canManage()||tab!=='context')return
        if(action==='trash')go(trash)
        else if(!out.parent||byId(out.parent))go(out.parent?stored(byId(out.parent)):home)
        notice(action==='move'?deskMessage('library.moved')+out.count+deskMessage('library.skipped_2')+deskMessage('library.text',{n:out.skipped}):
          deskMessage('library.processed')+out.count+deskMessage('attention.items'))
      }catch(e){
        if(batchScope!==board()){if(current())dialog.close();return}
        if(e.httpStatus===400){
          submitted=false
          throw Error(batchError(e,selected))
        }
        selection=null
        if(current())dialog.close()
        notice(unknown)
        await refresh(false,true)
      }finally{
        saving=false
        dialog.removeEventListener('cancel',block)
        if(handler===$('form').onsubmit)$('dismiss').disabled=$('cancel').disabled=$('content').inert=false
      }
    })
    check()
  }
  function upload(previous){
    if(!previous)return batchDialog('upload')
    const input=el('input','');input.type='file';input.required=true
    const scope=board(),revision=data.library.batchRevision
    const fields=[el('p','lib-path',subtitle(previous)),el('p','work-impact',deskMessage('files.new_version')),
      el('label','',deskMessage('library.choose_local_file'),input)]
    let submitted=false
    form(deskMessage('library.upload_new_version'),fields,deskMessage('library.preview_limits'),deskMessage('shell.save'),async()=>{
      if(saving||submitted)return
      const file=input.files[0]
      if(!file)throw Error(deskMessage('library.couldn_t_read_file'))
      const extension=name=>name.includes('.')?name.split('.').at(-1).toLowerCase():''
      if(extension(file.name)!==extension(previous.name))throw Error(deskMessage('library.upload_a_file_in_the_same_format'))
      if(!canManage()||board()!==scope||!revision||data.library.batchRevision!==revision)
        throw Error(deskMessage('library.project_files_or_permissions_changed_refresh_and'))
      const details={id:previous.id,revision:previous.revision,name:file.name,size:file.size}
      const request={action:'replace',batchRevision:revision,items:[details]}
      const handler=$('form').onsubmit,block=e=>e.preventDefault()
      const current=()=>dialog.open&&handler===$('form').onsubmit
      saving=submitted=true
      $('dismiss').disabled=$('cancel').disabled=$('content').inert=true
      dialog.addEventListener('cancel',block)
      $('hint').textContent=deskMessage('library.checking_and_saving_the_entire_batch')
      try{
        const result=await api('library-batch',request,undefined,[file])
        if(scope!==board()){if(current())dialog.close();return}
        if(result.id!==previous.id||result.revision!==previous.revision+1||result.size!==file.size||
            result.versions!==previous.versions+1)throw Error()
        if(current())dialog.close()
        await refresh(false,true)
        if(data&&board()===scope&&tab==='context'){
          showPreview(stored(result))
          notice(deskMessage('library.new_version_saved'))
        }
      }catch(e){
        if(scope!==board()){if(current())dialog.close();return}
        if(e.httpStatus===400){
          submitted=false
          throw Error(batchError(e,[file]))
        }
        if(current())dialog.close()
        notice(deskMessage('library.batch_unconfirmed_refresh_the_library_and_verify'))
        await refresh(false,true)
      }finally{
        saving=false
        dialog.removeEventListener('cancel',block)
        if(handler===$('form').onsubmit)$('dismiss').disabled=$('cancel').disabled=$('content').inert=false
      }
    })
  }
  function addMenu(anchor){
    if(!canManage())return
    pop(anchor,menuItem(deskMessage('library.add_file'),'upload',()=>upload()),
      'webkitdirectory' in el('input','')&&menuItem(deskMessage('library.import_folder'),'folder',()=>batchDialog('upload',[],true)),
      menuItem(deskMessage('library.new_folder'),'folderAdd',()=>edit(null,'create')),
      menuItem(deskMessage('library.link_local_folder'),'linked',()=>linkFolder()),el('hr',''),
      menuItem(deskMessage('library.add_handoff_materials'),'plan',()=>startProject('intake')),menuItem(deskMessage('library.trash'),'trash',()=>go(trash)))
  }
  shell.ondragover=e=>{
    if(e.dataTransfer.types.includes('Files')){e.preventDefault();e.dataTransfer.dropEffect=canManage()?'copy':'none'}
  }
  shell.ondrop=e=>{
    e.preventDefault()
    if(projectLocked())return notice(deskMessage('library.resume_the_project_before_adding_files'))
    if(!canManage())return notice(deskMessage('library.only_the_coordinator_can_add_project_files'))
    if(saving||selection||dialog.open)return
    if(Array.from(e.dataTransfer.items||[]).some(item=>item.webkitGetAsEntry?.()?.isDirectory))
      return notice(deskMessage('library.choose_individual_files_folder_drops_are_not'))
    if(e.dataTransfer.files.length)batchDialog('upload',Array.from(e.dataTransfer.files))
  }
  function mount(){
    const fresh=!shell.isConnected
    if(fresh){list.replaceChildren(shell);scroll.scrollTop=top}
    const current=JSON.stringify([canManage(),data.settings.version,data.library,data.files,data.intake,data.decisions,data.tasks.map(t=>[t.id,t.thread,t.title,t.label,t.nativeArchived])])
    if(last===current){
      if(fresh&&!preview)reload(top)
      return
    }
    last=current
    if(preview){
      const f=preview.item
      if(f.kind==='stored'){
        const next=byId(f.id)
        if(!next||next.trashed!==f.trashed)return go(home)
        preview.item=stored(next)
      }
      if(f.kind==='intake'&&!data.intake.files?.some(i=>i.id===f.id))return go(home)
    }
    reload(fresh?top:scroll.scrollTop)
  }
  function leave(){
    selection=null
    if(shell.isConnected){
      top=scroll.scrollTop
      if(menu.matches(':popover-open'))menu.hidePopover()
    }
  }
  function reset(){
    selection=null;returnFocus='';bulk.replaceChildren();bulk.hidden=true
    ++seq;clearTimeout(timer);preview=returnTo=null;dir=home;page={};roots=[];last='';top=0
    searchBar.hidden=true;query.value='';scroll.replaceChildren();head.replaceChildren();menu.replaceChildren()
  }
  function fromTask(file,resume){
    if(!snapshot(file))return notice(deskMessage('files.none'))
    const target=tab
    switchTo('context',true)
    returnTo=resume||target;scrollBefore=scroll.scrollTop;showPreview(attachment(file))
  }
  function decisions(){
    switchTo('context',true);go(home)
    pendingJump='decisions'
  }
  function keys(e){
    if(menu.matches(':popover-open'))return
    if(selection){
      if(e.key==='Escape'){e.preventDefault();selection=null;draw()}
      return
    }
    if(e.key==='Escape'){
      e.preventDefault()
      if(preview)backPreview()
      else if(!searchBar.hidden)search(false)
      else if(dir!==home)up()
    }
    if(e.key==='/'&&!preview&&!e.target.matches('textarea,input')){e.preventDefault();search(true)}
  }
  function position(){
    return {dir:dir===trash?'trash':dir.kind==='stored'?dir.id:null,top:preview?scrollBefore:scroll.scrollTop,
      query:query.value,filter,type,sort,direction}
  }
  function restorePosition(view){
    const folder=byId(view.dir)
    dir=view.dir==='trash'?trash:folder?.folder&&!folder.trashed?stored(folder):home
    top=view.top;query.value=view.query;searchBar.hidden=!query.value
    filter=view.filter;type=view.type;sort=view.sort;direction=view.direction
  }
  function localize(){
    query.placeholder=deskMessage('library.search_files_folders_or_task_ids')
    query.setAttribute('aria-label',deskMessage('library.search_files_and_folders'))
    const close=searchBar.lastElementChild
    close.title=deskMessage('library.close_file_search')
    close.setAttribute('aria-label',close.title)
    floatingPin.lastChild.nodeValue=deskMessage('library.drop_here_to_pin_in_all_files')
    if(shell.isConnected&&!preview)draw()
  }
  return {localize,mount,leave,reset,fromTask,decisions,keys,reload,uploadBody,bytes,position,restorePosition}
})()
