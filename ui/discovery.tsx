import {useEffect,useRef,useState} from 'react'
import {ArrowUpRight,ChevronDown,ChevronUp,FileAudio,ListMusic,LoaderCircle,Search,X} from 'lucide-react'
import {
 discover,external,initialOptions,providers,request,searchGroups,searchLinks,trackInfo,
 type Discovery,type Keywords,type ReleaseLink,type SearchOptions,type SearchSnapshot,type Song
} from './api'
import './discovery.css'
import {AudioPanel} from './audio'

const sourceNames={...providers,...searchGroups}

function Sources({options,change,disabled}:{options:SearchOptions;change:(o:SearchOptions)=>void;disabled:boolean}){
 const {source,quality}=options
 return <div className="releaseOptions">
  <label>Search source
   <select value={source} disabled={disabled} onChange={e=>change({...options,source:e.target.value as SearchOptions['source']})}>
    <option value="all">All sources</option>
    <option value="free">Free music only</option>
    <option value="torrents">Torrents only</option>
    <optgroup label="Single source">
     {Object.entries(providers).map(([key,name])=><option key={key} value={key}>{name}{key==='musicbrainz'?' (song information)':''}</option>)}
    </optgroup>
   </select>
  </label>
  {(source==='all'||source==='torrents'||source==='nyaa')&&<label>Nyaa audio quality
   <select aria-label="Audio quality" value={quality} disabled={disabled} onChange={e=>change({...options,quality:e.target.value as SearchOptions['quality']})}>
    <option value="any">All audio</option><option value="lossless">Lossless</option><option value="lossy">Lossy</option>
   </select>
  </label>}
  <label className="check fallback"><input type="checkbox" disabled={disabled} checked={!!options.autoFallback}
    onChange={e=>change({...options,autoFallback:e.target.checked})}/>Automatically retry weak searches with alternate titles, artists, aliases or albums</label>
 </div>
}

function destinations({source}:SearchOptions){
 return {...providers,all:'Internet Archive, Openverse, Nyaa and MusicBrainz',
   free:'Internet Archive and Openverse',torrents:'Internet Archive and Nyaa'}[source]
}

const linkGroups = [
  ['Free music',['Internet Archive','Openverse','Free Music Archive','Jamendo','SoundCloud','Wikimedia Commons']],
  ['Torrents',['Nyaa','Archive torrents','Live Music Archive','Etree']],
  ['More searches',['VGMdb','Discogs','MusicBrainz','Google']]
] as const

function BrowserLinks({links}:{links:ReturnType<typeof searchLinks>}){
 return <div className="manualLinks" aria-label="Browser searches">
  {linkGroups.map(([group,names])=><div className="linkGroup" key={group}>
    <b>{group}</b>
    <div className="releaseLinks">{names.map(name=><a key={name} {...external} href={links[name]}>{name}<ArrowUpRight/></a>)}</div>
  </div>)}
  <p className="hint">These links open in your browser. Check each listing for download permission and availability.</p>
 </div>
}

function Tracklist({links}:{links:ReleaseLink[]}){
 const [album,setAlbum]=useState<{tracks:string[],source:ReleaseLink['source']}>()
 const [expanded,setExpanded]=useState(false)
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const choices=links.filter(link=>link.albumId)
 if(!choices.length)return null
 async function toggle(){
   setExpanded(!expanded)
   if(expanded||album)return
   setBusy(true);setError('')
   const errors:string[]=[]
   for(const {source,albumId} of choices){
     try{
       const tracks=await request<string[]>('tracklist',{source,albumId})
       if(tracks.length){setAlbum({source,tracks});setBusy(false);return}
     }catch(e){errors.push((e as Error).message)}
   }
   setError(errors.join(' ')||'No tracklist available.')
   setBusy(false)
 }
 return <div className="tracklist">
  <button className="text" aria-expanded={expanded} onClick={toggle} disabled={busy}>
    {busy?<LoaderCircle className="spin"/>:<ListMusic/>}Tracklist{expanded?<ChevronUp/>:<ChevronDown/>}
  </button>
  {expanded&&<div>
    {error&&<p className="warn notice" role="alert">{error}</p>}
    {album&&<><span className="hint">{album.tracks.length} {album.tracks.length===1?'track':'tracks'} returned · {providers[album.source]}</span>
     <ol>{album.tracks.map((track,i)=><li key={i}>{track}</li>)}</ol></>}
  </div>}
 </div>
}

const levels={strong:'Strong match',possible:'Possible match',weak:'Weak match'}
function ReleaseResults({data}:{data:Discovery}){
 const {results,errors,searched}=data
 const section=useRef<HTMLElement>(null)
 useEffect(()=>{
   const el=section.current
   const dialog=el?.closest('dialog')
   if(!el||!dialog)return
   // Reveal the first result without moving the page behind the native dialog.
   const offset=el.getBoundingClientRect().top-dialog.getBoundingClientRect().top
   if(offset>dialog.clientHeight-260)dialog.scrollTop+=offset-76
 },[data])
 return <section ref={section} className="releaseResults" aria-label="Release results">
  <div className="row between">
   <h3 role="status">{results.length?results.length+' '+(results.length===1?'release':'releases'):errors.length?'No results to show':'No releases found'}</h3>
   {searched.length>0&&<details className="searchLog"><summary>Searches ({searched.length})</summary>
    <ul>{searched.map((term,i)=><li key={i}>{term}</li>)}</ul>
   </details>}
  </div>
  {errors.map((error,i)=><p key={i} className="notice warn" role="alert">{error}</p>)}
  {!results.length&&<p className="hint">Try another suggestion, broaden your search or open a search link above.</p>}
  {results.map(r=><article key={JSON.stringify([r.links[0].url,r.title,r.artist])} className="release">
   <div className="resultHeading">
    <div><b>{r.title}</b><span>{[r.artist,r.album,r.date,r.size,r.seeders&&r.seeders+' seeders'].filter(Boolean).join(' · ')}</span></div>
    <span className={'confidence '+r.level}>{levels[r.level]}</span>
   </div>
   <p className="hint">{r.reason}</p>
   <div className="releaseLinks">{r.links.map(link=><a key={link.url} href={link.url} {...external}>
     {[providers[link.source],link.source==='musicbrainz'&&'Song info',link.license,link.torrent&&'Torrent listing'].filter(Boolean).join(' · ')}<ArrowUpRight/>
   </a>)}</div>
   <Tracklist links={r.links}/>
  </article>)}
 </section>
}

function LocalConverter({busy,change,expand}:{busy:string;change:(active:boolean)=>void;expand:boolean}){
 const [format,setFormat]=useState('mp3')
 const [status,setStatus]=useState('')
 const [error,setError]=useState('')
 const panel=useRef<HTMLDetailsElement>(null)
 useEffect(()=>{if(expand&&panel.current)panel.current.open=true},[expand])
 useEffect(()=>{
   if(status||error)panel.current?.querySelector('[role="status"],[role="alert"]')?.scrollIntoView({block:'nearest'})
 },[status,error])
 async function convert(){
   setError('');setStatus('');change(true)
   try{
     const {path}=await request<{path?:string}>('convert',{format})
     setStatus(path?'Saved '+path+'. Scan your library again to include the new file.':'Canceled. No file was saved.')
   }catch(e){setError((e as Error).message)}
   finally{change(false)}
 }
 return <details ref={panel} className="localConverter">
  <summary>Convert local file</summary>
  <p className="hint">Choose an audio or video file you have permission to use. Needle saves a new copy on this PC. For your own uploads, download the video from <a {...external} href="https://studio.youtube.com/">YouTube Studio<ArrowUpRight/></a> first.</p>
  <div className="controls">
   <select aria-label="Output format" value={format} disabled={!!busy} onChange={e=>{setFormat(e.target.value);setStatus('');setError('')}}>
    <option value="mp3">MP3</option><option value="flac">FLAC</option>
   </select>
   <button className="outline" disabled={!!busy} onClick={convert}>
    {busy==='convert'?<LoaderCircle className="spin"/>:<FileAudio/>}Choose file and save as {format.toUpperCase()}
   </button>
  </div>
  <p className="hint">{format==='flac'?'FLAC keeps the decoded audio quality. It cannot restore lost detail.':'MP3 makes a smaller, lossy copy.'} If prompted, select a trusted ffmpeg.exe.</p>
  {busy==='convert'&&<p role="status">Choose your file and a new filename in Windows, then wait for conversion.</p>}
  {status&&<p role="status">{status}</p>}
  {error&&<p className="notice warn" role="alert">{error}</p>}
 </details>
}

export function ReleaseSearch({song,demo,onSaved,onConverting}:{song:Song;demo:boolean;onSaved:()=>Promise<void>;onConverting:(active:boolean)=>void}){
 const [keywords,setKeywords]=useState<Keywords>(song)
 const [query,setQuery]=useState(song.query)
 const [aliasText,setAliasText]=useState((song.aliases||[]).join(', '))
 const [options,setOptions]=useState(song.discovery?.options||initialOptions)
 const [response,setResponse]=useState(song.discovery?.response)
 const [alternates,setAlternates]=useState(song.discovery?.response.variants||[])
 const [more,setMore]=useState(false)
 const [busy,setBusy]=useState('')
 const [error,setError]=useState('')
 const [notice,setNotice]=useState('')
 const input=useRef<HTMLInputElement>(null)
 const terms=query.trim()
 const links=searchLinks(terms,options)
 const aliases=[...new Set(aliasText.split(/[,，、]/).map(a=>a.trim()).filter(Boolean))]
 const suggestions=[...new Set([keywords.query,...(keywords.variants||[]),...alternates,...aliases])].filter(Boolean)
 const artist=keywords.searchArtist||song.artist
 const aliasError=aliases.length>8||aliases.some(a=>a.length>128)
 const disabled=!!busy||!terms||aliasError
 const noResults=response?.results.length===0
 const converter=!demo&&<LocalConverter busy={busy} expand={noResults} change={active=>{
   setBusy(active?'convert':'');onConverting(active)
 }}/>
 function clear(){setError('');setResponse(undefined);setNotice('')}
 function edit(value:string){setQuery(value);clear()}
 async function lookup(broaden:boolean){
   if(disabled)return
   setBusy(broaden?'broaden':'search');setError('');setResponse(undefined)
   try{
     const results=await discover(song,terms,options,broaden,aliases)
     setResponse(results);setAlternates(results.variants)
   }
   catch(e){setError((e as Error).message)}
   finally{setBusy('')}
 }
 async function save(forget:boolean){
   setBusy('save');setError('');setNotice('')
   try{
    const next=await request<Keywords>('remember',{track:trackInfo(song),query:forget?'':terms,aliases:forget?keywords.aliases||[]:aliases})
    setKeywords(next);setQuery(next.query);setAliasText((next.aliases||[]).join(', '))
    if(forget)setResponse(undefined)
    await onSaved()
    setNotice(forget?'Saved terms removed for this track.':'Saved on this PC.')
   }catch(e){setError((e as Error).message)}
   finally{setBusy('')}
 }
 return <div className="discovery">
  {!demo&&<AudioPanel song={song} terms={terms} expand={noResults} disabled={!!busy}
    lock={active=>{setBusy(active?'audio':'');onConverting(active)}}/>}
  <label htmlFor="query">Search terms</label>
  <input id="query" ref={input} maxLength={512} value={query} disabled={!!busy} onChange={e=>edit(e.target.value)}
   onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing)lookup(false)}}/>
  <div className="suggestions" role="group" aria-label="Suggested searches">
   {suggestions.slice(0,more?undefined:4).map(term=><button key={term} disabled={!!busy} onClick={()=>{edit(term);input.current?.focus()}}
     aria-pressed={terms===term}>{term}</button>)}
   {suggestions.length>4&&<button aria-expanded={more} onClick={()=>setMore(!more)}>{more?'Show less':'More terms'}</button>}
  </div>
  {(artist||!demo)&&<details className="remember">
   <summary>{demo?'Artist aliases':'Remember on this PC'}{keywords.remembered&&<span>Saved</span>}</summary>
   {artist&&<>
    <label htmlFor="aliases">Artist aliases <small>for {artist}</small></label>
    <input id="aliases" aria-label="Artist aliases" value={aliasText} disabled={!!busy} placeholder="Separate names with commas"
      onChange={e=>{setAliasText(e.target.value);setAlternates([]);clear()}}/>
    <p className="hint">Broaden search can try these names.{!demo&&' Saved aliases apply to every track by this artist. To remove them, clear the field and save.'}</p>
    {aliasError&&<p className="notice warn" role="alert">Use up to eight aliases of 128 characters each.</p>}
   </>}
   {!demo&&<div className="controls">
    <button className="outline" disabled={disabled} onClick={()=>save(false)}>Save search</button>
    {keywords.remembered&&<button className="text" disabled={!!busy} onClick={()=>save(true)}>Forget search</button>}
    <span role="status" className="hint">{notice}</span>
   </div>}
   {keywords.remembered&&!!keywords.aliases?.length&&<p className="hint">Forget search keeps the artist’s saved aliases.</p>}
  </details>}
  <Sources options={options} change={next=>{setOptions(next);clear()}} disabled={!!busy}/>
  <p className="hint">Search sends your terms to {destinations(options)}. Broaden search can also use alternate titles, artist aliases, albums, channel names and show titles.</p>
  <div className="controls">
   <button className="primary" disabled={disabled} onClick={()=>lookup(false)}>
    {busy==='search'?<LoaderCircle className="spin"/>:<Search/>}Search {sourceNames[options.source]}
   </button>
   <button className="outline" disabled={disabled} onClick={()=>lookup(true)}>{busy==='broaden'&&<LoaderCircle className="spin"/>}Broaden search</button>
  </div>
  {!noResults&&converter}
  {terms&&<BrowserLinks links={links}/>}
  {error&&<p role="alert" className="notice warn">{error}</p>}
  {(busy==='search'||busy==='broaden')&&<p role="status" className="hint">Searching {destinations(options)}…</p>}
  {response&&<ReleaseResults data={response}/>}
  {noResults&&converter}
 </div>
}

const batchLimit=10
export function BatchSearch({tracks,close,save}:{tracks:Song[];close:()=>void;save:(song:Song,entry:SearchSnapshot)=>void}){
 const modal=useRef<HTMLDialogElement>(null)
 const active=useRef<AbortController|null>(null)
 const [options,setOptions]=useState(initialOptions)
 const [selected,setSelected]=useState(()=>new Set(tracks.slice(0,batchLimit).map(s=>s.key)))
 const [current,setCurrent]=useState('')
 const [completed,setCompleted]=useState(0)
 const [message,setMessage]=useState('')
 useEffect(()=>{
   const el=modal.current!
   el.showModal()
   return ()=>{active.current?.abort();el.close()}
 },[])
 function stop(){
   active.current?.abort()
   active.current=null;setCurrent('');setMessage('Search stopped. Completed results are available in Find releases.')
 }
 function choose(key:string){
   const next=new Set(selected)
   if(next.has(key))next.delete(key)
   else if(next.size<batchLimit)next.add(key)
   setSelected(next);setMessage('');setCompleted(0)
 }
 async function start(){
   const controller=new AbortController()
   active.current=controller
   setMessage('');setCompleted(0)
   for(const song of tracks){
    if(!selected.has(song.key))continue
    setCurrent(song.key)
    let response:Discovery
    try{response=await discover(song,song.query,options,false,song.aliases||[],controller.signal)}
    catch(e){response={results:[],searched:[],variants:[],errors:[(e as Error).message]}}
    if(controller.signal.aborted)return
    save(song,{options,response});setCompleted(n=>n+1)
   }
   active.current=null;setCurrent('');setMessage('Search complete. Open Find releases next to each track to review the results.')
 }
 return <dialog ref={modal} className="batchDialog" aria-labelledby="batch-title" onCancel={e=>{e.preventDefault();close()}}>
  <div className="modal discovery">
   <div className="row between"><h2 id="batch-title">Search missing tracks</h2>
    <button className="icon" aria-label="Close" onClick={close}><X/></button></div>
   <p>Choose up to {batchLimit} missing tracks on this page. Only the checked terms will be sent to {destinations(options)}, one track at a time.</p>
   <Sources options={options} disabled={!!current} change={setOptions}/>
   <div className="batchTracks">{tracks.map(s=><label className="check" key={s.key}>
    <input type="checkbox" checked={selected.has(s.key)} disabled={!!current||(!selected.has(s.key)&&selected.size>=batchLimit)} onChange={()=>choose(s.key)}/>
    <span>{s.query}</span>
    {current===s.key&&<LoaderCircle className="spin"/>}
   </label>)}</div>
   <div className="row between">
    <span className="hint" role="status">{current||message?completed+' of '+selected.size+' searched':selected.size+' selected'}</span>
    {current?<button className="outline" onClick={stop}>Stop search</button>:
     <button className="primary" disabled={!selected.size} onClick={start}><Search/>Start search</button>}
   </div>
   {message&&<p role="status" className="hint">{message}</p>}
  </div>
 </dialog>
}
