import { chromium } from '@playwright/test'
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, existsSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'

const base=path.resolve('.test-data')
mkdirSync(base,{recursive:true})
const dir=mkdtempSync(path.join(base,'desktop-'))
const folder=path.join(dir,'Music')
mkdirSync(path.join(folder,'Album'),{recursive:true})
for(const name of ['Aki - Station.flac','Moonlit.ogg','Aki - Fern.mp3','Aki - Fern.wav']){
  writeFileSync(path.join(folder,'Album',name),'')
}
const port=path.join(dir,'port.txt')
const exe=path.resolve('dist/Needle/Needle.exe')
const child=spawn(exe,['--test-port-file',port],{windowsHide:true,stdio:'ignore'})
let url,browser,page
try{
 for(let i=0;i<100&&!url;i++){
   if(child.exitCode!==null)throw Error('Needle launcher exited '+child.exitCode)
   if(existsSync(port))url=readFileSync(port,'utf8')
   if(!url)await wait(100)
 }
 if(!url)throw Error('Launcher did not start')
 browser=await chromium.launch({channel:'chrome',headless:true})
 page=await browser.newPage({viewport:{width:1366,height:900},acceptDownloads:true})
 page.setDefaultTimeout(6500)
 const problems=[]
 page.on('pageerror',e=>problems.push(e.message))
 const button=name=>page.getByRole('button',{name,exact:true})
 const click=name=>button(name).click()
 const shot=async name=>{
    await page.screenshot({path:path.join(base,name+'.png'),fullPage:true})
    assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),name+' has horizontal overflow')
 }
 await page.goto(url)
 await page.locator('.primary:not(:disabled)').waitFor()
 await shot('desktop')
 await click('Connect Google')
 await page.getByText('Choose credentials JSON').waitFor()
 await page.locator('input[accept=".json"]').setInputFiles({name:'fake.json',mimeType:'application/json',buffer:Buffer.from('{}')})
 await click('Sign in with Google')
 await page.getByRole('alert').getByText(/original Google/).or(page.getByText(/original Google/)).first().waitFor()
 await click('Close')
 await click('Try a sample')
 await page.getByText('Sunday mixtape').waitFor()
 await shot('missing')
 assert.equal(await page.locator('.track').count(),3)
 assert.equal(await page.locator('.track a[href^="https://nyaa.si/"]').count(),3)
 await button('Find releases').first().click()
 const field=page.getByLabel('Search terms')
 await field.fill('坂 & Sound')
 await page.getByLabel('Audio quality').selectOption('lossless')
 const href=new URL(await page.getByRole('link',{name:'Open search'}).getAttribute('href'))
 assert.equal(href.hostname,'nyaa.si')
 assert.equal(href.searchParams.get('q'),'坂 & Sound')
 assert.equal(href.searchParams.get('c'),'2_1')
 let failLookup=true
 await page.route('**/api/lookup',route=>{
   assert.deepEqual(route.request().postDataJSON(),{query:'坂 & Sound',quality:'lossless'})
   if(failLookup){
     failLookup=false
     return route.fulfill({status:400,json:{error:'Could not reach Nyaa. Check your connection or try again later.'}})
   }
   return route.fulfill({json:[{title:'Synthetic release',size:'42 MiB',seeders:'2',date:'2026-01-01',url:'https://nyaa.si/view/123'}]})
 })
 await click('Search Nyaa')
 await page.getByText(/Could not reach Nyaa/).waitFor()
 assert.equal(await page.getByRole('link',{name:'Open search'}).getAttribute('href'),href.href)
 await click('Search Nyaa')
 await page.getByText('Synthetic release').waitFor()
 await shot('lookup')
 await click('Close')
 await click('Back to scanner')
 await click('Paste list')
 await click('This PC')
 await page.getByLabel('One track per line').fill('Aki - Station\nAki - Moonlit\nAki - Fern\nAki - Origami')
 await page.getByLabel('Music folder path').fill(folder)
 await click('Scan library')
 await page.getByText('Imported tracks').waitFor()
 const download=page.waitForEvent('download')
 await click('Export CSV')
 const file=await download
 const csv=readFileSync(await file.path(),'utf8')
 assert(csv.includes('Origami')&&csv.includes('nyaa.si')&&!csv.includes('Moonlit'))
 await page.locator('.counts button').filter({hasText:'Review'}).click()
 await click('Compare files')
 await click('Confirm match')
 await page.getByText('No tracks in this category.').waitFor()
 await click('Show all')
 assert.equal(await page.locator('.track').count(),4)
 await click('Dark mode')
 await page.setViewportSize({width:390,height:844})
 await wait(300)
 await shot('narrow-results')
 await page.locator('.track').filter({hasText:'Moonlit'}).getByRole('button').click()
 await click('Undo my decision')
 await page.getByText('Compare files').waitFor()
 await click('Back to scanner')
 await page.reload()
 await page.getByText('Imported tracks').waitFor()
 await button('Light mode').waitFor()
 await wait(300)
 await shot('narrow')
 await page.getByText('Imported tracks').click()
 await button('Find releases').waitFor()
 await click('Back to scanner')
 page.once('dialog',dialog=>dialog.accept())
 await click('Clear history')
 await page.getByText('Your saved scans will appear here.').waitFor()
 await page.setViewportSize({width:320,height:720})
 await shot('phone')
 await click('Quit Needle')
 await page.getByRole('dialog').getByRole('button',{name:'Quit Needle'}).click()
 await page.getByText('Needle has closed.').waitFor()
 assert.deepEqual(problems,[])
 console.log('Passed packaged launcher, Google setup guard, sample, mocked listings, local scan, CSV, decisions, history, theme, responsive layouts and quit.')
} catch(error) {
 if(page){
   console.error((await page.locator('body').innerText()).slice(0,1000))
   await page.screenshot({path:path.join(base,'failure.png'),fullPage:true})
 }
 throw error
} finally{
 await browser?.close()
 if(url&&child.exitCode===null){
   const origin=new URL(url).origin
   await fetch(origin+'/api/quit',{method:'POST',headers:{'content-type':'application/json','origin':origin,'x-needle':new URL(url).hash.slice(1)},body:'{}'}).catch(()=>{})
   for(let i=0;i<40&&child.exitCode===null;i++)await wait(100)
 }
 if(child.exitCode!==0)console.error('Launcher exit status:',child.exitCode)
}
