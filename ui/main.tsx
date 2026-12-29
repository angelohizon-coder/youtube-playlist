import {useEffect, useRef, useState, type ReactNode} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowRight,ArrowLeftRight,ArrowUpRight,AudioLines,ChevronRight,Check,Computer,Disc3,FileUp,FolderOpen,History,Link2,ListMusic,LoaderCircle,LockKeyhole,Moon,Play,Power,Settings2,Sun,TriangleAlert,X} from 'lucide-react'
import {external,request,type Report,type Info,type Song,type ScanForm} from './api'
import {RecordArt,ServiceIcon} from './art'
import {Results,TrackDetails} from './results'
import './style.css'

type Dialog = 'connect'|'settings'|'list'|'song'|'quit'|null
const initial:ScanForm={source:'youtube',library:'drive',link:'',text:'',folder:'',name:''}
const start:Info={connected:false,drive:false,dark:false,history:[],form:{}}
const fmt=(time:number)=>new Date(time*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})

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
 const [info,setInfo]=useState(start)
 const [form,setForm]=useState(initial)
 const [report,setReport]=useState<Report|null>(null)
 const [song,setSong]=useState<Song|null>(null)
 const [dialog,setDialog]=useState<Dialog>(null)
 const [busy,setBusy]=useState('')
 const [error,setError]=useState('')
 const [dark,setDark]=useState(false)
 const [config,setConfig]=useState('')
 const [drive,setDrive]=useState(true)
 const [options,setOptions]=useState<{id:string;title:string}[]>([])
 const [done,setDone]=useState(false)
 const [ready,setReady]=useState(false)
 const [reportPage,setReportPage]=useState(0)
 const upload=useRef<HTMLInputElement>(null)
 const creds=useRef<HTMLInputElement>(null)
 useEffect(()=>{
    if(done)return
    request<Info>('state').then(i=>{setInfo(i);setForm({...initial,...i.form});setDark(i.dark);setReady(true)}).catch(e=>setError(e.message))
    const timer=setInterval(()=>{if(!done)request('ping').catch(()=>setError('The app has stopped. Launch Needle again.'))},25000)
    return ()=>clearInterval(timer)
 },[done])
 useEffect(()=>{document.documentElement.dataset.theme=dark?'dark':'light'},[dark])
 const update=(piece:Partial<ScanForm>)=>{setError('');setForm(old=>({...old,...piece}))}
 function show(modal:Dialog){
   setError('');setConfig('')
   if(modal==='connect')setDrive(form.library==='drive'||info.drive)
   setDialog(modal)
 }
 async function run(label:string,fn:()=>Promise<void>){
   if(busy)return
   setBusy(label);setError('')
   try{await fn()}catch(e){setError((e as Error).message)}finally{setBusy('')}
 }
 const googleMissing=(form.source==='youtube'&&!info.connected)||(form.library==='drive'&&!info.drive)
 const scan=(demo=false)=>run(demo?'Preparing sample…':'Comparing tracks and filenames…',async()=>{
   if(!demo&&googleMissing){show('connect');return}
   const result=await request<Report>('scan',demo?{demo}:form)
   setReport(result);setReportPage(p=>p+1)
   if(!demo)setInfo(await request('state'))
   window.scrollTo(0,0)
 })
 const chooseList=()=>run('Reading playlists…',async()=>{
   if(!info.connected){show('connect');return}
   setOptions(await request('playlists'))
   show('list')
 })
 async function read(input:HTMLInputElement,credentials=false){
   const file=input.files?.[0];input.value=''
   if(!file)return
   await run('Reading file…',async()=>{
    if(file.size>(credentials?64000:3000000))throw new Error('That file is too large. Select a smaller file.')
    const text=await file.text()
    if(credentials)setConfig(text)
    else update({text,name:file.name.replace(/\.[^.]+$/,'')})
   })
 }
 const panel=<> {busy&&<div className="notice" role="status"><LoaderCircle className="spin"/>{busy}</div>}
  {error&&<div className="notice warn" role="alert"><TriangleAlert/><span>{error}</span></div>}</>
 const close=()=>show(null)
 const clear=(disconnect:boolean)=>run('Clearing local data…',async()=>{
    if(!confirm('Erase saved scans, choices and inputs on this PC'+(disconnect?' and remove the saved Google sign-in?':'?')))return
    setInfo(await request('clear',{disconnect}));setForm(initial);setReport(null);setSong(null);setOptions([]);close()
 })
 if(done)return <main className="goodbye"><img src="/needle.svg" width="48"/><h1>Needle has closed.</h1><p>You can close this tab.</p></main>
 return <>
  <header><div className="wrap row between">
    <button className="brand" aria-label="Needle home" onClick={()=>{setReport(null);setError('')}}><img src="/needle.svg" alt=""/>Needle</button>
    <div className="row tools">
     <button className="outline account" disabled={!!busy||!ready} onClick={()=>show('connect')}>
      {info.connected?<Check/>:<span className="google" aria-hidden="true">G</span>}{info.connected?'Connected':'Connect Google'}</button>
     <button className="icon" title={dark?'Light mode':'Dark mode'} aria-label={dark?'Light mode':'Dark mode'} disabled={!ready||!!busy}
      onClick={()=>{setDark(!dark);request('theme',{dark:!dark}).catch(e=>setError(e.message))}}>{dark?<Sun/>:<Moon/>}</button>
     <button className="icon" title="Settings" aria-label="Settings" disabled={!!busy} onClick={()=>show('settings')}><Settings2/></button>
    </div>
  </div></header>
  <main className="wrap">
   {!report?<><section className="hero">
    <div>
     <div className="eyebrow"><AudioLines size={18}/> Playlist checker</div>
     <h1>Find missing tracks<span className="period">.</span></h1>
     <p>Compare a YouTube or YouTube Music playlist with your music library.</p>
    </div>
    <RecordArt/>
   </section>
   <section className="card scan">
    <div className="sources">
     <div className="source">
      <h2><span className="step">01</span> Playlist</h2>
      <div className="toggle" role="group" aria-label="Playlist source">
       <button aria-pressed={form.source==='youtube'} onClick={()=>update({source:'youtube',name:''})}><ServiceIcon/>YouTube</button>
       <button aria-pressed={form.source==='text'} onClick={()=>update({source:'text',name:''})}><ListMusic/>Paste list</button>
      </div>
      {form.source==='youtube'?<>
       <label htmlFor="url">Playlist link</label>
       <div className="field"><Link2/><textarea rows={1} id="url" value={form.link} placeholder="Paste one or more playlist links" onChange={e=>update({link:e.target.value,name:''})}/></div>
       <button className="text" onClick={chooseList} disabled={!!busy}><ListMusic/>Choose from my playlists<ChevronRight/></button>
      </>:<>
       <label htmlFor="titles">One track per line</label>
       <textarea id="titles" placeholder={'Artist - Title\nArtist - Another title'} value={form.text} onChange={e=>update({text:e.target.value,name:''})}/>
       <input ref={upload} hidden type="file" accept=".csv,.tsv,.txt" onChange={e=>read(e.currentTarget)}/>
       <button className="text" onClick={()=>upload.current?.click()}><FileUp/>Import TXT, CSV or TSV</button>
      </>}
     </div>
     <div className="middle"><ArrowLeftRight/></div>
     <div className="source">
      <h2><span className="step">02</span> Music library</h2>
      <div className="toggle" role="group" aria-label="Music location">
       <button aria-pressed={form.library==='drive'} onClick={()=>{if(form.library!=='drive')update({library:'drive',folder:''})}}><ServiceIcon drive/>Google Drive</button>
       <button aria-pressed={form.library==='local'} onClick={()=>{if(form.library!=='local')update({library:'local',folder:''})}}><Computer/>This PC</button>
      </div>
      <label htmlFor="folder">{form.library==='drive'?<>Drive folder link <small>Optional</small></>:'Music folder path'}</label>
      <div className="field"><FolderOpen/><input id="folder" value={form.folder} placeholder={form.library==='drive'?'Leave blank to scan My Drive':'Choose a folder or paste its path'} onChange={e=>update({folder:e.target.value})}/></div>
      {form.library==='drive'?<p className="hint">Includes subfolders. Skips trash and shortcuts.</p>:
       <button className="text" disabled={!!busy} onClick={()=>run('Choose a folder in Windows…',async()=>{
         const {folder}=await request<{folder:string}>('folder')
         if(folder)update({folder})
       })}><FolderOpen/>Browse folders</button>}
     </div>
    </div>
    <div className="actions row between">
     <span className="hint row"><LockKeyhole/>Read-only scan</span>
     <div className="row controls">
      <button className="plain" onClick={()=>scan(true)} disabled={!!busy||!ready}><Play/>Try a sample</button>
      <button className="primary" disabled={!!busy||!ready} onClick={()=>scan()}>{busy&&!dialog?'Working…':'Scan library'}<ArrowRight/></button>
     </div>
    </div>
   </section>
   </>:<Results key={reportPage} report={report} back={()=>{setReport(null);setError('')}} select={s=>{setSong(s);show('song')}}/>}
   {!dialog&&panel}
   {!report&&<section className="recent">
     <div className="row between"><h2><History/> Recent scans</h2>
     {info.history.length>0&&<button className="text" disabled={!!busy} onClick={()=>clear(false)}>Clear history</button>}</div>
     {!info.history.length?<div className="empty"><Disc3/>Your saved scans will appear here.</div>:
     info.history.map(h=><button key={h.id} className="past" disabled={!!busy} onClick={()=>run('Opening report…',async()=>{
       setReport(await request('report',{id:h.id}));setReportPage(p=>p+1);window.scrollTo(0,0)
     })}><ListMusic/><b>{h.name}</b><span>{h.total} tracks · {h.missing} missing</span><time>{fmt(h.created)}</time><ChevronRight/></button>)}
   </section>}
   <footer className="row between"><span>Needle 1.0.0 · Stored on this PC</span><button className="text" disabled={!!busy} onClick={()=>show('quit')}><Power/>Quit Needle</button></footer>
  </main>
  {dialog&&<Modal title={{connect:'Connect Google',settings:'Settings',list:'Your playlists',song:song?.status==='missing'?'Find releases':'Track details',quit:'Quit Needle?'}[dialog]} locked={!!busy} close={close}>
    {dialog==='connect'&&<>
      <p>Use your own Google desktop credentials. Sign-in opens in your browser.</p>
      <ol>
       <li>Open <a {...external} href="https://console.cloud.google.com/auth/overview/personal">Google Personal Mode <ArrowUpRight/></a> with the account you’ll use here. Create a <b>Desktop app</b> and download its JSON file.</li>
       <li>In the same project enable <a {...external} href="https://console.cloud.google.com/apis/library/youtube.googleapis.com">YouTube Data API v3</a> and, for cloud scans, <a {...external} href="https://console.cloud.google.com/apis/library/drive.googleapis.com">Google Drive API</a>.</li>
       <li>Choose the JSON file below. Your credentials stay on this PC, protected by Windows.</li>
      </ol>
      <input hidden type="file" accept=".json" ref={creds} onChange={e=>read(e.currentTarget,true)}/>
      <button className="outline" disabled={!!busy} onClick={()=>creds.current?.click()}><FileUp/>{config?'JSON selected · Change':info.connected?'Replace saved JSON':'Choose credentials JSON'}</button>
      <label className="check"><input type="checkbox" checked={drive} onChange={e=>setDrive(e.target.checked)}/>Also allow read-only Drive metadata</label>
      <p className="hint">{drive?'Google grants access to names and metadata across Drive, even when you scan one folder.':'Only read-only YouTube access will be requested. Use This PC to scan a synced folder.'}</p>
      {info.connected&&<p className="hint">Reconnecting clears saved scans and choices to keep accounts separate.</p>}
      <div className="modalBtns"><button disabled={(!config&&!info.connected)||!!busy} className="primary" onClick={()=>run('Complete sign-in in your browser within 3 minutes…',async()=>{
        const next=await request<Info>('connect',{drive,config})
        setInfo(next);setReport(null);setOptions([]);setSong(null)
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
    {dialog==='song'&&song&&report&&<TrackDetails song={song} demo={report.demo} disabled={!!busy} decide={pick=>run('Saving decision…',async()=>{
      setReport(await request('report',{id:report.id,decision:{key:song.key,pick}}))
      setInfo(await request('state'));close()
    })}/>}
    {dialog==='settings'&&<>
     <h3>Google account</h3>
     <p>{!info.connected?'No account connected.':info.drive?'YouTube and Drive metadata connected.':'YouTube connected.'}</p>
     <div className="row controls"><button className="outline" onClick={()=>show('connect')}>{info.connected?'Reconnect':'Connect Google'}</button>
     {info.connected&&<button className="plain" onClick={()=>clear(true)}>Disconnect</button>}</div>
     <h3>Saved on this PC</h3>
     <p>Needle keeps your 10 latest scans for up to 28 days. Confirmed choices carry over when the same files match. Clearing history also removes saved inputs and choices.</p>
     <button className="outline" onClick={()=>clear(false)}>Clear history</button>
     <h3>Search privacy</h3><p>Scanning sends nothing to Nyaa. When you search, only your search terms and audio category are included in the request. Results link to listing pages.</p>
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
