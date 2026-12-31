"""Build music tags and local relative filenames without opening any files."""

from datetime import date, datetime
from pathlib import Path
import re
import unicodedata

import keywords


_FIELDS = {key: key for key in (
    "title", "artist", "album", "date", "track", "disc", "genre", "composer", "comment", "copyright"
)}
_FIELDS.update(albumartist="album_artist", tracknumber="track", discnumber="disc",
               year="date", releasedate="date")
_NUMBER = re.compile(r"([0-9]{1,4})(?:\s*/\s*([0-9]{1,4}))?")
_EXTENSIONS = {"mp3", "m4a", "flac", "opus", "ogg"}
_DEVICE = re.compile(r"con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³]", re.I)
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")


def _text(value):
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFC", _CONTROLS.sub(" ", value))
    return " ".join(value.split())[:512].rstrip()


def _date(value):
    # Validate at the supplied precision. Never manufacture a month or day.
    if re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
        try:
            date(*map(int, (value.split("-") + ["1", "1"])[:3]))
            return value
        except ValueError:
            return ""
    if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]", value):
        try:
            return datetime.fromisoformat(value).date().isoformat()
        except ValueError:
            pass
    return ""


def valid_fields(raw: dict | None) -> dict[str, str]:
    """Normalize recognized tag names and skip missing or malformed fields."""
    result = {}
    for key, value in (raw or {}).items():
        field = _FIELDS.get(re.sub(r"[\s_-]", "", key.casefold())) if isinstance(key, str) else None
        if not field:
            continue
        if field in ("date", "disc", "track") and type(value) is int and 0 < value <= 9999:
            value = str(value)
        value = _text(value)
        if not value or value.casefold() in ("<unknown>", "unknown " + field.replace("_", " ")):
            continue
        if field in ("artist", "album", "album_artist") and value.casefold() == "unknown":
            continue
        if field == "date":
            value = _date(value)
        elif field in ("disc", "track"):
            number = _NUMBER.fullmatch(value)
            if not number or not int(number[1]) or (number[2] and int(number[2]) < int(number[1])):
                continue
            value = value.replace(" ", "")
        if value:
            result.setdefault(field, value)
    return result


def tags_for(track: dict, embedded: dict | None = None, catalog: dict | None = None) -> dict[str, str]:
    """Keep existing tags, then fill gaps from the playlist and a confirmed catalog match."""
    tags = valid_fields(embedded)
    playlist = valid_fields(track)
    # A regular upload channel, even one labelled "Official", is not a credit.
    channel = _text(track.get("channel"))
    if not re.search(r"(?:-\s*topic|VEVO| official artist channel|公式チャンネル)$", channel, re.I):
        channel = ""
    song = keywords.describe({**playlist, "channel": channel})
    if song["title"]:
        playlist["title"] = _text(song["title"])
    if "artist" not in playlist:
        playlist.update(valid_fields({"artist": song["artist"]}))

    for source in (playlist, valid_fields(catalog)):
        # A recording can be on multiple releases with different dates and numbering.
        if tags.get("album") and source.get("album") and (
                keywords.normalize(tags["album"]) != keywords.normalize(source["album"])):
            for key in ("date", "track", "disc", "album_artist"):
                source.pop(key, None)
        for key, value in source.items():
            tags.setdefault(key, value)

    video = track.get("videoId")
    if isinstance(video, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        tags["purl"] = "https://www.youtube.com/watch?v=" + video
    return tags


def _units(value):
    return len(value.encode("utf-16-le")) // 2


def _component(value, limit):
    value = re.sub(r'[<>:"/\\|?*]+', "_", value).strip(" .") or "_"
    if _DEVICE.fullmatch(value.partition(".")[0].rstrip()):
        value = "_" + value
    if _units(value) <= limit:
        return value
    # Keep both the beginning of the name and edition information at the end.
    data = value.encode("utf-16-le")
    end = limit // 3
    head = data[:2 * (limit - end - 1)].decode("utf-16-le", errors="ignore")
    tail = data[-2 * end:].decode("utf-16-le", errors="ignore")
    return head.rstrip() + "…" + tail.lstrip()


def relative_path(tags: dict, extension: str) -> Path:
    """Create a safe relative name. The caller chooses the root and checks for collisions."""
    ext = extension.removeprefix(".").lower() if isinstance(extension, str) else ""
    if ext not in _EXTENSIONS:
        raise ValueError("Choose a supported music file extension.")
    fields = valid_fields(tags)
    if "title" not in fields:
        raise ValueError("Enter a title for the recording.")
    artist = fields.get("artist")
    folders = [_component(part, 44) for part in (artist or fields.get("album_artist"), fields.get("album"))
               if part]
    track = int(fields["track"].split("/")[0]) if "track" in fields else None
    disc = int(fields["disc"].split("/")[0]) if "disc" in fields else None
    number = f"{track:02}" if track else ""
    if disc:
        number = f"{disc}-{number}" if number else f"Disc {disc}"
    prefix = [part for part in (number, _component(artist, 32) if artist else "") if part]
    # Leave room for the chosen destination directory on Windows.
    budget = 180 - sum(_units(part) + 1 for part in folders) - len(ext) - 1
    title = fields["title"]
    if artist:
        # Some embedded titles already include the artist. Keep the original
        # display tag and remove only an explicit matching prefix in the path.
        title = re.sub(r"^" + re.escape(artist) + r"(?:\s+-\s+|\s*[–—]\s*)(?=\S)", "", title, flags=re.I)
    stem = " - ".join([*prefix, title])
    return Path(*folders, _component(stem, budget) + "." + ext)
