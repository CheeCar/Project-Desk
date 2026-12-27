'use strict'

// Each preference identifies one registration. Reinstalling a language, even
// under the same name, requires a new choice. Ignore legacy browser settings.
const deskLanguages=Object.keys(deskBundles.languages).map(id=>({
  id,name:deskBundles.languages[id]['locale.name'],registration:deskBundles.registrations?.[id]
}))
const deskPreference='project-desk:display:v1:'+(globalThis.location?.pathname||'/')
const deskChoice=item=>item.registration?item.id+'@'+item.registration:item.id
let deskLocale='en'
try{
  const saved=localStorage.getItem(deskPreference)
  deskLocale=deskLanguages.find(item=>deskChoice(item)===saved)?.id||'en'
}catch{}
const sourceText=id=>deskBundles.native[id]??deskBundles.languages.en[id]
const escapeWords=value=>value.replace(/[.*+?^\x24{}()|[\]\\]/g,'\\$&')
const deskFormat=()=>deskLocale==='en'?'en-US':deskLocale
const deskMessage=(id,values={})=>{
  const selected=deskBundles.languages[deskLocale],fallback=deskBundles.languages.en
  const source=Object.hasOwn(selected,id)?selected[id]:Object.hasOwn(fallback,id)?fallback[id]:id
  return source.replace(/\{([a-zA-Z]\w*)\}/g,(token,key)=>Object.hasOwn(values,key)?String(values[key]):token)
}
const deskPluralRules=new Map()
const deskPlural=(id,n,values={},numberOptions)=>{
  if(!deskPluralRules.has(deskLocale))deskPluralRules.set(deskLocale,new Intl.PluralRules(deskFormat()))
  const category=deskPluralRules.get(deskLocale).select(n)
  const labels=deskBundles.languages[deskLocale]
  const suffix=Object.hasOwn(labels,id+'.'+category)?category:
    Object.hasOwn(labels,id+'.other')?'other':n===1?'one':'other'
  return deskMessage(id+'.'+suffix,{...values,n:n.toLocaleString(deskFormat(),numberOptions)})
}
function deskLocaleHeaders(){
  if(deskLocale==='en')return {}
  const registration=deskBundles.registrations?.[deskLocale]
  return {'X-Desk-Locale':deskLocale,...(registration?{'X-Desk-Registration':registration}:{})}
}
// Keep display metadata out of the normalized response, cached records,
// comparisons and subsequent writes. Only opt-in display sites read it.
const deskOverlays=new WeakMap()
function deskPresent(response){
  const view=response?._display
  if(!view)return response
  delete response._display
  if(view.locale!==deskLocale)return response
  function bind(record,fields){
    if(!record||typeof record!=='object'||!fields||typeof fields!=='object')return
    deskOverlays.set(record,{locale:view.locale,fields})
    for(const [key,child] of Object.entries(fields))
      if(typeof child==='object'&&Object.hasOwn(record,key))bind(record[key],child)
  }
  bind(response,view.fields)
  return response
}
function deskDisplay(record,field){
  const overlay=deskOverlays.get(record)
  const value=record?.[field]
  if(!overlay||overlay.locale!==deskLocale)return value
  const translated=overlay.fields[field]
  if(typeof value==='string'&&typeof translated==='string')return translated
  if(Array.isArray(value)&&translated)return value.map((_,index)=>deskDisplay(value,index))
  return value
}

// Bind only the declared shell nodes captured before the application starts.
// An element later repurposed by a form or a chat no longer owns that text.
const deskShell=(()=>{
  const bindings=[]
  for(const element of document.querySelectorAll('[data-label],[data-title],[data-aria],[data-placeholder]')){
    for(const [name,attr] of [['title','title'],['aria','aria-label'],['placeholder','placeholder'],['label','']]){
      const id=element.getAttribute('data-'+name)
      if(!id)continue
      const node=element.firstChild
      const apply=()=>{
        const label=deskMessage(id)
        if(attr)element.setAttribute(attr,label)
        else if(node)node.nodeValue=label
        else element.textContent=label
      }
      bindings.push(apply)
    }
  }
  function update(){
    document.documentElement.lang=deskLocale
    document.documentElement.dir=deskBundles.directions[deskLocale]||'ltr'
    document.title=deskMessage('shell.overview')+' · Project Desk'
    for(const id of ['threads','tasks','context'])
      document.getElementById(id).firstChild.nodeValue=deskMessage('shell.'+id)
    for(const apply of bindings)apply()
  }
  update()
  return update
})()

// Only module-level label factories belong here. Per-view listeners would
// retain closed conversations and their drafts.
const deskLabelUpdates=[]
function deskButtonTitle(node,key,suffix=''){
  node.title=deskMessage(key)+suffix
  node.setAttribute('aria-label',node.title)
}
function deskOnLanguage(update){
  update(false)
  if(deskLanguages.length>1)deskLabelUpdates.push(update)
}
function chooseDeskLanguage(code){
  const item=deskLanguages.find(choice=>choice.id===code)
  if(!item||item.id===deskLocale)return false
  let saved=false
  try{
    localStorage.setItem(deskPreference,deskChoice(item))
    saved=localStorage.getItem(deskPreference)===deskChoice(item)
  }catch{}
  deskLocale=item.id
  deskShell()
  for(const update of deskLabelUpdates)update(true)
  return saved
}
