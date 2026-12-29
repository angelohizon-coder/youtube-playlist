import {useState} from 'react'
import {ArrowLeft,ArrowUpRight,Check,ChevronLeft,ChevronRight,Download,ExternalLink,FileAudio,LoaderCircle,Search,Undo2,X} from 'lucide-react'
import {external,labels,exportCSV,request,type Report,type Song,type Listing,type Status} from './api'
const filters=['all',...Object.keys(labels)] as ('all'|Status)[]
const size=40
export function Results({report,back,select}:{report:Report;back:()=>void;select:(s:Song)=>void}){
 const [filter,setFilter]=useState<Status|'all'>(report.rows.some(r=>r.status==='missing')?'missing':'all')
 const [search,setSearch]=useState('')
 const [page,setPage]=useState(0)
 const needle=search.trim().toLowerCase()
 const rows=report.rows.filter(r=>(filter==='all'||filter===r.status)&&
   (!needle||[r.title,r.artist,r.channel,...r.candidates.map(c=>c.name)].some(v=>v.toLowerCase().includes(needle))))
 const current=Math.max(0,Math.min(page,Math.ceil(rows.length/size)-1))
 const change=(status:'all'|Status)=>{setPage(0);setFilter(status)}
 return <section className="results">
  <button className="text" onClick={back}><ArrowLeft/>Back to scanner</button>
  <div className="reportHead row between">
   <div>{report.demo&&<div className="eyebrow">Sample scan</div>}<h1>{report.name}</h1>
    <p>{report.rows.length.toLocaleString()} tracks compared with {report.fileCount.toLocaleString()} files · {new Date(report.created*1000).toLocaleString()}</p>
   </div>
   <button className="outline" onClick={()=>exportCSV(report,rows)} disabled={!rows.length}><Download/>Export CSV</button>
  </div>
  <div className="counts">{filters.map(k=><button key={k} onClick={()=>change(k)} aria-pressed={filter===k}>
    <span className={'row '+k}><i/>{k==='all'?'All tracks':labels[k]}</span>
    <strong>{(k==='all'?report.rows:report.rows.filter(s=>s.status===k)).length.toLocaleString()}</strong>
  </button>)}</div>
  <div className="card table">
   <div className="tablehead row between">
    <h2>{filter==='all'?'All tracks':filter==='missing'?'Missing tracks':labels[filter]}</h2>
    <div className="field"><Search/><input type="search" aria-label="Filter tracks" placeholder="Search tracks or artists" value={search} onChange={e=>{setPage(0);setSearch(e.target.value)}}/></div>
   </div>
   {filter==='missing'&&<p className="hint note">Open a track’s Nyaa search page or use Find releases to review listings here.</p>}
   {!rows.length&&<div className="empty"><Search/>{needle?'No tracks match this search.':'No tracks in this category.'}<button className="text" onClick={()=>{setSearch('');change('all')}}>Show all</button></div>}
   {rows.slice(current*size,(current+1)*size).map((s,i)=><div className="track" key={i}>
     <div className="row song"><div className={'album art'+(i%5)}><FileAudio/></div><div>
      <b>{s.title}</b><small>{s.artist||s.channel||s.reason}</small>
     </div></div>
     <span className={'tag '+s.status}><i/>{s.status==='duplicate'?'Duplicate':labels[s.status]}</span>
     <div className="trackActions">
     {s.status==='missing'&&<a href={s.search} {...external} title={'Search Nyaa for '+s.query}>Nyaa<ArrowUpRight/></a>}
     <button className={s.status==='missing'?'outline tinted':'outline'} onClick={()=>select(s)}>
      {s.status==='missing'?<><Search/>Find releases</>:<>{s.status==='review'?'Compare files':'View details'}<ChevronRight/></>}
     </button></div>
   </div>)}
   {rows.length>size&&<div className="page row between">
    <button className="plain" disabled={!current} onClick={()=>setPage(current-1)}><ChevronLeft/>Previous</button>
    <span>{current+1} / {Math.ceil(rows.length/size)}</span>
    <button className="plain" disabled={(current+1)*size>=rows.length} onClick={()=>setPage(current+1)}>Next<ChevronRight/></button>
   </div>}
  </div>
 </section>
}

export function TrackDetails({song:s,demo,disabled,decide}:{song:Song;demo:boolean;disabled:boolean;decide:(pick:string)=>void}){
 const [query,setQuery]=useState(s.query)
 const [quality,setQuality]=useState('any')
 const [listings,setListings]=useState<Listing[]|null>(null)
 const [error,setError]=useState('')
 const [loading,setLoading]=useState(false)
 const category=quality==='lossless'?'2_1':quality==='lossy'?'2_2':'2_0'
 const url='https://nyaa.si/?'+new URLSearchParams({f:'0',c:category,q:query.trim()})
 async function lookup(){
    setError('');setListings(null);setLoading(true)
    try{setListings(await request('lookup',{query,quality}))}catch(e){setError((e as Error).message)}
    finally{setLoading(false)}
 }
 return <>
  <div className="trackTitle"><b>{s.title}</b><small>{s.artist||s.channel}</small>
   <p>{s.reason}</p>
   {s.videoId&&<a {...external} href={'https://www.youtube.com/watch?v='+encodeURIComponent(s.videoId)}>View on YouTube <ArrowUpRight/></a>}
  </div>
  {s.status==='missing'?<>
   <label htmlFor="query">Search terms</label>
   <div className="row lookup">
    <input id="query" value={query} maxLength={512} disabled={loading} onChange={e=>{setQuery(e.target.value);setListings(null);setError('')}}/>
    <select value={quality} aria-label="Audio quality" disabled={loading} onChange={e=>{setQuality(e.target.value);setListings(null);setError('')}}>
     <option value="any">All audio</option><option value="lossless">Lossless</option><option value="lossy">Lossy</option>
    </select>
   </div>
   <p className="hint">Searching sends these terms and the audio category to Nyaa. Results are links to listing pages.</p>
   <div className="row controls">
    <button className="primary" disabled={loading||!query.trim()} onClick={lookup}>{loading?<LoaderCircle className="spin"/>:<Search/>}Search Nyaa</button>
    {!!query.trim()&&<a className="plain" href={url} {...external}>Open search<ExternalLink/></a>}
   </div>
   {error&&<p className="notice warn" role="alert">{error}</p>}
   {listings&&!listings.length&&<p role="status">No listings returned. Try just the artist or album name.</p>}
   {listings?.map(r=><a className="listing" key={r.url} {...external} href={r.url}><div><b>{r.title}</b><small>{[r.size,r.date,r.seeders&&r.seeders+' seeders'].filter(Boolean).join(' · ')}</small></div><ArrowUpRight/></a>)}
  </>:s.candidates.map(c=><div key={c.id} className="match">
     <b>{c.name}</b><small>{c.path}</small>
     <div className="row between">
      {c.url&&<a href={c.url} {...external}>Open in Drive <ArrowUpRight/></a>}
      {!s.manual&&!demo&&s.status!=='found'&&<button className="text" disabled={disabled} onClick={()=>decide(c.id)}><Check/>Confirm match</button>}
     </div>
   </div>)}
   {demo&&s.candidates.length>0&&<p className="hint">This sample uses fictional filenames. Match decisions are available for your own scans.</p>}
   {!demo&&s.candidates.length>0&&<div className="modalBtns">
     {s.manual?<button disabled={disabled} className="outline" onClick={()=>decide('reset')}><Undo2/>Undo my decision</button>:
      <button disabled={disabled} className="outline" onClick={()=>decide('missing')}><X/>Mark as missing</button>}
   </div>}
 </>
}
