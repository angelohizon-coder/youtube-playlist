"""Organize a selected local recording using playlist and catalog metadata."""
from pathlib import Path
import re
import secrets

import catalogs
import conversion
import discovery
import keywords
from library import local_files
import matcher
import music_metadata
import youtube_search


_EXTRA = music_metadata.EDITABLE - {"title", "artist", "album"}
_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
_LINK_FIELDS = {"title", "artist", "album"}


def track_info(raw):
    track = discovery.track_info(raw)
    if duration := keywords.duration_seconds(raw.get("durationSeconds")):
        track["durationSeconds"] = duration
    for key in _EXTRA:
        if key in raw:
            track[key] = discovery.terms(raw[key], allow_empty=True)
    vid = raw.get("videoId", "")
    if not isinstance(vid, str) or (vid and not _VIDEO.fullmatch(vid)):
        raise ValueError("Check the YouTube video ID.")
    track["videoId"] = vid
    return track


def _directory(folder):
    if not conversion._local(folder) or not folder.is_dir():
        raise ValueError("Choose an existing folder on a local drive without links or junctions.")
    return folder


def _match(folder, track):
    files = [f for f in local_files(_directory(folder)) if Path(f["name"]).suffix.lower() in conversion._INPUT]
    tags = music_metadata.tags_for(track)
    # Only a complete ID or a single strong artist + title match can select a file.
    # An uploader, a similar spelling, or a title on its own is insufficient.
    needle = dict(title=tags.get("title", ""), artist=tags.get("artist", ""), videoId=track["videoId"])
    if not needle["artist"]:
        needle["title"] = ""
    match, = matcher.match_tracks([needle], files, exact_only=True)
    if match["status"] == "duplicate":
        raise ValueError("Several local recordings match. Choose a single file to select the right version.")
    if match["status"] != "found":
        raise ValueError("No exact local match by video ID or artist and title. Choose a single file or another folder.")
    return Path(match["candidates"][0]["path"])


def _choose(mode, track):
    """Only a native picker can grant access to a source and destination."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as exc:
        raise ValueError("The Windows file picker is unavailable. Reinstall Needle with its runtime.") from exc
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = None
        if mode == "folder":
            name = filedialog.askdirectory(parent=root, mustexist=True, title="Search this folder and all subfolders for your recording")
            if not name:
                return
            folder = Path(name)
            source = _match(folder, track)
        else:
            name = filedialog.askopenfilename(parent=root, title="Choose your audio or video file",
                filetypes=[("Audio and video", tuple("*" + ext for ext in conversion._INPUT))])
            if not name:
                return
            source = Path(name)
            if not conversion._local(source) or source.suffix.lower() not in conversion._INPUT or not source.is_file():
                raise ValueError("Choose a supported audio or video file on a local drive.")
        ffmpeg = conversion._ffmpeg(lambda: filedialog.askopenfilename(
            parent=root, title="Choose a trusted copy of ffmpeg.exe to run",
            filetypes=[("FFmpeg executable", "ffmpeg.exe")]))
        if not ffmpeg:
            return
        name = filedialog.askdirectory(parent=root, mustexist=True,
                                       title="Save organized music from " + source.name[:80] + " in this folder")
        if name:
            return ffmpeg, source, _directory(Path(name)), folder
    except tk.TclError as exc:
        raise ValueError("The Windows file picker could not open. Restart Needle and try again.") from exc
    finally:
        if root is not None:
            root.destroy()


def _output(folder, relative):
    destination = folder / relative
    if (not destination.is_relative_to(folder) or not conversion._local(destination)
            or len(str(destination).encode("utf-16-le")) // 2 >= 260):
        raise ValueError("Choose a shorter destination folder without links or junctions.")
    if destination.exists():
        raise ValueError("That organized file already exists. Choose another destination to keep both copies.")
    parent = folder
    for component in relative.parts[:-1]:
        parent /= component
        if not conversion._local(parent) or (parent.exists() and not parent.is_dir()):
            raise ValueError("Choose a different destination. An artist or album folder is blocked.")
        parent.mkdir(exist_ok=True)
        _directory(parent)
    return destination


def _link_tags(track, source, embedded, ext):
    """Explicit form fields win. Infer missing names from the selected file only."""
    supplied = {field: track[field] for field in _LINK_FIELDS if track.get(field)}
    tags = music_metadata.tags_for(track, embedded, overrides=supplied)
    if not tags.get("title") or not tags.get("artist"):
        video = track["videoId"]
        if video:
            token = re.escape(video)
            suffix = rf"(?:\[{token}\]|\({token}\)|(?:^|\s+|-){token})$"
        else:
            # Without a link, avoid stripping ordinary words such as "(Alternative)".
            token = r"(?=[A-Za-z0-9_-]*[0-9_-])[A-Za-z0-9_-]{11}"
            suffix = rf"(?:\[{token}\]|\({token}\)|(?<!\s)-{token})$"
        label = re.sub(suffix, "", source.stem)
        if label != source.stem:
            label = label.rstrip(" -–—")
        guess = keywords.describe({"title": label}) if label else {"title": video or source.stem, "artist": ""}
        if tags.get("artist") and keywords.normalize(tags["artist"]) == keywords.normalize(guess["title"]):
            guess = keywords.describe({"title": label, "artist": tags["artist"]})
        for field in ("artist", "title"):
            if guess[field]:
                tags.setdefault(field, guess[field])

    warning = ""
    # Standard M4A metadata can omit purl. Keep an existing comment alongside
    # the canonical source URL rather than replacing it with the link.
    url, note = tags.get("purl"), tags.get("comment", "")
    if ext == "m4a" and url and note and url not in note:
        space = 512 - len(url) - 1
        if len(note) > space:
            warning = "The copy's comment was shortened to fit the source link."
        tags["comment"] = note[:space].rstrip() + " " + url
    return tags, warning


class Organizer:
    """Keep one native folder selection in memory until cleared or the app exits."""

    def __init__(self):
        self.folders = None

    def info(self, track):
        return dict(tags=music_metadata.tags_for(track), folders=self.folders)

    def save(self, body):
        if set(body) - {"format", "track", "source", "session", "enrich"}:
            raise ValueError("Select your recording and destination in Windows.")
        return self._save(body, track_info(body.get("track")))

    def save_link(self, body: dict) -> dict:
        """Use a link only to identify and tag a local recording. No online lookup."""
        if not isinstance(body, dict) or set(body) - (_LINK_FIELDS | {"url", "format", "source", "session"}):
            raise ValueError("Select your recording and destination in Windows.")
        url = body.get("url", "")
        video = youtube_search.video_id(url)
        if not video and (body.get("source") != "file" or not isinstance(url, str) or url.strip() or len(url) > 4096):
            raise ValueError("Enter a YouTube video link, or choose a single file without a link.")
        fields = {}
        for field in _LINK_FIELDS:
            value = body.get(field, "")
            if not isinstance(value, str) or len(value) > 512:
                raise ValueError("Use up to 512 characters each for title, artist and album.")
            if value.strip():
                fields[field] = value
        track = dict(music_metadata.validate_overrides(fields), videoId=video)
        return self._save(body, track, standalone=True)

    def _save(self, body, track, *, standalone=False):
        mode, fmt = body.get("source"), body.get("format")
        if mode not in ("folder", "file", "reuse") or fmt not in ("best", "mp3", "flac"):
            raise ValueError("Choose a local source and an output format.")
        if mode == "reuse":
            if not self.folders or body.get("session") != self.folders["session"]:
                raise ValueError("The folder selection changed. Choose your folders again.")
            folder = Path(self.folders["source"])
            output = _directory(Path(self.folders["output"]))
            source = _match(folder, track)
            ffmpeg = conversion._ffmpeg()
            if not ffmpeg:
                raise ValueError("FFmpeg is no longer available. Choose your folders again.")
        else:
            selected = _choose(mode, track)
            if not selected:
                return {}
            ffmpeg, source, output, folder = selected

        audio = conversion.probe(ffmpeg, source)
        ext = conversion.best_format(audio["codec"]) if fmt == "best" else fmt
        warning = ""
        catalog = {}
        if not standalone and body.get("enrich") is True:
            # Never use embedded file tags, filenames or paths as online search terms.
            data, errors = discovery._parallel({"musicbrainz": lambda: catalogs.album_tags(track)})
            catalog = data.get("musicbrainz", {})
            if errors:
                warning = errors["musicbrainz"] + " Used the available local and playlist tags."
            elif not catalog:
                warning = "No unique album match on MusicBrainz. Used the available local and playlist tags."
        if standalone:
            tags, warning = _link_tags(track, source, audio["tags"], ext)
        else:
            tags = music_metadata.tags_for(track, audio["tags"], catalog)
        destination = _output(output, music_metadata.relative_path(tags, ext))
        conversion.write_audio(ffmpeg, source, destination, fmt, audio, tags)
        if mode == "folder":
            self.folders = dict(source=str(folder), output=str(output), session=secrets.token_urlsafe(16))
        return dict(path=str(destination), tags=tags, format=ext, codec=audio["codec"],
                    folders=self.folders, warning=warning)
