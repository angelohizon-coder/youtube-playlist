"""A local, user-authorized library workspace. Media requests use opaque IDs."""
from collections import defaultdict
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile

import analysis
import conversion
import enrichment
import google_api
from library import local_files, protect
import matcher
import music_metadata
import organizer


DEFAULTS = dict(format="best", template="", year=False, gain=False, remember=False, layout="list")


def preferences(raw):
    if not isinstance(raw, dict) or set(raw) - set(DEFAULTS):
        raise ValueError("Check the organizer settings.")
    prefs = DEFAULTS | raw
    if (prefs["format"] not in ("best", "flac", "mp3") or prefs["layout"] not in ("list", "compact", "grid")
            or any(type(prefs[k]) is not bool for k in ("year", "gain", "remember"))):
        raise ValueError("Check the audio format and layout.")
    prefs["template"] = music_metadata.validate_template(prefs["template"])
    return prefs


def _choose(kind, initial=None):
    import tkinter as tk
    from tkinter import filedialog
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if kind == "file":
            return filedialog.askopenfilename(parent=root, title="Choose a recording for this track",
                filetypes=[("Audio and video", tuple("*" + ext for ext in conversion._INPUT))])
        if kind == "ffmpeg":
            return filedialog.askopenfilename(parent=root, title="Choose a trusted ffmpeg.exe",
                                               filetypes=[("FFmpeg", "ffmpeg.exe")])
        name = "Choose your local recordings" if kind == "source" else "Save organized copies in this folder"
        options = {"initialdir": str(initial)} if initial and conversion._local(initial) else {}
        return filedialog.askdirectory(parent=root, title=name, mustexist=True, **options)
    except tk.TclError as exc:
        raise ValueError("The Windows file picker could not open.") from exc
    finally:
        if root is not None:
            root.destroy()


def _stamp(path):
    if not conversion._local(path) or not path.is_file():
        raise ValueError("This file is no longer available on a local drive. Reload the folder.")
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def _granted_file(root, files, key):
    if not isinstance(key, str) or key not in files:
        raise ValueError("Select a file from this folder.")
    item = files[key]
    path = Path(item["path"])
    if not path.is_relative_to(root) or _stamp(path) != (item["size"], item["modified"]):
        raise ValueError("This recording changed. Reload the folder before continuing.")
    return path


def _public_audio(audio):
    return {k: v for k, v in audio.items() if k != "fingerprint"}


def _index(body, maximum):
    value = body.get("index")
    if type(value) is not int or not 0 <= value < maximum:
        raise ValueError("Select a playlist track.")
    return value


class Studio:
    def __init__(self, lib):
        self.lib = lib
        self.source = self.output = None
        self.session = self.report = None
        self.files = {}
        self.stats = {}
        self._picks = []
        self._primary = None
        self.prefs = preferences(json.loads(lib.setting("studioPrefs", "{}")))
        stored = lib.setting("studioFolders")
        if self.prefs["remember"] and stored:
            try:
                folders = json.loads(protect(stored, decrypt=True))
                for key in ("source", "output"):
                    if folders.get(key):
                        setattr(self, key, organizer._directory(Path(folders[key])))
            except (OSError, ValueError):
                self.source = self.output = None

    def config(self):
        return dict(prefs=self.prefs, source=str(self.source or ""), output=str(self.output or ""),
                    ffmpeg=bool(conversion._ffmpeg()))

    def _persist(self):
        self.lib.set("studioPrefs", json.dumps(self.prefs))
        if self.prefs["remember"]:
            folders = dict(source=str(self.source or ""), output=str(self.output or ""))
            self.lib.set("studioFolders", protect(json.dumps(folders).encode()))
        else:
            self.lib.set("studioFolders", None)

    def grant(self, folder):
        """Called only after a successful native picker, never with a submitted text path."""
        selected = organizer._directory(Path(folder))
        if self.source != selected:
            self.source = selected
            self.session = None
            self.files.clear()
            self.stats.clear()
            self._picks.clear()

    def _open(self, report_id, *, batch=False):
        if not batch or (self._primary and self._primary["id"] != report_id):
            self._primary = None
        if not self.source:
            raise ValueError("Choose your recordings folder in Windows first.")
        report = self.lib.report(report_id)
        root = organizer._directory(self.source)
        items = local_files(root)
        files = {}
        for item in items:
            path = Path(item["path"])
            if path.suffix.lower() not in conversion._INPUT:
                continue
            size, modified = _stamp(path)
            files[item["id"]] = dict(item, relative=str(path.relative_to(root)), size=size, modified=modified)
        self.stats = {key: value for key, value in self.stats.items() if key in files and key in self.files
                      and all(files[key][k] == self.files[key][k] for k in ("size", "modified"))}
        self.files, self.report = files, report
        self.session = secrets.token_urlsafe(20)
        if batch and report.get("localFolder") and root == Path(report["localFolder"]):
            # Keep a second grant only for the checked folder's confirmed recordings.
            confirmed = {row["candidates"][0]["id"] for row in report["rows"]
                         if row["status"] == "found" and len(row["candidates"]) == 1}
            self._primary = dict(id=report_id, session=self.session, root=root,
                                 files={key: files[key] for key in confirmed if key in files})
        return dict(session=self.session, files=[dict(id=key, name=f["name"], relative=f["relative"],
                    size=f["size"], stats=_public_audio(self.stats[key]) if key in self.stats else None)
                    for key, f in files.items()], subfolders=items.subfolder_count, **self._matches())

    def _matches(self):
        rows = self.report["rows"]
        indexed = []
        for key, item in self.files.items():
            data = self.stats.get(key)
            indexed.append(dict(item, tags=data["tags"], durationSeconds=data["duration"]) if data else item)
        tracks = [dict(t, artistAliases=t.get("aliases", [])) for t in rows]
        matches = matcher.match_tracks(tracks, indexed)
        duplicates = self._duplicates()
        similar = defaultdict(list)
        for pair in duplicates["pairs"]:
            similar[pair["first"]].append(pair["second"])
            similar[pair["second"]].append(pair["first"])
        result = []
        for row, match in zip(rows, matches, strict=True):
            ids = [f["id"] for f in match["candidates"]]
            pick = ""
            reason = match["reason"]
            tags = music_metadata.tags_for(row)
            if row.get("manual") and row["status"] == "found" and row["candidates"][0]["id"] in self.files:
                pick = row["candidates"][0]["id"]
                ids = [pick] + [k for k in ids if k != pick]
                reason = "Previously confirmed in this scan."
            elif row.get("manual") and row["status"] == "missing":
                reason = "Previously rejected. Choose a file to override."
            elif match["status"] == "found" and (tags.get("artist") or
                    (row.get("videoId") and row["videoId"] in self.files[ids[0]]["name"])):
                pick = ids[0]
            elif match["status"] == "found":
                reason = "Title only. Check the recording before choosing it."
            # Only suggest acoustic neighbors. Never use similarity alone to authorize a copy.
            neighbors = [key for key in similar.get(pick, []) if key not in ids]
            if neighbors:
                ids.extend(neighbors)
                reason += " Similar recordings are included for comparison."
            result.append(dict(pick=pick, ids=ids, reason=reason, tags=tags))
        self._picks = [match["pick"] for match in result]
        return dict(matches=result, duplicates=duplicates)

    def _duplicates(self):
        """Compare in duration order. Keep acoustic similarities separate from certain matches."""
        groups = defaultdict(list)
        for key, st in self.stats.items():
            if st.get("fingerprint") and st.get("duration"):
                groups[int(st["duration"] // 4)].append(key)
        pairs = []
        comparisons = 0
        for bucket, keys in groups.items():
            for i, key in enumerate(keys):
                for other in keys[:i] + groups.get(bucket - 1, []):
                    comparisons += 1
                    if comparisons > 60000 or len(pairs) >= 500:
                        return dict(pairs=pairs, limited=True)
                    a, b = self.stats[key], self.stats[other]
                    confidence = analysis.similarity(a, b)
                    if confidence >= .75:
                        best = key if a["score"] > b["score"] else other if b["score"] > a["score"] else ""
                        pairs.append(dict(first=key, second=other, confidence=round(confidence, 3), best=best))
        return dict(pairs=pairs, limited=False)

    def _file(self, key):
        return _granted_file(self.source, self.files, key)

    def _batch_local(self, body, row):
        index, key, session = body["index"], body["file"], body["session"]
        active = self.session and self.session == session and self.report["id"] == body["id"]
        if active:
            if index >= len(self._picks) or self.report["rows"][index]["key"] != row["key"]:
                raise ValueError("The scan changed. Reload the folder.")
            path = self._file(key)
        elif self._primary and session == self._primary["session"] and body["id"] == self._primary["id"]:
            path = _granted_file(self._primary["root"], self._primary["files"], key)
        else:
            raise ValueError("This folder session changed. Reload the folder.")
        matched = (row["status"] == "found" and len(row["candidates"]) == 1
                   and row["candidates"][0]["id"] == key and row["candidates"][0]["path"] == str(path))
        # A separate recordings folder may have a strong match for a missing or Drive row.
        if not matched and (not active or row.get("manual") or self._picks[index] != key):
            raise ValueError("Choose a matching recording or select a single file in Windows.")
        return path

    def _batch_drive(self, row, is_drive, stack):
        if not is_drive or not self.lib.setting("drive") or not self.lib.setting("downloads"):
            raise ValueError("Connect Google Drive with file access and scan your Drive recordings first.")
        if row["status"] != "found" or len(row["candidates"]) != 1:
            raise ValueError("Confirm a single Google Drive recording before converting this track.")
        candidate = row["candidates"][0]
        key = candidate.get("id")
        if (not isinstance(key, str) or not google_api._ID.fullmatch(key)
                or candidate.get("url") != f"https://drive.google.com/file/d/{key}/view"):
            raise ValueError("Select a recording from a Google Drive scan.")
        suffix = Path(candidate["name"]).suffix.lower()
        if suffix not in conversion._INPUT:
            raise ValueError("Choose a supported audio or video recording.")
        # Neither a Drive filename nor a client-supplied path can name the temporary file.
        root = organizer._directory(Path(tempfile.gettempdir()))
        directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="needle-drive-", dir=root))
        path = organizer._directory(Path(directory)) / ("source" + suffix)
        version = candidate.get("version")
        options = {"expected_version": version} if version else {}
        google_api.download_file(self.lib.token(), key, path, **options)
        conversion._check_source(path)
        return path

    def _batch_save(self, body):
        """Convert one current scan row. The caller can only echo existing grants."""
        if not isinstance(body, dict):
            raise ValueError("Choose a playlist track.")
        mode = body.get("mode")
        fields = {"id", "index", "mode", "format", "output"}
        if mode == "local":
            fields.update(("session", "file"))
        if (set(body) != fields or mode not in ("drive", "local", "pick")
                or body["format"] not in ("best", "mp3", "flac")):
            raise ValueError("Choose a recording and a supported output format.")
        if not self.output or body["output"] != str(self.output):
            raise ValueError("The destination changed. Choose the output folder again.")
        organizer._directory(self.output)
        row, is_drive = self.lib.batch_row(body["id"], body["index"])
        if self._primary and self._primary["id"] != body["id"]:
            self._primary = None
        if row["status"] == "unavailable" or row.get("unavailable"):
            raise ValueError("This track is unavailable.")
        ffmpeg = conversion._ffmpeg()
        if not ffmpeg:
            raise ValueError("Select a trusted ffmpeg.exe to use the audio tools.")
        with ExitStack() as stack:
            if mode == "drive":
                path = self._batch_drive(row, is_drive, stack)
            elif mode == "local":
                path = self._batch_local(body, row)
            else:
                selected = _choose("file")
                if not selected:
                    return {}
                path = Path(selected)
                conversion._check_source(path)
            job = dict(index=body["index"], prefs=self.prefs | {"format": body["format"]})
            return self._export(job, ffmpeg, path, body["id"], row)

    def _export(self, body, ffmpeg, path, report_id, row):
        index = body["index"]
        if row["status"] == "unavailable":
            raise ValueError("This track is unavailable.")
        overrides = music_metadata.validate_overrides(body.get("edits", {}))
        prefs = preferences(body.get("prefs", self.prefs))
        preview = body.get("preview") is True
        audio = conversion.probe(ffmpeg, path)
        warnings = []
        lookup = body.get("enrich") is True
        catalog = {}
        if lookup:
            try:
                catalog = enrichment.musicbrainz(row)
                if not catalog:
                    warnings.append("No unique MusicBrainz release.")
            except (OSError, ValueError) as exc:
                warnings.append(str(exc))
        tags = music_metadata.tags_for(row, audio["tags"], catalog, overrides)
        fmt = prefs["format"]
        ext = conversion.best_format(audio["codec"]) if fmt == "best" else fmt
        relative = music_metadata.relative_path(tags, ext, prefs["template"], prefs["year"])
        result = dict(relative=str(relative), format=ext, tags=tags, warning=" ".join(warnings))
        if preview:
            return result
        if not self.output:
            raise ValueError("Choose a destination for the organized copies.")
        destination = organizer._output(organizer._directory(self.output), relative)
        if destination == path:
            raise ValueError("Choose a separate folder for the new copy.")
        # An explicit clear must also remove that tag from the source metadata.
        values = tags | {key: None for key, value in overrides.items() if not value}
        conversion.write_audio(ffmpeg, path, destination, fmt, audio, values, replaygain=prefs["gain"])
        try:
            self.lib.record_copy(report_id, index, destination)
        except (OSError, ValueError, sqlite3.Error):
            warnings.append("Saved the copy. Rescan to refresh this track.")
        if body.get("artwork") is True:
            release = catalog.get("musicbrainz_albumid")
            pattern = prefs["template"] or music_metadata.DEFAULT_TEMPLATE
            if (not release or not tags.get("album") or tags.get("album") != catalog.get("album")
                    or release != tags.get("musicbrainz_albumid") or "{album}" not in pattern.rpartition("/")[0]
                    or destination.parent == self.output):
                warnings.append("Cover skipped. A matching release and an album folder are required.")
            else:
                try:
                    result["cover"] = enrichment.save_cover(destination.parent, release)
                    if not result["cover"]:
                        warnings.append("Cover unavailable or already present.")
                except (ValueError, OSError):
                    warnings.append("Could not save this album cover.")
        return dict(result, path=str(destination), warning=" ".join(warnings))

    def run(self, action, body):
        if action == "studioConfig":
            return self.config()
        if action == "studioPrefs":
            self.prefs = preferences(body.get("prefs"))
            self._persist()
            return self.config()
        if action == "studioChoose":
            kind = body.get("kind")
            if kind not in ("source", "output", "ffmpeg"):
                raise ValueError("Choose a folder or FFmpeg.")
            if kind == "ffmpeg":
                conversion._ffmpeg(lambda: _choose(kind))
            else:
                initial = getattr(self, kind)
                if not initial and kind == "source":
                    hint = self.lib.report(body["id"]).get("localFolder")
                    initial = Path(hint) if hint else None
                chosen = _choose(kind, initial)
                if chosen:
                    if kind == "source":
                        self.grant(chosen)
                    else:
                        self.output = organizer._directory(Path(chosen))
                    self._persist()
                return dict(self.config(), chosen=bool(chosen))
            return self.config()
        if action == "studioOpen":
            return self._open(body.get("id"), batch=body.get("batch") is True)
        if action == "studioBatchSave":
            return self._batch_save(body)
        if not self.session or body.get("session") != self.session:
            raise ValueError("This folder session changed. Reload the folder.")
        if action == "studioMatches":
            return self._matches()
        if action == "studioTags":
            track = self.report["rows"][_index(body, len(self.report["rows"]))]
            provider = body.get("provider")
            if provider == "musicbrainz":
                return dict(tags=enrichment.musicbrainz(track))
            if provider == "discogs":
                release = body.get("value")
                return dict(tags=enrichment.discogs(track, release), url=enrichment.discogs_url(release))
            if provider == "vgmdb":
                return dict(tags=enrichment.vgmdb(body.get("value")))
            raise ValueError("Choose a supported catalog.")
        key = body.get("file")
        source = self._file(key)
        ffmpeg = conversion._ffmpeg()
        if not ffmpeg:
            raise ValueError("Select a trusted ffmpeg.exe to use the audio tools.")
        if action == "studioAnalyze":
            data = analysis.analyze(ffmpeg, source)
            self._file(key)
            self.stats[key] = data
            return _public_audio(data)
        if action == "studioPlay":
            return analysis.preview(ffmpeg, source)
        if action == "studioCover":
            return analysis.thumbnail(ffmpeg, source)
        if action == "studioIdentify":
            return analysis.identify(ffmpeg, source, body.get("key", ""), body.get("userKey", ""))
        if action == "studioWrite":
            rows = self.report["rows"]
            return self._export(body, ffmpeg, source, self.report["id"], rows[_index(body, len(rows))])
        raise ValueError("Unknown library action.")
