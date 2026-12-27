'use strict'

function deskUsage(){
  const hint=text=>el('div','du-hint',text)
  const section=el('section','ps-group du-usage')
  const feedback=el('div','du-feedback'),content=el('div','')
  const scope=()=>JSON.stringify([data?.root,data?.coordinator,data?.away?.scope])
  const original=scope()
  let measured=[],retired=false
  const permitted=()=>!retired&&data?.settings?.canEdit===true&&data.operations?.ready!==false&&original===scope()
  section.syncAccess=()=>{
    if(!section.isConnected)return
    const members=new Set((data?.workers||[]).filter(w=>!w.archived&&!w.nativeArchived&&!w.unavailable).map(w=>w.id))
    if(!permitted()||measured.some(id=>id!==data.coordinator&&!members.has(id))){
      retired=true;refresh.hidden=true;content.replaceChildren()
      feedback.textContent=deskMessage('usage.project_or_access_changed_reopen_usage')
    }
  }
  feedback.setAttribute('role','status')
  const refresh=compactIcon('refresh',deskMessage('usage.refresh_usage'),load)
  const heading=el('div','line',el('div','ps-title',deskMessage('usage.tokens')),grow(),refresh)
  section.append(heading,feedback,content)
  const compact=new Intl.NumberFormat(deskFormat(),{notation:'compact',maximumFractionDigits:1})
  const valid=n=>Number.isSafeInteger(n)&&n>=0
  const fraction=(n,total)=>!valid(n)||!total?'—':n===0?'0%':
    n/total<.001?'<0.1%':(100*n/total).toFixed(1).replace(/\.0$/,'')+'%'
  function amount(n,estimated=false){
    const value=el('span','du-count',valid(n)?(estimated?'≈':'')+compact.format(n):'—')
    value.title=valid(n)?(estimated?deskMessage('usage.estimated'):'')+deskPlural('count.tokens',n):deskMessage('usage.no_verifiable_usage_data')
    return value
  }
  function tokens(row,gaps=row.gaps){
    if(valid(row.total))return row.total
    if(gaps?.includes('total'))return null
    if(valid(row.input)&&valid(row.output)&&valid(row.input+row.output))return row.input+row.output
    return null
  }
  function summarize(rows){
    const groups={input:0,output:0,reasoning:0,cached:0,other:0}
    let total=0,known=0,estimated=false
    const jobs=new Map()
    for(const row of rows){
      const n=tokens(row)
      if(n===null)continue
      known++
      estimated||=!valid(row.total)||row.source==='account'||!!row.estimated
      total+=n
      // Cache reads and reasoning are subsets of input and output respectively.
      // Leave partial or conflicting breakdowns unclassified.
      const {input,output,cached,reasoning}=row
      if((valid(input)?input:0)+(valid(output)?output:0)>n)groups.other+=n
      else{
        let rest=n
        if(valid(input)&&valid(cached)&&cached<=input){
          groups.input+=input-cached;groups.cached+=cached;rest-=input
        }
        if(valid(output)&&valid(reasoning)&&reasoning<=output){
          groups.output+=output-reasoning;groups.reasoning+=reasoning;rest-=output
        }
        groups.other+=rest
      }
      // A schedule is a drill-down of the original thread. Attribute each
      // verified turn once, even if job history contains multiple status rows.
      const turns=new Map()
      let sum=0
      for(const turn of row.turns||[]){
        if(!turn.id||!turn.job||turns.has(turn.id)||turn.basis==='incomplete')continue
        const value=tokens(turn,row.gaps)
        if(value===null)continue
        turns.set(turn.id,{job:turn.job,value})
        sum+=value
      }
      if(sum>n)continue
      for(const {job,value} of turns.values()){
        const item=jobs.get(job)||{tokens:0,turns:0}
        item.tokens+=value;item.turns++
        jobs.set(job,item)
      }
    }
    return {total:known?total:null,groups,jobs,known,estimated}
  }
  function breakdown({groups,total}){
    const labels={input:deskMessage('usage.input'),output:deskMessage('usage.output'),reasoning:deskMessage('usage.reasoning'),cached:deskMessage('usage.cache_read'),other:deskMessage('usage.unclassified')}
    const legend=el('div','du-legend')
    const ns='http://www.w3.org/2000/svg'
    const chart=document.createElementNS(ns,'svg')
    chart.setAttribute('class','du-chart')
    chart.setAttribute('viewBox','0 0 1000 10')
    chart.setAttribute('preserveAspectRatio','none')
    chart.setAttribute('aria-hidden','true')
    let start=0
    for(const [key,n] of Object.entries(groups)){
      if(!n)continue
      const rect=document.createElementNS(ns,'rect')
      rect.setAttribute('class','du-'+key)
      rect.setAttribute('x',String(start/total*1000))
      rect.setAttribute('width',String(n/total*1000))
      rect.setAttribute('height','10')
      chart.append(rect)
      start+=n
      legend.append(el('div','',el('span','du-dot du-'+key),labels[key],amount(n)))
    }
    return el('div','',chart,legend,hint(deskMessage('usage.input_excludes_cache_reads_output_excludes_reasoning')+
      (groups.other?deskMessage('usage.amounts_without_a_complete_breakdown_appear_under'):'')))
  }
  function table(headers,lines){
    const row=(tag,items)=>el('tr','',...items.map(x=>el(tag,'',x)))
    const body=el('tbody','')
    for(const line of lines)body.append(row('td',line))
    return el('table','du-table',el('thead','',row('th',headers)),body)
  }
  function attribution(stats){
    const info=stats.attribution,box=el('div','du-by'),tabs=el('div','du-tabs'),list=el('div','du-groups')
    const full=n=>valid(n)?n.toLocaleString(deskFormat()):'—'
    const details=n=>valid(n)?deskPlural('count.tokens',n):deskMessage('usage.no_verified_measurement')
    const labels={thread:deskMessage('usage.threads'),task:deskMessage('usage.tasks'),result:deskMessage('usage.results')}
    if(info.origins)labels.origin=deskMessage('usage.actions')
    const originLabels={wake:deskMessage('activity.background_wake'),'lead-wake':deskMessage('usage.lead_wake'),
      recovery:deskMessage('activity.quota_recovery'),direct:deskMessage('activity.thread_questions_and_decisions'),
      pull:deskMessage('activity.pr_auto_fix'),compact:deskMessage('usage.compaction'),successor:deskMessage('attention.handoff'),
      batch:deskMessage('activity.batch'),chat:deskMessage('activity.live_chat'),thread:deskMessage('usage.thread_chat'),
      schedule:deskMessage('activity.scheduled_task')}
    const reasons={launch:deskMessage('usage.task_launch'),schedule:deskMessage('usage.schedule_receipt'),
      single:deskMessage('usage.one_open_task_at_dispatch_estimated_attribution'),
      multiple:deskMessage('usage.multiple_tasks_at_dispatch_not_split'),
      unrecorded:deskMessage('usage.no_dispatch_evidence'),ambiguous:deskMessage('usage.conflicting_evidence'),
      unassigned:deskMessage('usage.independent_turn'),incomplete:deskMessage('usage.no_reliable_increment')}
    const title=el('strong','',deskMessage('usage.usage_attribution'))
    const worker=id=>data.workers?.find(w=>w.id===id&&!w.unavailable&&!w.archived&&!w.nativeArchived)
    const task=b=>data.tasks?.find(t=>t.id===b.id&&t.revision===b.revision)
    const review=b=>data.reviews?.find(r=>r.id===b.id&&r.state==='approved'&&r.sender===b.thread&&
      r.decided===b.decided&&worker(r.sender)&&!data.unverified)
    const byThread=new Map(),byTask=new Map(),byResult=new Map(),byOrigin=new Map()
    const add=(map,key,item)=>{if(!map.has(key))map.set(key,[]);map.get(key).push(item)}
    for(const row of stats.rows){
      for(const t of row.turns||[]){
        const item={row,t}
        add(byThread,row.id,item)
        add(byOrigin,t.origin||'',item)
        if(t.task)add(byTask,t.task,item)
        if(t.result)add(byResult,t.result.kind+t.result.id,item)
      }
    }
    function jump(label,validTarget,fn){
      return btn('du-open',()=>{
        if(!section.isConnected||!permitted()||!validTarget())return notice(deskMessage('usage.source_changed_refresh_usage'))
        deskSettings.close()
        fn()
      },label)
    }
    function threadLink(id){
      const label=deskMessage('timetable.view_thread')+' · '+id.slice(-6)
      return id===data.coordinator?link(id,deskMessage('usage.coordinator')):
        jump(label,()=>worker(id),()=>{switchTo('threads',true);visit({thread:id})})
    }
    function related(b,axis){
      if(axis==='thread')return threadLink(b.id)
      if(b.kind==='review')return jump(deskMessage('usage.view_review'),()=>review(b),
        ()=>coordinationUI.open({thread:b.thread,review:b.id}))
      return jump(deskMessage('results.view_task'),()=>task(b)&&(axis!=='result'||task(b).state==='done'),
        ()=>{switchTo('tasks',true);visit({task:b.id})})
    }
    function line({row,t},axis){
      const parts=[t.utc?time(t.utc).title:deskMessage('context-window.time_unavailable')]
      if(t.lastUtc&&t.lastUtc!==t.utc)parts.push(time(t.lastUtc).title)
      if(t.activity)parts.push(deskMessage('usage.dispatch')+t.activity)
      if(t.task)parts.push(deskMessage('collab.task')+t.task)
      if(t.result?.kind==='review')parts.push(deskMessage('usage.review')+t.result.id)
      if(t.job)parts.push(deskMessage('usage.schedule')+t.job)
      if(t.resultConflict)parts.push(deskMessage('usage.multiple_results_not_split'))
      if(originLabels[t.origin])parts.push(originLabels[t.origin])
      const reason=axis==='origin'?t.originGap:t.basis
      if(reasons[reason])parts.push(reasons[reason])
      const turn=el('details','du-id',el('summary','',deskMessage('context-window.turn')+t.id.slice(-6)),
        el('code','',t.id))
      turn.title=deskMessage('usage.show_full_turn_id')
      return el('div','du-turn',el('div','',axis==='thread'?null:threadLink(row.id),
        turn),hint(parts.join(' · ')),
        el('span','',(t.estimated?'≈':'')+details(t.tokens)+' · '+deskMessage('usage.cache_read_2')+full(t.cacheRead)))
    }
    function group(b,axis){
      const thread=axis==='thread',isReview=b.kind==='review'
      const items=(axis==='origin'?byOrigin.get(b.id):thread?byThread.get(b.id):axis==='task'?byTask.get(b.id):byResult.get(b.kind+b.id))||[]
      const label=axis==='origin'?(originLabels[b.id]||deskMessage('usage.unattributed')):thread?(b.id===data.coordinator?deskMessage('activity.coordinator'):b.label)+' · '+b.id.slice(-6):
        isReview?deskMessage('collab.thread_review')+b.id+' · '+(worker(b.thread)?.label||'—'):
        deskMessage('collab.task')+b.id+' · '+(task(b)?.title||deskMessage('usage.record_changed'))
      const n=thread?tokens(b):b.total
      const approx=b.estimated||b.source==='account'||!valid(b.total)
      const wrap=el('details','du-item',el('summary','',el('span','',label),amount(n,approx)))
      wrap.ontoggle=()=>{
        if(!wrap.open||wrap.childElementCount>1)return
        const cache=b.partialCache?deskMessage('usage.partial_data'):full(b.cached)
        const values=[(approx&&valid(n)?'≈':'')+details(n),deskMessage('usage.cache_read_2')+cache]
        if(thread)values.push(deskMessage('usage.not_linked_to_a_task')+full(b.unattributed?.task),
          deskMessage('usage.not_linked_to_a_result')+full(b.unattributed?.result))
        if(axis==='origin'){
          wrap.append(hint(b.id?values.join(' · '):values[0]))
          if(!b.id)for(const r of stats.rows){
            const linked=(r.turns||[]).reduce((n,t)=>n+(t.origin&&valid(t.tokens)?t.tokens:0),0)
            const all=tokens(r)
            if(all===null||all>linked)wrap.append(el('div','line',threadLink(r.id),grow(),amount(all===null?null:all-linked,r.estimated||r.source==='account')))
          }
        }else wrap.append(hint(values.join(' · ')),related(b,axis))
        if(!items.length)wrap.append(hint(deskMessage('usage.turn_level_evidence_is_unavailable')))
        let count=0
        const more=btn('link',next,deskMessage('usage.more_turns'))
        function next(){
          more.remove()
          const end=Math.min(count+20,items.length)
          while(count<end)wrap.append(line(items[items.length-1-count++],axis))
          if(count<items.length)wrap.append(more)
        }
        next()
      }
      return wrap
    }
    function display(selection){
      axis=selection
      tabs.replaceChildren()
      for(const [key,text] of Object.entries(labels)){
        const button=btn('',()=>display(key),text)
        button.setAttribute('aria-pressed',String(key===axis))
        tabs.append(button)
      }
      list.replaceChildren()
      const rows=axis==='thread'?stats.rows:info[axis+'s']
      const amountOf=b=>axis==='thread'?tokens(b):b.total
      const ordered=rows.slice().sort((a,b)=>(amountOf(b)??-1)-(amountOf(a)??-1))
      if(axis==='origin'){
        for(const b of ordered)list.append(group(b,axis))
        list.append(group({id:'',total:info.originUnattributed,estimated:stats.rows.some(r=>r.source==='account'||r.estimated)},axis))
        if(info.watchGaps?.length){
          const gaps=el('details','du-unknown',el('summary','',deskMessage('usage.watch_gaps')))
          gaps.ontoggle=()=>{
            if(!gaps.open||gaps.childElementCount>1)return
            gaps.append(hint(deskMessage('usage.watch_scope')))
            for(const b of info.watchGaps)gaps.append(el('div','du-turn',related(b,'task'),
              hint(deskMessage('collab.task')+b.id+' · '+deskMessage('usage.reserved',{n:b.count})+
                (day(b.utc)?' · '+time(b.utc).title:''))))
          }
          list.append(gaps)
        }
        return
      }
      if(axis!=='thread'){
        const n=info[axis+'Unattributed']
        list.append(el('div','line du-residual',deskMessage('usage.unattributed'),grow(),amount(n,stats.rows.some(r=>r.source==='account'||r.estimated||!valid(r.total)&&valid(tokens(r))))))
      }
      if(axis!=='thread')list.append(hint(deskMessage(axis==='task'?
        'usage.based_on_task_evidence_at_dispatch_multiple':'usage.completed_tasks_show_task_usage_thread_reviews')))
      function addGroups(target,entries){
        let count=0
        const more=btn('link',next,deskMessage('usage.show_more'))
        function next(){
          more.remove()
          const end=Math.min(count+30,entries.length)
          while(count<end)target.append(group(entries[count++],axis))
          if(count<entries.length)target.append(more)
        }
        next()
      }
      if(axis==='thread')addGroups(list,ordered)
      else{
        const matched=ordered.filter(b=>valid(b.total)),unknown=ordered.slice(matched.length)
        list.append(el('div','du-coverage',deskMessage('usage.matched')+matched.length+'/'+ordered.length))
        if(unknown.length)list.append(hint(deskMessage(stats.start?'usage.period_reason':'usage.older_records_may_lack_dispatch_links_submission')))
        addGroups(list,matched)
        if(unknown.length){
          const other=el('details','du-unknown',el('summary','',deskMessage('usage.usage_unavailable')+unknown.length))
          other.ontoggle=()=>{if(other.open&&other.childElementCount===1)addGroups(other,unknown)}
          list.append(other)
        }
      }
      if(!ordered.length)list.append(hint(deskMessage('usage.no_verified_entries')))
    }
    box.append(title,tabs,hint(deskMessage('usage.views_overlap_do_not_add_them_unattributed')),list)
    display(axis)
    return box
  }
  // Attribute only measured turns with a known day. Cumulative baselines,
  // conflicting totals and cross-midnight intervals stay in the all-time view.
  function day(stamp){
    if(typeof stamp!=='string'||!/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(stamp))return ''
    const date=new Date(stamp.replace(' ','T')+'Z')
    if(!Number.isFinite(date.valueOf())||date.toISOString().slice(0,19)!==stamp.replace(' ','T'))return ''
    return stamp.slice(0,10)
  }
  function calendar(report){
    const days=new Map(),dated=new Map(),end=day(report.utc)
    for(const row of report.rows){
      if(row.conflict||tokens(row)===null||!row.id)continue
      const seen=new Set(),dupes=new Set()
      let sum=0
      for(const t of row.turns||[]){
        if(seen.has(t.id))dupes.add(t.id)
        seen.add(t.id)
        if(valid(t.tokens))sum+=t.tokens
      }
      if(!valid(sum)||sum>tokens(row))continue
      for(const t of row.turns||[]){
        if(!t.id||dupes.has(t.id)||!valid(t.tokens)||t.basis==='incomplete'||t.baseline||t.dayUnverified)continue
        const date=day(t.utc)
        if(!date||day(t.lastUtc)!==date||t.utc>t.lastUtc||!end||t.lastUtc>report.utc)continue
        const value=days.get(date)||{total:0,estimated:false}
        value.total+=t.tokens
        value.estimated||=!!(t.estimated||row.estimated||row.source==='account')
        days.set(date,value)
        dated.set(t,date)
      }
    }
    return {days,dated,end}
  }
  function rangeReport(report,calendar,start){
    const make=b=>({...b,total:null,cached:null,turns:0,estimated:false,partialCache:false})
    const info=report.attribution
    const tasks=new Map((info?.tasks||[]).map(b=>[b.id,make(b)]))
    const origins=new Map((info?.origins||[]).map(b=>[b.id,make(b)]))
    const results=new Map((info?.results||[]).map(b=>[b.kind+b.id,make(b)]))
    const add=(b,t,estimated)=>{
      if(!b)return false
      b.total=(b.total??0)+t.tokens;b.turns++;b.estimated||=estimated||b.kind==='review'
      if(valid(t.cacheRead)&&t.cacheRead<=t.tokens)b.cached=(b.cached??0)+t.cacheRead
      else b.partialCache=true
      return true
    }
    let taskUnattributed=0,resultUnattributed=0,originUnattributed=0,known=false
    const rows=report.rows.map(r=>{
      const turns=(r.turns||[]).filter(t=>calendar.dated.has(t)&&calendar.dated.get(t)>=start)
      const row={...r,turns,total:null,unattributed:{task:null,result:null}}
      for(const k of ['cached','input','output','reasoning'])row[k]=null
      if(!turns.length)return row
      known=true
      row.total=0;row.unattributed={task:0,result:0}
      const missing=new Set()
      for(const t of turns){
        const approx=!!(t.estimated||r.estimated||r.source==='account')
        row.estimated||=approx
        row.total+=t.tokens
        for(const k of ['cached','input','output','reasoning']){
          const n=k==='cached'?t.cacheRead:t[k]
          if(!valid(n)||n>t.tokens)missing.add(k)
          else row[k]=(row[k]||0)+n
        }
        if(!add(origins.get(t.origin),t,approx))originUnattributed+=t.tokens
        if(!add(tasks.get(t.task),t,approx))row.unattributed.task+=t.tokens
        if(!t.result||!add(results.get(t.result.kind+t.result.id),t,approx))row.unattributed.result+=t.tokens
      }
      for(const k of missing)row[k]=null
      taskUnattributed+=row.unattributed.task
      resultUnattributed+=row.unattributed.result
      return row
    })
    return {...report,rows,start,attribution:info?{tasks:[...tasks.values()],results:[...results.values()],
      origins:info.origins?[...origins.values()].filter(b=>b.turns):null,originUnattributed:known?originUnattributed:null,
      taskUnattributed:known?taskUnattributed:null,resultUnattributed:known?resultUnattributed:null}:null}
  }
  function trend(index,start,total){
    const entries=[...index.days].filter(([date])=>!start||date>=start).sort(([a],[b])=>b.localeCompare(a))
    const chart=el('div','du-trend',el('strong','',deskMessage('usage.trend')))
    const max=entries.reduce((n,[,v])=>Math.max(n,v.total),1)
    const extra=el('details','du-more-days',el('summary','',deskMessage('usage.view_days')))
    let displayed=0
    function draw(parent,items){
      for(const [date,v] of items){
        const bar=el('progress','')
        bar.max=max;bar.value=v.total;bar.setAttribute('aria-hidden','true')
        parent.append(el('div','du-day',el('time','',date),bar,amount(v.total,v.estimated)))
      }
    }
    for(const [,v] of entries)displayed+=v.total
    draw(chart,entries.slice(0,5))
    if(entries.length>5){
      let cursor=5
      const more=btn('link',()=>{
        more.remove()
        draw(extra,entries.slice(cursor,cursor+30));cursor+=30
        if(cursor<entries.length)extra.append(more)
      },deskMessage('usage.show_more'))
      extra.ontoggle=()=>{if(extra.open&&cursor===5)more.onclick()}
      chart.append(extra)
    }
    if(!entries.length)chart.append(hint(deskMessage('usage.empty_period')))
    if(!start&&valid(total)&&total>displayed)chart.append(el('div','du-hint',deskMessage('usage.excluded'),amount(total-displayed)))
    chart.append(hint(deskMessage('usage.trend_gap')))
    return chart
  }
  const fold=(text,...parts)=>el('details','du-secondary',el('summary','',text),...parts)
  let period=0,axis='thread'
  function render(report){
    const index=calendar(report)
    const choices=el('div','du-tabs du-period'),body=el('div','')
    choices.setAttribute('role','group')
    choices.setAttribute('aria-label',deskMessage('usage.period'))
    if(!index.end)period=0
    function select(n){
      if(n&&!index.end)return
      period=n
      const start=n?new Date(Date.parse(index.end+'T00:00:00Z')-(n-1)*86400000).toISOString().slice(0,10):''
      for(const [days,b] of buttons)b.setAttribute('aria-pressed',String(days===n))
      const stats=start?rangeReport(report,index,start):report
      body.replaceChildren(renderPeriod(stats,index))
    }
    const buttons=[0,7,30].map(n=>{
      const b=btn('',()=>select(n),n?deskMessage('usage.days_back',{n}):deskMessage('usage.all_time'))
      b.disabled=!!(n&&!index.end)
      choices.append(b);return [n,b]
    })
    select(period)
    return el('div','du-report',choices,body,fold(deskMessage('usage.all_quotas'),quotas(report.limits,report.limitsUtc)))
  }
  function renderPeriod(stats,index){
    const rows=stats.rows.slice().sort((a,b)=>(tokens(b)??-1)-(tokens(a)??-1))
    const {total,groups,jobs,known,estimated}=summarize(rows)
    const output=el('div','')
    if(stats.start)output.append(hint(deskMessage('usage.range',{start:stats.start,end:index.end})))
    const measured=stats.start?deskMessage('usage.scope_total'):known&&known===rows.length?deskMessage('usage.total'):deskMessage('usage.known_subtotal')
    output.append(el('div','line du-sum',measured,grow(),amount(total,estimated)))
    output.append(hint(deskMessage('usage.coverage',{n:known,total:rows.length})+
      (estimated?deskMessage('usage.includes_account_estimates_or_sums_of_input'):'')))
    if(rows.some(r=>r.gaps?.length))output.append(hint(deskMessage('usage.some_readings_are_missing_or_invalid_usage')))
    if(rows.some(r=>r.conflict))output.append(hint(deskMessage('usage.when_sources_disagree_only_account_data_is')))
    output.append(trend(index,stats.start,total))
    if(total){
      // One incomplete turn must not obscure other, fully classified turns.
      const classified=stats.start?summarize(rows.flatMap(r=>r.turns.map(t=>({
        total:t.tokens,input:t.input,output:t.output,cached:t.cacheRead,reasoning:t.reasoning
      })))).groups:groups
      output.append(fold(deskMessage('usage.amount_by_kind'),breakdown({total,groups:classified})))
    }
    if(stats.attribution)output.append(attribution(stats))
    const schedules=data.operations?.jobs||[]
    if(schedules.length&&!stats.start){
      const plans=schedules.map(j=>{
        const part=jobs.get(j.id)
        const n=part?.tokens??(j.used===0?0:null)
        const link=btn('du-open',()=>openScheduleFromSettings(j.id),j.title)
        return [el('div','',link,part?el('small','',part.turns+deskMessage('usage.metered_turns')):null),
          String(j.used),amount(n,!!part),fraction(n,total)]
      })
      output.append(fold(deskMessage('settings.scheduled_tasks'),table([deskMessage('settings.scheduled_tasks'),deskMessage('usage.runs'),deskMessage('usage.tokens'),deskMessage('usage.share')],plans),
        hint(deskMessage('usage.runs_include_reserved_and_unconfirmed_attempts_estimates'))))
    }
    if(rows.length){
      const threads=rows.map(row=>{
        const n=tokens(row)
        const source=n===null?deskMessage('usage.missing_data'):row.source==='account'?deskMessage('context-window.account_estimate'):row.source==='session'?deskMessage('context-window.local_session'):deskMessage('usage.unknown_source')
        const note=row.conflict?deskMessage('usage.sources_disagree'):row.gaps?.length?deskMessage('usage.metering_gaps'):''
        return [el('div','',row.label,el('small','',note?source+' · '+note:source)),amount(n,row.source==='account'||row.estimated||!valid(row.total)),fraction(n,total)]
      })
      output.append(fold(deskMessage('usage.source_details'),table([deskMessage('usage.conversations'),deskMessage('usage.tokens'),deskMessage('usage.share')],threads)))
    }
    return output
  }
  function quotas(limits,utc){
    const box=el('div','du-quota')
    if(!limits)return el('div','',box,hint(deskMessage('usage.account_limits_unavailable_refresh_later')))
    const allowed=limits.ordinaryUsageAllowed
    if(typeof allowed==='boolean')box.append(hint(deskMessage(allowed?'usage.regular_quota_available':'usage.regular_quota_unavailable')))
    else box.append(hint(deskMessage('usage.regular_unknown')))
    const unknown=deskMessage('context-window.unknown')
    const credit={available:deskMessage('usage.credit_yes'),empty:deskMessage('usage.credit_no'),
      unlimited:deskMessage('usage.credit_unlimited')}[limits.credits]||unknown
    box.append(el('div','line',deskMessage('usage.credit_label'),grow(),credit),
      el('div','line',deskMessage('usage.reset_credits'),grow(),valid(limits.resetCredits)?String(limits.resetCredits):unknown),
      hint(deskMessage('usage.quota_scope')+(day(utc)?' · '+time(utc).title:'')))
    for(const [key,label] of [['primary',deskMessage('usage.primary_limit')],['secondary',deskMessage('usage.other_limit')]]){
      const item=limits[key]
      if(!valid(item?.used))continue
      const m=item.minutes
      const name=!m?label:m%1440===0?m/1440+deskMessage('usage.d'):m%60===0?m/60+deskMessage('usage.hr'):m+deskMessage('runs.min')
      const meter=el('progress','')
      meter.max=100;meter.value=Math.min(100,item.used)
      meter.setAttribute('aria-label',name+deskMessage('usage.quota_used'))
      const reset=item.reset?new Date(item.reset*1000).toLocaleString(deskFormat(),{
        month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',timeZoneName:'short'}):null
      box.append(el('div','du-window',el('div','line',name,grow(),deskMessage('context-window.used')+item.used+'%'),meter,
        hint(reset?deskMessage('usage.resets')+reset:deskMessage('usage.reset_time_unavailable'))))
    }
    return box
  }
  async function load(){
    if(!section.isConnected||refresh.disabled)return
    if(!permitted()){
      refresh.hidden=true
      content.replaceChildren()
      feedback.textContent=deskMessage('usage.open_settings_from_the_current_coordinator_to')
      return
    }
    refresh.disabled=true
    refresh.classList.add('busy')
    feedback.textContent=deskMessage('usage.checking_conversation_usage_for_this_project')
    try{
      const stats=await api('usage-report')
      if(!section.isConnected)return
      measured=stats.rows.map(r=>r.id).filter(Boolean)
      section.syncAccess()
      if(!permitted())return
      content.replaceChildren(render(stats))
      feedback.textContent=deskMessage('usage.updated')+time(stats.utc).title
    }catch(e){
      if(!section.isConnected)return
      const msg=e.name==='TimeoutError'?deskMessage('usage.usage_request_timed_out'):e.message
      feedback.replaceChildren(el('span','du-error',msg),btn('link',load,deskMessage('environment.retry')))
      content.replaceChildren()
    }finally{
      refresh.disabled=false
      refresh.classList.remove('busy')
    }
  }
  queueMicrotask(load)
  return section
}
