import {useEffect,useRef,useState} from 'react'
import {ArrowUpRight,ChevronDown,FileAudio,LoaderCircle,Search,Video as VideoIcon} from 'lucide-react'
import {external,request,trackInfo,type Song} from './api'

type Video={videoId:string;title:string;channel:string;artist:string;level:'strong'|'possible'|'weak';reason:string;durationSeconds?:number;fallbackQuery?:string}
type Tags=Record<string,string>
type Folders={session:string;source:string;output:string}
type Info={tags:Tags;folders:Folders|null;connected?:boolean}
type Saved=Info & {path:string;format:string;codec:string;warning:string}
type Props={song:Song;terms?:string;disabled:boolean;lock:(active:boolean)=>void}

function metadata(s:Song,video?:Video){
 const {album_artist,track,disc,date,genre,composer}=s
 const {isrc,publisher,lyricist,performer,conductor,arranger,producer,catalog_number,musicbrainz_trackid,musicbrainz_albumid}=s
 return {...trackInfo(s),album_artist,track,disc,date,genre,composer,videoId:video?.videoId||'',
   isrc,publisher,lyricist,performer,conductor,arranger,producer,catalog_number,musicbrainz_trackid,musicbrainz_albumid,
   artist:s.artist||video?.artist||'',channel:video?.channel||s.channel}
}
function describe(tags:Tags){
 return [tags.artist,tags.title,tags.album,tags.date,tags.disc&&'Disc '+tags.disc,
    tags.track&&'Track '+tags.track,tags.genre].filter(Boolean).join(' · ')
}
function Links({id,terms}:{id?:string;terms:string}){
 const q=encodeURIComponent(terms)
 return <div className="releaseLinks">
  <a {...external} href={'https://www.youtube.com/'+(id?'watch?v='+id:'results?search_query='+q)}>YouTube<ArrowUpRight/></a>
  <a {...external} href={'https://music.youtube.com/'+(id?'watch?v='+id:'search?q='+q)}>YouTube Music<ArrowUpRight/></a>
 </div>
}

export function AudioPanel({song,terms,disabled,lock}:Props){
 const original:Video|undefined=/^[\w-]{11}$/.test(song.videoId)?{...song,level:'strong',reason:'From your playlist'}:undefined
 const [query,setQuery]=useState<string>()
 const [videos,setVideos]=useState<Video[]>([])
 const [video,setVideo]=useState<Video|undefined>(original)
 const [info,setInfo]=useState<Info>()
 const [mode,setMode]=useState('folder')
 const [format,setFormat]=useState('best')
 const [enrich,setEnrich]=useState(false)
 const [account,setAccount]=useState(false)
 const [fallback,setFallback]=useState(false)
 const [task,setTask]=useState('')
 const [message,setMessage]=useState('')
 const [error,setError]=useState('')
 const [saved,setSaved]=useState<Saved>()
 const results=useRef<HTMLDivElement>(null)
 const feedback=useRef<HTMLDivElement>(null)
 const input=(query??terms??song.query)
 const busy=!!task||disabled
 const link=/^(?:https?:\/\/|(?:www\.|music\.|m\.)?youtube\.com\/|youtu\.be\/)/i.test(input.trim())
 useEffect(()=>{
   let active=true
   request<Info>('audioInfo',{track:metadata(song,original)}).then(data=>{
     if(active){setInfo(data);if(data.folders)setMode('reuse')}
   }).catch(e=>{if(active)setError(e.message)})
   return ()=>{active=false}
 },[song])
 useEffect(()=>{
   if(task)return
   if(message&&videos.length&&!saved&&!error)results.current?.scrollIntoView({block:'center'})
   else if(message||error||saved)feedback.current?.scrollIntoView({block:'nearest'})
 },[message,error,saved,task,videos])
 function reset(){setMessage('');setError('');setSaved(undefined)}
 function edit(text:string){setQuery(text);setVideo(undefined);setVideos([]);reset()}
 function select(next?:Video){setVideo(next);reset()}
 async function run(action:'find'|'save'|'local'){
   if(busy||!info)return
   reset()
   lock(true)
   try{
     let match=action==='local'?undefined:video
     if(action==='find'||(!match&&action==='save')){
       setQuery(input)
       setTask('Looking up the YouTube link…')
       setVideo(undefined);setVideos([])
       const rows=await request<Video[]>('youtubeSearch',{track:metadata(song,original),query:input.trim(),account,
         autoFallback:fallback&&!account,aliases:song.aliases||[]})
       setVideos(rows)
       const strong=rows.filter(row=>row.level==='strong')
       match=strong.length===1?strong[0]:undefined
       setVideo(match)
       if(!match){
         setMessage(rows.length?'Select the correct recording before saving.':'No matches. Try another title or paste a link.')
         return
       }
       if(action==='find'){setMessage('Matched one recording. Check the link before saving.');return}
     }
     setTask(mode==='reuse'?'Matching your recording…':'Choose your source and destination in Windows.')
     const result=await request<Saved>('organize',{track:metadata(song,match),format,source:mode,enrich,report:song.reportId,row:song.key,
       session:mode==='reuse'?info.folders?.session:undefined})
     if(result.path){
       window.dispatchEvent(new CustomEvent('needle-copy',{detail:song.reportId}))
       setSaved(result);setInfo({...info,folders:result.folders})
       if(mode==='folder')setMode('reuse')
     }else setMessage('Canceled. No file was saved.')
   }catch(e){setError((e as Error).message)}
   finally{setTask('');lock(false)}
 }
 return <details className="audioPanel">
  <summary><VideoIcon/>YouTube &amp; YouTube Music<ChevronDown/></summary>
  <div className="audioBody">
   <label htmlFor="video-query">Artist, title or video link</label>
   <div className="controls">
    <input id="video-query" disabled={busy} value={input} maxLength={4096} onChange={e=>edit(e.target.value)}
      onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing)void run('find')}}/>
    <button className="outline" disabled={busy||!info||!input.trim()} onClick={()=>run('find')}><Search/>{link?'Check link':'Find link'}</button>
   </div>
   <div className="releaseOptions">
    <label>Save audio as
     <select value={format} disabled={busy} onChange={e=>{setFormat(e.target.value);reset()}}>
      <option value="best">Best available</option><option value="mp3">MP3</option><option value="flac">FLAC</option>
     </select>
    </label>
    <label>Local source
     <select value={mode} disabled={busy||!info} onChange={e=>{setMode(e.target.value);reset()}}>
      {info?.folders&&<option value="reuse">Use previous folders</option>}
      <option value="folder">Search a folder</option><option value="file">Choose one file</option>
     </select>
    </label>
   </div>
   <p className="hint">Search terms go to YouTube. Audio comes from your local file.</p>
   {mode==='reuse'&&info?.folders&&<p className="hint">Search {info.folders.source}<br/>Save in {info.folders.output}</p>}
   {mode==='folder'&&<small>Includes all subfolders. Matches by video ID or artist and title.</small>}
   {!account&&!link&&<label className="check"><input type="checkbox" disabled={busy} checked={fallback}
     onChange={e=>setFallback(e.target.checked)}/>Try alternate titles and artist names</label>}
   {info?.connected&&!link&&<label className="check">
    <input type="checkbox" checked={account} disabled={busy} onChange={e=>setAccount(e.target.checked)}/>
    Search with my connected Google account
   </label>}
   {videos.length>0&&<div ref={results} className="videoMatches" role="radiogroup" aria-label="Choose a recording">
    {videos.map(v=><div key={v.videoId}>
     <label className="check"><input type="radio" name="recording" checked={v.videoId===video?.videoId}
       disabled={busy} onChange={()=>select(v)}/><span>{v.title}<small>{v.channel}</small></span></label>
     <small>{v.reason}{v.durationSeconds?' · '+Math.floor(v.durationSeconds/60)+':'+String(v.durationSeconds%60).padStart(2,'0'):''}</small>
     {v.fallbackQuery&&<small>Alternative search · {v.fallbackQuery}</small>}<Links id={v.videoId} terms=""/>
    </div>)}
   </div>}
   {!!video&&!videos.length&&<div className="knownVideo"><b>{video.reason}</b><Links id={video.videoId} terms=""/></div>}
   {!video&&!link&&input.trim()&&<Links terms={input}/>}
   {!!message&&!!videos.length&&<p role="status" className="hint">{message}</p>}
   {original&&original.videoId!==video?.videoId&&<button className="text" disabled={busy} onClick={()=>{
     setQuery(undefined);setVideos([]);select(original)
   }}>Use original playlist link</button>}
   <label className="check"><input type="checkbox" checked={enrich} disabled={busy} onChange={e=>setEnrich(e.target.checked)}/>
     Look up missing album tags on MusicBrainz</label>
   {!saved&&<small className="tagHint">Fill missing tags from {info?describe({...info.tags,artist:info.tags.artist||video?.artist||''}):'your playlist'}.</small>}
   <div className="controls">
    <button className="primary" disabled={busy||!info||(!video&&(!input.trim()||!!videos.length))} onClick={()=>run('save')}>
     {task?<LoaderCircle className="spin"/>:<FileAudio/>}{video?'Organize audio':'Find link & organize'}
    </button>
    {!video&&<button className="text" disabled={busy||!info} onClick={()=>run('local')}>Organize without link</button>}
   </div>
   {!saved&&<p className="hint">{format==='best'?'Keeps the original stream when supported. Otherwise saves FLAC.':format==='mp3'?'MP3 may reduce audio quality.':'FLAC preserves the available detail.'}</p>}
   <div ref={feedback}>
    {(task||(message&&!videos.length))&&<p role="status">{task||message}</p>}
    {error&&<p role="alert" className="notice warn">{error}</p>}
    {saved&&<div role="status" className="tagPreview"><b>Saved {saved.format.toUpperCase()} · {saved.codec.toUpperCase()} source</b>
     <p>{saved.path}</p><small>{describe(saved.tags)}<br/>{saved.warning}</small>
    </div>}
   </div>
  </div>
 </details>
}
