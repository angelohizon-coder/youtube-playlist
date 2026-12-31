import {useCallback,useEffect,useMemo,useRef,useState} from 'react'
import {AudioLines,Check,ChevronLeft,ChevronRight,Disc3,FolderOpen,Headphones,LoaderCircle,Pause,Play,RefreshCw,X} from 'lucide-react'
import {localMedia,request,type Report} from './api'
import {Editor} from './studioEditor'
import {initial,quality,template,useQueue,type Config,type Draft,type Exported,type Insights,type Prefs,type Recording,type Stats,type Workspace} from './studioData'
import './studio.css'

type Dashboard={total:number;lossless:number;flags:number;similar:number}
type Covers=Map<string,string>
type BarProps={report:Report;refreshed:(report:Report)=>void;onLayout:(layout:string)=>void;onCovers:(covers:Record<string,string>)=>void}
export function LibraryBar({report,refreshed,onLayout,onCovers}:BarProps){
 const covers=useRef<Covers>(new Map())
 useEffect(()=>()=>{for(const url of covers.current.values())URL.revokeObjectURL(url)},[])
 const [open,setOpen]=useState(false)
 const [watch,setWatch]=useState(false)
 const [loading,setLoading]=useState(false)
 const [summary,setSummary]=useState<Dashboard>()
 const [notice,setNotice]=useState('')
 const [error,setError]=useState('')
 const signature=useRef('')
 const latest=useRef(refreshed)
 latest.current=refreshed
 const count=report.rows.filter(r=>r.status==='found'||r.status==='duplicate').length
 const percent=Math.round(count*100/Math.max(1,report.rows.length))
 const refresh=useCallback(async(poll=false)=>{
   if(poll&&document.querySelector('dialog[open]'))return
   if(!poll)setLoading(true)
   try{
     const next=await request<{signature?:string;report?:Report}>('refresh',{id:report.id,signature:poll?signature.current:undefined})
     if(next.signature)signature.current=next.signature
     if(next.report){
       latest.current(next.report)
       setNotice('Report refreshed at '+new Date().toLocaleTimeString())
     }
     setError('')
   }catch(e){setError((e as Error).message)}
   finally{setLoading(false)}
 },[report.id])
 useEffect(()=>{
   request<Config>('studioConfig').then(c=>onLayout(c.prefs.layout)).catch(e=>setError(e.message))
   const onCopy=(e:Event)=>{if((e as CustomEvent).detail===report.id)void refresh()}
   window.addEventListener('needle-copy',onCopy)
   return ()=>window.removeEventListener('needle-copy',onCopy)
 },[report.id,refresh,onLayout])
 useEffect(()=>{
   if(!watch)return
   let live=true,timer=0
   async function poll(){await refresh(true);if(live)timer=window.setTimeout(poll,15000)}
   void poll()
   return ()=>{live=false;clearTimeout(timer)}
 },[refresh,watch])
 return <>
  <section className="libraryBar card">
   <div className="completion">
    <div className="row between"><b>{percent}% matched</b><small>{count} of {report.rows.length} tracks</small></div>
    <progress aria-label="Library completeness" max={report.rows.length||1} value={count}/>
    {summary&&<small>{summary.total} analyzed · {summary.lossless} lossless · {summary.flags} flagged · {summary.similar} possible duplicate pairs</small>}
   </div>
   <div className="controls">
    {report.localFolder&&<>
     <label className="check" title="Refresh every 15 seconds while the report is open"><input type="checkbox" checked={watch} onChange={e=>setWatch(e.target.checked)}/>Watch folder</label>
     <button className="icon" disabled={loading} aria-label="Refresh local report" onClick={()=>refresh()}><RefreshCw className={loading?'spin':''}/></button>
    </>}
    <button className="primary" disabled={loading} onClick={()=>setOpen(true)}><AudioLines/>Organize playlist</button>
   </div>
   {(notice||watch||error)&&<small className="barNotice" role={error?'alert':'status'}>{error||[watch&&'Monitoring this folder and subfolders every 15 seconds while this report is open',notice].filter(Boolean).join(' · ')}</small>}
  </section>
  {open&&<Studio report={report} close={()=>{setOpen(false);onCovers(Object.fromEntries(covers.current))}} covers={covers.current} onLayout={onLayout} onStats={setSummary} refresh={()=>refresh()}/>}
 </>
}

type Props={report:Report;close:()=>void;onLayout:(layout:string)=>void;onStats:(summary:Dashboard)=>void;refresh:()=>Promise<void>;covers:Covers}
function Studio({report,close,onLayout,onStats,refresh,covers}:Props){
 const modal=useRef<HTMLDialogElement>(null)
 const [config,setConfig]=useState<Config>(initial)
 const [workspace,setWorkspace]=useState<Workspace>()
 const [drafts,setDrafts]=useState<Record<number,Draft>>({})
 const [selected,setSelected]=useState(new Set<number>())
 const [tab,setTab]=useState('queue')
 const [page,setPage]=useState(0)
 const [search,setSearch]=useState('')
 const [filter,setFilter]=useState('all')
 const [editor,setEditor]=useState<number>()
 const [enrich,setEnrich]=useState(false)
 const [artwork,setArtwork]=useState(false)
 const [status,setStatus]=useState('')
 const [error,setError]=useState('')
 const [task,setTask]=useState('')
 const [player,setPlayer]=useState<{url:string;title:string;cover?:string}>()
 const urls=useRef(new Set<string>())
 const queue=useQueue()
 const progress=queue.progress
 const busy=!!progress||!!task
 const prefs=config.prefs
 const files=useMemo(()=>new Map(workspace?.files.map(f=>[f.id,f])),[workspace])
 const rows=report.rows
 const session=workspace?.session
 const all=workspace?.files||[]
 const measured=all.filter(f=>f.stats)
 const matches=workspace?.matches||[]
 const dupes=workspace?.duplicates
 const stats={total:measured.length,lossless:measured.filter(f=>f.stats?.lossless).length,
   flags:measured.filter(f=>f.stats?.flags.length).length,similar:dupes?.pairs.length||0}
 function go(to:string){setTab(to);setPage(0);setSearch('');setFilter('all');setEditor(undefined);modal.current?.scrollTo(0,0)}
 function adjust(changes:Partial<Prefs>){setConfig(c=>({...c,prefs:{...c.prefs,...changes}}));setStatus('')}
 function draft(i:number):Draft{return drafts[i]||{file:matches[i]?.pick||'',edits:{}}}
 function assign(i:number,d:Draft){
   setDrafts(old=>({...old,[i]:d}))
   if(d.explicit)setSelected(old=>new Set(old).add(i))
 }
 function releasePlayer(){
   if(player){URL.revokeObjectURL(player.url);urls.current.delete(player.url)}
   setPlayer(undefined)
 }
 function url(blob:Blob){
   const value=URL.createObjectURL(blob)
   urls.current.add(value)
   return value
 }
 function resetMedia(){
   setPlayer(undefined)
   for(const u of urls.current)URL.revokeObjectURL(u)
   urls.current.clear()
 }
 async function action(name:string,fn:()=>Promise<void>){
   if(busy)return
   setStatus('');setError('');setTask(name)
   try{await fn()}catch(e){setError((e as Error).message)}
   finally{setTask('')}
 }
 function initialSelection(data:Insights){
   const used=new Set<string>(),chosen=new Set<number>()
   data.matches.forEach((m,i)=>{
     if(m.pick&&!used.has(m.pick)&&!rows[i].organizedPath&&rows[i].status!=='unavailable'){
       used.add(m.pick);chosen.add(i)
     }
   })
   return chosen
 }
 async function load(){
   const result=await request<Workspace>('studioOpen',{id:report.id})
   const retained=new Set(result.files.filter(f=>f.stats).map(f=>f.id))
   for(const [id,src] of covers)if(!retained.has(id)){URL.revokeObjectURL(src);covers.delete(id)}
   for(const file of result.files)file.cover=covers.get(file.id)
   resetMedia();setWorkspace(result);setSelected(initialSelection(result));setDrafts({});queue.setLog({})
   go('queue')
   if(!result.files.length)setStatus('No supported recordings in this folder. Choose another source.')
 }
 useEffect(()=>{
   const element=modal.current!
   element.showModal()
   void action('Opening your library…',async()=>{
     const data=await request<Config>('studioConfig')
     setConfig(data)
     if(data.source)await load()
   })
   return ()=>{element.close();resetMedia()}
 },[])
 useEffect(()=>{if(workspace)onStats(stats)},[stats.total,stats.lossless,stats.flags,stats.similar,session])
 function choose(kind:string){
   action('Choose in Windows…',async()=>{
    const next=await request<Config>('studioChoose',{kind,id:report.id})
    setConfig({...next,prefs})
    if(kind==='source'&&next.source){
      if(config.source!==next.source){setWorkspace(undefined);setSelected(new Set());resetMedia()}
      if(config.source!==next.source||!workspace)await load()
    }
   })
 }
 async function savePreferences(){
   const data=await request<Config>('studioPrefs',{prefs})
   setConfig(data);onLayout(data.prefs.layout)
 }
 function play(file:string){
   action('Preparing local audio…',async()=>{
     if(!session)return
     releasePlayer()
     const blob=await localMedia('studioPlay',session,file)
     const source=files.get(file)!
     setPlayer({url:url(blob),title:source.name,cover:source.cover})
   })
 }
 function write(i:number,preview=false){
   const d=draft(i)
   return request<Exported>('studioWrite',{session,index:i,file:d.file,edits:d.edits,prefs,preview,enrich,artwork})
 }
 const checked=[...selected].filter(i=>draft(i).file&&queue.log['r'+i]?.state!=='saved')
 const failed=rows.map((_,i)=>i).filter(i=>queue.log['r'+i]?.state==='failed')
 function exportRows(indices:number[]){
   action('Organizing recordings…',async()=>{
     await savePreferences()
     const result=await queue.run('Organizing',indices.map(i=>'r'+i),async id=>{
       const record=await write(Number(id.slice(1)))
       return [record.relative,record.cover&&'Cover saved',record.warning].filter(Boolean).join(' · ')
     })
     if(result.saved)await refresh()
     setStatus(result.saved+' saved · '+result.failed+' failed · '+result.skipped+' skipped. Originals kept.')
   })
 }
 function analyze(){
   action('Analyzing local recordings…',async()=>{
     if(!workspace||!session)return
     const next=new Map(files)
     const ids=all.filter(f=>!f.stats).map(f=>f.id)
     const result=await queue.run('Analyzing',ids,async id=>{
       const audio=await request<Stats>('studioAnalyze',{session,file:id})
       let cover=''
       if(covers.size<250){
         try{
           const blob=await localMedia('studioCover',session,id)
           if(blob.size){cover=URL.createObjectURL(blob);covers.set(id,cover)}
         }catch{/* Optional image. */}
       }
       next.set(id,{...next.get(id)!,stats:audio,cover})
       return quality(audio)
     })
     setWorkspace({...workspace,files:[...next.values()]})
     const update=await request<Insights>('studioMatches',{session})
     setWorkspace({...workspace,...update,files:[...next.values()]})
     const chosen=initialSelection(update)
     matches.forEach((m,i)=>{if(m.pick&&!selected.has(i))chosen.delete(i)})
     Object.entries(drafts).forEach(([i,d])=>{if(d.explicit&&selected.has(+i))chosen.add(+i)})
     setDrafts(old=>Object.fromEntries(Object.entries(old).map(([i,d])=>[i,d.explicit?d:{...d,file:update.matches[+i].pick}])))
     setSelected(chosen)
     setStatus(result.saved+' analyzed · '+result.failed+' failed · '+result.skipped+' skipped. Review the updated matches before organizing.')
   })
 }
 const available=rows.map((_,i)=>i).filter(i=>draft(i).file&&rows[i].status!=='unavailable'&&queue.log['r'+i]?.state!=='saved')
 const q=search.trim().toLowerCase()
 const indices=rows.map((_,i)=>i).filter(i=>{
   if(filter==='selected'&&!selected.has(i)||filter==='review'&&draft(i).file||
     filter==='failed'&&queue.log['r'+i]?.state!=='failed')return false
   const song=rows[i]
   return !q||[song.title,song.artist,song.album,files.get(draft(i).file)?.name].join(' ').toLowerCase().includes(q)
 })
 const visibleFiles=all.filter(f=>(filter!=='flagged'||f.stats?.flags.length)&&f.relative.toLowerCase().includes(q))
 const count=tab==='queue'?indices.length:visibleFiles.length
 const limit=20
 const current=Math.max(0,Math.min(page,Math.ceil(count/limit)-1))
 const start=current*limit
 function showEditor(i:number){setEditor(i);modal.current?.scrollTo(0,0)}
 function toggle(i:number){setSelected(old=>{
   const next=new Set(old);if(next.has(i))next.delete(i);else next.add(i);return next
 })}
 const isQueue=tab==='queue'
 return <dialog className="studio" ref={modal} aria-labelledby="studio-title" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
  <div className="studioTop">
   <div className="row between">
    <h2 id="studio-title"><AudioLines/>Organize playlist</h2>
    <button className="icon" disabled={busy} aria-label="Close organizer" onClick={close}><X/></button>
   </div>
   {editor===undefined&&<div className="studioTabs">
    {['queue','files','preferences'].map((t,i)=><button key={t} aria-pressed={tab===t} disabled={busy} onClick={()=>go(t)}>
      {['Queue','Files & quality','Preferences'][i]}</button>)}
   </div>}
   {progress&&<div className="job">
     <div className="row between"><b>{progress.paused?'Pausing between tracks':progress.name} · {progress.done} of {progress.total}</b>
      <div className="controls"><button className="text" onClick={queue.pause}>{progress.paused?<><Play/>Resume</>:<><Pause/>Pause</>}</button>
      <button className="text" onClick={queue.stop}>Stop</button></div>
     </div>
     <progress aria-label="Queue progress" value={progress.done} max={progress.total}/>
     <small>{files.get(progress.now)?.name||rows[Number(progress.now.slice(1))]?.title} {progress.eta&&' · About '+progress.eta+' left'}</small>
   </div>}
   {!progress&&task&&<p role="status" className="row hint"><LoaderCircle className="spin"/>{task}</p>}
   {error&&<p className="notice warn" role="alert">{error}</p>}
   {!task&&status&&<p className="hint" role="status">{status}</p>}
  </div>
  <div className="studioBody">
   {editor!==undefined&&session?<Editor key={editor} session={session} song={rows[editor]} index={editor}
     files={files} match={matches[editor]} draft={draft(editor)} update={d=>assign(editor,d)} play={play}
     busy={busy} close={()=>setEditor(undefined)} preview={()=>write(editor,true)}/>:<>
    {tab==='preferences'?<div className="preferences">
     <h3>Organized copies</h3>
     <label>Filename template<input value={prefs.template} disabled={busy} placeholder={template} maxLength={256} onChange={e=>adjust({template:e.target.value})}/></label>
     <p className="hint">Separate folders with /. The audio extension is added automatically. Leave blank for the default.</p>
     <div className="controls tokens">{['artist','album_artist','album','year','number','track','disc','title','genre','composer'].map(field=>
       <button key={field} className="text" onClick={()=>adjust({template:prefs.template+'{'+field+'}'})}>{'{'+field+'}'}</button>)}</div>
     <label className="check"><input type="checkbox" checked={prefs.year} onChange={e=>adjust({year:e.target.checked})}/>Prefix album folders with the release year</label>
     <label className="check"><input type="checkbox" checked={prefs.gain} onChange={e=>adjust({gain:e.target.checked})}/>Write ReplayGain tags for compatible players without changing the audio level</label>
     <label className="check"><input type="checkbox" checked={prefs.remember} onChange={e=>adjust({remember:e.target.checked})}/>Remember the selected source and destination on this PC after quitting</label>
     <div className="editGrid">
      <label>Default format<Format value={prefs.format} change={format=>adjust({format})}/></label>
      <label>Report layout<select value={prefs.layout} onChange={e=>adjust({layout:e.target.value})}>
       <option value="list">List</option><option value="compact">Compact</option><option value="grid">Grid</option>
      </select></label>
     </div>
     <p className="hint">Preferences apply to playlist batches. Choose Review on a track to preview your filename and tags.</p>
     <div className="controls"><button className="primary" disabled={busy} onClick={()=>action('Saving…',async()=>{await savePreferences();setStatus('Preferences saved on this PC.')})}><Check/>Save preferences</button>
     <button className="text" disabled={busy} onClick={()=>adjust(initial.prefs)}>Restore defaults</button></div>
    </div>:<>
     <div className="paths">
      <div><button className="outline" disabled={busy} onClick={()=>choose('source')}><FolderOpen/>{config.source?'Change source':'Choose recordings'}</button>
        <small>{config.source||'Select a local folder to include all subfolders.'}</small></div>
      {isQueue&&<div><button className="outline" disabled={busy} onClick={()=>choose('output')}><FolderOpen/>{config.output?'Change destination':'Choose destination'}</button>
        <small>{config.output||'Save a new copy of each selected recording.'}</small></div>}
     </div>
     {!config.ffmpeg&&<p className="notice">Audio tools need FFmpeg. <button className="text" disabled={busy} onClick={()=>choose('ffmpeg')}>Select ffmpeg.exe</button></p>}
     {config.source&&<div className="controls sourceInfo">
      <span>{all.length} files · {workspace?.subfolders||0} {workspace?.subfolders===1?'subfolder':'subfolders'}</span>
      <button disabled={busy} className="text" onClick={()=>action('Reading your folder…',load)}><RefreshCw/>Reload folder</button>
      <button disabled={busy||!config.ffmpeg||all.length===measured.length} className="outline" onClick={analyze}><AudioLines/>Analyze files</button>
     </div>}
     {!workspace?<div className="studioEmpty"><Disc3/><h3>Choose the folder with your recordings</h3>
      <p>Needle checks filenames and video IDs first. Analyze files to compare audio fingerprints, quality and embedded tags. Only selected tracks are copied.</p></div>:<>
      {isQueue?<div className="queueActions">
        <div className="controls">
         <label>Format<Format disabled={busy} value={prefs.format} change={format=>adjust({format})}/></label>
         <button className="primary" disabled={busy||!config.output||!config.ffmpeg||!checked.length} onClick={()=>exportRows(checked)}>
           <Headphones/>Organize {checked.length} selected</button>
         {!!failed.length&&<button disabled={busy} className="outline" onClick={()=>exportRows(failed)}>Retry failed ({failed.length})</button>}
        </div>
        <details className="albumOptions"><summary>Album and artwork options</summary><div className="controls">
         <label className="check"><input type="checkbox" checked={enrich} disabled={busy} onChange={e=>{setEnrich(e.target.checked);if(!e.target.checked)setArtwork(false)}}/>Fill missing tags from MusicBrainz</label>
         <label className="check"><input type="checkbox" checked={artwork} disabled={busy} onChange={e=>{setArtwork(e.target.checked);if(e.target.checked)setEnrich(true)}}/>Save album covers</label>
        </div></details>
        <small>{enrich?'Send artist and title to MusicBrainz'+(artwork?' and release IDs to Cover Art Archive':'')+'. ':'Local processing. '}Existing files are never overwritten. {prefs.gain&&'ReplayGain on.'}</small>
       </div>:<div className="qualitySummary">
        <div className="metrics">{[[stats.total,'Analyzed'],[stats.lossless,'Lossless'],[stats.flags,'Flagged'],[stats.similar,'Similar pairs']].map(([n,title])=>
         <div key={title}><b>{n}</b><small>{title}</small></div>)}</div>
        <p className="hint">Analyze compares local audio fingerprints and measures the file format. Similar recordings need review. A higher score reflects the encoding, not the original master.</p>
        {dupes?.limited&&<p>Comparison limit reached. Narrow your source folder for a complete comparison.</p>}
        {dupes?.pairs.length?<details className="toolsBox" open><summary>Possible duplicate recordings</summary>
          {dupes.pairs.map(pair=><section key={pair.first+pair.second}>
            <b>{Math.round(pair.confidence*100)}% fingerprint similarity</b>
            <div className="comparison">{[pair.first,pair.second].map(id=><article key={id}>
              <b>{files.get(id)?.relative}</b><small>{quality(files.get(id)?.stats)}</small>
              {pair.best===id&&<b className="good">Preferred encoding</b>}
              <button className="text" disabled={busy} onClick={()=>play(id)}><Play/>Play</button>
            </article>)}</div>
          </section>)}</details>:null}
       </div>}
      <div className="queueFilter controls">
        <input type="search" placeholder={isQueue?'Find a track':'Find a file'} aria-label="Filter organizer" value={search} onChange={e=>{setSearch(e.target.value);setPage(0)}}/>
        <select aria-label="Show organizer items" value={filter} onChange={e=>{setFilter(e.target.value);setPage(0)}}>
         <option value="all">{isQueue?'All tracks':'All files'}</option>
         {isQueue?<><option value="selected">Selected</option><option value="review">Needs a file</option><option value="failed">Failed</option></>:<option value="flagged">Flagged</option>}
        </select>
      </div>
      {isQueue&&<div className="row between selection">
       <button className="text" disabled={busy||!available.length} onClick={()=>setSelected(new Set(available))}>Select all matched ({available.length})</button>
       <button className="text" disabled={busy} onClick={()=>setSelected(new Set())}>Clear selection</button></div>}
      {isQueue?indices.slice(start,start+limit).map(i=>{
        const d=draft(i),s=rows[i],match=matches[i],file=files.get(d.file),id='r'+i,entry=queue.log[id]
        return <div className="studioRow" key={i}>
          <input type="checkbox" aria-label={'Select '+s.title} disabled={busy||!file||entry?.state==='saved'||s.status==='unavailable'} checked={selected.has(i)&&entry?.state!=='saved'} onChange={()=>toggle(i)}/>
          <Art file={file}/>
          <div className="rowMain"><b>{s.title}</b><small>{[s.artist,s.album].filter(Boolean).join(' · ')}</small>
           <small>{file?.relative||match?.reason}</small>
           {file?.stats&&<small>{quality(file.stats)}</small>}
           {entry&&<small className={entry.state}>{entry.state==='saved'?'Saved · ':''}{entry.note}</small>}
          </div>
          <div className="controls">
           {file&&<button className="icon" aria-label={'Play '+s.title} disabled={busy||!config.ffmpeg} onClick={()=>play(d.file)}><Play/></button>}
           {progress&&selected.has(i)&&progress.now!==id&&!entry?<button className="text" onClick={()=>queue.skip(id)}>Skip</button>:
            <button disabled={busy||s.status==='unavailable'} className="outline" onClick={()=>showEditor(i)}>{entry?.state==='failed'?'Fix':file?'Edit tags':'Review'}</button>}
           {entry?.state==='failed'&&<button disabled={busy||!file} className="text" onClick={()=>exportRows([i])}>Retry</button>}
          </div>
        </div>
      }):visibleFiles.slice(start,start+limit).map(f=><div key={f.id} className="studioRow">
        <Art file={f}/><div className="rowMain"><b>{f.name}</b><small>{f.relative}</small>
         <small>{(f.size/1048576).toFixed(1)} MB · {quality(f.stats)||queue.log[f.id]?.note||'Pending analysis'}</small>
         {!!f.stats?.flags.length&&<small className="failed">{f.stats.flags.join(' · ')}</small>}
        </div>
        {progress&&!f.stats&&progress.now!==f.id?<button className="text" onClick={()=>queue.skip(f.id)}>Skip</button>:
        <button disabled={busy||!config.ffmpeg} className="outline" onClick={()=>play(f.id)}><Play/>Play</button>}
       </div>)}
      {!count&&<p className="empty">Nothing matches this filter.</p>}
      {count>limit&&<div className="row between page">
       <button className="plain" disabled={!current} onClick={()=>setPage(current-1)}><ChevronLeft/>Previous</button>
       <small>{current+1} / {Math.ceil(count/limit)}</small>
       <button className="plain" disabled={start+limit>=count} onClick={()=>setPage(current+1)}>Next<ChevronRight/></button>
      </div>}
     </>}
    </>}
   </>}
  </div>
  {player&&<div className="player"><div className="row between"><b>{player.title}</b><button className="icon" aria-label="Stop playback" onClick={releasePlayer}><X/></button></div>
   <audio controls autoPlay src={player.url} aria-label="Local recording"/><small>Local playback · First 15 minutes</small></div>}
 </dialog>
}
function Art({file}:{file?:Recording}){
 return file?.cover?<img alt="" className="album" src={file.cover}/>:<span className="album art1"><Disc3/></span>
}
function Format({value,change,disabled}:{value:string;change:(format:string)=>void;disabled?:boolean}){
 return <select value={value} disabled={disabled} onChange={e=>change(e.target.value)}>
  <option value="best">Best available</option><option value="flac">FLAC</option><option value="mp3">MP3</option>
 </select>
}
