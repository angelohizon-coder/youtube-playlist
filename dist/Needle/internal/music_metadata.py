"""Build music tags and local relative filenames without opening any files."""

from datetime import date, datetime
from pathlib import Path
import re
import unicodedata

import keywords


_FIELDS = {key: key for key in (
    "title", "artist", "album", "date", "track", "disc", "genre", "composer", "comment", "copyright",
    "isrc", "publisher", "lyricist", "language", "performer", "conductor", "arranger", "producer"
)}
_FIELDS.update(albumartist="album_artist", tracknumber="track", discnumber="disc",
               year="date", releasedate="date", label="publisher", catalognumber="catalog_number",
               musicbrainztrackid="musicbrainz_trackid", musicbrainzrecordingid="musicbrainz_trackid",
               musicbrainzalbumid="musicbrainz_albumid", musicbrainzreleaseid="musicbrainz_albumid")
_MBID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}")
EDITABLE = frozenset(_FIELDS.values())
DEFAULT_TEMPLATE = "{artist}/{album}/{number} - {artist} - {title}"
_TOKEN = re.compile(r"\{([a-z_]+)\}")
_TOKENS = EDITABLE | {"number", "year"}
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
        if field == "language" and value.casefold() == "und":
            continue
        if field == "date":
            value = _date(value)
        elif field in ("disc", "track"):
            number = _NUMBER.fullmatch(value)
            if not number or not int(number[1]) or (number[2] and int(number[2]) < int(number[1])):
                continue
            value = value.replace(" ", "")
        elif field.startswith("musicbrainz_"):
            value = value.lower()
            if not _MBID.fullmatch(value) or not value.strip("0-"):
                continue
        elif field == "isrc":
            value = value.upper().replace("-", "").replace(" ", "")
            if not _ISRC.fullmatch(value):
                continue
        if value:
            result.setdefault(field, value)
    return result


def validate_overrides(raw: dict | None) -> dict[str, str]:
    """Explicit blank fields clear a tag. Reject typos instead of silently dropping edits."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.keys() - EDITABLE:
        raise ValueError("Choose recognized music tag fields.")
    edits = {}
    for key, value in raw.items():
        if not isinstance(value, str) or len(value) > 512 or _CONTROLS.search(value):
            raise ValueError(f"Use one line of up to 512 characters for {key}.")
        if not value.strip() and key != "title":
            edits[key] = ""
        else:
            checked = valid_fields({key: value})
            if key not in checked:
                raise ValueError(f"Enter a valid {key.replace('_', ' ')}.")
            edits.update(checked)
    return edits


def tags_for(track: dict, embedded: dict | None = None, catalog: dict | None = None,
             overrides: dict | None = None) -> dict[str, str]:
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
            for key in ("date", "track", "disc", "album_artist", "musicbrainz_albumid", "publisher", "catalog_number"):
                source.pop(key, None)
        for key, value in source.items():
            tags.setdefault(key, value)

    video = track.get("videoId")
    if isinstance(video, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        tags["purl"] = "https://www.youtube.com/watch?v=" + video
    for key, value in validate_overrides(overrides).items():
        if value:
            tags[key] = value
        else:
            tags.pop(key, None)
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


def validate_template(template: str) -> str:
    """Allow only literal path parts and known tokens. No expression evaluation."""
    if not isinstance(template, str) or len(template) > 256 or _CONTROLS.search(template):
        raise ValueError("Use one line of up to 256 characters for the naming template.")
    value = template.strip().replace("\\", "/")
    if not value:
        return ""
    pattern = value.removesuffix("{ext}").removesuffix(".") if value.endswith("{ext}") else value
    parts = pattern.split("/")
    if len(parts) > 6 or any(not part.strip(" .") for part in parts) or re.search(r'[<>:"|?*]', pattern):
        raise ValueError("Use a relative naming template with up to five folders and a filename.")
    if (set(_TOKEN.findall(pattern)) - _TOKENS or re.search(r"[{}]", _TOKEN.sub("", pattern))
            or not _TOKEN.search(parts[-1])):
        raise ValueError("Use known {tag} names and include at least one tag in the filename.")
    return value


def _render(pattern, values):
    # Do not process user-supplied tag values as template syntax. Drop empty
    # bracketed fields and their adjacent separators when metadata is absent.
    result, start, present = "", 0, False
    for token in re.finditer(r"(\[|\()?\{([a-z_]+)\}(\]|\))?", pattern):
        left, key, right = token.groups()
        literal = pattern[start:token.start()]
        value = values.get(key)
        if value:
            result += literal + (left or "") + value + (right or "")
            present = True
        else:
            result += re.sub(r"[\s_.–—-]+$", "", literal)
        start = token.end()
    if not present and _TOKEN.search(pattern):
        return ""
    return (result + pattern[start:]).strip(" _-–—")


def relative_path(tags: dict, extension: str, template: str = "", year: bool = False) -> Path:
    """Create a safe relative name. The caller chooses the root and checks for collisions."""
    ext = extension.removeprefix(".").lower() if isinstance(extension, str) else ""
    if ext not in _EXTENSIONS:
        raise ValueError("Choose a supported music file extension.")
    fields = valid_fields(tags)
    if "title" not in fields:
        raise ValueError("Enter a title for the recording.")
    artist = fields.get("artist")
    template = validate_template(template)
    if type(year) is not bool:
        raise ValueError("Choose whether to include the album year.")
    fields["year"] = fields.get("date", "")[:4]
    album_folder = fields.get("album", "")
    if year and fields["year"] and album_folder and "{year}" not in template.rpartition("/")[0]:
        album_folder = f'[{fields["year"]}] {album_folder}'
    track = int(fields["track"].split("/")[0]) if "track" in fields else None
    disc = int(fields["disc"].split("/")[0]) if "disc" in fields else None
    number = f"{track:02}" if track else ""
    if disc:
        number = f"{disc}-{number}" if number else f"Disc {disc}"
    title = fields["title"]
    if artist:
        # Some embedded titles already include the artist. Keep the original
        # display tag and remove only an explicit matching prefix in the path.
        title = re.sub(r"^" + re.escape(artist) + r"(?:\s+-\s+|\s*[–—]\s*)(?=\S)", "", title, flags=re.I)
    if not template or template == DEFAULT_TEMPLATE:
        folders = [_component(part, 44) for part in (artist or fields.get("album_artist"), album_folder)
                   if part]
        stem = " - ".join(part for part in (number, _component(artist, 32) if artist else "", title) if part)
    else:
        parts = template.removesuffix("{ext}").removesuffix(".").split("/")
        fields.update(number=number, disc=str(disc) if disc else "", track=f"{track:02}" if track else "")
        if "{artist}" in parts[-1]:
            fields["title"] = title
        limit = min(44, 95 // max(1, len(parts) - 1))
        folder_fields = dict(fields, album=album_folder)
        folders = [_component(part, limit) for p in parts[:-1] if (part := _render(p, folder_fields))]
        stem = _render(parts[-1], fields)
        if not stem:
            raise ValueError("No available tags for the filename. Try including {title}.")
    # Leave room for the chosen destination directory on Windows.
    budget = 180 - sum(_units(part) + 1 for part in folders) - len(ext) - 1
    return Path(*folders, _component(stem, budget) + "." + ext)
