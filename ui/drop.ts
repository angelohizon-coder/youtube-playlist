// A browser drop grants access to names. Only a native selection authorizes the organizer.
const media=/\.(mp3|mp2|mpa|flac|wav|m4a|aac|ogg|opus|mp4|webm|mkv|mov|wma|aiff|alac|m4v|ape|oga|mka|aif|aifc|dsf|dff|wv|tta|tak|mpc|avi|wmv)$/i

export async function droppedFiles(data:DataTransfer){
 const files=Array.from(data.files)
 const entries=Array.from(data.items).map(item=>item.webkitGetAsEntry()).filter((e):e is FileSystemEntry=>!!e)
 const playlist=files[0]
 if(files.length===1&&/\.(txt|csv|tsv)$/i.test(playlist.name)&&!entries[0]?.isDirectory){
   if(playlist.size>3000000)throw new Error('Choose a playlist smaller than 3 MB.')
   return {source:'text' as const,text:await playlist.text(),name:playlist.name.replace(/\.[^.]+$/,'')}
 }
 const names:string[]=[]
 let length=0
 function add(path:string){
   if(!media.test(path))return
   length+=new TextEncoder().encode(path).length+1
   if(length>3000000||names.length>=100000)throw new Error('This list is too large. Use Browse folders to scan it directly.')
   names.push(path)
 }
 async function visit(item:FileSystemEntry){
   if(item.isFile){add(item.fullPath.slice(1));return}
   if(!item.isDirectory)return
   const reader=(item as FileSystemDirectoryEntry).createReader()
   while(true){
     const next=await new Promise<FileSystemEntry[]>((resolve,reject)=>reader.readEntries(resolve,reject))
     if(!next.length)break
     for(const entry of next)await visit(entry)
   }
 }
 if(entries.length){for(const entry of entries)await visit(entry)}
 else for(const file of files)add(file.webkitRelativePath||file.name)
 if(!names.length)throw new Error('Drop a playlist file or a folder with supported recordings.')
 return {library:'names' as const,filenames:names.sort().join('\n')}
}
