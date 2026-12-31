"""Local file inventories, protected settings and scan reports for Needle."""
import csv
import ctypes
import hashlib
import io
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from ctypes import wintypes
from pathlib import Path

import discovery
import conversion
import google_api
import keywords
import matcher
import music_metadata
import public_playlist
import releases
import youtube_search
from media import EXTENSIONS, MediaFiles


class _Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.c_void_p)]


def protect(data: bytes, decrypt=False) -> bytes:
    """Windows DPAPI, scoped to the signed-in Windows user."""
    buf = ctypes.create_string_buffer(data)
    src = _Blob(len(data), ctypes.addressof(buf))
    out = _Blob()
    crypto = ctypes.WinDLL("crypt32", use_last_error=True)
    method = crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    if not method(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("Windows could not access the saved sign-in. Disconnect and connect again.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def local_files(folder):
    root = Path(folder)
    if not root.is_absolute() or root.drive.startswith("\\\\") or not root.is_dir():
        raise ValueError("Choose a local music folder available on this PC.")
    files = MediaFiles()

    def on_error(error):
        where = getattr(error, "filename", None) or root
        raise ValueError(f"Could not read {where}. Check folder access and scan again. No partial report was saved.")

    for base, dirs, names in os.walk(root, onerror=on_error):
        if Path(base) != root:
            files.subfolder_count += 1
        # Traverse all real branches, including hidden and empty directories.
        # A redirect could leave the selected tree or point back to an ancestor.
        dirs[:] = sorted(d for d in dirs if not os.path.isjunction(os.path.join(base, d))
                         and not os.path.islink(os.path.join(base, d)))
        for name in sorted(names):
            if name.lower().endswith(EXTENSIONS):
                path = str(Path(base) / name)
                if os.path.islink(path):
                    continue
                files.append(dict(id=digest(path.casefold()), name=name, path=path, url=""))
    return files


def listed_files(raw):
    """Use only pasted names. Never open paths from a list or follow links."""
    files = {}
    for number, line in enumerate(raw.lstrip('\ufeff').splitlines(), 1):
        path = line.strip().strip('"').strip()
        if not path:
            continue
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        if (not name.lower().endswith(EXTENSIONS) or '://' in path
                or '\t' in path or len(path) > 4096 or len(files) >= 100000):
            raise ValueError(f"Check filename on line {number}. Paste one media filename per line, "
                             "including the extension, or choose a folder.")
        files[path] = dict(id=digest("filename", path), path=path, name=name, url="")
    return list(files.values())


_COLUMN_NAMES = {
    'song': 'title', 'trackname': 'title', 'songtitle': 'title', 'videotitle': 'title',
    'artistname': 'artist', 'artists': 'artist', 'albumname': 'album', 'release': 'album',
    'channelname': 'channel', 'channeltitle': 'channel', 'videoownerchanneltitle': 'channel',
    'uploader': 'channel', 'youtubeid': 'videoid', 'youtubevideoid': 'videoid',
    'track#': 'tracknumber', 'trackno': 'tracknumber', 'disc#': 'discnumber', 'discno': 'discnumber',
    'disk': 'disc', 'disknumber': 'discnumber', 'releaseyear': 'year', 'albumartists': 'albumartist',
    'composers': 'composer', 'genres': 'genre',
}
_LINK_COLUMNS = ('videoid', 'youtube', 'youtubeurl', 'youtubemusic', 'youtubemusicurl', 'videourl', 'url')
_TAG_COLUMNS = ('track', 'tracknumber', 'disc', 'discnumber', 'date', 'releasedate', 'year',
                'albumartist', 'composer', 'genre', 'language', 'isrc', 'publisher', 'lyricist', 'performer',
                'conductor', 'arranger', 'producer', 'catalognumber', 'musicbrainzrecordingid',
                'musicbrainzreleaseid', 'musicbrainztrackid', 'musicbrainzalbumid')
_LINK_FIELD = re.compile(r"(?:[a-z]+://|(?:www\.|music\.|m\.)?youtube\.com/|youtu\.be/)", re.I)


def _plain_row(line):
    parts = [field.strip() for field in line.split("\t")]
    if _LINK_FIELD.match(parts[0]):
        raise ValueError("For a playlist URL, choose YouTube link. Paste list needs track names.")
    video = ""
    if len(parts) > 1 and _LINK_FIELD.match(parts[-1]):
        video = youtube_search.video_id(parts.pop())
        if not video:
            raise ValueError("Use a valid YouTube video link after the track name.")
    if len(parts) == 1 or (len(parts) == 2 and video):
        parts = re.split(r"\s+[-–—]\s+", parts[0], maxsplit=1) + parts[1:]
        if len(parts) == 1:
            parts.insert(0, "")
    if len(parts) > 3:
        raise ValueError("Use artist, title, optional album and an optional YouTube link per row.")
    return dict(artist=parts[0], title=parts[1], album=parts[2] if len(parts) == 3 else "", videoid=video)


def _import_track(values, number):
    title = values.get('title', '')
    artist, album, channel = (values.get(key, '') for key in ('artist', 'album', 'channel'))
    if not title:
        raise ValueError(f"Missing a title on row {number}. Check the playlist columns.")
    if len(artist) + len(title) + len(album) > 512 or len(channel) > 512:
        raise ValueError(f"Use up to 512 characters for artist, title and album on row {number}.")
    videos = set()
    for key in _LINK_COLUMNS:
        value = values.get(key)
        if not value:
            continue
        if key in ('videoid', 'youtube') and re.fullmatch(r'[A-Za-z0-9_-]{11}', value):
            videos.add(value)
        elif vid := youtube_search.video_id(value):
            videos.add(vid)
    if len(videos) > 1:
        raise ValueError(f"Conflicting YouTube video IDs on row {number}.")
    # Preserve the exact legacy track shape when no optional metadata is present.
    tags = music_metadata.valid_fields({key: values[key] for key in _TAG_COLUMNS if values.get(key)})
    if duration := keywords.duration_seconds(values.get('durationseconds') or values.get('duration') or values.get('length')):
        tags['durationSeconds'] = duration
    if album:
        tags['album'] = album
    return dict(artist=artist, title=title, channel=channel, videoId=next(iter(videos), ""),
                unavailable=False, **tags)


def _playlist_rows(raw):
    first = io.StringIO(raw, newline=None).readline()
    delim = '\t' if '\t' in first else ','
    fields = [re.sub(r'[\s_-]', '', x.casefold()) for x in next(csv.reader([first], delimiter=delim))]
    fields = [_COLUMN_NAMES.get(x, x) for x in fields]
    if 'title' not in fields:
        fields = ['title' if x == 'track' else x for x in fields]
    if 'title' in fields and len(fields) > 1 and not any(_LINK_FIELD.match(x) for x in fields):
        reader = csv.reader(io.StringIO(raw), delimiter=delim)
        next(reader)
        for row in reader:
            if not any(x.strip() for x in row):
                continue
            yield {key: value.strip() for key, value in zip(fields, row)}, reader.line_num
    else:
        for number, line in enumerate(io.StringIO(raw, newline=None), 1):
            if line.strip():
                yield _plain_row(line), number


def parse_list(raw):
    """Import playlist text and optional tags. Never open links or copy URL parameters into tracks."""
    raw = raw.lstrip('\ufeff').strip(" \r\n")
    if not raw.strip():
        raise ValueError("Paste at least one song or choose a playlist file.")
    items = []
    for values, number in _playlist_rows(raw):
        if len(items) >= 10000:
            raise ValueError("Use up to 10,000 tracks at a time.")
        items.append(_import_track(values, number))
    if not items:
        raise ValueError("Use 1–10,000 tracks with up to 512 characters per row.")
    return items


def sample():
    tracks = parse_list("""Rina Vale - Peach Signal
Kiri Club - Slow Parade
Sunday Figures - Silhouette
Rina Vale - Coastline
Linden Lake - Out of Frame
Niko Ferry - Bell Street
Yuzu Moon - Paper Cities
Yuzu Moon - Sunroom (Live)
Paris Blue - Old Radio
Onda - Northbound
Deleted video""")
    tracks[-1]['unavailable'] = True
    names = ['Rina Vale - Peach Signal.flac', 'Sunday Figures - Silhouette.mp3',
             'Niko Ferry - Bell Street.m4a', 'Paris Blue - Old Radio.mp3',
             'Silhouette - Sunday Figures.wav', 'Linden Lake - Out of Frame.flac',
             'Yuzu Moon - Sunroom.mp3', 'Coastline.mp3']
    return tracks, [dict(id=digest(n), path="Sample library/" + n, name=n, url="") for n in names]


def _preference_keys(track, description):
    # Scope tracks with no identified artist to their uploader. Never learn an
    # artist alias from a shared channel such as a record label.
    artist = description['artist'].casefold()
    source = artist or track.get('channel', '').casefold()
    return (digest("artist", artist) if artist else "",
            digest("song", source, description["title"].casefold()))


def _search_fields(track, preferences):
    meta = keywords.describe(track)
    artist_key, track_key = _preference_keys(track, meta)
    aliases = preferences.get(artist_key, [])
    saved = preferences.get(track_key, "")
    variants = keywords.describe(track, aliases)["variants"] if aliases else meta["variants"]
    query = saved or (variants[0] if variants else track["title"][:512].strip())
    return dict(query=query, searchArtist=meta["artist"], aliases=aliases, remembered=saved,
                variants=variants, search=releases.search_url(query) if query else "")


class Library:
    def __init__(self, home):
        home.mkdir(exist_ok=True, parents=True)
        self.path = home / "library.sqlite"
        self._batch_snapshot = None
        with closing(self.db()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value BLOB);
            CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT,
                created INTEGER, name TEXT, summary TEXT, payload TEXT);
            CREATE TABLE IF NOT EXISTS decisions (key TEXT PRIMARY KEY, pick TEXT);
            CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS organized (report INTEGER, position INTEGER, path TEXT,
                size INTEGER, modified INTEGER, PRIMARY KEY(report,position));
            """)
        self.prune()

    def db(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.execute("PRAGMA secure_delete=ON")
        return db

    def prune(self):
        with closing(self.db()) as db:
            cutoff = int(time.time()) - 28*86400
            db.execute("""DELETE FROM reports WHERE created < ? OR id NOT IN
                        (SELECT id FROM reports ORDER BY id DESC LIMIT 10)""",
                       (cutoff,))
            db.execute("DELETE FROM settings WHERE key='form' AND NOT EXISTS(SELECT 1 FROM reports)")
            db.execute("DELETE FROM organized WHERE report NOT IN (SELECT id FROM reports)")

    def setting(self, key, fallback=None):
        with closing(self.db()) as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else fallback

    def set(self, key, value):
        with closing(self.db()) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))

    def info(self):
        self.prune()
        with closing(self.db()) as db:
            history = [dict(id=i, created=t, name=n, **json.loads(s)) for i,t,n,s in db.execute(
                "SELECT id,created,name,summary FROM reports ORDER BY id DESC")]
        return dict(connected=bool(self.setting("auth")), drive=bool(self.setting("drive")), dark=bool(self.setting("dark")),
                    downloads=bool(self.setting("drive") and self.setting("downloads")),
                    history=history, form=json.loads(self.setting("form", "{}")))

    def connect(self, raw, drive, *, downloads=False):
        if type(drive) is not bool or type(downloads) is not bool or (downloads and not drive):
            raise ValueError("Choose Drive access before enabling file downloads.")
        config = google_api.parse_credentials(raw) if raw else self.auth()['client']
        token = google_api.authorize(config, drive, downloads=downloads)
        sealed = protect(json.dumps(dict(client=config, refresh=token)).encode())
        with closing(self.db()) as db:
            db.execute("BEGIN")
            db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)",
                           [('auth', sealed), ('drive', drive), ('downloads', downloads)])
            self._clear_reports(db)
            db.commit()
        return self.info()

    def _clear_reports(self, db):
        self._batch_snapshot = None
        db.execute("DELETE FROM organized")
        db.execute("DELETE FROM reports")
        db.execute("DELETE FROM decisions")
        db.execute("DELETE FROM searches")
        discovery.clear_cache()
        db.execute("DELETE FROM settings WHERE key IN ('form','studioPrefs','studioFolders')")

    def clear(self, disconnect):
        with closing(self.db()) as db:
            db.execute("BEGIN")
            self._clear_reports(db)
            if disconnect:
                db.execute("DELETE FROM settings WHERE key IN ('auth','drive','downloads')")
            db.commit()
        return self.info()

    def auth(self):
        data = self.setting("auth")
        if not data:
            raise ValueError("Connect Google first, or use a pasted list and a local folder.")
        return json.loads(protect(data, decrypt=True))

    def token(self):
        auth = self.auth()
        return google_api.access_token(auth['client'], auth['refresh'])

    def preferences(self):
        with closing(self.db()) as db:
            return {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM searches")}

    def remember(self, body):
        track = discovery.track_info(body.get("track"))
        aliases = discovery.artist_aliases(body.get("aliases", []))
        query = discovery.terms(body.get("query"), allow_empty=True)
        artist_key, track_key = _preference_keys(track, keywords.describe(track))
        if aliases and not artist_key:
            raise ValueError("Identify an artist before saving aliases.")
        with closing(self.db()) as db, db:
            db.execute("BEGIN")
            for key, value in ((artist_key, aliases), (track_key, query)):
                if not key:
                    continue
                if value:
                    db.execute("INSERT OR REPLACE INTO searches VALUES (?,?)", (key, json.dumps(value)))
                else:
                    db.execute("DELETE FROM searches WHERE key=?", (key,))
        return _search_fields(track, {artist_key: aliases, track_key: query})

    def scan(self, form, demo=False):
        omissions = []
        if demo:
            tracks, files = sample()
            name = "Sunday mixtape"
            form = {}
        else:
            source, location = form.get("source"), form.get("library")
            if source not in ("public", "youtube", "text") or location not in ("local", "names", "drive"):
                raise ValueError("Choose a playlist and a music library.")
            linked, drive = source != "text", location == "drive"
            folder = form.get("folder", "").strip() if location != "names" else ""
            filenames = form.get("filenames", "") if location == "names" else ""
            if drive and not self.setting("drive"):
                raise ValueError("Choose your Google Drive folder in File Explorer or paste filenames.")
            urls = list(dict.fromkeys(form.get("link", "").split())) if linked else []
            if linked and not 1 <= len(urls) <= 20:
                raise ValueError("Add 1–20 playlist links, separated by spaces or new lines.")
            tracks = [] if linked else parse_list(form.get("text", ""))
            if source == "public":
                urls = list(dict.fromkeys(google_api._source_id(url) for url in urls))
            # Only a deliberately selected account source may trigger a token refresh.
            token = self.token() if source == "youtube" or drive else None
            if drive:
                files = google_api.drive_files(token, folder)
            elif location == "names":
                files = listed_files(filenames)
            else:
                files = local_files(folder)
            # A successfully enumerated, empty target is useful for starting a new
            # playlist collection. Incomplete scans and filename lists still fail.
            if not files and not (form.get("batch") is True and location != "names" and isinstance(files, MediaFiles)):
                raise ValueError("No supported media files found. Check your folder or filename list and try again. No tracks were marked missing.")
            for url in urls:
                items = public_playlist.playlist(url) if source == "public" else google_api.playlist(token, url)
                if isinstance(items, public_playlist.PlaylistTracks) and items.omitted != 0:
                    omissions.append(items.omitted)
                tracks.extend(items)
                if len(tracks) > 10000:
                    raise ValueError("Scan up to 10,000 tracks at a time. Choose fewer playlists.")
            name = form.get("name", "").strip()[:120] or (
                ("YouTube playlist" if len(urls) == 1 else f"{len(urls)} playlists") if linked else "Imported tracks")
            form = dict(name=name, source=source, library=location, folder=folder, filenames=filenames,
                        text="" if linked else form.get("text", ""),
                        link=form.get("link", "").strip() if linked else "")
        preferences = {} if demo else self.preferences()
        searches = [_search_fields(track, preferences) for track in tracks]
        # Keep saved aliases separate from the original track and decision keys.
        matches = matcher.match_tracks(
            (dict(track, artistAliases=search["aliases"]) for track, search in zip(tracks, searches)), files)
        rows = []
        for track, match in zip(tracks, matches, strict=True):
            key = digest(form.get('library'), form.get('folder'), track,
                         sorted(x['id'] for x in match['candidates']))
            rows.append(dict(**track, **match, key=key))
        info = dict(name=name, created=int(time.time()), fileCount=len(files), demo=demo, rows=rows)
        if omissions:
            count = sum(omissions) if None not in omissions else None
            amount = "1 unavailable track" if count == 1 else f"{count or 'some'} unavailable tracks"
            info["playlistNotice"] = f"YouTube hid {amount}. The totals include only visible entries."
        if form.get("library") == "drive":
            info["driveFolder"] = form["folder"]
        if isinstance(files, MediaFiles):
            info["subfolderCount"] = files.subfolder_count
            if form.get("library") == "local":
                info["localFolder"] = form["folder"]
        if demo:
            return self.with_searches(info, searches)
        with closing(self.db()) as db:
            result = self.apply(info, dict(db.execute("SELECT key,pick FROM decisions")))
            cursor = db.execute("INSERT INTO reports(created,name,summary,payload) VALUES (?,?,?,?)",
                                (info["created"], name, self.summary(result), json.dumps(info)))
            result["id"] = cursor.lastrowid
        self.set("form", json.dumps(form))
        self.prune()
        return self.with_searches(result, searches)

    @staticmethod
    def with_searches(report, searches):
        for row, fields in zip(report["rows"], searches, strict=True):
            row.update(fields)
        return report

    @staticmethod
    def summary(report):
        return json.dumps(dict(total=len(report['rows']),
                               missing=sum(r['status']=='missing' for r in report['rows'])))

    @staticmethod
    def apply(report, choices):
        report = dict(report, rows=[row.copy() for row in report['rows']])
        for row in report['rows']:
            pick = choices.get(row['key'])
            if pick == "missing" and row['candidates']:
                row.update(status='missing', reason="You rejected the suggested files.", manual=True)
            elif pick and any(f['id'] == pick for f in row['candidates']):
                row.update(status='found', reason="You confirmed this file.", manual=True,
                           candidates=[f for f in row['candidates'] if f['id'] == pick])
        return report

    def batch_row(self, report_id, index):
        """Read a scanned match, never a local copy substituted into a displayed report."""
        if type(report_id) is not int or not 0 < report_id < 2**63 or type(index) is not int or index < 0:
            raise ValueError("Choose a track from an existing scan.")
        with closing(self.db()) as db:
            # Writes are serialized by AppServer. Reuse one snapshot while processing
            # a queue, but honor removed reports and changed match decisions each time.
            if not db.execute("SELECT 1 FROM reports WHERE id=? AND created>=?",
                              (report_id, int(time.time()) - 28*86400)).fetchone():
                raise ValueError("This scan has expired. Check the playlist again.")
            if not self._batch_snapshot or self._batch_snapshot[0] != report_id:
                raw = db.execute("SELECT payload FROM reports WHERE id=?", (report_id,)).fetchone()
                self._batch_snapshot = (report_id, json.loads(raw[0]))
            report = self._batch_snapshot[1]
            if index >= len(report["rows"]):
                raise ValueError("Choose a track from this playlist.")
            row = report["rows"][index]
            choices = dict(db.execute("SELECT key,pick FROM decisions WHERE key=?", (row["key"],)))
            return self.apply({"rows": [row]}, choices)["rows"][0], "driveFolder" in report

    def record_copy(self, report_id, position, path):
        """Record only paths returned by a successful local export."""
        path = Path(path)
        stat = path.stat()
        with closing(self.db()) as db:
            db.execute("INSERT OR REPLACE INTO organized VALUES (?,?,?,?,?)",
                       (report_id, position, str(path), stat.st_size, stat.st_mtime_ns))

    @staticmethod
    def _include_copies(db, result, report_id):
        extra = set()
        for i, name, size, modified in db.execute(
                "SELECT position,path,size,modified FROM organized WHERE report=?", (report_id,)):
            path = Path(name)
            try:
                if not conversion._local(path) or not path.is_file():
                    continue
                stat = path.stat()
                if (stat.st_size, stat.st_mtime_ns) != (size, modified):
                    continue
            except OSError:
                continue
            if not 0 <= i < len(result["rows"]):
                continue
            row = result["rows"][i]
            row["organizedPath"] = name
            if not result.get("localFolder") or not path.is_relative_to(result["localFolder"]):
                extra.add(path)
            if row["status"] in ("missing", "review"):
                row.update(scanStatus=row["status"], status="found", reason="Needle verified the organized copy on this PC.",
                           candidates=[dict(id=digest(name.casefold()), path=name, name=path.name, url="")])
                row.pop("manual", None)
        result["fileCount"] += len(extra)

    def refresh(self, report_id, previous=None):
        """Refresh only the local inventory. Never refetch a playlist or open pasted paths."""
        with closing(self.db()) as db:
            stored = db.execute("SELECT payload FROM reports WHERE id=?", (report_id,)).fetchone()
            if not stored:
                raise ValueError("Reopen a recent scan or start a new one.")
            report = json.loads(stored[0])
            folder = report.get("localFolder")
            if not folder:
                return dict(report=self.report(report_id))
            root = Path(folder)
            if not conversion._local(root):
                raise ValueError("Select a local folder without links or junctions.")
            files = local_files(folder)
            stamps = []
            for file in files:
                stat = Path(file["path"]).stat()
                stamps.append((file["path"], stat.st_size, stat.st_mtime_ns))
            # A custom export destination can be outside the watched tree.
            for name, in db.execute("SELECT path FROM organized WHERE report=? ORDER BY position", (report_id,)):
                path = Path(name)
                if path.is_relative_to(root):
                    continue
                try:
                    if conversion._local(path) and path.is_file():
                        stat = path.stat()
                        stamps.append((name, stat.st_size, stat.st_mtime_ns))
                except OSError:
                    continue
            signature = digest(files.subfolder_count, stamps)
            if signature == previous:
                return dict(signature=signature)
            tracks = [{k: v for k, v in row.items() if k not in ("status", "reason", "candidates", "key")}
                      for row in report["rows"]]
            preferences = self.preferences()
            matches = matcher.match_tracks(
                (dict(t, artistAliases=_search_fields(t, preferences)["aliases"]) for t in tracks), files)
            rows = []
            for track, match in zip(tracks, matches, strict=True):
                key = digest("local", folder, track, sorted(c["id"] for c in match["candidates"]))
                rows.append(dict(**track, **match, key=key))
            report.update(rows=rows, fileCount=len(files), subfolderCount=files.subfolder_count)
            db.execute("UPDATE reports SET payload=? WHERE id=?", (json.dumps(report), report_id))
            self._batch_snapshot = None
        return dict(signature=signature, report=self.report(report_id))

    def report(self, report_id, decision=None):
        self.prune()
        with closing(self.db()) as db:
            saved = db.execute("SELECT payload FROM reports WHERE id=?", (report_id,)).fetchone()
            if not saved:
                raise ValueError("This scan is no longer in history. Run a new scan.")
            report = json.loads(saved[0])
            if decision:
                key, pick = decision['key'], decision['pick']
                row = next((r for r in report["rows"] if r["key"] == key), None)
                if not row or not row["candidates"] or (pick not in ('missing', 'reset') and
                                                       pick not in [f['id'] for f in row['candidates']]):
                    raise ValueError("The selection has changed. Reopen the scan.")
                if pick == 'reset':
                    db.execute("DELETE FROM decisions WHERE key=?", (key,))
                else:
                    db.execute("INSERT OR REPLACE INTO decisions VALUES (?, ?)", (key, pick))
            choices = dict(db.execute("SELECT key,pick FROM decisions"))
            if decision:
                # Keep counts in older scans in sync with the shared manual choices.
                for other_id, payload in db.execute(
                        "SELECT id,payload FROM reports WHERE id<>? AND instr(payload,?)>0", (report_id, key)):
                    other = self.apply(json.loads(payload), choices)
                    db.execute("UPDATE reports SET summary=? WHERE id=?", (self.summary(other), other_id))
            result = self.apply(report, choices)
            self._include_copies(db, result, report_id)
            result['id'] = report_id
            db.execute("UPDATE reports SET summary=? WHERE id=?", (self.summary(result), report_id))
        preferences = self.preferences()
        return self.with_searches(result, (_search_fields(row, preferences) for row in result["rows"]))
