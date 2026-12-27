'use strict'

// Separate four facts: the process, scheduler observations, standing
// authorizations, and actual work. No setting or operation is changed here.
window.deskServiceHealth=(()=>{
  const t=(name,values)=>deskMessage('service.'+name,values)
  let panel
  function describe(board){
    const h=board.serviceHealth||{},ops=board.operations||{}
    const edit=board.settings?.canEdit===true
    const issue=board.lifecycle?.state!=='active'?'paused':h.handoff?'handoff':
      board.environment?.enabled===false?'disabled':!ops.ready?'manual':
      board.unverified?'unverified':board.backgroundError?'error':h.state
    const status=['paused','handoff','disabled','manual','unverified','error','busy','stopped',
      'checking','delayed','starting'].includes(issue)?issue:'unknown'
    const kind=h.guarded===true?'guarded':h.guarded===false?'foreground':'unknown'
    const notes=[...new Set([t(kind),t(status)])]
    if(h.gap)notes.push(t('gap',{time:new Date(h.gap.at*1000).toLocaleString(deskLocale),
      seconds:h.gap.seconds}))
    const lines=[]
    if(edit){
      const lead=board.leadWake,wake=board.wake,pair=board.pairWake
      const leadScope=lead?.decisions?'reviewsAndDecisions':'reviews'
      const mode=lead?.always?'persistent':lead?.active?'temporary':'off'
      lines.push(t('lead',{what:mode==='off'?t(mode):t(mode)+' · '+t(leadScope)})+
        (lead?.suspended?' · '+t('suspended'):''))
      if(board.reportWake?.enabled){
        const report=board.reportWake
        lines.push(deskMessage('report.title')+' · '+(report.spent?deskMessage('report.spent'):
          report.reconfirm?deskMessage('report.reconfirm'):report.active?t(report.always?'persistent':'temporary'):
          report.suspended?t('suspended'):deskMessage('runs.expired')))
      }
      lines.push(t('workers',{n:wake?.active?wake.threads.length:0}))
      lines.push(t('pair',{state:t(pair?.active?'enabled':pair?.enabled?'suspended':'off')}))
      lines.push(t('schedules',{n:(ops.jobs||[]).filter(j=>j.enabled).length}))
      if(h.uncertain||ops.running?.some(row=>row.unverified)||ops.jobs?.some(j=>j.state==='uncertain')||
          ops.alerts?.some(a=>!a.seen&&['lost','queue-check'].includes(a.kind)))
        notes.push(t('uncertain'))
    }else lines.push(t('basic'))
    const active=(ops.running||[]).filter(item=>item.state==='running').length
    const queued=(ops.running||[]).filter(item=>item.state==='queued').length
    lines.push(t('activity',{active,queued}))
    return {title:t('title'),notes,lines}
  }
  function sync(){
    if(!panel?.node.isConnected||!data)return
    const summary=describe(data),stamp=JSON.stringify(summary)
    if(panel.stamp===stamp)return
    panel.stamp=stamp
    panel.info.replaceChildren(...summary.notes.map(msg=>el('div','ps-hint',msg)))
    panel.lines.replaceChildren(...summary.lines.map(msg=>el('div','ps-hint',msg)))
  }
  function section(){
    const info=el('div',''),lines=el('div','')
    info.setAttribute('role','status')
    const node=el('section','ps-group service-health',el('div','ps-title',t('title')),info,
      el('details','ps-scope-help',el('summary','',t('scope')),lines,el('div','ps-hint',t('limits'))))
    panel={node,info,lines}
    queueMicrotask(sync)
    return node
  }
  return {section,sync,describe}
})()
