"""Local Chromium geometry probe for translated Overview controls."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import desk_catalog

WIDTHS = (320, 375, 630, 910)
ASSETS = desk_catalog.LOCALES.parent / "assets"


def page(tag, overlay):
    ui = desk_catalog.english()["languages"]["en"]
    if overlay:
        ui.update(overlay["ui"])
    # Use only our own static shell and CSS. There is no server or page session.
    markup = (ASSETS / "index.html").read_text(encoding="utf-8")
    markup = re.sub(r"<link[^>]*>|<script[^>]*></script>", "", markup)
    styles = "\n".join((ASSETS / name).read_text(encoding="utf-8")
                       for name in ("panel.css", "chat.css", "library.css", "settings.css", "activity.css"))
    args = dict(widths=WIDTHS, tag=tag, dir=overlay["dir"] if overlay else "ltr",
                ui=ui, markup=markup, styles=styles)
    # Encode text as data, including any HTML closing delimiters in the shell.
    payload = json.dumps(args, ensure_ascii=True).replace("<", r"\u003c")
    return ("""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<body><script>const fixture=""" + payload + "\n" + PROBE + "</script></body>")


PROBE = r"""
const measurements=[],overflow=[]
for(const width of fixture.widths){
  const frame=document.createElement('iframe')
  frame.width=width;frame.height=700;frame.style.border='none'
  document.body.append(frame)
  const doc=frame.contentDocument
  doc.open();doc.write(fixture.markup);doc.close()
  doc.documentElement.lang=fixture.tag
  doc.documentElement.dir=fixture.dir
  const style=doc.createElement('style')
  style.textContent=fixture.styles
  doc.head.append(style)
  const text=key=>fixture.ui[key]
  const icon=shape=>{
    const node=doc.createElementNS('http://www.w3.org/2000/svg','svg')
    node.setAttribute('class',shape)
    return node
  }
  const measure=(node,key)=>{
    const rect=node.getBoundingClientRect()
    if(!rect.width||!rect.height)throw Error('Missing control')
    const item={width,key,client:node.clientWidth,scroll:node.scrollWidth,
      height:node.clientHeight,content:node.scrollHeight}
    measurements.push(item)
    if(item.scroll>item.client+1||item.content>item.height+1||rect.left < -1||rect.right>width+1)
      overflow.push(item)
  }
  const byId=id=>doc.getElementById(id)
  for(const id of ['threads','tasks','context']){
    byId(id).textContent=text('shell.'+id)
  }
  byId('name').textContent='Verification workspace'
  byId('project').prepend(icon('folder'))
  byId('project').append(icon('down'))
  for(const key of ['thread.new','panel.new_task']){
    byId('create').replaceChildren(icon('plus'),text(key))
    measure(byId('create'),key)
    const parent=byId('create').parentElement,project=byId('project'),name=byId('name')
    const item=measurements.at(-1),bounds=parent.getBoundingClientRect()
    item.header={client:parent.clientWidth,scroll:parent.scrollWidth,name:name.clientWidth}
    const outside=[project,byId('create'),byId('alerts'),byId('settings')].some(node=>{
      const rect=node.getBoundingClientRect()
      return rect.left<bounds.left-6||rect.right>bounds.right+6
    })
    if((outside||parent.scrollWidth>parent.clientWidth+1||name.clientWidth<42)&&!overflow.includes(item))
      overflow.push(item)
  }
  for(const id of ['threads','tasks','context'])measure(byId(id),'shell.'+id)
  const box=doc.createElement('dialog')
  box.id='desk-settings'
  const shell=doc.createElement('div'),nav=doc.createElement('nav')
  shell.className='ps-shell';shell.dataset.columns='2';nav.className='ps-nav'
  box.append(shell);shell.append(nav);doc.body.append(box)
  const controls=['settings.general','settings.models','settings.notifications','settings.memory',
    'settings.environment','context-window.context','settings.usage','settings.advanced']
  for(const key of controls){
    const item=doc.createElement('button'),label=doc.createElement('span')
    label.className='ps-tab-label';label.textContent=text(key)
    item.append(label);nav.append(item)
  }
  box.showModal()
  controls.forEach((key,i)=>measure(nav.children[i],key))
  box.close()
  frame.remove()
}
const output=document.createElement('pre')
output.id='geometry'
output.textContent=JSON.stringify({measured:true,locale:fixture.tag,widths:fixture.widths,measurements,overflow})
document.body.replaceChildren(output)
"""


def measure(browser, tag, overlay):
    candidates = [browser] if browser else [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium", "chromium", "google-chrome", "chromium-browser"]
    exe = next((shutil.which(item) for item in candidates if shutil.which(item)), None)
    if not exe:
        raise ValueError("Layout not measured. Specify an installed Chromium browser with --browser")
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".layout-") as work:
        root = Path(work)
        file = root / "controls.html"
        file.write_text(page(tag, overlay), encoding="utf-8")
        args = [exe, "--headless", "--dump-dom", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-component-update", "--disable-default-apps",
                "--disable-extensions", "--disable-sync", "--disable-breakpad", "--disable-crash-reporter",
                "--disable-gpu", "--host-resolver-rules=MAP * ~NOTFOUND", "--use-mock-keychain",
                "--password-store=basic", "--user-data-dir=" + str(root / "profile"), file.as_uri()]
        try:
            result = subprocess.run(args, cwd=root, env={"HOME": work, "TMPDIR": work, "PATH": os.defpath},
                                    timeout=30, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Layout not measured. The local browser timed out") from exc
        match = re.search(rb'<pre id="geometry">([^<]+)</pre>', result.stdout)
        if result.returncode or not match:
            raise ValueError("Layout not measured. Check local browser access")
        report = json.loads(match[1])
        if (not report.get("measured") or report.get("widths") != list(WIDTHS)
                or len(report.get("measurements", [])) != len(WIDTHS) * 13):
            raise ValueError("Layout not measured at all requested widths")
        return report
