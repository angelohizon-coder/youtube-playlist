export type Status = 'found'|'missing'|'review'|'duplicate'|'unavailable'
export const providers={archive:'Internet Archive',openverse:'Openverse',nyaa:'Nyaa',musicbrainz:'MusicBrainz'}
export const searchGroups={all:'all',free:'free music',torrents:'torrents'}
export type Provider = keyof typeof providers
export type SearchOptions = {
  source:keyof typeof searchGroups|Provider; quality:'any'|'lossless'|'lossy'; autoFallback?:boolean
}
export type ReleaseLink = {source:Provider; url:string; albumId?:string; torrent?:boolean; license?:string}
export type Release = {
  title:string; artist:string; album:string; date:string; level:'strong'|'possible'|'weak'; reason:string
  links:ReleaseLink[]; size?:string; seeders?:string
}
export type Discovery = {results:Release[]; errors:string[]; variants:string[]; searched:string[]}
export type SearchSnapshot = {options:SearchOptions; response:Discovery}
export type Keywords = {
  query:string; variants?:string[]; searchArtist?:string; aliases?:string[]; remembered?:string
}
export type Song = Keywords & {
  title:string; artist:string; channel:string; videoId:string; status:Status; reason:string
  track?:string; disc?:string; album_artist?:string; date?:string; genre?:string; composer?:string
  durationSeconds?:number; organizedPath?:string; reportId?:number; scanStatus?:Status
  language?:string;isrc?:string;publisher?:string;lyricist?:string;performer?:string;conductor?:string;
  arranger?:string;producer?:string;catalog_number?:string;musicbrainz_trackid?:string;musicbrainz_albumid?:string
  key:string; search:string; album?:string; manual?:boolean; discovery?:SearchSnapshot
  candidates:{id:string;name:string;path:string;url:string}[]
}
export type Report = { id:number; name:string; created:number; demo:boolean; fileCount:number; subfolderCount?:number; localFolder?:string; driveFolder?:string; playlistNotice?:string; rows:Song[] }
export type ScanForm = { source:'public'|'youtube'|'text'; library:'drive'|'local'|'names'; name:string; link:string; folder:string; filenames:string; text:string }
export type Info = {connected:boolean; drive:boolean; downloads:boolean; dark:boolean; history:{id:number; name:string; total:number; missing:number; created:number}[]; form:Partial<ScanForm>}
export const labels:Record<Status,string> = {missing:'Missing', found:'Found', review:'Review', duplicate:'Duplicates', unavailable:'Unavailable'}
export const external = {target:'_blank',rel:'noreferrer noopener'}
const secret = location.hash.slice(1) || sessionStorage.getItem('key') || ''
sessionStorage.setItem('key',secret)
history.replaceState(null,'',location.pathname)
export class PlaylistReadError extends Error{
  readonly playlistId:string
  constructor(message:string,readonly link:string,id:unknown){
    super(message)
    // Never turn a pasted URL, a multi-playlist request or an arbitrary server string into a link.
    this.playlistId=typeof id==='string'&&/^[A-Za-z0-9_-]{1,256}$/.test(id)&&/^\S+$/.test(link.trim())?id:''
  }
}
export async function request<T>(action:string,body:object={},signal?:AbortSignal):Promise<T>{
  let response:Response
  try{
    response=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Needle':secret},body:JSON.stringify(body),signal})
  }catch{throw new Error('The app has stopped. Double-click Needle.exe to reopen it.')}
  const data=await response.json()
  if(!response.ok){
    const message=data.error||'Could not complete that request.'
    if(action==='scan'&&response.status===400&&data.playlistError===true&&
       'source' in body&&body.source==='public'&&'link' in body&&typeof body.link==='string'){
      throw new PlaylistReadError(message,body.link,data.playlistId)
    }
    throw new Error(message)
  }
  return data
}
export const initialOptions:SearchOptions={source:'all',quality:'any'}
export async function localMedia(action:'studioPlay'|'studioCover',session:string,file:string){
  const response=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Needle':secret},
    body:JSON.stringify({session,file})})
  if(!response.ok)throw new Error((await response.json()).error||'Could not open the local file.')
  return response.blob()
}
export function trackInfo(s:Song){
  return {title:s.title,artist:s.artist,album:s.album||'',channel:s.channel,durationSeconds:s.durationSeconds,language:s.language}
}
export function discover(s:Song,query:string,options:SearchOptions,broaden:boolean,aliases:string[],signal?:AbortSignal){
  return request<Discovery>('discover',{query:query.trim(),...options,broaden,track:{...trackInfo(s),aliases}},signal)
}
export function searchLinks(query:string,options=initialOptions){
  const q=query.trim()
  const category={lossless:'2_1',lossy:'2_2',any:'2_0'}[options.quality]
  const words=[...new Set(q.normalize('NFKC').match(/[\p{L}\p{M}\p{N}]+/gu)||[])].slice(0,12).map(w=>'"'+w+'"')
  const archive=(filter:string,torrent:boolean)=>{
    const fields=['mediatype:audio',filter,'-access-restricted-item:true']
    if(torrent)fields.push('format:"Archive BitTorrent"')
    return 'https://archive.org/search?'+new URLSearchParams({query:[...fields,...words].join(' AND ')})
  }
  const cc='licenseurl:http*creativecommons.org*'
  return {
    'Internet Archive':archive(cc,false),
    Openverse:'https://openverse.org/search/audio?'+new URLSearchParams({q,category:'music'}),
    'Free Music Archive':'https://freemusicarchive.org/search?'+new URLSearchParams({quicksearch:q}),
    Jamendo:'https://www.jamendo.com/search?'+new URLSearchParams({q}),
    SoundCloud:'https://soundcloud.com/search/sounds?'+new URLSearchParams({q:q+' free download'}),
    'Wikimedia Commons':'https://commons.wikimedia.org/w/index.php?'+new URLSearchParams({title:'Special:MediaSearch',type:'audio',search:q}),
    Nyaa:'https://nyaa.si/?'+new URLSearchParams({f:'0',c:category,q}),
    'Archive torrents':archive(cc,true),
    'Live Music Archive':archive('collection:etree',true),
    Etree:'https://www.etree.org/?'+new URLSearchParams({searchzz:q}),
    VGMdb:'https://vgmdb.net/search?'+new URLSearchParams({q}),
    Discogs:'https://www.discogs.com/search/?'+new URLSearchParams({q,type:'release'}),
    MusicBrainz:'https://musicbrainz.org/search?'+new URLSearchParams({query:q,type:'recording'}),
    Google:'https://www.google.com/search?'+new URLSearchParams({q:q+' official free download'})
  }
}
export function exportCSV(report:Report, rows:Song[]){
  const quote=(value:string)=>{
    const safe=/^[\s=+@-]/.test(value)?"'"+value:value
    return '"'+safe.replaceAll('"','""')+'"'
  }
  const links=Object.keys(searchLinks('')).map(name=>name+' search')
  const data=[['Title','Artist or channel','Album','Status','Reason','Files','YouTube','Search terms',...links],...rows.map(s=>{
    const query=s.status==='missing'?s.query:''
    return [s.title,s.artist||s.channel,s.album||'',labels[s.status],s.reason,
      s.status==='missing'?'':s.candidates.map(c=>c.path).join(' | '),
      s.videoId?'https://www.youtube.com/watch?v='+encodeURIComponent(s.videoId):'',query,
      ...(query?Object.values(searchLinks(query)):links.map(()=>''))]
  })].map(r=>r.map(quote).join(',')).join('\r\n')
  const url=URL.createObjectURL(new Blob(['\uFEFF'+data],{type:'text/csv;charset=utf-8'}))
  const a=document.createElement('a')
  a.href=url
  a.download='Needle-'+report.created+'.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
