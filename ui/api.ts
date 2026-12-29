export type Status = 'found'|'missing'|'review'|'duplicate'|'unavailable'
export type Song = {
  title:string; artist:string; channel:string; videoId:string; status:Status; reason:string
  key:string; query:string; search:string; manual?:boolean
  candidates:{id:string;name:string;path:string;url:string}[]
}
export type Report = { id:number; name:string; created:number; demo:boolean; fileCount:number; rows:Song[] }
export type ScanForm = { source:'public'|'youtube'|'text'; library:'drive'|'local'|'names'; name:string; link:string; folder:string; filenames:string; text:string }
export type Info = {connected:boolean; drive:boolean; dark:boolean; history:{id:number; name:string; total:number; missing:number; created:number}[]; form:Partial<ScanForm>}
export type Listing = {title:string;url:string;size:string;date:string;seeders:string}
export const labels:Record<Status,string> = {missing:'Missing', found:'Found', review:'Review', duplicate:'Duplicates', unavailable:'Unavailable'}
export const external = {target:'_blank',rel:'noreferrer noopener'}
const secret = location.hash.slice(1) || sessionStorage.getItem('key') || ''
sessionStorage.setItem('key',secret)
history.replaceState(null,'',location.pathname)
export async function request<T>(action:string,body:object={}):Promise<T>{
  let response:Response
  try{
    response=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Needle':secret},body:JSON.stringify(body)})
  }catch{throw new Error('The app has stopped. Double-click Needle.exe to reopen it.')}
  const data=await response.json()
  if(!response.ok)throw new Error(data.error||'Could not complete that request.')
  return data
}
export function exportCSV(report:Report, rows:Song[]){
  const quote=(value:string)=>{
    const safe=/^[\s=+@-]/.test(value)?"'"+value:value
    return '"'+safe.replaceAll('"','""')+'"'
  }
  const data=[['Title','Artist or channel','Status','Reason','Files','YouTube','Nyaa search'],...rows.map(s=>[
    s.title,s.artist||s.channel,labels[s.status],s.reason,s.status==='missing'?'':s.candidates.map(c=>c.path).join(' | '),
    s.videoId?'https://www.youtube.com/watch?v='+encodeURIComponent(s.videoId):'',s.status==='missing'?s.search:''
  ])].map(r=>r.map(quote).join(',')).join('\r\n')
  const url=URL.createObjectURL(new Blob(['\uFEFF'+data],{type:'text/csv;charset=utf-8'}))
  const a=document.createElement('a')
  a.href=url
  a.download='Needle-'+report.created+'.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
