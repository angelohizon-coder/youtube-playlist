import {useEffect,useRef,useState} from 'react'
import {ArrowRight,Check,FileAudio,FolderSearch,LoaderCircle,PenLine,X} from 'lucide-react'
import {request} from './api'
import {RecordArt,ServiceIcon} from './art'

const formats={best:'Best available',mp3:'MP3',flac:'FLAC'}
const hints={best:'Keep the original audio quality. Use FLAC if a direct copy isn’t supported.',
  mp3:'Smaller files for most players. Encoding as MP3 can reduce quality.',
  flac:'Lossless audio. FLAC preserves the source quality without restoring lost detail.'}
type Format=keyof typeof formats
type Tags={title:string;artist:string;album:string}
type Details=Pick<Tags,'title'|'artist'> & {videoId:string;warning:string}
type Folders={source:string;output:string;session:string}
type Saved={path?:string;format:string;tags:Tags;warning:string;folders?:Folders}
type Props={initial:string;visible:boolean;disabled:boolean;lock:(active:boolean)=>void;playlist:(url:string)=>void}
const empty:Tags={title:'',artist:'',album:''}

function playlistLink(link:string){
 try{
  const pasted=(link.match(/^\[[^\]]*\]\((https?:\/\/[^()\s]+)\)$/i)?.[1]||link).replace(/\\([_&])/g,'$1')
  const url=new URL(pasted.includes('://')?pasted:'https://'+pasted)
  const ids=url.searchParams.getAll('list'),id=ids[0]
  if(ids.length!==1||!/^[\w-]{1,256}$/.test(id)||!/^https?:$/.test(url.protocol)||url.username||url.password||url.port)return
  if(!/^(?:(?:www\.|music\.|m\.)?youtube\.com|youtu\.be)$/.test(url.hostname))return
  const only=url.pathname==='/playlist'&&url.hostname!=='youtu.be'
  return {only,url:(only&&url.hostname==='music.youtube.com'?'https://music.youtube.com':'https://www.youtube.com')+'/playlist?list='+id}
 }catch{return}
}

export function Convert({initial,visible,disabled,lock,playlist}:Props){
 const [value,setValue]=useState(initial)
 const [format,setFormat]=useState<Format>('best')
 const [edits,setEdits]=useState<Partial<Tags>>({})
 const [details,setDetails]=useState<Details>()
 const [expanded,setExpanded]=useState(false)
 const [folders,setFolders]=useState<Folders>()
 const [task,setTask]=useState('')
 const [error,setError]=useState('')
 const [note,setNote]=useState('')
 const [saved,setSaved]=useState<Saved>()
 const input=useRef<HTMLInputElement>(null)
 const feedback=useRef<HTMLDivElement>(null)
 useEffect(()=>{
   if(error||saved||note)feedback.current?.scrollIntoView({block:'nearest'})
 },[error,saved,note])
 if(!visible)return null
 const url=value.trim()
 const collection=playlistLink(url)
 const list=collection?.only
 const busy=disabled||!!task
 const tags={...empty,...details,...edits}
 function reset(){setSaved(undefined);setNote('');setError('')}
 function change(text:string){
   setValue(text);setDetails(undefined);setEdits({});reset()
 }
 async function run(source:'file'|'folder'|'reuse'|'details'){
   if(busy||list)return
   reset();lock(true)
   try{
    let info=details
    const manual=edits.title?.trim()&&edits.artist?.trim()
    if(url&&(source==='details'||(!info&&!manual))){
      setTask('Getting song details…')
      info=await request<Details>('linkInfo',{url,lookup:true})
      setDetails(info)
    }
    if(source==='details'){setExpanded(true);return}
    const fields={...empty,...info,...edits}
    setTask(source==='reuse'?'Matching your recording…':'Choose your recording and where to save the copy in Windows.')
    const result=await request<Saved>('saveLink',{
      source,url,format,title:fields.title,artist:fields.artist,album:fields.album,
      session:source==='reuse'?folders?.session:undefined
    })
    if(!result.path){setNote('Canceled. No file was saved.');return}
    setSaved(result);setExpanded(false)
    if(result.folders)setFolders(result.folders)
   }catch(e){setError((e as Error).message)}
   finally{setTask('');lock(false)}
 }
 return <section className="card single" aria-labelledby="convert-title">
  <div className="singleHead">
   <div><h1 id="convert-title">Convert a track<span className="period">.</span></h1>
    <p>Save a new copy of an audio or video file on your PC.</p>
   </div>
   <RecordArt/>
  </div>
  <label htmlFor="songLink">YouTube or YouTube Music link <small>Optional</small></label>
  <div className="field linkField"><ServiceIcon/>
   <input ref={input} type="text" inputMode="url" id="songLink" maxLength={4096} value={value}
     aria-describedby="linkPurpose" autoComplete="off" spellCheck={false} placeholder="Paste a song or video link"
     onChange={e=>change(e.target.value)} disabled={busy}
     onKeyDown={e=>{if(e.key==='Enter'&&url&&!e.nativeEvent.isComposing){if(collection?.only)playlist(collection.url);else void run('details')}}}/>
   {value&&<button className="icon" aria-label="Clear link" disabled={busy} onClick={()=>{change('');input.current?.focus()}}><X/></button>}
  </div>
  <p id="linkPurpose" className="hint">Needle asks YouTube for song details only. Audio comes from your file.</p>
  {collection&&!list&&<button className="text" disabled={busy} onClick={()=>playlist(collection.url)}>Use whole playlist<ArrowRight/></button>}
  {collection?.only?<button className="outline toPlaylist" disabled={busy} onClick={()=>playlist(collection.url)}>Check this playlist<ArrowRight/></button>:<>
   <fieldset className="formatChoice" disabled={busy}>
    <legend>Output format</legend>
    <div>{(Object.keys(formats) as Format[]).map(id=>
     <label key={id}><input type="radio" name="convert-format" value={id} checked={id===format} onChange={()=>{setFormat(id);reset()}}/>
      <span>{format===id&&<Check/>}{formats[id]}</span></label>)}</div>
    <p className="hint">{hints[format]}</p>
   </fieldset>
   <div className="row between convertOptions">
    <button className="text" aria-expanded={expanded} disabled={busy} onClick={()=>setExpanded(!expanded)}><PenLine/>{expanded?'Hide details':'Edit song details'}</button>
    {url&&<button className="text" disabled={busy} onClick={()=>run('details')}>{details?'Refresh details':'Get details from YouTube'}</button>}
   </div>
   {expanded&&<div className="songFields">
    {(['title','artist','album'] as const).map(field=><label key={field}>{field[0].toUpperCase()+field.slice(1)}
     <input maxLength={512} placeholder="Automatic" disabled={busy} value={tags[field]}
       onChange={e=>{setEdits(old=>({...old,[field]:e.target.value}));reset()}}/></label>)}
   </div>}
   {details?.warning&&!saved&&<p className="hint">{details.warning}</p>}
   <button className="primary doConvert" disabled={busy} onClick={()=>run('file')}>
    {task?<LoaderCircle className="spin"/>:<FileAudio/>}Choose file &amp; convert
   </button>
   {url&&<div className="folderMatch">
    {folders&&<button className="text" disabled={busy} onClick={()=>run('reuse')}>Reuse previous folders</button>}
    <button className="text" disabled={busy} onClick={()=>run('folder')}><FolderSearch/>{folders?'Choose other folders':'Find a matching file in a folder'}</button>
    {folders&&<details><summary>Folder locations</summary><p>Search {folders.source}</p><p>Save in {folders.output}</p></details>}
   </div>}
   <div ref={feedback}>
   {(task||note)&&<p className="hint statusText" role="status">{task||note}</p>}
   {error&&<p className="notice warn" role="alert">{error}</p>}
   {saved&&<div className="savedAudio" role="status">
    <b><Check/>Saved {saved.format.toUpperCase()}</b><p>{saved.path}</p>
    {details?.warning&&<p>YouTube was unavailable. Needle used the details from your file and any edits you made.</p>}
    {saved.warning&&<p>{saved.warning}</p>}
    <button className="text" onClick={()=>{change('');setExpanded(false);input.current?.focus()}}>Convert another track<ArrowRight/></button>
   </div>}
   </div>
  </>}
 </section>
}
