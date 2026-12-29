export function RecordArt(){
 return <svg className="record" viewBox="0 0 400 200" aria-hidden="true">
   <defs>
    <linearGradient id="vinyl" x1="0" x2="0.9" y1="0" y2="0.7">
      <stop offset="0" stopColor="#101113"/><stop offset=".4" stopColor="#44464e"/>
      <stop offset=".6" stopColor="#151619"/><stop offset=".88" stopColor="#0f1115"/><stop offset="1" stopColor="#35383c"/>
    </linearGradient>
    <linearGradient id="cover" x1=".2" x2=".8" y1="0" y2="1">
      <stop stopColor="#ff8651"/><stop offset=".53" stopColor="#ff5b27"/><stop offset="1" stopColor="#eb3b1e"/>
    </linearGradient>
    <clipPath id="jacket"><rect x="90" y="29" width="145" height="145" rx="4"/></clipPath>
    <pattern id="dots" width="3" height="3" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".55" fill="#2a1816" opacity=".42"/></pattern>
    <filter id="shadow" x="-25%" y="-30%" width="160%" height="170%"><feDropShadow dx="-2" dy="6" stdDeviation="5" floodColor="#311600" floodOpacity=".18"/></filter>
    <path id="spark" d="M0 -15 Q1 -1 13 0 Q1 1 0 15 Q-1 1 -13 0 Q-1 -1 0 -15"/>
   </defs>
   <g filter="url(#shadow)">
    <g transform="translate(261 92)">
      <circle r="78" fill="url(#vinyl)" stroke="#111"/>
      {Array.from({length:29},(_,i)=><circle key={i} r={34+i*1.42} fill="none" strokeWidth={i%7===0?.8:.45} stroke="white" opacity={i%7===0?.23:.15}/>)}
      <circle r="31" fill="#fff0ce"/><circle r="24" stroke="#fb5b2a" strokeWidth="1" fill="none"/>
      <circle r="12" fill="#fa5527"/><circle r="4" fill="#191919"/>
    </g>
    <g transform="rotate(-10 162 100)" clipPath="url(#jacket)">
      <rect x="90" y="29" width="145" height="145" fill="url(#cover)"/>
      <circle cx="208" cy="43" r="76" fill="url(#dots)"/>
      <path d="M90 171 Q168 161 235 79 V174H90Z" fill="#1e1c1f"/>
      {Array.from({length:7},(_,i)=><path key={i} d={'M85 '+(71+i*15)+' C161 '+(75+i*14)+' 151 '+(165+i*10)+' 244 '+(57+i*12)} fill="none" stroke="#ffedca" strokeWidth="5"/>)}
      <g fill="#271d1a"><circle cx="109" cy="47" r="7"/><circle cx="119" cy="47" r="7" opacity=".62"/></g>
      <g stroke="#211b19" strokeWidth="1.7"><path d="M191 43h31m-30 4h30m-14 4h14"/></g>
      <rect x="90" y="29" width="145" height="145" fill="url(#dots)" opacity=".22"/>
    </g>
   </g>
   <use href="#spark" fill="currentColor" transform="translate(48 118) scale(.85)"/>
   <use href="#spark" fill="#fa5b27" transform="translate(65 100) scale(.49)"/>
   <use href="#spark" fill="#fa5b27" transform="translate(350 34)"/>
   <use href="#spark" fill="currentColor" transform="translate(368 51) scale(.52)"/>
 </svg>
}

export function ServiceIcon({drive=false}:{drive?:boolean}){
 return drive ? <svg width="22" height="20" viewBox="0 0 88 80" aria-hidden="true">
 <path fill="#0066da" d="M0 55l14 24h60L60 55Z"/><path fill="#00ac47" d="M0 55 31 1h27L14 79Z"/>
 <path fill="#ffba00" d="M31 1h27l30 54H61Z"/><path fill="#ea4335" d="M61 55h27L74 79Z"/>
 <path fill="#00832d" d="M31 1h27L44 24Z"/><path fill="#2684fc" d="M27 55h34l13 24H14Z"/>
 </svg> : <svg width="23" height="18" viewBox="0 0 24 17" aria-hidden="true"><rect width="24" height="17" rx="5" fill="#f42423"/><path fill="white" d="M10 4.5V13L17 8.5Z"/></svg>
}
