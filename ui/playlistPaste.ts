const hosts = new Set(['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'])
const rowSelector = 'ytd-playlist-video-renderer, ytmusic-responsive-list-item-renderer, ytmusic-playlist-panel-video-renderer, tr, li, [role="row"]'
const text = (node:Element) => (node.textContent || '').replace(/\s+/g, ' ').trim()

function youtubeLink(link:Element) {
  try {
    const url = new URL(link.getAttribute('href') || '', 'https://www.youtube.com/')
    if (url.protocol === 'https:' && hosts.has(url.hostname) && !url.port && !url.username && !url.password) return url
  } catch { /* Ignore malformed clipboard links. */ }
}

function musicMetadata(row:Element) {
  const names = []
  let album = ''
  for (const link of row.querySelectorAll('a[href]')) {
    const url = youtubeLink(link)
    if (!url || !text(link)) continue
    if (/^\/(?:channel\/|browse\/UC|@)/.test(url.pathname)) names.push(text(link))
    if (/^\/browse\/MPRE/.test(url.pathname) ||
        (url.pathname === '/playlist' && url.searchParams.get('list')?.startsWith('OLAK5uy_'))) album = text(link)
  }
  return {artist:[...new Set(names)].join(', '),album}
}

/** Extract visible track metadata. The inert template never enters the live document. */
export function copiedPlaylist(html:string):string[] {
  if (!html || html.length > 10_000_000) return []
  const template = document.createElement('template')
  template.innerHTML = html
  const fragment = template.content
  for (const node of fragment.querySelectorAll('script,style,noscript,svg,iframe,object,[hidden],[aria-hidden="true"]')) node.remove()
  const tracks:string[] = []
  // Skip duplicate links in a single row, but keep repeated tracks in different rows.
  const seen = new Set<Element>()
  for (const link of fragment.querySelectorAll('a[href]')) {
    const url = youtubeLink(link)
    if (url?.pathname !== '/watch') continue
    const ids = url.searchParams.getAll('v')
    if (ids.length !== 1 || !/^[\w-]{11}$/.test(ids[0])) continue
    if (link.closest('#thumbnail,ytd-thumbnail,ytmusic-thumbnail-renderer,ytd-compact-video-renderer,ytd-rich-item-renderer') || link.querySelector('img')) continue
    const title = text(link)
    if (!title || /^(?:\d+:){1,2}\d{2}$/.test(title)) continue
    const row = link.closest(rowSelector)
    if (row && seen.has(row)) continue
    if (row) seen.add(row)
    const music = url.hostname === 'music.youtube.com' || row?.localName.startsWith('ytmusic-')
    const {artist,album} = music && row ? musicMetadata(row) : {artist:'',album:''}
    const label = album ? [artist,title,album].join('\t')
      : artist && !title.startsWith(artist + ' - ') ? artist + ' - ' + title : title
    // Retain the video ID without carrying over playlist IDs or tracking parameters.
    tracks.push(label + '\thttps://www.youtube.com/watch?v=' + ids[0])
  }
  return tracks
}
