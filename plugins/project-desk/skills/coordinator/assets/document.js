'use strict'

// File contents become text nodes. No Markdown-provided URLs, HTML or styles.
const deskDocument=(()=>{
  const maxText=512*1024,maxRows=150,maxColumns=24,maxCell=2048
  const hint=text=>el('div','dd-hint',text)
  const limit=()=>{throw new RangeError('preview limit')}
  function region(node,label){
    node.tabIndex=0
    node.setAttribute('role','region')
    node.setAttribute('aria-label',label)
    return node
  }
  function raw(text,wrap=false){
    return region(el('pre',wrap?'dd-code dd-wrap':'dd-code',el('code','',text)),deskMessage('document.file_content'))
  }
  function sheet(rows,cut,md=null,align=[]){
    const width=Math.min(maxColumns,Math.max(...rows.map(r=>r.length)))
    if(md&&(md.cells-=rows.length*width)<0)limit()
    const head=el('thead',''),body=el('tbody','')
    const table=el('table','',head,body)
    for(const [i,row] of rows.entries()){
      const tr=el('tr','')
      for(let j=0;j<width;j++){
        let text=row[j]??''
        if(!i&&!text)text=deskMessage('document.column')+(j+1)
        if(text.length>maxCell){text=text.slice(0,maxCell)+'…';cut.cell=true}
        const number=!md&&i&&/^-?\d+(\.\d+)?%?$/.test(text)
        const cell=el(i?'td':'th',align[j]||(number?'dd-right':''))
        if(!i)cell.scope='col'
        if(md)inline(cell,text,md)
        else cell.textContent=text
        tr.append(cell)
      }
      if(i)body.append(tr)
      else head.append(tr)
    }
    const label=(rows.length-1)+(cut.rows?'+':'')+deskMessage('document.rows')+width+(cut.columns?'+':'')+deskMessage('document.columns')
    const frame=el('div','dd-grid',region(el('div','dd-scroll',table),label))
    if(!md)frame.append(hint(label+deskMessage('document.first_row_is_the_header')))
    if(cut.rows||cut.columns||cut.cell)frame.append(hint(deskMessage('document.some_rows_columns_or_cells_were_truncated')))
    return frame
  }
  function delimited(text,separator){
    const rows=[],cut={}
    let row=[],value='',quoted=false,closed=false
    function finish(){
      if(row.length<maxColumns)row.push(value)
      else cut.columns=true
      value='';closed=false
    }
    for(let i=0;i<text.length;i++){
      if(rows.length>maxRows){cut.rows=true;break}
      const c=text[i]
      if(quoted){
        if(c!=='"')value+=c
        else if(text[i+1]==='"'){value+='"';i++}
        else{quoted=false;closed=true}
      }else if(c===separator)finish()
      else if(c==='\r'||c==='\n'){
        finish();rows.push(row);row=[]
        if(c==='\r'&&text[i+1]==='\n')i++
      }else if(closed||c==='"'&&value)throw new SyntaxError()
      else if(c==='"')quoted=true
      else value+=c
    }
    if(quoted)throw new SyntaxError()
    if(row.length||value||closed){finish();rows.push(row)}
    return sheet(rows,cut)
  }
  // Validate JSON, then reindent the original tokens. Re-serializing parsed
  // values would round long identifiers, reorder numeric keys and drop duplicates.
  function prettyJSON(text){
    JSON.parse(text)
    let out='',depth=0,string=false,last=''
    const newline=()=>'\n'+'  '.repeat(depth)
    for(let i=0;i<text.length;i++){
      if(out.length>2*maxText)limit()
      const c=text[i]
      if(string){
        out+=c
        if(c==='\\')out+=text[++i]
        else if(c==='"')string=false
        continue
      }
      if(/\s/.test(c))continue
      const closing=c==='}'||c===']'
      const empty=(last==='{'||last==='[')&&closing
      if(closing)depth--
      if(!empty&&(closing||last==='{'||last==='['||last===','))out+=newline()
      out+=c===':'?': ':c
      if(c==='"')string=true
      if((c==='{'||c==='[')&&++depth>48)limit()
      last=c
    }
    return raw(out)
  }

  function inline(node,text,budget){
    const marks=/\x60([^\x60\n]+)\x60|\*\*([^*\n]+)\*\*|__([^_\n]+)__|\*([^*\n]+)\*|~~([^~\n]+)~~/g
    let offset=0
    for(const m of text.matchAll(marks)){
      if(--budget.nodes<0)limit()
      node.append(text.slice(offset,m.index),el(m[1]?'code':m[4]?'em':m[5]?'del':'strong','',m[1]||m[2]||m[3]||m[4]||m[5]))
      offset=m.index+m[0].length
    }
    node.append(text.slice(offset))
    return node
  }
  function columns(line){
    const cells=line.trim().replace(/^\|/,'').replace(/(?<!\\)\|$/,'').split(/(?<!\\)\|/,maxColumns+1)
    return cells.map(s=>s.trim().replace(/\\\|/g,'|'))
  }
  function markdown(text){
    const lines=text.replace(/\r\n?/g,'\n').split('\n',12001)
    if(lines.length>12000)limit()
    const article=el('article','dd-md'),budget={nodes:2200,cells:4000}
    const fence=/^ {0,3}(\x60{3,}|~{3,})(.*)$/
    const heading=/^ {0,3}(#{1,6})[ \t]+(\S.*)$/
    const item=/^ {0,3}(?:[-+*]|(\d{1,9})[.)])[ \t]+(\S.*)$/
    const quote=/^ {0,3}> ?/,rule=/^ {0,3}([-*_])\1{2,}\s*$/
    const rich=(tag,s)=>inline(el(tag,''),s,budget)
    function tableStart(i){
      if(!lines[i].includes('|')||!lines[i+1]?.includes('-'))return false
      const dividers=columns(lines[i+1])
      return dividers.every(s=>/^:?-+:?$/.test(s))&&columns(lines[i]).length===dividers.length
    }
    function starts(i){
      const s=lines[i]
      return !s.trim()||fence.test(s)||heading.test(s)||quote.test(s)||item.test(s)||rule.test(s)||tableStart(i)
    }
    let i=0
    while(i<lines.length){
      const line=lines[i]
      if(!line.trim()){i++;continue}
      if(--budget.nodes<0)limit()
      let match
      if((match=fence.exec(line))){
        const marker=match[1],start=++i
        while(i<lines.length){
          const end=/^ {0,3}(\x60+|~+)\s*$/.exec(lines[i])
          if(end&&end[1][0]===marker[0]&&end[1].length>=marker.length)break
          i++
        }
        const lang=match[2].trim().slice(0,42)
        const block=raw(lines.slice(start,i).join('\n'))
        if(lang)block.prepend(el('small','dd-lang',lang))
        article.append(block);i++
      }else if((match=heading.exec(line))){
        article.append(rich('h'+match[1].length,match[2].trim()));i++
      }else if(rule.test(line)){
        article.append(el('hr',''));i++
      }else if(quote.test(line)){
        const parts=[]
        while(i<lines.length&&quote.test(lines[i]))parts.push(lines[i++].replace(quote,''))
        article.append(rich('blockquote',parts.join('\n')))
      }else if((match=item.exec(line))){
        const ordered=!!match[1],list=el(ordered?'ol':'ul','')
        if(ordered)list.start=Number(match[1])
        while(i<lines.length&&(match=item.exec(lines[i]))&&!!match[1]===ordered){
          if(--budget.nodes<0)limit()
          list.append(rich('li',match[2]));i++
        }
        article.append(list)
      }else if(tableStart(i)){
        const rows=[columns(lines[i++])],cut={columns:false}
        const align=columns(lines[i++]).map(s=>s.endsWith(':')?(s.startsWith(':')?'dd-center':'dd-right'):'')
        while(i<lines.length&&lines[i].includes('|')){
          if(rows.length<=maxRows)rows.push(columns(lines[i]))
          else cut.rows=true
          i++
        }
        cut.columns=rows.some(r=>r.length>maxColumns)
        article.append(sheet(rows,cut,budget,align))
      }else{
        const start=i++
        while(i<lines.length&&!starts(i))i++
        article.append(rich('p',lines.slice(start,i).join(' ')))
      }
    }
    return article
  }

  function picture({name,image,mime}){
    const error=()=>hint(deskMessage('document.unsupported_image_format_or_damaged_file'))
    if(typeof image!=='string'||image.length>6*1024*1024)return error()
    const match=/^data:(image\/(?:png|jpeg|gif|webp));base64,/.exec(image)
    if(!match||mime&&mime!==match[1])return error()
    const body=image.slice(match[0].length)
    if(body.length%4||!/^[a-zA-Z0-9+/]+={0,2}$/.test(body))return error()
    const padding=body.endsWith('==')?2:body.endsWith('=')?1:0
    if(3*body.length/4-padding>4*1024*1024)return error()
    const magic=atob(body.slice(0,24))
    const signatures={'image/png':/^\x89PNG\r\n\x1a\n/,'image/jpeg':/^\xff\xd8\xff/,
      'image/gif':/^GIF8[79]a/,'image/webp':/^RIFF[\s\S]{4}WEBP/}
    if(!signatures[match[1]].test(magic))return error()
    const img=el('img','')
    img.alt=name||deskMessage('document.images');img.decoding='async'
    const zoom=el('small','','')
    const fit=btn('',()=>resize(null),deskMessage('document.fit'))
    const actual=btn('',()=>resize(1),deskMessage('document.actual_size'))
    const minus=btn('',()=>resize(ratio()/1.5),'−'),plus=btn('',()=>resize(ratio()*1.5),'+')
    minus.setAttribute('aria-label',deskMessage('document.zoom_out'));plus.setAttribute('aria-label',deskMessage('document.zoom_in'))
    const tools=el('div','dd-tools',fit,actual,grow(),minus,zoom,plus)
    const stage=region(el('div','dd-photo',img),deskMessage('document.image_preview'))
    const panel=el('div','',tools,stage)
    const ratio=()=>img.clientWidth/img.naturalWidth
    function resize(n){
      if(!img.naturalWidth)return
      if(n===null)img.removeAttribute('width')
      else img.width=Math.max(1,Math.round(img.naturalWidth*Math.min(4,Math.max(1/64,n))))
      fit.setAttribute('aria-pressed',String(n===null))
      actual.setAttribute('aria-pressed',String(n===1))
      zoom.textContent=n===null?deskMessage('document.fit_to_view'):Math.round(100*img.width/img.naturalWidth)+'%'
    }
    img.onload=()=>{
      resize(null)
      panel.append(hint(img.naturalWidth+' × '+img.naturalHeight+' px'))
    }
    img.onerror=()=>panel.replaceChildren(error())
    img.src=image
    return panel
  }
  function format(name,mime){
    const ext=name.split('.').at(-1).toLowerCase()
    const type=(mime||'').split(';')[0]
    if(ext==='md'||ext==='markdown'||type==='text/markdown')return 'Markdown'
    if(ext==='tsv'||type==='text/tab-separated-values')return 'TSV'
    if(ext==='csv'||type==='text/csv')return 'CSV'
    if(ext==='json'||type==='application/json')return 'JSON'
    if(/^(?:js|mjs|cjs|jsx|ts|tsx|py|rb|sh|bash|zsh|go|c|cpp|cs|java|swift|rs|php|sql|html|xml|svg|css|toml|ya?ml)$/.test(ext))return sourceText('document.code')
    return sourceText('document.text')
  }
  function render(file){
    const {name='',text,image,mime,reason}=file
    const root=el('section','desk-document')
    if(reason||image||typeof text!=='string'||!text){
      root.append(reason?hint(reason):image?picture(file):hint(text===''?deskMessage('document.file_is_empty'):deskMessage('document.nothing_to_preview')))
      return root
    }
    if(text.length>maxText){root.append(hint(deskMessage('document.file_exceeds_the_text_preview_limit')));return root}
    const type=format(name,mime)
    const source=raw(text,type===sourceText('document.text'))
    const clean=text.replace(/^\ufeff/,'')
    const tools=el('div','dd-tools',el('small','dd-type',type===sourceText('document.text')?deskMessage('document.text'):type===sourceText('document.code')?deskMessage('document.code'):type))
    let rich
    try{
      if(clean.trim()){
        if(type==='Markdown')rich=markdown(clean)
        if(type==='CSV'||type==='TSV')rich=delimited(clean,type==='CSV'?',':'\t')
        if(type==='JSON')rich=prettyJSON(clean)
      }
    }catch(e){
      if(!(e instanceof RangeError||e instanceof SyntaxError))throw e
      root.append(hint(e instanceof RangeError?deskMessage('document.this_document_is_too_complex_to_preview'):type+deskMessage('document.format_error_showing_source')))
    }
    const wrap=btn('',()=>setWrap(!source.classList.contains('dd-wrap')),deskMessage('document.wrap_lines'))
    function setWrap(enabled){
      source.classList.toggle('dd-wrap',enabled)
      wrap.setAttribute('aria-pressed',String(enabled))
    }
    const view=btn('',()=>showSource(false),deskMessage('backups.preview')),original=btn('',()=>showSource(true),deskMessage('document.source'))
    function showSource(on){
      if(rich)rich.hidden=on
      source.hidden=!on
      wrap.hidden=!on
      view.setAttribute('aria-pressed',String(!on))
      original.setAttribute('aria-pressed',String(on))
    }
    if(rich)tools.append(view,original)
    else setWrap(type===sourceText('document.text'))
    showSource(!rich)
    const copy=btn('',async()=>{
      try{
        await navigator.clipboard.writeText(text)
        notice(deskMessage('document.source_copied'))
      }catch{
        showSource(true)
        window.getSelection()?.selectAllChildren(source)
        notice(deskMessage('document.source_selected_press_c_or_ctrl_c'))
      }
    },icon('copy'),deskMessage('document.copy_source'))
    tools.append(grow(),wrap,copy)
    root.prepend(tools)
    if(rich)root.append(rich)
    root.append(source)
    return root
  }
  return {render}
})()
