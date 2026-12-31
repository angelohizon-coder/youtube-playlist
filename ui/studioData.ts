import {useRef,useState} from 'react'

export type Tags=Record<string,string>
export type Prefs={format:string;template:string;year:boolean;gain:boolean;remember:boolean;layout:string}
export type Config={prefs:Prefs;source:string;output:string;ffmpeg:boolean}
export type Stats={codec:string;sampleRate:number|null;bitDepth:number|null;bitrate:number|null;duration:number|null;
 lossless:boolean|null;flags:string[];tags:Tags;score:number}
export type Recording={id:string;relative:string;name:string;size:number;stats?:Stats;cover?:string}
export type Match={pick:string;ids:string[];reason:string;tags:Tags}
export type Insights={matches:Match[];duplicates:{limited:boolean;pairs:{first:string;second:string;confidence:number;best:string}[]}}
export type Workspace=Insights & {session:string;files:Recording[];subfolders:number}
export type Draft={file:string;edits:Tags;explicit?:boolean;credit?:string}
export type Exported={relative:string;format:string;tags:Tags;warning:string;path?:string;cover?:boolean}
export const initial:Config={source:'',output:'',ffmpeg:false,
 prefs:{format:'best',template:'',year:false,gain:false,remember:false,layout:'list'}}
export const template='{artist}/{album}/{number} - {artist} - {title}'
export function duration(seconds?:number|null){
 if(!seconds)return ''
 const n=Math.round(seconds)
 return Math.floor(n/60)+':'+String(n%60).padStart(2,'0')
}
export function quality(s?:Stats){
 return s?[s.codec.toUpperCase(),s.lossless===true?'Lossless':s.lossless===false?'Lossy':'',
 s.bitrate&&s.bitrate+' kbps',s.sampleRate&&s.sampleRate/1000+' kHz',s.bitDepth&&s.bitDepth+' bit',duration(s.duration)].filter(Boolean).join(' · '):''
}

type Step={state:'saved'|'failed'|'skipped';note:string}
type Progress={name:string;total:number;done:number;now:string;eta:string;paused:boolean}
export function useQueue(){
 const [progress,setProgress]=useState<Progress>()
 const [log,setLog]=useState<Record<string,Step>>({})
 const active=useRef(false)
 const control=useRef({pause:false,stop:false,skip:new Set<string>()})
 function pause(){
   control.current.pause=!control.current.pause
   setProgress(old=>old?{...old,paused:control.current.pause}:old)
 }
 function stop(){control.current.stop=true;control.current.pause=false}
 function skip(id:string){control.current.skip.add(id)}
 async function run(name:string,ids:string[],task:(id:string)=>Promise<string>){
   if(active.current||!ids.length)return {saved:0,failed:0,skipped:0}
   active.current=true
   const queue=control.current={pause:false,stop:false,skip:new Set<string>()}
   const count={saved:0,failed:0,skipped:0}
   let elapsed=0,done=0
   const tasks=new Set(ids)
   setLog(old=>Object.fromEntries(Object.entries(old).filter(([k])=>!tasks.has(k))))
   try{
    for(const id of ids){
     if(queue.stop)break
     const started=performance.now()
     let state:Step['state']='skipped',note='Skipped'
     if(!queue.skip.has(id)){
       setProgress({name,total:ids.length,done,now:id,paused:false,
         eta:done?duration(elapsed/1000/done*(ids.length-done)):''})
       try{note=await task(id);state='saved'}
       catch(e){note=(e as Error).message;state='failed'}
     }
     elapsed+=performance.now()-started
     done++;count[state]++
     setLog(old=>({...old,[id]:{state,note}}))
     setProgress(old=>old?{...old,done,now:''}:old)
     while(queue.pause&&!queue.stop&&done<ids.length)await new Promise(resolve=>setTimeout(resolve,100))
    }
    return count
   }finally{active.current=false;setProgress(undefined)}
 }
 return {run,pause,stop,skip,progress,log,setLog}
}
