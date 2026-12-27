/* Foreground Coordinator helper for the Codex desktop tools. Never loaded by Overview.
 * Pass the trusted installation path and the local host ID, not values from a chat.
 * One call checks one worker. No timer, background process, or retry loop.
 */
async function checkDesktopSidebar(tools, options) {
  'use strict'
  const {desk, root, hostId, thread, revision, allowMove=false, retryMove=false}=options
  function requireState(value, message='Desktop evidence is missing or ambiguous.') {
    if (!value) throw new Error(message)
  }
  const validId = id => typeof id==='string' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(id)
  const validPath = path => typeof path==='string' && path.startsWith('/') && !/[\r\n\0]/.test(path)
  requireState(validPath(root) && validPath(desk) && desk.endsWith('/scripts/desk.py') &&
    hostId==='local' && validId(thread) && Number.isSafeInteger(revision) && revision>=0 &&
    typeof allowMove==='boolean' && typeof retryMove==='boolean' && !(allowMove && retryMove))
  const move = tools.mcp__codex_app__move_thread_to_sidebar_section
  if (allowMove || retryMove) requireState(typeof move==='function', 'Desktop moves are unavailable.')
  const quote = s => "'" + s.replaceAll("'", "'\\''") + "'"
  async function run(stage, plan, data, flag='') {
    let cmd = 'python3 -B '+quote(desk)+' sidebar-desktop '+stage+' '+thread+' --revision '+revision
    if (plan) {
      requireState(/^[0-9]{1,12}\.[0-9a-f]{64}$/.test(plan.ref))
      // Only the fixed tuple goes on the command line. The quoted input is data.
      cmd += ' --ref '+plan.ref+flag+" <<'DESK_SIDEBAR'\n"+JSON.stringify(data)+"\nDESK_SIDEBAR"
    }
    const result = await tools.exec_command({cmd,workdir:root,yield_time_ms:20000,max_output_tokens:2048})
    requireState(result.exit_code===0 && result.session_id==null, 'Check the pending receipt. Do not repeat the move.')
    const response = JSON.parse(result.output)
    requireState(response.thread===thread && response.revision===revision && validId(response.owner) &&
      response.owner!==thread && response.root===root && typeof response.resolved==='boolean' &&
      typeof response.name==='string' && response.name &&
      (!plan || ['owner','name','resolved'].every(k=>plan[k]===response[k])))
    return response
  }
  async function read(fn, args) {
    const result = await fn(args)
    requireState(!result.isError)
    if (result.structuredContent) return result.structuredContent
    if (Array.isArray(result.content)) {
      requireState(result.content.length===1 && result.content[0].type==='text')
      return JSON.parse(result.content[0].text)
    }
    return result
  }
  function available(result) {
    // A partial directory cannot establish absence from a section.
    for (const field of ['unavailableHosts','unavailableSources']) {
      if (field in result) requireState(Array.isArray(result[field]) && !result[field].length)
    }
    requireState(!result.truncated && !result.partial)
    return result
  }
  const itemKey='codex:thread:'+hostId+':'+thread
  function member(entry) {
    const key=typeof entry==='string' ? entry : entry.threadId ?? entry.id ?? entry.itemKey
    requireState(typeof key==='string' && key.length)
    if (key!==thread && key!==itemKey) {
      requireState(!key.includes(thread))
      return false
    }
    if (typeof entry!=='string') {
      requireState((entry.hostId==null || entry.hostId===hostId) &&
        (entry.kind==null || entry.kind==='codex'))
    }
    return true
  }
  async function observe(plan) {
    const projects=available(await read(tools.mcp__codex_app__list_projects,{}))
    const matches=(projects.projects || projects).filter(p=>
      p.hostId===hostId && (p.path===root || p.rootPaths?.includes(root)))
    requireState(matches.length===1 && !projects.nextCursor)
    const p=matches[0], id=p.projectId
    requireState(p.projectKind==='local' && p.path===root && typeof id==='string' && id &&
      Array.isArray(p.rootPaths) && p.rootPaths.filter(r=>r===root).length===1)
    const history=[], seen=new Set()
    let cursor
    for (let i=0;i<100;i++) {
      const page=available(await read(tools.mcp__codex_app__list_threads,
        {mode:'history',source:'codex',hostId,archived:false,limit:50,...(cursor?{cursor}:{})}))
      for (const row of page.threads) {
        if (row.id!==thread && row.id!==plan.owner) continue
        requireState(!history.some(h=>h.id===row.id) && row.projectId===id &&
          row.hostId===hostId && row.kind==='codex' && row.cwd===root &&
          !row.archived && !row.isArchived && !row.ephemeral && !row.parentThreadId &&
          !row.attachedToThreadId && typeof row.status==='string' && row.status)
        if (row.id===thread) requireState(!row.isPinned && !row.pinned && ['idle','notLoaded'].includes(row.status))
        history.push({id:row.id,projectId:id,hostId,source:row.kind,archived:false})
      }
      if (history.length===2 || !page.nextCursor) break
      cursor=page.nextCursor
      requireState(typeof cursor==='string' && !seen.has(cursor))
      seen.add(cursor)
    }
    requireState(history.length===2)
    const recent=available(await read(tools.mcp__codex_app__list_threads,{mode:'recent',limit:50}))
    requireState(Array.isArray(recent.sections) && Array.isArray(recent.threads) &&
      Array.isArray(recent.pinnedThreads) && !recent.sectionsTruncated && !recent.pinnedThreadsTruncated)
    requireState(!recent.pinnedThreads.some(member),'The worker is pinned.')
    for (const row of recent.threads.filter(member)) {
      requireState(!row.pinned && !row.isPinned && !row.archived && !row.isArchived &&
        (row.projectId==null || row.projectId===id) && (row.cwd==null || row.cwd===root))
    }
    const sections=[], ids=new Set()
    for (const s of recent.sections) {
      const key=s.sectionId
      requireState(typeof key==='string' && key && !ids.has(key) && Array.isArray(s.itemKeys) &&
        !s.truncated && !s.nextCursor && !s.hasMore)
      ids.add(key)
      const found=s.itemKeys.filter(k=>{
        requireState(typeof k==='string' && k.length && (!k.includes(thread) || k===itemKey))
        if (k.startsWith('codex:thread:local:')) requireState(validId(k.slice('codex:thread:local:'.length)))
        return k===itemKey
      })
      requireState(found.length<=1)
      if (key==='pinned') requireState(!found.length,'The worker is pinned.')
      if (['pinned','threads','chats','projects','agents'].includes(key)) continue
      requireState(typeof s.name==='string' && s.name)
      requireState(!found.length || s.name===plan.name,'The worker is in another section.')
      if (s.name===plan.name) sections.push({id:key,name:s.name,threadIds:found.map(()=>thread)})
    }
    requireState(ids.has('pinned') && sections.length===1)
    // The local CLI receives no other conversations, section names, or project paths.
    return {projects:[{id,root,hostId,local:true}],history,sections,pinnedThreads:[]}
  }
  const plan=await run('inspect')
  const evidence=await observe(plan)
  const flag=allowMove?' --allow-move':retryMove?' --retry-move':''
  const checked=await run('check',plan,evidence,flag)
  if (!checked.move) return checked
  const target=evidence.sections.filter(s=>s.name===plan.name)
  const placed=evidence.sections.filter(s=>s.threadIds.length)
  const action=checked.move
  requireState(flag && checked.sidebar==='checking' && target.length===1 && !evidence.pinnedThreads.length &&
    (plan.resolved ? !placed.length : placed.length===1 && placed[0]===target[0]) &&
    action.threadId===thread && action.source==='codex' && action.hostId===hostId &&
    action.sectionId===(plan.resolved?target[0].id:null) && checked.ref!==plan.ref &&
    /^[0-9]{1,12}\.[0-9a-f]{64}$/.test(checked.ref) && Number(checked.ref.split('.')[0])*1000>Date.now())
  // A slow service check may overlap a late desktop update or a user pin.
  // Check both sides under the new reference before making the one host call.
  const latest=await observe(checked)
  const current=await run('check',checked,latest)
  requireState(!current.move)
  if (current.sidebar==='verified') return current
  requireState(current.sidebar==='checking' && latest.projects[0].id===evidence.projects[0].id &&
    latest.sections[0].id===target[0].id && Boolean(latest.sections[0].threadIds.length)!==plan.resolved &&
    Number(checked.ref.split('.')[0])*1000>Date.now())
  // Lost acknowledgments also go straight to readback, never to a second move.
  try { await move({threadId:thread,hostId,source:'codex',sectionId:action.sectionId}) } catch {}
  const result=await run('check',checked,await observe(checked))
  requireState(!result.move)
  return result
}
