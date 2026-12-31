"""Optional catalog metadata and front cover for a confirmed music release."""

from datetime import datetime
from functools import lru_cache
import http.client
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import catalogs
import conversion
import keywords
from music_metadata import tags_for, valid_fields


def _items(items):
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _join(names):
    return "; ".join(dict.fromkeys(name.strip() for name in names if isinstance(name, str) and name.strip()))


def _genre(details):
    return _join(item.get("name") for item in _items(details.get("genres"))
                 if isinstance(item.get("count", 1), int) and item.get("count", 1) > 0)


def _isrc(codes):
    if not isinstance(codes, list):
        return ""
    values = {row["isrc"] for code in codes if "isrc" in (row := valid_fields({"isrc": code}))}
    return next(iter(values)) if len(values) == 1 else ""


_ROLES = {"composer": "composer", "lyricist": "lyricist", "producer": "producer",
          "instrument": "performer", "vocal": "performer", "performer": "performer",
          "conductor": "conductor", "arranger": "arranger"}


def _recording_fields(data):
    roles = {}
    relations = _items(data.get("relations"))
    works = [item["work"] for item in relations
             if item.get("type") == "performance" and isinstance(item.get("work"), dict)]
    if len(works) == 1:
        relations += _items(works[0].get("relations"))
    for relation in relations:
        key = _ROLES.get(relation.get("type"))
        if key and isinstance(relation.get("artist"), dict):
            roles.setdefault(key, []).append(relation["artist"].get("name"))
    return valid_fields({"isrc": _isrc(data.get("isrcs")), "genre": _genre(data),
                         **{key: _join(values) for key, values in roles.items()}})


def _release_fields(data):
    fields = {"genre": _genre(data), "date": data.get("date"), "album_artist": catalogs._credit(data)}
    labels = _items(data.get("label-info"))
    if len(labels) == 1:
        fields["catalog_number"] = labels[0].get("catalog-number")
        if isinstance(labels[0].get("label"), dict):
            fields["publisher"] = labels[0]["label"].get("name")
    return valid_fields(fields)


@lru_cache(maxsize=64)
def _mb_fields(kind, identifier):
    includes = {"recording": "artist-credits+isrcs+genres+artist-rels+work-rels+work-level-rels",
                "release": "artist-credits+labels+genres"}
    path = f"/ws/2/{kind}/{identifier}?inc={includes[kind]}&fmt=json"
    try:
        data = catalogs._fetch("musicbrainz", path)
        if data.get("id") != identifier:
            raise ValueError("MusicBrainz returned a different ID.")
        return _recording_fields(data) if kind == "recording" else _release_fields(data)
    except (TypeError, KeyError, AttributeError, RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("MusicBrainz returned unreadable metadata.") from exc


def musicbrainz(track: dict) -> dict[str, str]:
    """Keep consensus fields, resolving IDs only when the exact search matches agree."""
    matches = catalogs.recording_matches(track)
    tags = catalogs.agreed_album(matches)
    if not matches:
        return {}
    for kind, key in (("recording", "musicbrainz_trackid"), ("release", "musicbrainz_albumid")):
        identifiers = {row.get(key) for row in matches}
        if len(identifiers) != 1 or (kind == "release" and not tags.get("album")):
            continue
        identifier = valid_fields({key: identifiers.pop()}).get(key)
        if not identifier:
            continue
        tags[key] = identifier
        if kind == "recording":
            code = _isrc([row.get("isrc") for row in matches])
            if code:
                tags["isrc"] = code
        try:
            # Share MusicBrainz's request spacing with ordinary release searches.
            with catalogs._LOCKS["musicbrainz"]:
                details = _mb_fields(kind, identifier)
        except ValueError:
            # The first request already verified the IDs and common album fields.
            continue
        for name, value in details.items():
            if name == "isrc" and tags.get(name) not in (None, value):
                tags.pop(name)
            else:
                tags.setdefault(name, value)
    return tags


_DISCOGS_RELEASE = re.compile(
    r"(?:https://(?:www\.)?discogs\.com/(?:[a-z]{2}/)?release/)?([1-9][0-9]{0,10})(?:-[^/?#\s]+)?/?",
    re.ASCII | re.I)
_DISCOGS_LOCK = threading.Lock()
_DISCOGS_NEXT = 0.0


def _discogs_id(value):
    match = _DISCOGS_RELEASE.fullmatch(str(value).strip()) if isinstance(value, (str, int)) else None
    if not match:
        raise ValueError("Enter a Discogs release ID or a discogs.com release link.")
    return match[1]


def discogs_url(release_id):
    return "https://www.discogs.com/release/" + _discogs_id(release_id)


def _discogs_data(identifier):
    global _DISCOGS_NEXT
    with _DISCOGS_LOCK:
        delay = _DISCOGS_NEXT - time.monotonic()
        if delay > 5:
            raise ValueError("Discogs reached its request limit. Try again in a minute.")
        if delay > 0:
            time.sleep(delay)
        _DISCOGS_NEXT = time.monotonic() + 2.5
        conn = http.client.HTTPSConnection("api.discogs.com", timeout=8)
        try:
            conn.request("GET", "/releases/" + identifier,
                         headers={"Accept": "application/json", "User-Agent": catalogs._AGENT})
            response = conn.getresponse()
            if response.status == 429:
                _DISCOGS_NEXT = time.monotonic() + 60
                raise ValueError("Discogs reached its request limit. Try again in a minute.")
            if response.status != 200:
                raise ValueError(f"Discogs returned HTTP {response.status}. Check the release ID or try again later.")
            if response.headers.get_content_type() != "application/json":
                raise ValueError("Discogs did not return metadata.")
            raw = response.read(catalogs._MAX_BYTES + 1)
            if len(raw) > catalogs._MAX_BYTES:
                raise ValueError("Discogs returned too much data.")
            data = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(data, dict) or str(data.get("id")) != identifier:
                raise ValueError("Discogs returned a different release.")
            return data
        except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
            raise ValueError("Discogs returned unreadable metadata.") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError("Could not reach Discogs. Try again later.") from exc
        finally:
            conn.close()


def _discogs_credit(items):
    parts = []
    for credit in _items(items):
        name = re.sub(r" \([0-9]+\)$", "", catalogs._text(credit.get("name")))
        if name:
            parts.extend((name, catalogs._text(credit.get("join")) or ","))
    return " ".join(parts[:-1]).replace(" ,", ",")


def discogs(track: dict, release_id) -> dict[str, str]:
    """Consult a selected release only. No personal token, media, prices or image URLs."""
    wanted = tags_for(track)
    if not wanted.get("artist") or not wanted.get("title"):
        return {}
    key = catalogs._recording_key(wanted["artist"], wanted["title"])
    data = _discogs_data(_discogs_id(release_id))
    album = catalogs._text(data.get("title"))
    if not album or (wanted.get("album") and keywords.normalize(wanted["album"]) != keywords.normalize(album)):
        return {}
    credit = _discogs_credit(data.get("artists"))
    matches = []
    for row in _items(data.get("tracklist")):
        if row.get("type_", "track") != "track":
            continue
        artist = _discogs_credit(row.get("artists")) or credit
        if catalogs._recording_key(artist, catalogs._text(row.get("title"))) == key:
            matches.append(row)
    if len(matches) != 1:
        return {}
    item = matches[0]
    genres = data.get("genres")
    fields = {"album": album, "album_artist": credit, "genre": _join(genres) if isinstance(genres, list) else ""}
    fields["date"] = valid_fields({"date": data.get("released")}).get("date") or data.get("year")
    labels = _items(data.get("labels"))
    if len(labels) == 1:
        fields["publisher"] = labels[0].get("name")
        fields["catalog_number"] = labels[0].get("catno")
    position = re.fullmatch(r"(?:([0-9]+)-)?([0-9]+)", catalogs._text(item.get("position")))
    if position:
        fields.update(disc=position[1], track=position[2])
    credits = _items(item.get("extraartists"))
    for role, tag in (("Composed By", "composer"), ("Lyrics By", "lyricist"), ("Arranged By", "arranger")):
        fields[tag] = _join(c.get("name") for c in credits if c.get("role") == role)
    return valid_fields(fields)


_VGM_LABELS = {"albumtitle": "album", "tracktitle": "title", "publishedby": "publisher",
               "composedby": "composer", "arrangedby": "arranger", "performedby": "performer",
               "lyricsby": "lyricist", "作曲": "composer", "編曲": "arranger", "作詞": "lyricist",
               "発売日": "date", "アルバム": "album"}


def vgmdb(text: str) -> dict[str, str]:
    """Import labeled text pasted from VGMdb without requesting or scraping the site."""
    if not isinstance(text, str) or not text.strip() or len(text) > 16384:
        raise ValueError("Paste up to 16,384 characters of labeled VGMdb metadata.")
    tags, conflicts = {}, set()
    for line in text.splitlines():
        match = re.fullmatch(r"\s*([^:\t：]{1,48})\s*[:\t：]\s*(.+)", line)
        if not match:
            continue
        label = re.sub(r"[\s_-]", "", match[1].casefold())
        label = _VGM_LABELS.get(label, label)
        value = match[2].strip()
        if label in ("date", "releasedate"):
            for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y/%m/%d", "%Y年%m月%d日"):
                try:
                    value = datetime.strptime(value, fmt).date().isoformat()
                    break
                except ValueError:
                    pass
        for key, clean in valid_fields({label: value}).items():
            if key in tags and tags[key] != clean:
                conflicts.add(key)
            tags[key] = clean
    return {key: value for key, value in tags.items() if key not in conflicts}


def clear_cache():
    _mb_fields.cache_clear()


_MAX_COVER = 2 * 1024 * 1024
_ARCHIVE_HOST = re.compile(r"(?:(?:s3|(?:ia|dn)[0-9]{4,8})\.[a-z]{2}\.)?archive\.org")


def _archive_redirect(location, identifier):
    # Some older CAA redirects advertise HTTP. Contact only verified HTTPS
    # archive hosts serving this exact release's JPEG thumbnail.
    if not isinstance(location, str) or len(location) > 512:
        raise ValueError("Invalid cover archive redirect.")
    link = urlsplit(location)
    item = "mbid-" + identifier
    if (link.scheme not in ("http", "https") or not _ARCHIVE_HOST.fullmatch(link.netloc)
            or link.query or link.fragment or not re.fullmatch(
                rf"/(?:download/|[0-9]+/items/)?{item}/{item}-[0-9]+-500\.jpg", link.path)):
        raise ValueError("Unexpected cover archive redirect.")
    return link.netloc, link.path


def _jpeg(data):
    # Require a bounded baseline/progressive frame and scan before writing.
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    offset, frame = 2, False
    while offset + 4 < len(data):
        if data[offset] != 255:
            return False
        marker = data[offset+1]
        size = int.from_bytes(data[offset+2:offset+4], "big")
        if size < 2 or offset + 2 + size > len(data) - 2:
            return False
        if marker in (0xc0, 0xc1, 0xc2):
            height = int.from_bytes(data[offset+5:offset+7], "big")
            width = int.from_bytes(data[offset+7:offset+9], "big")
            if size < 11 or not (0 < width <= 1200 and 0 < height <= 1200):
                return False
            frame = True
        if marker == 0xda:
            return frame and size >= 8 and offset + 2 + size < len(data) - 2
        offset += 2 + size
    return False


def _front_cover(identifier):
    host, path = "coverartarchive.org", f"/release/{identifier}/front-500"
    for _ in range(4):
        conn = http.client.HTTPSConnection(host, timeout=6)
        try:
            conn.request("GET", path, headers={"Accept": "image/jpeg", "User-Agent": catalogs._AGENT})
            response = conn.getresponse()
            if response.status == 404:
                return None
            if response.status in (301, 302, 303, 307, 308):
                host, path = _archive_redirect(response.getheader("Location"), identifier)
                continue
            if response.status != 200 or response.headers.get_content_type() != "image/jpeg":
                raise ValueError("Cover Art Archive did not return a JPEG cover.")
            data = response.read(_MAX_COVER + 1)
            if len(data) > _MAX_COVER or not _jpeg(data):
                raise ValueError("The album cover is invalid or too large.")
            return data
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError("Could not reach Cover Art Archive.") from exc
        finally:
            conn.close()
    raise ValueError("Too many redirects from Cover Art Archive.")


def save_cover(folder: Path, release_id: str) -> bool:
    """Save a verified release's JPEG beside music, without replacing any existing item."""
    identifier = valid_fields({"musicbrainz_albumid": release_id}).get("musicbrainz_albumid")
    if not identifier or identifier != release_id:
        raise ValueError("Choose a verified MusicBrainz release for the album cover.")
    folder = Path(folder)
    destination = folder / "cover.jpg"
    try:
        if not conversion._local(folder) or not folder.is_dir():
            raise ValueError("Choose a local album folder without links or junctions.")
        if os.path.lexists(destination):
            return False
        original = folder.stat()
        data = _front_cover(identifier)
        if not data:
            return False
        # A user might replace the album folder while the network request runs.
        if not conversion._local(folder) or not os.path.samestat(original, folder.stat()):
            raise ValueError("The album folder changed while fetching its cover.")
        temp = folder / (".needle-cover-" + uuid4().hex)
        created = None
        try:
            with temp.open("xb") as file:
                created = os.fstat(file.fileno())
                file.write(data)
            if (not conversion._local(temp) or not os.path.samestat(original, folder.stat())
                    or not os.path.samestat(created, temp.stat())):
                raise ValueError("The album folder changed while saving its cover.")
            if os.name == "nt":
                temp.rename(destination)  # Windows refuses to replace an existing file.
                created = None
            else:
                os.link(temp, destination)
        except FileExistsError:
            return False
        finally:
            if (created and conversion._local(temp) and os.path.samestat(original, folder.stat())
                    and temp.exists() and os.path.samestat(created, temp.stat())):
                temp.unlink(missing_ok=True)
        return True
    except OSError as exc:
        raise ValueError("Could not save cover.jpg in the album folder.") from exc
