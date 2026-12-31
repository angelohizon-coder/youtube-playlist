# Needle 1.8.2

Needle is a free Windows x64 app. **Convert audio** saves tagged copies of one recording or a playlist. **Check playlist** compares a playlist with your files. Use local or synced folders without a Google account, or connect Google Drive for a cloud inventory and optional downloads.

## Open the app

Download [Needle-Windows.zip](https://github.com/angelohizon-coder/youtube-playlist/raw/main/dist/Needle-Windows.zip) and extract it in full. Open the extracted Needle folder and double-click **Needle.exe**. Keep **ffmpeg.exe**, all seven DLLs and the **internal** folder beside it. Needle is an unsigned local build. It includes its own runtime and uses the Windows default browser. You do not need to install Python, Node or FFmpeg separately.

Choose **Check playlist → Try a sample** to see a fictional library. Sample scans stay out of history. **Quit Needle** stops the local server. If you close the browser, the server exits after about three minutes without a heartbeat once any active task finishes.

## Convert a playlist

1. Open **Convert audio → Playlist batch**. Paste a YouTube or YouTube Music playlist link. You can also use **Paste list** or choose a playlist under **My account** when connected. A single video link with a playlist ID offers **Use whole playlist**.
2. Choose **This PC → Browse folders** to check a local or synced Drive folder, including all subfolders. Or select **Google Drive**, enter a folder link or leave it blank for My Drive. Click **Check tracks**. A complete scan of an empty folder is allowed in batch mode.
3. Needle lists missing tracks first. **Find more recordings** checks another local folder and preselects unique matches for missing tracks. **Choose file** saves one from a recording you select. Use **Review** to confirm uncertain matches. YouTube supplies playlist details only.
4. Choose **Best available**, **MP3** or **FLAC** and a destination on your PC. Use **Save** or **Download** beside one recording. For a batch, check individual rows or use **Select all ready**, then **Save selected** or **Download selected**. Selection spans all pages in the current filter. Changing a filter clears the selection. Repeated recordings are selected once.
5. Keep the queue open while it processes one recording at a time. Pause, resume, stop after the current recording or retry failed rows. The list shows where each copy was saved. The counts at the top describe the checked folder. A new copy outside that folder does not add the original to Drive.

**Google Drive downloads are optional.** During connection, select **Check Google Drive** and enable **Allow downloads from Google Drive** to read recordings. Otherwise Drive access covers names and metadata only. Existing connections can use **Review Google permissions** before checking tracks. Reconnecting clears scan history, choices, searches and organizer settings. A synced Drive folder works through **This PC** without changing permissions.

## Convert one track

1. Open **Convert audio**. Paste a YouTube or YouTube Music song link for the title and artist, or leave it blank to work offline. You need a local audio or video file you own or have permission to convert. Needle uses the link for identification and song details only.
2. Choose **Best available** to keep the original audio stream where supported, or select **MP3** or **FLAC**. Converting compressed audio to FLAC cannot restore lost detail.
3. Select **Choose file & convert**, pick the recording, then choose the destination folder. With a link, you can also select **Find a matching file in a folder**. Needle checks all subfolders for a unique video ID or artist and title match. It asks you to choose a file if the match is ambiguous.
4. Needle names and tags the new copy and leaves the original intact. It never overwrites an existing file. For example, a recording of Harbor by North with album Sea can be saved as `North/Sea/North - Harbor.mp3`. Use **Edit song details** before converting to change the title, artist or album.

When you convert with a link, Needle requests public song details from YouTube unless you have already supplied the title and artist or fetched details. **Get details from YouTube** previews the same information. Only the video ID goes into the lookup. If the lookup fails, Needle uses your edits, recognized local tags and the filename. The saved source link omits tracking and playlist data.

Needle runs [FFmpeg](https://ffmpeg.org/) as a separate program. The Windows ZIP includes the unmodified [FFmpeg 9.1 shared build for Windows x64](https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/tag/autobuild-2026-12-30-12-43) under the GNU LGPL v3 or later. See the [corresponding FFmpeg source](https://github.com/FFmpeg/FFmpeg/commit/8cae55430e), build details and license texts in **internal/licenses**.

## Organize an entire playlist

**1.5 · Batch organization.** Open a real scan and select **Organize playlist**. Choose your local recordings and a separate destination. The queue includes tracks across all report pages. It checks all subfolders and preselects unique matches by artist and title or YouTube ID. A repeated file is selected once by default. Use **Review** to resolve ambiguous versions and **Edit tags** to change metadata. Choose **Organize selected** to write new copies.

- **Pause**, **Resume** and **Stop** act between recordings. You can skip upcoming tracks, retry an individual error or retry every failure. The time estimate uses the speed of completed jobs. Keep the organizer open while it runs. Closing it discards pending selections and uncommitted edits.
- **Preferences** saves the format, layout, optional ReplayGain tags, album year and naming template. Enable folder memory to reuse native selections after quitting. Use a pattern like `{album_artist}/{album}/{number} - {artist} - {title}`. The extension is automatic. Empty fields drop out of the path. **Preview name & tags** shows the final path before writing.
- The report refreshes after exporting, including custom names and copies saved outside the scanned folder. Your originals and existing files stay intact. Repeated scans of the same tracks retain confirmed choices when the candidate set is unchanged.

**1.6 · Identification and metadata.** Use **Analyze files** to read embedded tags, duration, codec, bitrate, sample rate and bit depth where available. This step also compares local audio fingerprints for possible duplicates and may take time on large libraries. It can change suggested matches. Check the updated queue before writing. **Files & quality** shows suspicious encodings and similar recordings side by side. Quality scores describe measured encoding properties. They cannot guarantee the quality of the original master. No duplicates are automatically deleted.

- Local analysis works with [FFmpeg](https://ffmpeg.org/download.html). No account is required. Fingerprints stay in memory and are used only to suggest comparisons. Comparisons are bounded at 60,000 pairs or 500 suggestions per folder. Very short or silent tracks may have no usable fingerprint.
- To identify an unknown file, choose **Review → All files**, select it, then expand **Identify recording & find album details**. Optional [AcoustID identification](https://acoustid.org/webservice) needs [Chromaprint](https://acoustid.org/chromaprint) (`fpcalc.exe` next to Needle.exe or FPCALC_PATH), an [application key](https://acoustid.org/new-application) and a [user key](https://acoustid.org/api-key). This sends the calculated fingerprint, duration and keys to AcoustID. The app does not store keys in the database. Review the suggested recording before using it.
- Under **Album and artwork options**, **Fill missing tags** sends playlist artist and title to [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API). Further requests use verified recording and album IDs. Optional **Save album covers** uses [Cover Art Archive](https://musicbrainz.org/doc/Cover_Art_Archive/API) and only saves `cover.jpg` inside a matching album folder. Conflicting releases and existing artwork are skipped.
- For a specific release, use **Discogs** and enter its release ID or URL. For **VGMdb**, paste labeled metadata such as Album, Release Date, Composer and Catalog Number, one per line. The VGMdb import is local. Check provider results before saving. Third-party services can be blocked or unavailable.

This application uses Discogs’ API but is not affiliated with, sponsored or endorsed by Discogs. ‘Discogs’ is a trademark of Zink Media, LLC. See the [Discogs API terms](https://support.discogs.com/hc/en-us/articles/360009334593-API-Terms-of-Use).

**1.7 · Library dashboard.** The dashboard shows the matched share of the playlist and the latest analysis summary. Duplicate matches count toward coverage. Use **Preferences** for list, compact or grid view. Select **Play** in the organizer to listen to a local preview of up to 15 minutes or 24 MiB. The player creates a temporary browser-compatible preview and leaves the source unchanged. Analysis can display up to 250 local cover thumbnails.

**Watch folder** checks a local report every 15 seconds for additions, removals and changes in its subfolders. Monitoring pauses while a dialog is open and stops when you leave the report. The refresh button runs a check immediately. This mode reuses the previously loaded playlist and does not start conversions or contact catalog services. For older reports without a saved folder, run a fresh local scan to enable monitoring.

## Scan for free without connecting Google

1. Select **Check playlist**. In YouTube or YouTube Music, select the playlist rows you want and copy them. In **Paste list**, press Ctrl+V. Check the extracted titles before scanning. If your browser copies only the visible rows, paste in batches. Keep one track per line, preferably `Artist - Title`. You can also type titles or import a UTF-8 TXT, CSV or TSV file. A CSV needs a header such as `Artist,Title`.
2. Choose **This PC** and **Browse folders**. Select a local folder or your existing [Google Drive for desktop](https://support.google.com/a/users/answer/13022292?hl=en) folder in File Explorer. Let Drive finish syncing. If you have no local folder, choose **Paste filenames** and provide one filename or path per line, including the extension. Needle only compares the names you provide and never opens pasted paths.
3. Select **Scan library**. Needle checks the selected folder and every level of its subfolders. The report counts the subfolders visited, including empty ones. Select a drive-letter path. Network paths, junctions and symbolic links are excluded. The scanner stops if it cannot read a directory or finds no recognized media.

Drop a TXT, CSV or TSV playlist on the scanner to load it. Dropping media files or a folder extracts filenames for comparison. Use **Browse folders** or **Choose recordings** to grant access to recordings for playback and organization.

When available, copied rows keep the artist, album and a clean YouTube video link. You can paste tab-separated artist, title and album rows or append a tab and a YouTube video link to a track name. CSV and TSV imports recognize Album, Album Artist, Track Number, Disc Number, Date or Year, Genre, Composer, Channel, Video ID, YouTube URL, Duration, Language, ISRC, credits and MusicBrainz IDs. Use a separate Title column when Track contains a number.

Needle can suggest Japanese kana and Korean Hangul readings, bilingual titles and Mandarin pinyin when Windows ICU is available and the title or Language column identifies Chinese. Automatic readings are approximate. Supply aliases for unusual spellings and kanji readings. When duration is available, conflicting lengths prompt review. Optional search retries can send alternate titles, artists, aliases and albums to the selected services.

**YouTube link** accepts up to 20 public or unlisted YouTube and YouTube Music playlists separated by spaces or new lines. You can check these links without signing in or subscribing to Premium. Needle uses playlist IDs and anonymous page tokens to read track details. It ignores share parameters and keeps underscores in playlist IDs. It follows the playlist across pages, preserves repeated tracks and checks the advertised count when available.

When YouTube reports hidden tracks, Needle requests the public list with unavailable entries shown. If YouTube still hides entries, Needle checks the visible tracks and shows a notice in **Playlist batch** and the saved report. The notice includes the hidden count when known. Needle skips hidden entries without guessing their titles or counting them as missing. A failed page, an unexpected gap or a different playlist ID still stops the scan.

If Needle cannot verify the list, it saves no partial report. **Open playlist** displays a single playlist in your browser. **Paste tracks instead** keeps the chosen folder and any existing text. Copy the song rows from YouTube, paste them in batches if necessary and check the count before scanning. For multiple links, include the rows from all of them. If you already connected Google, **Try My account** retries the links with your authorized YouTube account. Needle never switches to account access automatically.

## Optional direct Google API access

Skip this section for the free workflow above. If a page requests payment details, close it. The following steps are only for people who want to use their own API project for direct access to their Google account.

1. Use [Google Personal Mode](https://console.cloud.google.com/auth/overview/personal) with the account you intend to connect. Choose **Desktop app** and download the OAuth credentials JSON when offered. Personal mode is permanently limited to its creator. See [Google's setup guide](https://support.google.com/cloud/answer/15544987?hl=en).
2. In the same project enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) and, if needed, [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
3. In Needle select **Settings → Optional Google API access → Connect Google**, choose the JSON and complete sign-in in your default browser within three minutes. Keep the original JSON private and outside the app folder. You can uncheck Drive access if using **This PC**.
4. Select **My account** and choose a playlist or paste up to 20 YouTube or YouTube Music links separated by spaces or new lines. Each link must have a list ID. The [YouTube API](https://developers.google.com/youtube/data/reference/rest/v3/playlistItems/list) may omit or reject some generated mixes and special playlists. Use **Paste list** for those.
5. For a directly connected Drive account, select **Drive API**. Enter a Drive folder URL or leave the field empty to scan My Drive. Drive subfolders are included. Trash and shortcuts are skipped. Click **Scan library**. Use **Back to scanner** to adjust inputs or scan again.

If setup fails, check that you downloaded the Desktop app JSON, selected the project where the APIs were enabled and signed in with the same Google account. A managed device or network may restrict external requests. The local comparison and CSV export can work offline.

## Read the report

- **Missing** means the scan found no matching filename, or you rejected the suggestions. Select **Find releases** to search. Expand **Browser searches** for Nyaa and other sites.
- **Found** uses a video ID in a filename or strong title and artist evidence. The checker uses filenames and playlist metadata. It cannot verify audio contents or identify arbitrary filenames.
- **Review** includes uncertain artists, reordered words, phonetic spellings and alternate recordings. Compare the suggested paths, then confirm a match or mark the track as missing. Undo a decision from the track details.
- **Duplicates** are multiple matching filenames. They can include different formats or editions. No files are changed.
- **Unavailable** shows entries YouTube marks as unplayable, private or deleted, along with entries that lack a usable title or video ID. Needle excludes them from matching and batch saves.
- **Export CSV** exports the filtered rows across all pages. Choose **All tracks** first for the complete report. The CSV can include file paths and search links. Treat it as private.

## Find releases

Type words in any order in **Filter tracks** to search across the playlist title, artist, album, channel, saved terms and candidate filenames. Filtering stays on this PC.

1. For a missing track, select **Find releases**. Type your own keywords or open **Search options** for suggested terms, sources and filters. Needle strips common video labels, keeps recording versions and suggests alternatives from available artist names, kana readings, bilingual titles, album names and show credits. It leaves unknown kanji readings and translations alone.
2. Choose **Free music only** to check [Internet Archive](https://archive.org/) and [Openverse](https://openverse.org/) for audio labeled Creative Commons or public domain. **Torrents only** searches [Nyaa](https://github.com/nyaadevs/nyaa/blob/master/nyaa/templates/rss.xml) audio listings and Archive items marked with the [Archive BitTorrent format](https://archivesupport.zendesk.com/hc/en-us/articles/360004715251-Archive-BitTorrents). The quality filter applies to Nyaa. **Search all** checks all three services plus [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API/Search) for song information and album tracklists. You can also choose one service.
3. **Broaden search** tries the current terms and up to two distinct alternatives, including album names or alternate titles from matching catalog entries. Expand **Searches** to see which terms ran. Strong, possible and weak matches include reasons. Matching entries share a result when artist, title and album agree. Use **Tracklist** to inspect returned album tracks where available. A result never marks a local file as found. Release searches never download media, magnets or torrent files.
4. **Remember on this PC** saves a preferred search per track and up to eight aliases per artist. Saved aliases also help the next local scan. **Forget search** restores the default keywords for that track. To remove shared aliases, clear the field and save.
5. **Search missing tracks** lets you select up to ten distinct missing tracks on the current page and run their displayed queries sequentially. Stop at any time. Open **Find releases** on each row to see results for this report session.

**Browser searches** offers more options, including [Free Music Archive](https://freemusicarchive.org/about), Jamendo, [SoundCloud](https://help.soundcloud.com/hc/en-us/articles/115003448787-Downloading-tracks), Wikimedia Commons, [Etree](https://www.etree.org/) and [Live Music Archive](https://archivesupport.zendesk.com/hc/en-us/articles/360016553532-Live-Music-Archive-etree-org). Search results can include recordings without a free download. Check availability and permission on the source page. If a site's search opens blank, paste the keywords into its search field.

## Find a YouTube link and organize a recording

1. Open **Find releases** for a missing track, or open the details of a matched track. Expand **YouTube & YouTube Music**. A known playlist ID gives you both links immediately. For a track without an ID, use **Find link** to review results or **Find link & organize** to proceed automatically when there is one strong match. Needle compares the artist, title, version and channel. Choose a recording yourself if the results are ambiguous.
2. Adjust the search words or paste a video link if needed. A pasted link is checked for a valid video ID locally. Confirm the recording before using it. The public search reads only text results. If you have connected Google, you can select **Use my connected Google account** to search through the [YouTube Data API](https://developers.google.com/youtube/data/reference/rest/v3/search/list). You can also open a search in your browser and paste a result, or choose **Organize without link** to work offline.
3. Choose **Search a folder** for a recording you own or have permission to convert. Needle checks all subfolders for a single matching video ID or artist and title. Choose the destination in Windows. Needle can reuse these two folders for subsequent tracks until you quit, clear history or reconnect. Use **Choose one file** for an uncertain or duplicate match. A link supplies identification only. Audio comes from the local file.
4. **Best available** copies supported streams directly, keeping AAC or ALAC in M4A, Opus in Opus, Vorbis in Ogg, MP3 in MP3 and FLAC in FLAC. Other supported inputs are decoded to FLAC. You can explicitly choose MP3 or FLAC. Re-encoding to MP3 is lossy and FLAC cannot restore missing detail.
5. **Organize audio** reads the first audio track and keeps recognized embedded tags. Missing fields come from the playlist. Optional **MusicBrainz** lookup uses the artist and title to fill reliable album details. Needle omits disputed or unknown values. It adds the YouTube URL where the format permits. In M4A, the URL uses an empty comment field and leaves existing comments intact.

Needle creates a separate file such as `North/Evening/1-03 - North - Harbor.m4a`, omitting unknown parts. It never replaces an existing file. Scan the destination again to update your report. Needle automatically detects the bundled ffmpeg.exe. Set FFMPEG_PATH to use a different trusted copy.

## Choose a filename manually

1. Open **Check playlist**, scan your library, then select **Find releases → Convert local file** for a missing track. You can use it offline without running a release search.
2. Choose MP3 for a smaller file or FLAC for a lossless copy of the decoded audio. FLAC cannot restore detail already lost to compression. Choose a local audio or video file you own or have permission to convert. For [your own YouTube uploads](https://support.google.com/youtube/answer/56100?hl=en), use YouTube Studio → Content → Menu → Download to save the video first. Needle does not import audio from a URL.
3. Pick a new filename in your music folder. This option keeps recognized file tags without adding playlist metadata. Run **Scan library** again to include the new copy.

## Privacy and storage

The UI binds to 127.0.0.1 on a random port. Launch the app again instead of bookmarking this address. Google sign-in uses a desktop client, an authorization code with PKCE, and a loopback callback. YouTube access is read-only.

Google's [Drive permission options](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) apply to the entire account. The default Drive connection only reads metadata. The optional read-only file permission allows access to all files the account can read. Needle requests content only for specific recordings selected from a checked Drive library. It checks [download availability](https://developers.google.com/workspace/drive/api/guides/manage-downloads) and saves a temporary local file for conversion. The temporary copy is removed after processing. Each Drive file is limited to 2 GiB. Needle never uploads or changes the original Drive recording.

The database is stored at `%LOCALAPPDATA%\Needle\library.sqlite`. Google credentials are protected by Windows DPAPI for your Windows user. The scan reports, filenames, saved inputs, and decisions are local data in SQLite. The app keeps up to ten reports, pruning reports older than 28 days on use. Decisions are remembered for the same tracks and candidate files. Clear history to remove scans, saved inputs and decisions. Disconnect also removes the locally stored credentials. You can revoke account consent under [Google connections](https://myaccount.google.com/connections).

Scans do not contact release sites. Only explicit searches send terms and relevant filters to the selected services. Broadening can also use artist aliases, alternate titles, channel or show names and album titles. Multi-source searches use Openverse for the first phrase only to conserve the anonymous search allowance. Opening a tracklist sends the album identifier to MusicBrainz. Optional album tagging sends the playlist or selected recording's artist and title to MusicBrainz. Catalog requests exclude Google tokens, library paths, embedded file tags and files. YouTube text search uses a public page by default. Only the connected search option uses your Google account for a video search. Catalog responses are cached in memory. Saved searches and aliases stay in the local database until you remove them, clear history or reconnect an account. Conversion reads the selected or matched file locally.

The organizer stores its preferences and the paths of exported copies locally. Remembered organizer folders are protected by Windows DPAPI. Clear history also removes these settings, recorded paths and active folder grants. Files you created remain on disk.

## Build and verify from source

Use PowerShell on Windows x64 with Node.js 26, npm, CPython 3.12 x64 with Tcl/Tk, and the Windows .NET Framework 4 compiler. The browser test uses a local installation of Chrome. The Python backend uses only the standard library. The packager verifies the tracked FFmpeg files in **dist/Needle** against pinned SHA-256 checksums. Keep those files when rebuilding.

```powershell
git clone https://github.com/angelohizon-coder/youtube-playlist.git
Set-Location -LiteralPath '.\youtube-playlist'
npm.cmd ci
$env:NEEDLE_TEST_FFMPEG = (Resolve-Path -LiteralPath '.\dist\Needle\ffmpeg.exe').Path
python -m unittest discover -s tests
npm.cmd run build
python -B -I tools/package.py
npm.cmd run test:browser
npm.cmd run test:studio
npm.cmd run test:batch
```

If Python is outside PATH, substitute its full executable path using PowerShell's call operator. Set NEEDLE_TEST_FFMPEG to the full path of a trusted ffmpeg.exe before running the Python suite to test synthetic silent videos, codec preservation and tag readback. The included app icon can be rebuilt from the vector source with `node tools/icon.mjs`. Close the launcher before rebuilding. Build outputs are in dist. The test launcher writes to an isolated test database and uses synthetic files, simulated catalog responses and network failures.
