import {useEffect,useState} from 'react'
import {ArrowUpRight,ChevronRight,Music2,Play,X} from 'lucide-react'
import {external,request,searchLinks,type Song} from './api'
import {duration,quality,type Recording,type Match,type Draft,type Exported,type Tags} from './studioData'

type Credit={artist:string;title:string;album?:string;id:string;score:number}
const fields:Tags={title:'Title',artist:'Artist',album:'Album',album_artist:'Album artist',date:'Release date',genre:'Genre',
 track:'Track',disc:'Disc',composer:'Composer',isrc:'ISRC',musicbrainz_trackid:'MusicBrainz recording ID',
 musicbrainz_albumid:'MusicBrainz release ID',publisher:'Publisher',catalog_number:'Catalog number',
 language:'Language',lyricist:'Lyricist',performer:'Performer',arranger:'Arranger',conductor:'Conductor',producer:'Producer',
 copyright:'Copyright',comment:'Comment'}
type Props={session:string;song:Song;index:number;match:Match;files:Map<string,Recording>;draft:Draft;
 update:(d:Draft)=>void;play:(file:string)=>void;busy:boolean;close:()=>void;preview:()=>Promise<Exported>}
export function Editor({session,song,index,match,files,draft,update,play,busy,close,preview}:Props){
 const [filter,setFilter]=useState('')
 const [panel,setPanel]=useState('suggestions')
 const [key,setKey]=useState('')
 const [userKey,setUserKey]=useState('')
 const [proposals,setProposals]=useState<Credit[]>([])
 const [discogs,setDiscogs]=useState('')
 const [vgmdb,setVgmdb]=useState('')
 const [status,setStatus]=useState('')
 const [error,setError]=useState('')
 const [waiting,setWaiting]=useState(false)
 const [plan,setPlan]=useState<Exported>()
 const item=files.get(draft.file)
 const locked=waiting||busy
 const sourceTags={...match.tags,...item?.stats?.tags}
 const values={...sourceTags,...draft.edits}
 const links=searchLinks(song.query)
 const suggestions=match.ids.map(k=>files.get(k)).filter((v):v is Recording=>!!v)
 const choices=panel==='suggestions'?suggestions:[...files.values()].filter(f=>f.relative.toLowerCase().includes(filter.toLowerCase()))
 const top=Math.max(0,...suggestions.map(r=>r.stats?.score||0))
 useEffect(()=>{setPlan(undefined);setProposals([])},[draft.file])
 function edit(edits:Tags,credit?:string){
   update({...draft,edits:{...draft.edits,...edits},credit:credit||draft.credit});setPlan(undefined)
 }
 async function job(fn:()=>Promise<void>){
   setWaiting(true);setStatus('');setError('')
   try{await fn()}catch(e){setError((e as Error).message)}finally{setWaiting(false)}
 }
 function tags(provider:string,value=''){
   job(async()=>{
    const result=await request<{tags:Tags;url?:string}>('studioTags',{session,index,provider,value})
    if(!Object.keys(result.tags).length){setStatus('No reliable metadata found.');return}
    const patch=Object.fromEntries(Object.entries(result.tags).filter(([name])=>!values[name]))
    edit(patch,result.url)
    setStatus(Object.keys(patch).length+' empty fields filled. Review edits before saving.')
   })
 }
 return <section className="editSheet">
   <div className="row between">
    <div><div className="eyebrow">Review track {index+1}</div>
      <h2>{song.title}</h2><p>{[song.artist,song.album,duration(song.durationSeconds)].filter(Boolean).join(' · ')}</p></div>
    <button className="outline" disabled={locked} onClick={close}>Done<X/></button>
   </div>
   <p className="hint">{match.reason}</p>
   <div className="studioTabs">
    <button aria-pressed={panel==='suggestions'} disabled={locked} onClick={()=>setPanel('suggestions')}>Suggested ({suggestions.length})</button>
    <button aria-pressed={panel==='files'} disabled={locked} onClick={()=>setPanel('files')}>All files ({files.size})</button>
   </div>
   {panel==='files'&&<input type="search" aria-label="Search local files" placeholder="Search filenames and subfolders" value={filter} onChange={e=>setFilter(e.target.value)}/>}
   <div className="comparison">
    {choices.slice(0,30).map(f=><article key={f.id} className={draft.file===f.id?'picked':''}>
     <div className="row">{f.cover?<img alt="" src={f.cover}/>:<Music2/>}<b>{f.name}</b></div>
     <small>{f.relative}</small>
     {f.stats&&<>
      <p>{quality(f.stats)}</p>
      <small>{[f.stats.tags.artist,f.stats.tags.title,f.stats.tags.album,...f.stats.flags].filter(Boolean).join(' · ')}</small>
      {suggestions.length>1&&suggestions.every(r=>r.stats)&&f.stats.score===top&&suggestions.filter(r=>r.stats?.score===top).length===1&&panel==='suggestions'&&<b className="good">Highest technical score</b>}
     </>}
     <div className="controls">
      <button className="outline" disabled={locked} onClick={()=>play(f.id)}><Play/>Play</button>
      <button className="outline" disabled={locked} aria-pressed={draft.file===f.id}
       onClick={()=>update({...draft,file:f.id,explicit:true})}>{draft.file===f.id?'Selected':'Use file'}</button>
     </div>
    </article>)}
   </div>
   {!choices.length&&<p className="hint">No candidates. Try All files or analyze the folder to compare tags.</p>}
   {choices.length>30&&<p className="hint">Showing the first 30. Narrow the search to find another recording.</p>}
   {item&&<p className="chosen">Source · {item.relative}</p>}
   <details className="toolsBox">
    <summary>Identify recording &amp; find album details</summary>
    <p className="hint">MusicBrainz uses the playlist artist and title. Import only fills empty fields.</p>
    <div className="controls">
     <button className="outline" disabled={locked} onClick={()=>tags('musicbrainz')}>Look up MusicBrainz</button>
     <a {...external} href={links.Discogs}>Discogs<ArrowUpRight/></a>
     <a {...external} href={links.VGMdb}>VGMdb<ArrowUpRight/></a>
    </div>
    <label>Discogs release ID or URL<input value={discogs} onChange={e=>setDiscogs(e.target.value)}/></label>
    <button className="outline" disabled={locked||!discogs.trim()} onClick={()=>tags('discogs',discogs)}>Import Discogs details</button>
    <label>VGMdb fields<textarea placeholder={'Album: Evening\nRelease Date: 2025-01-05\nComposer: North'} value={vgmdb} maxLength={10000} onChange={e=>setVgmdb(e.target.value)}/></label>
    <button className="outline" disabled={locked||!vgmdb.trim()} onClick={()=>tags('vgmdb',vgmdb)}>Read pasted fields</button>
    <h3>Identify with AcoustID</h3>
    <p className="hint">Requires fpcalc. This sends a fingerprint and duration to AcoustID using the keys below. Keys stay in this form until you close it.</p>
    <div className="editGrid">
     <label>Application key<input type="password" autoComplete="off" value={key} onChange={e=>setKey(e.target.value)}/></label>
     <label>User key<input type="password" autoComplete="off" value={userKey} onChange={e=>setUserKey(e.target.value)}/></label>
    </div>
    <button disabled={locked||!item||!key.trim()} className="outline" onClick={()=>job(async()=>{
      const hits=await request<Credit[]>('studioIdentify',{session,file:draft.file,key:key.trim(),userKey:userKey.trim()})
      setProposals(hits);if(!hits.length)setStatus('No recording found.')
    })}>Identify chosen file</button>
    {proposals.map((p,i)=><button key={i} className="text" disabled={locked} onClick={()=>edit({artist:p.artist,title:p.title,
       ...(p.album?{album:p.album}:{}),...(p.id?{musicbrainz_trackid:p.id}:{})})}>{p.artist} · {p.title} · {Math.round(p.score*100)}% <ChevronRight/></button>)}
   </details>
   <h3>Metadata for the new copy</h3>
   <p className="hint">Edits override existing tags. Preview reads the file and shows the final name and tags.</p>
   {draft.credit&&<a {...external} href={draft.credit}>Data provided by Discogs.</a>}
   <div className="editGrid">{Object.entries(fields).slice(0,10).map(([k,label])=>
    <label key={k}>{label}<input disabled={locked} value={values[k]||''} onChange={e=>edit({[k]:e.target.value})}/></label>)}</div>
   <details className="toolsBox"><summary>Credits, identifiers and comments</summary>
    <div className="editGrid">{Object.entries(fields).slice(10).map(([k,label])=>
     <label key={k}>{label}<input disabled={locked} value={values[k]||''} onChange={e=>edit({[k]:e.target.value})}/></label>)}</div>
   </details>
   <div className="controls"><button className="primary" disabled={locked||!item} onClick={()=>job(async()=>setPlan(await preview()))}>Preview name &amp; tags</button>
    <button className="text" disabled={locked} onClick={()=>{update({...draft,edits:{},credit:''});setPlan(undefined);setStatus('')}}>Reset edits</button>
    <button className="outline" disabled={locked} onClick={close}>Back to queue</button></div>
   {(waiting||status)&&<p role="status">{waiting?'Checking metadata…':status}</p>}
   {error&&<p className="notice warn" role="alert">{error}</p>}
   {plan&&<div className="tagPreview"><b>{plan.relative}</b>
    <p>{Object.entries(plan.tags).map(([k,v])=>(fields[k]||k)+' · '+v).join(' / ')}</p>
    {plan.warning&&<small>{plan.warning}</small>}
   </div>}
 </section>
}
