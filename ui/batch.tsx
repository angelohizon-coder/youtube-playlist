import {useEffect,useMemo,useRef,useState} from 'react'
import {ArrowLeft,Check,Download,FileAudio,FolderOpen,FolderSearch,Info,LoaderCircle,Search} from 'lucide-react'
import {request,external,type Report,type Song} from './api'
import {initial,useQueue,type Config,type Exported,type Workspace} from './studioData'

type Props={
 report:Report; downloads:boolean; disabled:boolean; lock:(active:boolean)=>void
 back:()=>void; review:(song:Song)=>void; refresh:()=>Promise<void>
}
type Source={mode:'drive'|'local';key:string;name:string;session?:string;file?:string}
type Entry={song:Song;index:number;status:string;source?:Source;saved?:string;repeat?:boolean}
const pageSize=40
const pathKey=(s:string)=>s.replaceAll('/','\\').replace(/\\+$/,'').toLowerCase()
const group=(song:Song)=>song.scanStatus||song.status
const order=['missing','review','duplicate','found','unavailable']
function unique(entries:Entry[]){
 const sources=new Set<string>()
 const ids=new Set<number>()
 for(const {index,source,saved} of entries){
  if(source&&!saved&&!sources.has(source.key)){ids.add(index);sources.add(source.key)}
 }
 return ids
}

export function Batch({report,downloads,disabled,lock,back,review,refresh}:Props){
 const [config,setConfig]=useState<Config>(initial)
 const [primary,setPrimary]=useState<Workspace>()
 const [extra,setExtra]=useState<Workspace>()
 const [format,setFormat]=useState('best')
 const [selected,setSelected]=useState(new Set<number>())
 const [query,setQuery]=useState('')
 const [filter,setFilter]=useState('all')
 const [page,setPage]=useState(0)
 const [task,setTask]=useState('')
 const [notice,setNotice]=useState('')
 const [error,setError]=useState('')
 const [copies,setCopies]=useState<Record<number,{path:string;key?:string}>>({})
 const queue=useQueue()
 const progress=queue.progress
 const busy=disabled||!!task||!!progress
 const cloud=report.driveFolder!==undefined
 const current=useRef(false)
 const list=useRef<HTMLDivElement>(null)
 const batchName=cloud?'Google Drive':'your folder'

 function openFolder(){return request<Workspace>('studioOpen',{id:report.id,batch:true})}
 async function action(name:string,fn:()=>Promise<void>){
   if(current.current)return
   current.current=true;lock(true);setTask(name);setError('');setNotice('')
   try{await fn()}catch(e){setError((e as Error).message)}
   finally{current.current=false;lock(false);setTask('')}
 }
 useEffect(()=>{
   void action('Checking available recordings…',async()=>{
     const cfg=await request<Config>('studioConfig')
     setConfig(cfg);setFormat(cfg.prefs.format)
     if(cfg.source&&report.localFolder&&pathKey(cfg.source)===pathKey(report.localFolder)){
       setPrimary(await openFolder())
     }
   })
 },[])
 const entries=useMemo(()=>{
   const original=new Set(primary?.files.map(f=>f.id))
   const other=new Map(extra?.files.map(f=>[f.id,f.relative]))
   const completed=new Set(Object.values(copies).map(c=>c.key))
   return report.rows.map((song,index):Entry=>{
     const status=group(song)
     if(status==='unavailable')return {song,index,status}
     const saved=song.organizedPath||copies[index]?.path
     const candidate=song.candidates.length===1?song.candidates[0]:undefined
     let source:Source|undefined
     if(!saved&&status==='found'&&candidate){
       if(cloud&&downloads&&candidate.url){
         source={mode:'drive',key:'drive/'+candidate.id,name:candidate.name}
       }else if(primary&&original.has(candidate.id)){
         source={mode:'local',key:candidate.id,name:candidate.name,file:candidate.id,session:primary.session}
       }
     }
     if(!source&&!saved&&extra&&!song.manual&&(status==='missing'||status==='found')){
       const file=extra.matches[index]?.pick
       const name=other.get(file)
       if(file&&name)source={mode:'local',key:file,name,file,session:extra.session}
     }
     if(source&&completed.has(source.key))return {song,index,status,repeat:true}
     return {song,index,status,saved,source}
   })
 },[report,primary,extra,copies,cloud,downloads])
 const sorted=useMemo(()=>[...entries].sort((a,b)=>order.indexOf(a.status)-order.indexOf(b.status)),[entries])
 const words=query.trim().toLowerCase().split(/\s+/)
 const shown=sorted.filter(({song,status,saved,source})=>{
   if(filter==='missing'&&(status!=='missing'||saved))return false
   if(filter==='ready'&&!source)return false
   if(filter==='review'&&status!=='review'&&status!=='duplicate')return false
   if(filter==='unavailable'&&status!=='unavailable')return false
   if(filter==='saved'&&!saved)return false
   const text=[song.title,song.artist,song.album,song.channel,source?.name].join(' ').toLowerCase()
   return words.every(w=>text.includes(w))
 })
 const last=Math.max(0,Math.ceil(shown.length/pageSize)-1)
 const at=Math.min(last,page)
 const visible=shown.slice(at*pageSize,(at+1)*pageSize)
 const picked=shown.filter(e=>selected.has(e.index)&&e.source)
 const failed=shown.filter(e=>e.source&&queue.log[e.index]?.state==='failed')
 const available=unique(shown)
 const used=new Set(picked.map(e=>e.source!.key))
 const count=(status:string)=>entries.filter(e=>e.status===status).length
 const unavailable=count('unavailable')
 const savedCount=entries.filter(e=>e.saved).length
 const verb=(picked.length?picked:shown.filter(e=>e.source)).some(e=>e.source?.mode==='drive')?'Download':'Save'
 function reset(){setPage(0);setSelected(new Set())}
 function toggle(index:number){
   const updated=new Set(selected)
   if(updated.has(index))updated.delete(index);else updated.add(index)
   setSelected(updated)
 }
 async function choose(kind:'output'|'source'|'ffmpeg'){
   const next=await request<Config & {chosen?:boolean}>('studioChoose',{kind,id:report.id})
   setConfig(next)
   return next
 }
 function findFolder(){
   void action('Choose the recordings folder in Windows…',async()=>{
     const next=await choose('source')
     if(!next.source||!next.chosen)return
     const main=report.localFolder&&pathKey(next.source)===pathKey(report.localFolder)
     setTask('Checking recordings in all subfolders…')
     reset();setExtra(undefined);setQuery('');setFilter('all')
     const data=await openFolder()
     if(main){setPrimary(data);setNotice('Checked the music folder.');return}
     setExtra(data)
     const matched=unique(entries.map(e=>{
       const key=data.matches[e.index]?.pick
       const source=key&&e.status==='missing'&&!e.song.manual?{mode:'local' as const,key,name:key}:undefined
       return {...e,source}
     }))
     setSelected(matched)
     setNotice(matched.size?matched.size+' missing '+(matched.size===1?'track is':'tracks are')+' ready to save.':'No new matches for missing tracks. You can choose a file for any missing track.')
   })
 }
 async function destination(){
   let cfg=config
   if(!cfg.ffmpeg)cfg=await choose('ffmpeg')
   if(!cfg.ffmpeg)throw new Error('Select a trusted ffmpeg.exe to save recordings.')
   if(!cfg.output)cfg=await choose('output')
   if(!cfg.output)setNotice('No destination selected. Nothing was saved.')
   return cfg.output
 }
 async function write(e:Entry,output:string){
   const source=e.source
   const result=await request<Exported>('studioBatchSave',{
     id:report.id,index:e.index,mode:source?.mode||'pick',file:source?.file,session:source?.session,format,output
   })
   if(result.path){
     setCopies(old=>({...old,[e.index]:{path:result.path!,key:source?.key}}))
     setSelected(old=>{const next=new Set(old);next.delete(e.index);return next})
   }
   return result
 }
 async function reload(){
   try{await refresh()}catch{setError('Saved the copies. Check the playlist again to refresh the report.')}
 }
 function save(group:Entry[]){
   const ids=Array.from(unique(group),String)
   if(!ids.length||busy)return
   void action('Preparing to save…',async()=>{
     const output=await destination()
     if(!output)return
     const result=await queue.run('Saving',ids,async id=>{
       const file=await write(entries[Number(id)],output)
       if(!file.path)throw new Error('This recording could not be saved.')
       return file.warning||''
     })
     const pending=ids.length-result.saved-result.failed-result.skipped
     setNotice(result.saved+' saved · '+result.failed+' failed'+(pending?' · '+pending+' left':''))
     if(result.saved)await reload()
   })
 }
 function pick(entry:Entry){
   void action('Choose a recording in Windows…',async()=>{
     const output=await destination()
     if(!output)return
     const file=await write(entry,output)
     if(!file.path){setNotice('Canceled. Nothing was saved.');return}
     setNotice('1 saved · 0 failed')
     queue.setLog(old=>({...old,[entry.index]:{state:'saved',note:file.warning}}))
     await reload()
   })
 }
 function move(to:number){setPage(to);list.current?.scrollIntoView({block:'start'})}
 return <section className="batchQueue">
  <button className="text" disabled={busy} onClick={back}><ArrowLeft/>Back to playlist</button>
  <div className="batchHead">
    <h1>Playlist batch<span className="period">.</span></h1>
    <p>{entries.length} {entries.length===1?'track':'tracks'} · {count('found')} found in {batchName} · {count('missing')} missing
      {count('review')+count('duplicate')>0&&' · '+(count('review')+count('duplicate'))+' to review'}
      {unavailable>0&&' · '+unavailable+' unavailable'}{savedCount>0&&' · '+savedCount+' saved'}</p>
    {report.playlistNotice&&<div className="notice playlistNotice" role="status"><Info/><span>{report.playlistNotice}</span></div>}
  </div>
  <div className="batchTools card">
   <div className="controls">
    <label>Output format<select value={format} disabled={busy} onChange={e=>setFormat(e.target.value)}>
      <option value="best">Best available</option><option value="mp3">MP3</option><option value="flac">FLAC</option>
    </select></label>
    <button className="outline" disabled={busy} onClick={()=>action('Choose a destination in Windows…',async()=>{await choose('output')})}>
     <FolderOpen/>{config.output?'Change destination':'Choose destination'}
    </button>
    <button className="primary" disabled={busy||!picked.length} onClick={()=>save(picked)}><Download/>{verb} selected ({picked.length})</button>
   </div>
   {config.output&&<p className="hint">Save to {config.output}</p>}
   {!config.ffmpeg&&!task&&<button className="text" disabled={busy} onClick={()=>action('Choose FFmpeg…',async()=>{await choose('ffmpeg')})}>Select ffmpeg.exe to enable conversion</button>}
   <div className="batchSource">
    <p className="hint">{extra?'Also checking '+config.source:
      !cloud&&!primary?'Choose the scanned folder in Windows to use its recordings.':
      cloud&&!downloads?'This connection can check names. Choose a synced folder for audio.':
      count('missing')?'For missing tracks, choose a file or search another folder.':'Select recordings to save a new copy. Originals stay unchanged.'}</p>
    <button className="text" disabled={busy} onClick={findFolder}><FolderSearch/>Find more recordings</button>
   </div>
   {progress?<div className="batchProgress" role="status">
     <div className="controls"><LoaderCircle className="spin"/><b>{progress.paused?'Pausing between tracks':'Saving'} · {progress.done} of {progress.total}</b>
      <button className="text" onClick={queue.pause}>{progress.paused?'Resume':'Pause'}</button>
      <button className="text" onClick={queue.stop}>Stop after current</button></div>
     <progress value={progress.done} max={progress.total} aria-label="Saving recordings"/>
     {progress.now&&<p className="hint">{entries[Number(progress.now)].song.title}</p>}
   </div>:<div role="status" className="batchStatus">{task||notice}
     {!busy&&failed.length>0&&<button className="text" onClick={()=>save(failed)}>Retry failed ({failed.length})</button>}
   </div>}
   {error&&<p className="notice warn" role="alert">{error}</p>}
  </div>
  <div className="batchList card" ref={list}>
   <div className="controls">
    <div className="field"><Search/><input type="search" aria-label="Filter playlist tracks" value={query} disabled={busy}
      placeholder="Search tracks or artists" onChange={e=>{setQuery(e.target.value);reset()}}/></div>
    <select aria-label="Track status" disabled={busy} value={filter} onChange={e=>{setFilter(e.target.value);reset()}}>
     <option value="all">All tracks</option><option value="missing">Still missing</option><option value="ready">Ready to save</option>
     <option value="review">To review</option><option value="saved">Saved</option>
     {unavailable>0&&<option value="unavailable">Unavailable</option>}
    </select>
    <button className="text" disabled={busy||!available.size} onClick={()=>setSelected(available)}>Select all ready</button>
    <button className="text" disabled={busy||!picked.length} onClick={()=>setSelected(new Set())}>Clear selection</button>
   </div>
   {!visible.length&&<p className="empty">No tracks in this view.</p>}
   {visible.map(e=>{
     const {song,index,status,source,saved}=e
     const checked=selected.has(index)&&!!source
     const duplicate=!!source&&!checked&&used.has(source.key)
     const log=queue.log[index]
     const reviewable=status==='duplicate'||status==='review'
     const driveLink=cloud&&status==='found'&&song.candidates[0]?.url
     return <div key={index} className="batchRow">
       <input type="checkbox" aria-label={'Select '+song.title} disabled={busy||!source||duplicate} checked={checked} onChange={()=>toggle(index)}/>
       <div className="batchTrack"><b>{song.title}</b>
         <span>{[song.artist||song.channel,song.album].filter(Boolean).join(' · ')}</span>
         {status==='unavailable'?<small className="tag unavailable"><i/>Unavailable</small>:
          saved?<small className="savedPath"><Check/>Saved · {saved}</small>:
          <small>{status==='found'?(cloud?'In Drive':'In folder'):reviewable?'Review match':'Missing'}
           {source?' · '+source.name:''}{duplicate?' · Already selected':''}{e.repeat?' · Recording already saved':''}
          </small>}
         {log?.note&&<small role={log.state==='failed'?'alert':undefined}>{log.note}</small>}
       </div>
       {status!=='unavailable'&&<div className="batchButtons">
        {driveLink?<a {...external} href={driveLink}>Open in Drive</a>:
         !saved&&status!=='found'&&song.videoId&&<a {...external} href={'https://www.youtube.com/watch?v='+encodeURIComponent(song.videoId)}>YouTube</a>}
        {!saved&&reviewable&&<button className="outline" disabled={busy} onClick={()=>review(song)}>Review</button>}
        {!saved&&source&&<button className="outline" disabled={busy||duplicate} onClick={()=>save([e])}>
         {source.mode==='drive'?<><Download/>Download</>:<><FileAudio/>Save</>}</button>}
        {!saved&&!source&&!e.repeat&&!reviewable&&<button className="outline" disabled={busy} onClick={()=>pick(e)}>Choose file</button>}
       </div>}
     </div>
   })}
   {last>0&&<div className="controls pages"><button className="text" disabled={!at} onClick={()=>move(at-1)}>Previous</button>
     <span>Page {at+1} of {last+1}</span><button className="text" disabled={at===last} onClick={()=>move(at+1)}>Next</button></div>}
  </div>
 </section>
}
