// Use the release interpreter and UI, a temporary database and synthetic media only.
import {chromium} from '@playwright/test'
import {spawn,execFileSync} from 'node:child_process'
import {mkdtempSync,mkdirSync,readFileSync,existsSync,copyFileSync,readdirSync} from 'node:fs'
import {setTimeout as wait} from 'node:timers/promises'
import path from 'node:path'
import assert from 'node:assert/strict'
const base=path.resolve('.test-data')
mkdirSync(base,{recursive:true})
const home=mkdtempSync(path.join(base,'workbench-'))
const dist=path.resolve('dist/Needle/internal')
const root=path.join(home,'Recordings')
const folder=path.join(root,'Album')
const output=path.join(home,'Output')
const converted=path.join(home,'Converted')
const port=path.join(home,'port.txt')
mkdirSync(folder,{recursive:true})
mkdirSync(output)
mkdirSync(converted)
const ffmpeg=path.resolve(process.env.NEEDLE_TEST_FFMPEG||'dist/Needle/ffmpeg.exe')
const encode=(...args)=>execFileSync(ffmpeg,['-nostdin','-nostats','-loglevel','error','-n',...args],{windowsHide:true,timeout:20000})
const clip=path.join(folder,'North - Harbor.wav')
encode('-f','lavfi','-i','anullsrc=r=44100:cl=stereo','-t','1','-c:a','pcm_s16le',clip)
const original=readFileSync(clip)
for(const name of ['Station','Moon','Island','Island (Official Audio)'])copyFileSync(clip,path.join(folder,'North - '+name+'.wav'))
encode('-f','lavfi','-i','color=cyan:s=160x160','-frames:v','1',path.join(folder,'cover.jpg'))
const code=String.raw`
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import os,sys
import app,organizer,studio,youtube_search
base=Path(sys.argv[1])
studio._choose=lambda kind, initial=None: str(base/("Recordings" if kind=="source" else "Output"))
def choose(mode,track):
    folder=base/"Recordings" if mode=="folder" else None
    source=organizer._match(folder,track) if folder else base/"Recordings"/"Album"/"North - Harbor.wav"
    return Path(os.environ["FFMPEG_PATH"]),source,base/"Converted",folder
def details(request,deadline):
    url=urlsplit(request.full_url)
    assert (url.scheme,url.netloc,url.path)==("https","www.youtube.com","/oembed")
    if parse_qs(url.query).get("url")==["https://www.youtube.com/watch?v=Offline1234"]:
        raise TimeoutError
    assert parse_qs(url.query)=={"url":["https://www.youtube.com/watch?v=Ab_01234-X9"],"format":["json"]}
    return '{"title":"North - Harbor (Official Audio)","type":"video"}'
organizer._choose=choose
youtube_search.public_playlist._read=details
sys.argv=["app.py","--test-port-file",str(base/"port.txt")]
app.main()
`
const child=spawn(path.join(dist,'runtime/pythonw.exe'),['-I','-S','-B','-X','utf8','-c',code,home],
 {cwd:dist,env:{...process.env,FFMPEG_PATH:ffmpeg},windowsHide:true,stdio:'ignore'})
let browser,page,url
try{
 for(let i=0;i<150&&!existsSync(port)&&child.exitCode===null;i++)await wait(100)
 url=readFileSync(port,'utf8')
 browser=await chromium.launch({channel:'chrome',headless:true})
 page=await browser.newPage({viewport:{width:1366,height:900}})
 const events=[]
 page.on('pageerror',e=>events.push(e.message))
 page.setDefaultTimeout(12000)
 const click=name=>page.getByRole('button',{name,exact:true}).click()
 const shot=async name=>{
   await page.screenshot({path:path.join(base,name+'.png'),fullPage:true})
   assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),name+' body overflow')
   assert(await page.locator('dialog[open]').evaluateAll(items=>items.every(el=>el.scrollWidth<=el.clientWidth+1)),name+' dialog overflow')
 }
 await page.goto(url)
 await page.locator('.doConvert:not(:disabled)').waitFor()
 assert(await page.getByRole('radio',{name:'Best available'}).isChecked())
 await shot('studio-convert')
 await click('Choose file & convert')
 const saved=page.locator('.savedAudio')
 await saved.getByText('Saved FLAC',{exact:true}).waitFor()
 assert(existsSync(path.join(converted,'North','North - Harbor.flac')))
 await click('Convert another track')
 const link=page.locator('#songLink')
 await link.fill('https://youtu.be/Ab_01234-X9?list=discard&si=private')
 await click('Get details from YouTube')
 assert.equal(await page.getByLabel('Title',{exact:true}).inputValue(),'Harbor')
 assert.equal(await page.getByLabel('Artist',{exact:true}).inputValue(),'North')
 await page.getByLabel('Album',{exact:true}).fill('Sea')
 await page.getByRole('radio',{name:'MP3'}).check()
 await click('Find a matching file in a folder')
 await saved.getByText('Saved MP3',{exact:true}).waitFor()
 const mp3=path.join(converted,'North','Sea','North - Harbor.mp3')
 const copy=readFileSync(mp3)
 assert(copy.includes('https://www.youtube.com/watch?v=Ab_01234-X9'))
 assert(!copy.includes('si=private'))
 await click('Reuse previous folders')
 await page.getByRole('alert').filter({hasText:'already exists'}).waitFor()
 assert.deepEqual(readFileSync(mp3),copy)
 await page.getByRole('radio',{name:'FLAC'}).check()
 await click('Reuse previous folders')
 await saved.getByText('Saved FLAC',{exact:true}).waitFor()
 assert(existsSync(path.join(converted,'North','Sea','North - Harbor.flac')))
 assert.deepEqual(readFileSync(clip),original)
 await page.setViewportSize({width:320,height:720})
 await shot('studio-convert-phone')
 await page.setViewportSize({width:1366,height:900})
 await click('Convert another track')
 await link.fill('https://music.youtube.com/watch?v=Offline1234&si=discard')
 await page.getByRole('radio',{name:'MP3'}).check()
 await click('Check playlist')
 await click('Convert audio')
 assert(await page.getByRole('radio',{name:'MP3'}).isChecked())
 assert.match(await link.inputValue(),/Offline1234/)
 await click('Choose file & convert')
 await saved.getByText(/YouTube was unavailable/).waitFor()
 const offline=readFileSync(path.join(converted,'North','North - Harbor.mp3'))
 assert(offline.includes('https://www.youtube.com/watch?v=Offline1234'))
 assert(!offline.includes('si=discard'))
 assert.deepEqual(readFileSync(clip),original)
 await click('Check playlist')
 await page.locator('.primary:not(:disabled)').waitFor()
 await page.locator('.scan').evaluate(el=>{
   const dataTransfer=new DataTransfer()
   dataTransfer.items.add(new File(['North - Harbor\nNorth - Station\nNorth - Moon\nNorth - Island\nNorth - Willow'],'Set.txt'))
   el.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer}))
 })
 await page.waitForFunction(()=>document.querySelector('#titles').value.includes('Willow'))
 await page.getByLabel('Music folder path').fill(root)
 await click('Scan library')
 await page.getByText('80% matched').waitFor()
 await page.getByLabel('Watch folder').check()
 await page.getByText(/Report refreshed at/).waitFor()
 copyFileSync(clip,path.join(folder,'North - Willow.wav'))
 await page.getByText('100% matched').waitFor({timeout:24000})
 await page.getByLabel('Watch folder').uncheck()
 await click('Organize playlist')
 await click('Choose recordings')
 await click('Choose destination')
 await click('Preferences')
 await page.getByLabel('Filename template').fill('{artist}/{album}/{track} - {title}')
 await page.getByLabel('Report layout').selectOption('grid')
 await page.getByLabel(/Remember the selected source/).check()
 await click('Save preferences')
 await page.getByText('Preferences saved on this PC.').waitFor()
 await click('Queue')
 await click('Files & quality')
 await click('Analyze files')
 await page.getByText(/6 analyzed · 0 failed/).waitFor({timeout:30000})
 await page.locator('.studioRow img').first().waitFor()
 await page.locator('.studioRow button').first().click()
 await page.waitForFunction(()=>document.querySelector('audio')?.readyState>=2)
 await shot('studio-files')
 await click('Stop playback')
 await click('Queue')
 const row=name=>page.locator('.studioRow').filter({hasText:name})
 await row('Island').getByRole('button',{name:'Review'}).click()
 assert.equal(await page.locator('.comparison article').count(),2)
 await shot('studio-compare')
 await click('Done')
 await row('Harbor').getByRole('button',{name:'Edit tags'}).click()
 await page.getByLabel('Album',{exact:true}).fill('Sea')
 await page.getByLabel('Track',{exact:true}).fill('4')
 await click('Preview name & tags')
 await page.getByText(/04 - Harbor\.flac/).first().waitFor()
 await click('Back to queue')
 await shot('studio-queue')
 await page.getByText('Album and artwork options').click()
 assert(await page.getByLabel('Save album covers').isVisible())
 await page.getByText('Album and artwork options').click()
 await page.setViewportSize({width:320,height:720})
 await shot('studio-phone')
 await click('Preferences')
 await shot('studio-prefs')
 await click('Queue')
 await page.setViewportSize({width:1366,height:900})
 let inject=true,first=true
 await page.route('**/api/studioWrite',async route=>{
   const data=route.request().postDataJSON()
   if(first){first=false;await wait(1300)}
   if(data.index===1&&inject){
      inject=false
      return route.fulfill({status:400,json:{error:'Synthetic write failure'}})
   }
   return route.continue()
 })
 await click('Organize 4 selected')
 await click('Pause')
 await row('Moon').getByRole('button',{name:'Skip'}).click()
 await page.getByText(/1 of 4/).first().waitFor()
 await click('Resume')
 await page.getByText(/2 saved · 1 failed · 1 skipped/).waitFor()
 assert(existsSync(path.join(output,'North','Sea','04 - Harbor.flac')))
 await shot('studio-retry')
 await click('Retry failed (1)')
 await page.getByText(/1 saved · 0 failed/).waitFor()
 assert.deepEqual(readFileSync(clip),original)
 assert.equal(readdirSync(output,{recursive:true}).filter(s=>s.endsWith('.flac')).length,3)
 await click('Close organizer')
 await page.locator('.results.grid').waitFor()
 await click('Show all')
 assert.equal(await page.getByText('Organized on this PC').count(),3)
 assert.equal(await page.locator('.track img.album').count(),4)
 await shot('studio-dashboard')
 await page.setViewportSize({width:320,height:720})
 await shot('studio-phone-grid')
 assert.deepEqual(events,[])
 console.log('Passed packaged file conversion, link metadata, folder reuse, overwrite prevention, studio, folder watching, drop, analysis and thumbnails, playback, duplicate comparison, tag preview, layouts, pause/resume, skip, retry, saved copies, report refresh and original preservation.')
}catch(e){
 if(page){
   console.error((await page.locator('body').innerText()).slice(-1400))
   await page.screenshot({path:path.join(base,'studio-failure.png'),fullPage:true})
 }
 throw e
}finally{
 await browser?.close()
 if(url&&child.exitCode===null){
   const origin=new URL(url).origin
   await fetch(origin+'/api/quit',{method:'POST',headers:{'content-type':'application/json','origin':origin,'x-needle':new URL(url).hash.slice(1)},body:'{}'}).catch(()=>{})
 }
}
