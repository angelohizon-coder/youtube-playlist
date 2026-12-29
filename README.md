# Needle

Needle is a free Windows x64 playlist checker. Compare YouTube or YouTube Music tracks with your music filenames on this PC. The default scan works offline without a Google account, API key, Google Cloud project or payment card. Needle never modifies your media.

## Open the app

Double-click **dist/Needle/Needle.exe**. For another PC, extract **dist/Needle-Windows.zip** in full, then run Needle.exe. Keep the internal folder next to the launcher. Needle is an unsigned local build. It includes its own runtime and uses the Windows default browser. No separate Python or Node installation is needed to use it.

Choose **Try a sample** to see a fictional library. Sample scans do not enter history. **Quit Needle** stops the local server. If you close the browser, the server exits after about three minutes without a heartbeat once any active task finishes.

## Scan for free without connecting Google

1. In YouTube or YouTube Music, select the playlist rows you want and copy them. In **Paste list**, press Ctrl+V. Check the extracted titles before scanning. If your browser copies only the visible rows, paste in batches. Keep one track per line, preferably `Artist - Title`. You can also type titles or import a UTF-8 TXT, CSV or TSV file. A CSV needs a header such as `Artist,Title`.
2. Choose **This PC** and **Browse folders**. Select a local folder or your existing [Google Drive for desktop](https://support.google.com/a/users/answer/13022292?hl=en) folder in File Explorer. Let Drive finish syncing. If you have no local folder, choose **Paste filenames** and provide one filename or path per line, including the extension. Needle only compares the names you provide and never opens pasted paths.
3. Select **Scan library**. Folder scans include subfolders. Network paths, junctions and linked directories are excluded. Select a drive-letter path. The scanner stops if it cannot read a directory or finds no recognized media.

**YouTube link** can also try up to 20 public or unlisted playlists separated by spaces or new lines. This sends playlist IDs to YouTube to read public page metadata, without an API key, sign-in or cookies. It does not download audio or video. YouTube may block requests, hide items or change the page format. If a page cannot be read completely, use **Paste list**. For private playlists, copy rows from the browser where you can already see them. You can keep your playlists and Drive folders private.

## Optional direct Google API access

Skip this section for the free workflow above. If a page requests payment details, close it. The following steps are only for people who want to use their own API project for direct access to their Google account.

1. Use [Google Personal Mode](https://console.cloud.google.com/auth/overview/personal) with the account you intend to connect. Choose **Desktop app** and download the OAuth credentials JSON when offered. Personal mode is permanently limited to its creator. See [Google's setup guide](https://support.google.com/cloud/answer/15544987?hl=en).
2. In the same project enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) and, if needed, [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com).
3. In Needle select **Settings → Optional Google API access → Connect Google**, choose the JSON and complete sign-in in your default browser within three minutes. Keep the original JSON private and outside the app folder. You can uncheck Drive access if using **This PC**.
4. Select **My account** and choose a playlist or paste up to 20 YouTube or YouTube Music links separated by spaces or new lines. Each link must have a list ID. The [YouTube API](https://developers.google.com/youtube/data/reference/rest/v3/playlistItems/list) may omit or reject some generated mixes and special playlists. Use **Paste list** for those.
5. For a directly connected Drive account, select **Drive API**. Enter a Drive folder URL or leave the field empty to scan My Drive. Drive subfolders are included. Trash and shortcuts are skipped. Click **Scan library**. Use **Back to scanner** to adjust inputs or scan again.

If setup fails, check that you downloaded the Desktop app JSON, selected the project where the APIs were enabled and signed in with the same Google account. A managed device or network may restrict external requests. The local comparison and CSV export can work offline.

## Read the report

- **Missing** means the scan found no matching filename, or you rejected the suggestions. The Nyaa link opens a search page. **Find releases** lets you edit the query, filter by audio quality and request up to 20 [listing pages](https://github.com/nyaadevs/nyaa/blob/master/nyaa/templates/rss.xml). Search by artist or album if the full title returns no results. Check each listing for the recording you want. If the listing service is unavailable, the search URL remains available. Needle never downloads media, magnets or torrent files.
- **Found** uses a video ID in a filename or strong title and artist evidence. The checker uses filenames and playlist metadata. It cannot verify audio contents or identify arbitrary filenames.
- **Review** includes uncertain artist or recording matches. Compare the suggested paths, then confirm a match or mark the track as missing. Undo a decision from the track details.
- **Duplicates** are multiple matching filenames. They can include different formats or editions. No files are changed.
- **Unavailable** identifies items without a usable title, including inaccessible videos.
- **Export CSV** exports the filtered rows across all pages. Choose **All tracks** first for the complete report. The CSV can include file paths and search links. Treat it as private.

## Privacy and storage

The UI binds to 127.0.0.1 on a random port. Launch the app again instead of bookmarking this address. Google sign-in uses a desktop client, an authorization code with PKCE, and a loopback callback. YouTube access is read-only. [Drive metadata permission](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) is read-only and covers the account even when a scan uses one folder. The app requests names and metadata, never file contents.

The database is stored at `%LOCALAPPDATA%\Needle\library.sqlite`. Google credentials are protected by Windows DPAPI for your Windows user. The scan reports, filenames, saved inputs, and decisions are local data in SQLite. The app keeps up to ten reports, pruning reports older than 28 days on use. Decisions are remembered for the same tracks and candidate files. Clear history to remove scans, saved inputs and decisions. Disconnect also removes the locally stored credentials. You can revoke account consent under [Google connections](https://myaccount.google.com/connections).

Scans do not contact Nyaa. Opening a search or requesting listings sends your search terms and category to the site. No Google tokens or folder paths are needed for the listing search.

## Build and verify from source

Use PowerShell on Windows x64 with Node.js 26, npm, CPython 3.12 x64 with Tcl/Tk, and the Windows .NET Framework 4 compiler. The browser test uses a local installation of Chrome. The Python backend uses only the standard library.

```powershell
git clone https://github.com/angelohizon-coder/youtube-playlist.git
Set-Location -LiteralPath '.\youtube-playlist'
npm.cmd ci
python -m unittest discover -s tests
npm.cmd run build
python -B -I tools/package.py
npm.cmd run test:browser
```

If Python is outside PATH, substitute its full executable path using PowerShell's call operator. The included app icon can be rebuilt from the vector source with `node tools/icon.mjs`. Close the launcher before rebuilding. Build outputs are in dist. The test launcher writes to an isolated test database and uses synthetic files, a mocked listing response and a mocked network failure.
