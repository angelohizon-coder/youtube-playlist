// Exercise the packaged UI and loopback API with silent recordings and no external services.
import {chromium} from '@playwright/test'
import assert from 'node:assert/strict'
import {execFileSync,spawn} from 'node:child_process'
import {copyFileSync,existsSync,mkdirSync,mkdtempSync,readFileSync,readdirSync,writeFileSync} from 'node:fs'
import path from 'node:path'
import {setTimeout as wait} from 'node:timers/promises'

const base=path.resolve('.test-data')
mkdirSync(base,{recursive:true})
const home=mkdtempSync(path.join(base,'batch-'))
const dist=path.resolve('dist/Needle/internal')
const library=path.join(home,'Recordings','Album')
const alternate=path.join(home,'Alternate','Disc 1')
const output=path.join(home,'Output')
const port=path.join(home,'port.txt')
const driveLog=path.join(home,'downloads.txt')
const temp=path.join(home,'Temp')
for(const dir of [library,alternate,output,temp])mkdirSync(dir,{recursive:true})
const ffmpeg=path.resolve(process.env.NEEDLE_TEST_FFMPEG||'dist/Needle/ffmpeg.exe')
const silent=path.join(home,'Manual.wav')
execFileSync(ffmpeg,['-nostdin','-nostats','-loglevel','error','-n','-f','lavfi','-i',
 'anullsrc=r=44100:cl=stereo','-t','1','-c:a','pcm_s16le',silent],{windowsHide:true,timeout:20000})
const original=readFileSync(silent)
const ready=['Harbor','Station','Frost','Comet']
const source=title=>path.join(title==='Willow'?alternate:library,'North - '+title+'.wav')
for(const title of [...ready,'Willow'])copyFileSync(silent,source(title))

const code=String.raw`
from pathlib import Path
import sys,shutil,traceback,json
base=Path(sys.argv[1])
def offline(event,args):
    if event=="socket.connect" or (event=="socket.getaddrinfo" and args[0] not in ("127.0.0.1","localhost")):
        (base/"unexpected-network.txt").write_text(event)
        raise AssertionError("Unexpected network request")
sys.addaudithook(offline)
import app,studio,google_api,public_playlist
from media import MediaFiles
app.choose_folder=lambda: str(base/"Recordings")
def choose(kind,initial=None):
    return str(base/{"source":"Alternate","output":"Output","file":"Manual.wav"}[kind])
studio._choose=choose
read_playlist=public_playlist.playlist
def hidden_page(request,deadline):
    assert request.full_url=="https://www.youtube.com/playlist?list=PLHidden&hl=en"
    rows=[]
    for i,title in enumerate(("Harbor","Station","Willow"),1):
        rows.append({"playlistVideoRenderer":{
            "index":{"simpleText":str(i)},"title":{"simpleText":title},"videoId":f"Hidden{i:05d}",
            "shortBylineText":{"simpleText":"North - Topic"},"isPlayable":i!=2}})
    listing={"playlistVideoListRenderer":{"playlistId":"PLHidden","contents":rows}}
    section={"itemSectionRenderer":{"contents":[listing]}}
    content={"sectionListRenderer":{"contents":[section]}}
    tab={"tabRenderer":{"selected":True,"content":content}}
    data={"contents":{"twoColumnBrowseResultsRenderer":{"tabs":[tab]}},
          "header":{"playlistHeaderRenderer":{"numVideosText":{"simpleText":"4 videos"}}},
          "alerts":[{"alertWithButtonRenderer":{"type":"INFO","text":{"simpleText":"1 unavailable video is hidden"}}}]}
    return "<script>var ytInitialData = "+json.dumps(data)+";</script>"
public_playlist._read=hidden_page
def playlist(key):
    if key=="PLHidden":
        return read_playlist(key)
    titles={"PLBatch":["Harbor","Willow","Station","Frost","Comet"],
            "PLDrive":["Canal","Amber","Beacon","Delta","Canal"]}[key]
    return [dict(title=title,artist="North",channel="North - Topic",videoId=f"{key[2:]}{i:06d}")
            for i,title in enumerate(titles)]
public_playlist.playlist=playlist

# Start disconnected. The test can enable a simulated account on the next page load.
info=app.Library.info
def account(self):
    if (base/"account.txt").exists():
        self.set("auth","test-only")
        self.set("drive",True)
        self.set("downloads",(base/"account.txt").read_text()=="downloads")
    return info(self)
app.Library.info=account
def token(self):
    assert self.setting("auth")=="test-only"
    return "offline"
app.Library.token=token
def drive_files(token,folder):
    assert token=="offline" and google_api._source_id(folder,drive=True)=="test-drive"
    files=MediaFiles()
    for key,title in (("confirmed","Canal"),("copy1","Beacon"),("copy2","Beacon"),("delta","Delta")):
        name="North - "+title+".wav"
        files.append(dict(id=key,name=name,path=f"Drive/{key}/{name}",version="42",
                          url=f"https://drive.google.com/file/d/{key}/view"))
    return files
google_api.drive_files=drive_files
def download_file(token,file_id,destination,*,expected_version=""):
    with (base/"downloads.txt").open("a") as log:
        print(file_id,file=log)
    assert (token,expected_version)==("offline","42") and file_id in ("confirmed","delta","copy1")
    assert (base/"account.txt").read_text()=="downloads"
    assert not destination.exists() and destination.is_relative_to(base/"Temp")
    return shutil.copyfile(base/"Manual.wav",destination)
google_api.download_file=download_file
sys.argv=["app.py","--test-port-file",str(base/"port.txt")]
try:
    app.main()
except Exception:
    (base/"server-error.txt").write_text(traceback.format_exc())
    raise
`
const child=spawn(path.join(dist,'runtime/pythonw.exe'),['-I','-S','-B','-X','utf8','-c',code,home],
 {cwd:dist,env:{...process.env,FFMPEG_PATH:ffmpeg,TEMP:temp,TMP:temp,TMPDIR:temp},windowsHide:true,stdio:'ignore'})
let url,browser,page
try{
 for(let i=0;i<150&&!url&&child.exitCode===null;i++){
   if(existsSync(port))url=readFileSync(port,'utf8')
   if(!url)await wait(100)
 }
 assert(url,'Batch test server did not start')
 const origin=new URL(url).origin
 browser=await chromium.launch({channel:'chrome',headless:true})
 page=await browser.newPage({viewport:{width:1366,height:900}})
 page.setDefaultTimeout(12000)
 const errors=[],writes=[]
 page.on('pageerror',error=>errors.push(error.message))
 await page.route('**/*',route=>{
   const target=new URL(route.request().url())
   if(target.origin===origin)return route.continue()
   errors.push('Unexpected browser request to '+target.origin)
   return route.abort()
 })
 const button=(name,scope=page)=>scope.getByRole('button',{name,exact:true})
 const click=(name,scope)=>button(name,scope).click()
 const queue=page.locator('.batchQueue')
 const rows=page.locator('.batchRow')
 const row=title=>rows.filter({hasText:title})
 const link=page.getByLabel('Playlist link')
 const select=title=>page.getByRole('checkbox',{name:'Select '+title,exact:true})
 const shot=async name=>{
   await page.screenshot({path:path.join(base,'batch-'+name+'.png'),fullPage:true})
   assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),name+' body overflow')
 }
 const saved=(title,ext='flac')=>readFileSync(path.join(output,'North','North - '+title+'.'+ext))
 const openBatch=async key=>{
   if(page.url()==='about:blank')await page.goto(url)
   else await page.reload()
   assert.equal(await button('Convert audio').getAttribute('aria-pressed'),'true')
   await click('Playlist batch')
   for(const name of ['YouTube link','This PC'])assert.equal(await button(name).getAttribute('aria-pressed'),'true')
   await link.fill('https://music.youtube.com/playlist?list='+key+'&si=discard')
 }
 const check=async firstMissing=>{
   await click('Check tracks')
   await queue.waitFor()
   await rows.first().filter({hasText:firstMissing}).waitFor()
   assert.match(await rows.first().innerText(),/missing/i)
 }
 const finished=async result=>{
   await button('Stop after current').waitFor({state:'hidden'})
   await queue.locator('.batchStatus').filter({hasText:result}).waitFor()
 }
 let hold,failNext=false
 await page.route('**/api/studioBatchSave',async route=>{
   const data=route.request().postDataJSON()
   writes.push(data)
   if(hold)await hold
   if(failNext){
     failNext=false
     return route.fulfill({status:400,json:{error:'Synthetic batch failure'}})
   }
   return route.continue()
 })
 // Parse the synthetic public page through the real parser. One entry is omitted.
 // Station is present but unplayable even though a matching file exists on this PC.
 await openBatch('PLHidden')
 await click('Browse folders')
 await check('Willow')
 const notice=page.locator('.playlistNotice[role=status]')
 await notice.waitFor()
 const message=await notice.innerText()
 for(const word of [/YouTube/,/\b1\b/,/visible/i])assert.match(message,word)
 assert.equal(await rows.count(),3)
 await click('Select all ready')
 await button('Save selected (1)').waitFor()
 assert(await select('Harbor').isChecked())
 assert(!await select('Willow').isChecked())
 assert(await select('Station').isDisabled())
 assert(!await select('Station').isChecked())
 const status=page.getByLabel('Track status')
 await status.selectOption('unavailable')
 await row('Station').getByText('Unavailable',{exact:true}).waitFor()
 assert.equal(await rows.count(),1)
 assert.equal(await rows.locator('button,a').count(),0)
 assert(await button('Select all ready').isDisabled())
 assert(await button('Save selected (0)').isDisabled())
 await shot('unavailable')
 await status.selectOption('missing')
 await row('Willow').waitFor()
 assert.equal(await rows.count(),1)

 // The notice persists when the saved comparison is reopened outside the queue.
 await click('Check playlist')
 await page.locator('.recent .past').first().click()
 await page.locator('.reportHead .playlistNotice').waitFor()
 assert.equal(await notice.innerText(),message)
 await page.locator('.counts button').filter({hasText:'Unavailable'}).click()
 await page.locator('.track').filter({hasText:'Station'}).waitFor()
 assert.equal(await page.locator('.track').count(),1)
 await click('View details')
 const details=page.getByRole('dialog')
 await details.waitFor()
 assert.equal(await details.locator('a,.audioPanel,.discovery').count(),0)
 assert.equal(await details.getByRole('button').count(),1)
 await click('Close',details)
 assert.equal(writes.length,0)
 assert.deepEqual(readdirSync(output),[])
 assert(!existsSync(driveLog))
 await click('Convert audio')
 await openBatch('PLBatch')
 await click('Google Drive')
 assert(await button('Check tracks').isDisabled())
 await click('Connect Google Drive')
 assert(!await page.getByLabel('Allow downloads from Google Drive').isChecked())
 await click('Close',page.getByRole('dialog'))
 await click('This PC')
 await click('Browse folders')
 await shot('input')
 await check('Willow')
 assert.equal(await notice.count(),0)
 assert.equal(await status.locator('option[value=unavailable]').count(),0)
 await click('Choose destination')
 await page.getByLabel('Output format').selectOption('flac')
 await button('Choose file',row('Willow')).waitFor()
 for(const title of ready){
   await button('Save',row(title)).waitFor()
   assert(!await select(title).isChecked())
 }
 assert.equal(writes.length,0)
 await shot('local')
 await page.setViewportSize({width:320,height:720})
 await shot('phone')
 await page.setViewportSize({width:1366,height:900})

 // Sorting missing tracks first must not change the index used to save the recording.
 await click('Save',row('Harbor'))
 await finished(/1 saved · 0 failed/)
 assert.deepEqual(writes.map(data=>[data.mode,data.index]),[['local',0]])
 assert(saved('Harbor').includes('https://www.youtube.com/watch?v=Batch000000'))
 await click('Select all ready')
 await button('Save selected (3)').waitFor()
 await click('Clear selection')
 for(const title of ready.slice(1))assert(!await select(title).isChecked())

 // An alternate folder should only preselect new matches. Keep the original grants usable.
 await click('Find more recordings')
 await button('Save',row('Willow')).waitFor()
 assert(await select('Willow').isChecked())
 await click('Save selected (1)')
 await finished(/1 saved · 0 failed/)
 assert(saved('Willow').includes('https://www.youtube.com/watch?v=Batch000001'))
 assert.equal(writes.at(-1).index,1)
 assert.notEqual(writes[0].session,writes[1].session)
 await click('Select all ready')

 // Hold a request so pause/resume/stop are deterministic even with tiny source files.
 let release
 hold=new Promise(resolve=>{release=resolve})
 try{
   await Promise.all([page.waitForRequest('**/api/studioBatchSave'),click('Save selected (3)')])
   await click('Pause')
   await click('Resume')
   await click('Stop after current')
 }finally{release();hold=undefined}
 await finished(/1 saved · 0 failed · 2 left/)
 assert.equal(writes.length,3)
 assert.equal(writes[2].session,writes[0].session)
 assert.equal(readdirSync(path.join(output,'North')).length,3)

 // A bad recording must not abort the other selected writes.
 failNext=true
 await click('Save selected (2)')
 await finished(/1 saved · 1 failed/)
 const failed=rows.filter({hasText:'Synthetic batch failure'})
 await failed.waitFor()
 await shot('retry')
 await click('Retry failed (1)')
 await finished(/1 saved · 0 failed/)
 assert.equal(writes[5].index,writes[3].index)
 for(const title of ready)assert(saved(title).length>0)
 await page.getByLabel('Track status').selectOption('saved')
 assert.equal(await rows.count(),5)
 await click('Back to playlist')
 await link.waitFor()

 // Metadata access may check the inventory, but cannot authorize a download.
 const drive=async permission=>{
   writeFileSync(path.join(home,'account.txt'),permission)
   await openBatch('PLDrive')
   await click('Google Drive')
   await page.getByLabel('Drive folder link').fill('https://drive.google.com/drive/folders/test-drive')
   if(permission==='metadata')await button('Review Google permissions').waitFor()
   await check('Amber')
   await row('Beacon').waitFor()
   assert.equal(await button('Download',row('Amber')).count(),0)
   assert.equal(await button('Download',row('Beacon')).count(),0)
   assert(!existsSync(driveLog))
 }
 await drive('metadata')
 assert.equal(await button('Download').count(),0)
 await drive('downloads')
 await click('Change destination')
 await page.getByLabel('Output format').selectOption('mp3')
 await shot('drive')
 await click('Select all ready')
 await button('Download selected (2)').waitFor()
 await click('Clear selection')
 await click('Download',row('Canal').first())
 await finished(/1 saved · 0 failed/)
 assert.deepEqual(writes.filter(data=>data.mode==='drive').map(data=>data.index),[0])
 assert.equal(await button('Download',row('Canal')).count(),0)
 await page.getByText(/Recording already saved/).first().waitFor()
 assert(saved('Canal','mp3').includes('https://www.youtube.com/watch?v=Drive000000'))
 assert(!readdirSync(temp).some(file=>file.startsWith('needle-drive-')))
 await click('Choose file',row('Amber'))
 await finished(/1 saved · 0 failed/)
 assert(saved('Amber','mp3').includes('https://www.youtube.com/watch?v=Drive000001'))
 assert.equal(writes.at(-1).mode,'pick')
 assert.equal(readFileSync(driveLog,'utf8').trim(),'confirmed')
 assert.equal(readdirSync(path.join(output,'North')).length,7)
 await click('Review',row('Beacon'))
 await page.getByRole('button',{name:'Confirm match',exact:true}).first().click()
 await button('Download',row('Beacon')).waitFor()
 await select('Beacon').check()
 await select('Delta').check()
 await click('Download selected (2)')
 await finished(/2 saved · 0 failed/)
 assert.equal(readFileSync(driveLog,'utf8').trim().split(/\s+/).sort().join(','),'confirmed,copy1,delta')
 assert(saved('Beacon','mp3').length>0&&saved('Delta','mp3').length>0)
 assert(!readdirSync(temp).some(file=>file.startsWith('needle-drive-')))
 for(const title of [...ready,'Willow'])assert.deepEqual(readFileSync(source(title)),original)
 assert.deepEqual(readFileSync(silent),original)
 assert(!existsSync(path.join(home,'unexpected-network.txt')))
 assert.deepEqual(errors,[])
 console.log('Passed offline playlist batch checks, hidden and unavailable tracks, missing-first order, individual and selected saves, pause, stop, retry, alternate recordings, simulated Drive permissions, download isolation and source preservation.')
}catch(error){
 const report=path.join(home,'server-error.txt')
 if(existsSync(report))console.error(readFileSync(report,'utf8'))
 if(page){
   console.error((await page.locator('body').innerText()).slice(-1800))
   await page.screenshot({path:path.join(base,'batch-failure.png'),fullPage:true})
 }
 throw error
}finally{
 await browser?.close()
 if(url&&child.exitCode===null){
   const origin=new URL(url).origin
   await fetch(origin+'/api/quit',{method:'POST',headers:{'content-type':'application/json','origin':origin,
    'x-needle':new URL(url).hash.slice(1)},body:'{}'}).catch(()=>{})
 }
}
