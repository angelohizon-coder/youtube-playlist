// Embed the same vector app mark in the Windows launcher at standard DPI sizes.
import { chromium } from '@playwright/test'
import { readFileSync, writeFileSync } from 'node:fs'
const browser = await chromium.launch({channel:'chrome',headless:true})
try{
 const page = await browser.newPage()
 const svg = readFileSync('public/needle.svg','utf8')
 const images = []
 for(const n of [16,32,48,64,128,256]){
  await page.setViewportSize({width:n,height:n})
  await page.setContent('<style>body{margin:0}svg{display:block;width:100%}</style>'+svg)
  images.push({n, buffer:await page.screenshot({omitBackground:true})})
 }
 const header=Buffer.alloc(6+16*images.length)
 header.writeUInt16LE(1,2); header.writeUInt16LE(images.length,4)
 let offset=header.length
 images.forEach(({n,buffer},i)=>{
   const pos=6+16*i
   header[pos]=header[pos+1]=n%256
   header.writeUInt16LE(1,pos+4); header.writeUInt16LE(32,pos+6)
   header.writeUInt32LE(buffer.length,pos+8); header.writeUInt32LE(offset,pos+12)
   offset+=buffer.length
 })
 writeFileSync('public/needle.ico',Buffer.concat([header,...images.map(x=>x.buffer)]))
}finally{await browser.close()}
