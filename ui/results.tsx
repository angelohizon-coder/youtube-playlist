import {useState} from 'react'
import {ArrowLeft,ArrowUpRight,Check,ChevronLeft,ChevronRight,Download,FileAudio,Search,Undo2,X} from 'lucide-react'
import {external,labels,exportCSV,type Report,type Song,type SearchSnapshot,type Status} from './api'
import {BatchSearch,ReleaseSearch} from './discovery'
import {AudioPanel} from './audio'
import {LibraryBar} from './studio'
const filters=['all',...Object.keys(labels)] as ('all'|Status)[]
const size=40
// Alias and term edits change what a completed batch search means.
const searchKey=(song:Song)=>JSON.stringify([song.key,song.query,song.aliases])
const normalize=(value:string)=>value.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu,' ').trim()
function matches(song:Song,tokens:string[]){
 const text=normalize([song.title,song.artist,song.channel,song.album,song.query,...(song.aliases||[]),...(song.variants||[]),...song.candidates.map(c=>c.name)].join(' '))
 return tokens.every(token=>text.includes(token))
}
function resultCount({response:{results,errors}}:SearchSnapshot){
 if(!results.length)return errors.length?'Search incomplete':'No releases'
 return results.length+(results.length===1?' release':' releases')+(errors.length?' · Some sources unavailable':'')
}
export function Results({report,back,select,refreshed}:{report:Report;back:()=>void;select:(s:Song)=>void;refreshed:(r:Report)=>void}){
 const [layout,setLayout]=useState('list')
 const [artwork,setArtwork]=useState<Record<string,string>>({})
 const [filter,setFilter]=useState<Status|'all'>(report.rows.some(r=>r.status==='missing')?'missing':'all')
 const [search,setSearch]=useState('')
 const [page,setPage]=useState(0)
 const [batch,setBatch]=useState(false)
 const [searches,setSearches]=useState<Record<string,SearchSnapshot>>({})
 const needle=normalize(search)
 const tokens=needle.split(' ')
 const rows=report.rows.filter(r=>(filter==='all'||filter===r.status)&&(!needle||matches(r,tokens)))
 const current=Math.max(0,Math.min(page,Math.ceil(rows.length/size)-1))
 const visible=rows.slice(current*size,(current+1)*size)
 const missing=[...new Map(visible.filter(s=>s.status==='missing').map(s=>[s.key,s])).values()]
 const change=(status:'all'|Status)=>{setPage(0);setFilter(status)}
 return <section className={'results '+layout}>
  <button className="text" onClick={back}><ArrowLeft/>Back to scanner</button>
  <div className="reportHead row between">
   <div>{report.demo&&<div className="eyebrow">Sample scan</div>}<h1>{report.name}</h1>
     <p>{report.rows.length.toLocaleString()} tracks compared with {report.fileCount.toLocaleString()} files
       {report.subfolderCount!==undefined&&<> · {report.subfolderCount.toLocaleString()} {report.subfolderCount===1?'subfolder':'subfolders'} scanned</>}
       {' · '}{new Date(report.created*1000).toLocaleString()}</p>
   </div>
   <button className="outline" onClick={()=>exportCSV(report,rows)} disabled={!rows.length}><Download/>Export CSV</button>
  </div>
  <div className="counts">{filters.map(k=><button key={k} onClick={()=>change(k)} aria-pressed={filter===k}>
    <span className={'row '+k}><i/>{k==='all'?'All tracks':labels[k]}</span>
    <strong>{(k==='all'?report.rows:report.rows.filter(s=>s.status===k)).length.toLocaleString()}</strong>
  </button>)}</div>
  {!report.demo&&<LibraryBar report={report} refreshed={refreshed} onLayout={setLayout} onCovers={setArtwork}/>}
  <div className="card table">
   <div className="tablehead row between">
    <h2>{filter==='all'?'All tracks':filter==='missing'?'Missing tracks':labels[filter]}</h2>
    <div className="field"><Search/><input type="search" aria-label="Filter tracks" placeholder="Search tracks or artists" value={search} onChange={e=>{setPage(0);setSearch(e.target.value)}}/></div>
   </div>
   {filter==='missing'&&!!missing.length&&<div className="row between note batchNote">
    <p className="hint">Search for free music, torrent listings or album information. Choose one track or several together.</p>
    <button className="outline" onClick={()=>setBatch(true)}><Search/>Search missing tracks</button>
   </div>}
   {!rows.length&&<div className="empty"><Search/>{needle?'No tracks match this search.':'No tracks in this category.'}<button className="text" onClick={()=>{setSearch('');change('all')}}>Show all</button></div>}
   <div className="resultTracks">{visible.map((s,i)=>{
    const discovery=searches[searchKey(s)]
    const image=s.status==='found'&&artwork[s.candidates[0]?.id]
    return <div className="track" key={i}>
     <div className="row song">{image?<img className="album" src={image} alt=""/>:<div className={'album art'+(i%5)}><FileAudio/></div>}<div>
      <b>{s.title}</b><small>{[s.artist||s.channel||s.reason,s.album].filter(Boolean).join(' · ')}</small>
      {s.organizedPath&&<small className="releaseCount">Organized on this PC</small>}
      {s.status==='missing'&&discovery&&<small className="releaseCount">{resultCount(discovery)}</small>}
     </div></div>
     <span className={'tag '+s.status}><i/>{s.status==='duplicate'?'Duplicate':labels[s.status]}</span>
     <div className="trackActions">
     {s.status==='missing'&&<a href={s.search} {...external} title={'Search Nyaa for '+s.query}>Nyaa<ArrowUpRight/></a>}
     <button className={s.status==='missing'?'outline tinted':'outline'} onClick={()=>select({...s,discovery})}>
      {s.status==='missing'?<><Search/>Find releases</>:<>{s.status==='review'?'Compare files':'View details'}<ChevronRight/></>}
     </button></div>
    </div>})}</div>
   {rows.length>size&&<div className="page row between">
    <button className="plain" disabled={!current} onClick={()=>setPage(current-1)}><ChevronLeft/>Previous</button>
    <span>{current+1} / {Math.ceil(rows.length/size)}</span>
    <button className="plain" disabled={(current+1)*size>=rows.length} onClick={()=>setPage(current+1)}>Next<ChevronRight/></button>
   </div>}
  </div>
  {batch&&<BatchSearch tracks={missing} close={()=>setBatch(false)}
   save={(song,entry)=>setSearches(old=>({...old,[searchKey(song)]:entry}))}/>}
 </section>
}

export function TrackDetails({song:s,demo,disabled,decide,onSaved,onConverting}:{song:Song;demo:boolean;disabled:boolean;decide:(pick:string)=>void;onSaved:()=>Promise<void>;onConverting:(active:boolean)=>void}){
 return <>
  <div className="trackTitle"><b>{s.title}</b><small>{[s.artist||s.channel,s.album].filter(Boolean).join(' · ')}</small>
   <p>{s.reason}</p>
   {s.organizedPath&&<small>Saved copy · {s.organizedPath}</small>}
   {s.videoId&&<a {...external} href={'https://www.youtube.com/watch?v='+encodeURIComponent(s.videoId)}>View on YouTube <ArrowUpRight/></a>}
  </div>
  {s.status==='missing'?<ReleaseSearch song={s} demo={demo} onSaved={onSaved} onConverting={onConverting}/>:s.candidates.map(c=><div key={c.id} className="match">
     <b>{c.name}</b><small>{c.path}</small>
     <div className="row between">
      {c.url&&<a href={c.url} {...external}>Open in Drive <ArrowUpRight/></a>}
      {!s.manual&&!demo&&s.status!=='found'&&<button className="text" disabled={disabled} onClick={()=>decide(c.id)}><Check/>Confirm match</button>}
     </div>
   </div>)}
   {demo&&s.candidates.length>0&&<p className="hint">This sample uses fictional filenames. Match decisions are available for your own scans.</p>}
   {!demo&&s.status!=='missing'&&s.status!=='unavailable'&&<div className="discovery">
    <AudioPanel song={s} disabled={disabled} lock={onConverting}/>
   </div>}
   {!demo&&s.candidates.length>0&&!s.organizedPath&&<div className="modalBtns">
     {s.manual?<button disabled={disabled} className="outline" onClick={()=>decide('reset')}><Undo2/>Undo my decision</button>:
      <button disabled={disabled} className="outline" onClick={()=>decide('missing')}><X/>Mark as missing</button>}
   </div>}
 </>
}
