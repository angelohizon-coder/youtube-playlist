import {useEffect, useRef, useState, type ClipboardEvent, type ReactNode} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowRight,ArrowUpRight,AudioLines,ChevronRight,Computer,FileUp,FolderOpen,History,Link2,ListMusic,LoaderCircle,LockKeyhole,Moon,Play,Power,Settings2,Sun,TriangleAlert,X} from 'lucide-react'
import {external,PlaylistReadError,request,type Report,type Info,type Song,type ScanForm} from './api'
import {RecordArt,ServiceIcon} from './art'
import {copiedPlaylist} from './playlistPaste'
import {droppedFiles} from './drop'
import {Results,TrackDetails} from './results'
import {Convert} from './convert'
import {Batch} from './batch'
import './style.css'
import './simple.css'
import './batch.css'

type Dialog = 'connect'|'settings'|'list'|'song'|'quit'|null
const initial:ScanForm={source:'text',library:'local',link:'',text:'',folder:'',filenames:'',name:''}
const start:Info={connected:false,drive:false,downloads:false,dark:false,history:[],form:{}}
type View='convert'|'batch'|'scan'
const fmt=(time:number)=>new Date(time*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})
const openPlaylist=(id?:string)=>id&&<a {...external} href={'https://www.youtube.com/playlist?list='+id}>Open playlist<ArrowUpRight/></a>

function Modal({title,children,close,locked}:{title:string;children:ReactNode;close:()=>void;locked:boolean}){
 const ref=useRef<HTMLDialogElement>(null)
 useEffect(()=>{const el=ref.current!;el.showModal();return ()=>el.close()},[])
 return <dialog ref={ref} aria-labelledby="dialog-title" onCancel={e=>{e.preventDefault();if(!locked)close()}}
 onClick={e=>{if(e.target===ref.current&&!locked)close()}}>
  <div className="modal"><div className="row between"><h2 id="dialog-title">{title}</h2>
    <button className="icon" disabled={locked} aria-label="Close" onClick={close}><X/></button></div>
   {children}
  </div>
 </dialog>
}

function App(){
 const [view,setView]=useState<View>(()=>sessionStorage.getItem('task')==='scan'?'scan':'convert')
 const batch=view==='batch'
 const [trackLink,setTrackLink]=useState({url:'',revision:0})
 const [info,setInfo]=useState(start)
 const [form,setForm]=useState(initial)
 const [report,setReport]=useState<Report|null>(null)
 const [song,setSong]=useState<Song|null>(null)
 const [dialog,setDialog]=useState<Dialog>(null)
 const [busy,setBusy]=useState('')
 const [converting,setConverting]=useState(false)
 const [error,setError]=useState<string|PlaylistReadError>('')
 const [pasteNote,setPasteNote]=useState<{message:string;id?:string}>()
 const recovery=error instanceof PlaylistReadError&&form.source==='public'&&form.link===error.link?error:undefined
 const [dark,setDark]=useState(false)
 const [config,setConfig]=useState('')
 const [drive,setDrive]=useState(true)
 const [downloads,setDownloads]=useState(false)
 const [options,setOptions]=useState<{id:string;title:string}[]>([])
 const [done,setDone]=useState(false)
 const [ready,setReady]=useState(false)
 const [reportPage,setReportPage]=useState(0)
 const [dragging,setDragging]=useState(false)
 const upload=useRef<HTMLInputElement>(null)
 const titles=useRef<HTMLTextAreaElement>(null)
 const recoveryPanel=useRef<HTMLDivElement>(null)
 const namesFile=useRef<HTMLInputElement>(null)
 const creds=useRef<HTMLInputElement>(null)
 useEffect(()=>{
    if(done)return
    request<Info>('state').then(i=>{
      // Never start a session with a saved Google API mode preselected.
      const saved={...initial,...i.form}
      if(saved.source==='youtube'){saved.source='text';saved.name=''}
      if(saved.library==='drive'){saved.library='local';saved.folder=''}
      setInfo(i);setForm(saved);setDark(i.dark);setReady(true)
    }).catch(e=>setError(e.message))
    const timer=setInterval(()=>{if(!done)request('ping').catch(()=>setError('The app has stopped. Launch Needle again.'))},25000)
    return ()=>clearInterval(timer)
 },[done])
 useEffect(()=>{document.documentElement.dataset.theme=dark?'dark':'light'},[dark])
 useEffect(()=>{if(recovery)recoveryPanel.current?.scrollIntoView({block:'nearest'})},[recovery])
 const update=(piece:Partial<ScanForm>)=>{
   setError('')
   if(piece.text!==undefined||piece.source)setPasteNote(undefined)
   setForm(old=>({...old,...piece}))
 }
 const locked=!!busy||converting||!ready
 function navigate(next:View,link=''){
   if(locked)return
   setReport(null);setError('');setPasteNote(undefined);setView(next)
   if(next==='convert'&&link)setTrackLink(old=>({url:link,revision:old.revision+1}))
   if(next==='scan'&&!info.drive&&form.library==='drive')update({library:'local',folder:''})
   if(next==='batch'&&(!batch||link))update({source:'public',link:link||form.link,name:'',
     library:form.library==='names'?'local':form.library})
   sessionStorage.setItem('task',next)
   window.scrollTo(0,0)
 }
 function show(modal:Dialog){
   setError('');setConfig('')
   if(modal==='connect'){setDrive(form.library==='drive'||info.drive);setDownloads(info.downloads)}
   setDialog(modal)
 }
 async function run(label:string,fn:()=>Promise<void>){
   if(busy)return
   setBusy(label);setError('')
   try{await fn()}catch(e){setError(e instanceof PlaylistReadError?e:(e as Error).message)}finally{setBusy('')}
 }
 const usesAccount=form.source==='youtube'||form.library==='drive'
 const scan=(demo=false,source=form.source)=>run(demo?'Preparing sample…':'Comparing tracks and filenames…',async()=>{
   const result=await request<Report>('scan',demo?{demo}:{
     ...form,source,batch,text:source==='text'?form.text:'',link:source==='text'?'':form.link,
     filenames:form.library==='names'?form.filenames:'',folder:form.library==='names'?'':form.folder
   })
   setReport(result);setReportPage(p=>p+1)
   if(!demo)setInfo(await request('state'))
   window.scrollTo(0,0)
 })
 const chooseList=()=>run('Reading playlists…',async()=>{
   setOptions(await request('playlists'))
   show('list')
 })
 function pasteInstead(){
   update({source:'text',name:''})
   setPasteNote({message:'Copy the song rows from YouTube and paste them here. You can paste in batches.',id:recovery?.playlistId})
   requestAnimationFrame(()=>{
     const field=titles.current
     if(!field)return
     field.focus()
     field.setSelectionRange(field.value.length,field.value.length)
   })
 }
 function pasteTracks(event:ClipboardEvent<HTMLTextAreaElement>){
   const tracks=copiedPlaylist(event.clipboardData.getData('text/html'))
   if(!tracks.length)return
   event.preventDefault()
   const input=event.currentTarget
   const before=input.value.slice(0,input.selectionStart)
   const after=input.value.slice(input.selectionEnd)
   const insert=(before&&!before.endsWith('\n')?'\n':'')+tracks.join('\n')+(after&&!after.startsWith('\n')?'\n':'')
   update({text:before+insert+after,name:''})
   setPasteNote({message:`Pasted ${tracks.length} ${tracks.length===1?'track':'tracks'}. Check the list against YouTube and add any missing rows.`})
   const pos=before.length+insert.length
   requestAnimationFrame(()=>input.setSelectionRange(pos,pos))
 }
 async function read(input:HTMLInputElement,kind:'tracks'|'names'|'config'='tracks'){
   const file=input.files?.[0];input.value=''
   if(!file)return
   await run('Reading file…',async()=>{
    if(file.size>(kind==='config'?64000:3000000))throw new Error('That file is too large. Select a smaller file.')
    const text=await file.text()
    if(kind==='config')setConfig(text)
    else if(kind==='names')update({filenames:text})
    else update({text,name:file.name.replace(/\.[^.]+$/,'')})
   })
 }
 const panel=<> {busy&&<div className="notice" role="status"><LoaderCircle className="spin"/>{busy}</div>}
  {typeof error==='string'&&error&&<div className="notice warn" role="alert"><TriangleAlert/><span>{error}</span></div>}</>
 const close=()=>show(null)
 const clear=(disconnect:boolean)=>run('Clearing local data…',async()=>{
    if(!confirm('Erase saved scans, choices, searches, aliases and inputs on this PC'+(disconnect?' and remove the saved Google sign-in?':'?')))return
    setInfo(await request('clear',{disconnect}));setForm(initial);setPasteNote(undefined);setReport(null);setSong(null);setOptions([]);close()
    setTrackLink(old=>({url:'',revision:old.revision+1}))
 })
 if(done)return <main className="goodbye"><img src="/needle.svg" width="48"/><h1>Needle has closed.</h1><p>You can close this tab.</p></main>
 return <>
  <header><div className="wrap row between">
    <button className="brand" aria-label="Needle home" disabled={locked} onClick={()=>navigate('convert')}><img src="/needle.svg" alt=""/>Needle</button>
    <nav aria-label="Tasks">
     <button disabled={locked} aria-pressed={view!=='scan'} onClick={()=>navigate('convert')}><AudioLines/>Convert audio</button>
     <button disabled={locked} aria-pressed={view==='scan'} onClick={()=>navigate('scan')}><ListMusic/>Check playlist</button>
    </nav>
    <div className="row tools">
     <button className="icon" title={dark?'Light mode':'Dark mode'} aria-label={dark?'Light mode':'Dark mode'} disabled={!ready||!!busy}
      onClick={()=>{setDark(!dark);request('theme',{dark:!dark}).catch(e=>setError(e.message))}}>{dark?<Sun/>:<Moon/>}</button>
     <button className="icon" title="Settings" aria-label="Settings" disabled={locked} onClick={()=>show('settings')}><Settings2/></button>
    </div>
  </div></header>
  <main className={report?'wrap':'wrap workspace'}>
   {!report&&view!=='scan'&&<div className="convertModes toggle" role="group" aria-label="Conversion mode">
    <button disabled={locked} aria-pressed={!batch} onClick={()=>navigate('convert')}>Single track</button>
    <button disabled={locked} aria-pressed={batch} onClick={()=>navigate('batch')}><ListMusic/>Playlist batch</button>
   </div>}
   <Convert key={trackLink.revision} initial={trackLink.url} visible={view==='convert'} disabled={!ready||!!busy}
     lock={setConverting} playlist={url=>navigate('batch',url)}/>
   {view!=='convert'&&(!report?<section className={'card scan'+(dragging?' dragging':'')} onDragOver={e=>{
     if(e.dataTransfer.types.includes('Files')){e.preventDefault();setDragging(true)}
   }} onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node))setDragging(false)}} onDrop={e=>{
     e.preventDefault();setDragging(false)
     const data=e.dataTransfer
     run('Reading dropped files…',async()=>{
       const fields=await droppedFiles(data)
       if(batch&&fields.library==='names')throw new Error('Use Browse folders to select recordings for conversion.')
       update(fields)
     })
   }}>
    <div className="singleHead">
     <div><h1>{batch?'Convert a playlist':'Check a playlist'}<span className="period">.</span></h1>
      <p>{batch?'Check your drive, then save one track or a batch.':'Find songs missing from your music folder.'}</p></div>
     <RecordArt/>
    </div>
    <div className="sources">
     <div className="source">
      <div className="sourceHead"><h2>Playlist</h2>
      <div className="toggle" role="group" aria-label="Playlist source">
       <button aria-pressed={form.source==='text'} onClick={()=>update({source:'text',name:''})}><ListMusic/>Paste list</button>
       <button aria-pressed={form.source==='public'} onClick={()=>update({source:'public',name:''})}><ServiceIcon/>YouTube link</button>
       {info.connected&&<button aria-pressed={form.source==='youtube'} onClick={()=>update({source:'youtube',name:''})}>My account</button>}
      </div></div>
      {form.source!=='text'?<>
       <label className="srOnly" htmlFor="url">Playlist link</label>
       <div className="field"><Link2/><textarea rows={1} id="url" value={form.link} placeholder={batch?'YouTube or YouTube Music playlist link':'Paste one or more playlist links'} onChange={e=>update({link:e.target.value,name:''})}/></div>
       {recovery?<div ref={recoveryPanel} className="playlistRecovery">
        <div className="row" role="alert"><TriangleAlert/><span>{recovery.message}</span></div>
        <div className="controls">
         <button className="outline" disabled={locked} onClick={pasteInstead}>Paste tracks instead</button>
         {openPlaylist(recovery.playlistId)}
         {info.connected&&<button className="text" disabled={locked} onClick={()=>{update({source:'youtube'});void scan(false,'youtube')}}>Try My account</button>}
        </div>
       </div>:form.source==='youtube'?<button className="text" onClick={chooseList} disabled={!!busy}><ListMusic/>Choose from my playlists<ChevronRight/></button>:
        /^(?:https?:\/\/)?(?:(?:www\.|music\.|m\.)?youtube\.com\/(?:watch\?|shorts\/|live\/|embed\/)|youtu\.be\/)\S+$/i.test(form.link.trim())&&!/[?&]list=/.test(form.link)?
         <button className="text" onClick={()=>navigate('convert',form.link.trim())}>Convert this track<ArrowRight/></button>:
         <p className="hint">Public or unlisted playlists. For private playlists, use Paste list.</p>}
      </>:<>
       <label className="srOnly" htmlFor="titles">One track per line</label>
       <textarea ref={titles} id="titles" aria-describedby={pasteNote?'pasteNote':undefined} placeholder="Paste tracks from YouTube or YouTube Music, one per line" value={form.text} onPaste={pasteTracks} onChange={e=>update({text:e.target.value,name:''})}/>
       {pasteNote&&<div id="pasteNote" role="status" className="hint"><span>{pasteNote.message}</span>{openPlaylist(pasteNote.id)}</div>}
       <input ref={upload} hidden type="file" accept=".csv,.tsv,.txt" onChange={e=>read(e.currentTarget)}/>
       <div className="row between subActions">
        <button className="text" onClick={()=>upload.current?.click()}><FileUp/>Import TXT, CSV or TSV</button>
        {form.text.trim()&&<span className="hint">{form.text.split('\n').filter(s=>s.trim()).length.toLocaleString()} lines</span>}
       </div>
      </>}
     </div>
     <div className="source">
      <div className="sourceHead"><h2>Music library</h2>
      <div className="toggle" role="group" aria-label="Music location">
       <button aria-pressed={form.library==='local'} onClick={()=>update({library:'local',folder:form.library==='drive'?'':form.folder})}><Computer/>This PC</button>
       {!batch&&<button aria-pressed={form.library==='names'} onClick={()=>update({library:'names',folder:form.library==='drive'?'':form.folder})}><ListMusic/>Paste filenames</button>}
       {(batch||info.drive)&&<button aria-pressed={form.library==='drive'} onClick={()=>{if(form.library!=='drive')update({library:'drive',folder:''})}}><ServiceIcon drive/>{batch?'Google Drive':'Drive API'}</button>}
      </div></div>
      {form.library==='names'?<>
       <label className="srOnly" htmlFor="filenames">One filename per line</label>
       <textarea id="filenames" placeholder={'Artist - Title.flac\nArtist - Another title.mp3'} value={form.filenames} onChange={e=>update({filenames:e.target.value})}/>
       <input ref={namesFile} hidden type="file" accept=".txt" onChange={e=>read(e.currentTarget,'names')}/>
       <button className="text" disabled={!!busy} onClick={()=>namesFile.current?.click()}><FileUp/>Import filename list</button>
      </>:<>
      <label className="srOnly" htmlFor="folder">{form.library==='drive'?<>Drive folder link <small>Optional</small></>:'Music folder path'}</label>
      <div className="field"><FolderOpen/><input id="folder" value={form.folder} placeholder={form.library==='drive'?'Leave blank to scan My Drive':'Choose a folder or paste its path'} onChange={e=>update({folder:e.target.value})}/></div>
      {form.library==='drive'?batch?<div className="subActions">
       <p className="hint">{info.downloads?'Checks subfolders. Downloads only the files you select.':info.drive?'Metadata access can check names. For downloads, enable read-only file access or use a synced folder.':'Connect Google Drive or use This PC for a synced Drive folder.'}</p>
       {!info.downloads&&<button className="text" disabled={locked} onClick={()=>show('connect')}>{info.drive?'Review Google permissions':'Connect Google Drive'}</button>}
      </div>:<p className="hint">Includes subfolders. Skips trash and shortcuts.</p>:<div className="row between subActions">
       <button className="text" disabled={!!busy} onClick={()=>run('Choose a folder in Windows…',async()=>{
         const {folder}=await request<{folder:string}>('folder')
         if(folder)update({folder})
       })}><FolderOpen/>Browse folders</button>
       <span className="hint">{batch?'Local or synced Drive folder, including subfolders':'Includes all subfolders'}</span></div>}
      </>}
     </div>
    </div>
    <div className="actions row between">
     <span className="hint row"><LockKeyhole/>{usesAccount?'Read-only Google access':form.source==='public'?'Only playlist IDs go to YouTube':'Offline scan on this PC'}</span>
     <div className="row controls">
      {!batch&&<button className="plain" onClick={()=>scan(true)} disabled={!!busy||!ready}><Play/>Try a sample</button>}
      <button className="primary" disabled={locked||(form.library==='drive'&&!info.drive)} onClick={()=>scan()}>{busy&&!dialog?'Working…':batch?'Check tracks':'Scan library'}<ArrowRight/></button>
     </div>
    </div>
   </section>:batch?<Batch key={reportPage} report={report} downloads={info.downloads} back={()=>navigate('batch')}
      lock={setConverting} disabled={locked} review={row=>{setSong({...row,reportId:report.id});show('song')}}
      refresh={async()=>{
       setReport(await request<Report>('report',{id:report.id}))
       setInfo(await request<Info>('state'))
      }}/>:<Results key={reportPage} report={report} back={()=>navigate('scan')}
    refreshed={next=>{
      setReport(old=>old?.id===next.id?next:old)
      setInfo(old=>({...old,history:old.history.map(h=>h.id!==next.id?h:{...h,missing:next.rows.filter(r=>r.status==='missing').length})}))
    }} select={s=>{setSong({...s,reportId:report.id});show('song')}}/>)}
   {!dialog&&panel}
   {!report&&view==='scan'&&info.history.length>0&&<section className="recent">
     <div className="row between"><h2><History/> Recent scans</h2>
     <button className="text" disabled={!!busy} onClick={()=>clear(false)}>Clear history</button></div>
     {info.history.map(h=><button key={h.id} className="past" disabled={!!busy} onClick={()=>run('Opening report…',async()=>{
       setReport(await request('report',{id:h.id}));setReportPage(p=>p+1);window.scrollTo(0,0)
     })}><ListMusic/><b>{h.name}</b><span>{h.total} tracks · {h.missing} missing</span><time>{fmt(h.created)}</time><ChevronRight/></button>)}
   </section>}
   <footer className="row between"><span>Needle 1.8.1</span><button className="text" disabled={!!busy||converting} onClick={()=>show('quit')}><Power/>Quit Needle</button></footer>
  </main>
  {dialog&&<Modal title={{connect:'Connect Google',settings:'Settings',list:'Your playlists',song:song?.status==='missing'?'Find releases':'Track details',quit:'Quit Needle?'}[dialog]} locked={!!busy||converting} close={close}>
    {dialog==='connect'&&<>
      <p>Optional for direct account access. If Google asks for payment details, close setup and use Paste list with This PC or Paste filenames.</p>
      <ol>
       <li>Open <a {...external} href="https://console.cloud.google.com/auth/overview/personal">Google Personal Mode <ArrowUpRight/></a> with the account you’ll use here. Create a <b>Desktop app</b> and download its JSON file.</li>
       <li>In the same project enable <a {...external} href="https://console.cloud.google.com/apis/library/youtube.googleapis.com">YouTube Data API v3</a> and, for cloud scans, <a {...external} href="https://console.cloud.google.com/apis/library/drive.googleapis.com">Google Drive API</a>.</li>
       <li>Choose the JSON file below. Your credentials stay on this PC, protected by Windows.</li>
      </ol>
      <input hidden type="file" accept=".json" ref={creds} onChange={e=>read(e.currentTarget,'config')}/>
      <button className="outline" disabled={!!busy} onClick={()=>creds.current?.click()}><FileUp/>{config?'JSON selected · Change':info.connected?'Replace saved JSON':'Choose credentials JSON'}</button>
      <label className="check"><input type="checkbox" checked={drive} onChange={e=>{setDrive(e.target.checked);setDownloads(false)}}/>Check Google Drive</label>
      {drive&&<label className="check"><input type="checkbox" checked={downloads} onChange={e=>setDownloads(e.target.checked)}/>Allow downloads from Google Drive</label>}
      <p className="hint">{downloads?'Google grants read-only access to all files you can access in Drive. Needle downloads only the recordings you select.':drive?'Google grants access to names and metadata across Drive, even when you scan one folder.':'Only read-only YouTube access will be requested. Use This PC to scan a synced folder.'}</p>
      {info.connected&&<p className="hint">Reconnecting clears saved scans, choices, searches and organizer settings to keep accounts separate.</p>}
      <div className="modalBtns"><button disabled={(!config&&!info.connected)||!!busy} className="primary" onClick={()=>run('Complete sign-in in your browser within 3 minutes…',async()=>{
        const next=await request<Info>('connect',{drive,downloads,config})
        setInfo(next);setReport(null);setOptions([]);setSong(null)
        setTrackLink(old=>({url:'',revision:old.revision+1}))
        if(!drive&&form.library==='drive')update({library:'local',folder:''})
        close()
      })}>Sign in with Google<ArrowRight/></button></div>
    </>}
    {dialog==='list'&&<><p>Select a playlist to add its link. You can also paste links separated by spaces.</p>
      {!options.length&&<p>No playlists found for this channel.</p>}
      {options.map(o=><button className="choice" key={o.id} onClick={()=>{
        const url='https://www.youtube.com/playlist?list='+encodeURIComponent(o.id)
        const links=[...new Set([...form.link.split(/\s+/).filter(Boolean),url])]
        update({link:links.join(' '),name:links.length===1?o.title:''});close()
      }}><ListMusic/>{o.title}<ChevronRight/></button>)}</>}
    {dialog==='song'&&song&&report&&<TrackDetails song={song} demo={report.demo} disabled={!!busy||converting}
     onConverting={setConverting}
     onSaved={async()=>{setReport(await request<Report>('report',{id:report.id}))}}
     decide={pick=>run('Saving decision…',async()=>{
      setReport(await request('report',{id:report.id,decision:{key:song.key,pick}}))
      setInfo(await request('state'));close()
    })}/>}
    {dialog==='settings'&&<>
     <h3>Saved on this PC</h3>
     <p>Needle keeps your last 10 scans for up to 28 days. Clearing history also removes inputs, choices, searches and artist aliases.</p>
     <button className="outline" onClick={()=>clear(false)}>Clear history</button>
     <details className="optional"><summary>Privacy and online lookups</summary>
      <p>Needle converts files on your PC. YouTube receives video or playlist IDs for lookups. You can check pasted lists offline against a local folder. With optional Drive file access, Needle downloads selected recordings to a temporary folder for conversion.</p>
      <p>Release searches send keywords and filters to the selected sources. Album and tracklist lookups send artist and title or album IDs to MusicBrainz.</p>
     </details>
     <details className="optional"><summary>Optional Google API access{info.connected?' · Connected':''}</summary>
      <p>{!info.connected?'Use a Google Cloud project for private playlists, Drive or optional YouTube searches.':info.downloads?'YouTube and read-only Drive downloads connected.':info.drive?'YouTube and Drive metadata connected.':'YouTube connected.'}</p>
      <div className="row controls"><button className="outline" onClick={()=>show('connect')}>{info.connected?'Reconnect':'Connect Google'}</button>
      {info.connected&&<button className="plain" onClick={()=>clear(true)}>Disconnect</button>}</div>
     </details>
    </>}
    {dialog==='quit'&&<><p>This stops the local app. Saved scans will be available the next time you open Needle.</p>
      <div className="modalBtns"><button className="outline" onClick={close}>Cancel</button><button className="primary" onClick={()=>run('Closing…',async()=>{
         await request('quit');setDone(true);close()
      })}>Quit Needle</button></div></>}
    {panel}
  </Modal>}
 </>
}
createRoot(document.getElementById('root')!).render(<App/>)
