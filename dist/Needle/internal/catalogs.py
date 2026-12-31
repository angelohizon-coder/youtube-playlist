"""On-demand recording and album metadata. No credentials, artwork or previews."""

from copy import deepcopy
from functools import lru_cache
import http.client
import json
import re
import threading
import time
from urllib.parse import urlencode

import keywords
import music_metadata


_HOSTS = {"musicbrainz": "musicbrainz.org", "archive": "archive.org"}
_LABELS = {"musicbrainz": "MusicBrainz", "archive": "Internet Archive"}
_INTERVAL = {"musicbrainz": 1.05, "archive": 3.05}
_LOCKS = {source: threading.Lock() for source in _HOSTS}
_NEXT = dict.fromkeys(_HOSTS, 0.0)
_MAX_BYTES = 2 * 1024 * 1024
_MBID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_ARCHIVE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{4,99}")
_CC_URL = re.compile(
    r"https?://(?:www\.)?creativecommons\.org/(?:publicdomain/(mark|zero)/1\.0"
    r"|licenses/(?:publicdomain|(by(?:-nc)?(?:-sa|-nd)?)/(1\.0|2\.0|2\.5|3\.0|4\.0)"
    r"(?:/([a-z]{2,3}(?:-[a-z]{2})?))?))(?:/deed(?:\.[a-z_-]+)?)?/?", re.ASCII)
# Whole labels distinguish full audio from MP3 Sample, Flac FingerPrint,
# Ogg Video, playlists and other non-recording derivatives.
_AUDIO_FORMAT = re.compile(
    r"(?:(?:(?:vbr|cbr|[0-9]{2,4}\s*kbps) )?mp3|mp2|(?:24bit )?flac|aac|ogg(?: vorbis| opus)?|"
    r"vorbis|opus|wav|wave|aiff|alac|m4a|wma|shn|shorten|apple lossless|advanced audio coding|"
    r"windows media audio|mpeg-4 audio)", re.I)
_AGENT = "NeedleMusicChecker/1.7 ( https://github.com/angelohizon-coder/youtube-playlist )"


def _fetch(source, path):
    # Only use fixed catalog hosts. HTTPConnection never follows redirects.
    name = _LABELS[source]
    connection = http.client.HTTPSConnection(_HOSTS[source], timeout=8)
    try:
        delay = _NEXT[source] - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _NEXT[source] = time.monotonic() + _INTERVAL[source]
        connection.request("GET", path, headers={"User-Agent": _AGENT, "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"{name} returned HTTP {response.status}. Try again later.")
        if response.headers.get_content_type() != "application/json":
            raise ValueError(f"{name} did not return catalog data.")
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError(f"{name} returned too much data. Try a narrower search.")
        return json.loads(raw.decode("utf-8-sig"))
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f"Could not reach {name}. Try again later.") from exc
    finally:
        connection.close()


def _text(value):
    return " ".join(value.split())[:512] if isinstance(value, str) else ""


def _date(value):
    match = re.fullmatch(r"(\d{4}(?:-\d{2}(?:-\d{2})?)?)(?:T.*)?", _text(value))
    return match[1] if match else ""


def _rows(data, key):
    rows = data[key]
    if not isinstance(rows, list):
        raise TypeError("Expected catalog entries.")
    return rows


def _credit(item):
    parts = []
    for credit in item.get("artist-credit", []):
        name = _text(credit.get("name")) or _text(credit.get("artist", {}).get("name"))
        parts.append(name + credit.get("joinphrase", " "))
    return _text("".join(parts))


def _terms(query):
    # Quote only actual words so punctuation cannot introduce search operators.
    terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query)))[:12]
    if not terms:
        raise ValueError("Include at least one letter or number in your search.")
    return terms


def _mb_query(query):
    # The default MusicBrainz field only searches titles. Let keywords in any
    # order match the artist, the recording, alternate names or its releases.
    fields = ("artist", "recording", "alias", "release")
    return " AND ".join("(" + " OR ".join(f'{key}:"{term}"' for key in fields) + ")"
                        for term in _terms(query))


def _mb_results(data):
    results = []
    candidates = []
    for recording in _rows(data, "recordings"):
        title = _text(recording.get("title"))
        rid = _text(recording.get("id"))
        if not title or not _MBID.fullmatch(rid):
            continue
        note = _text(recording.get("disambiguation"))
        if note and keywords.is_edition(note) and not keywords.split_edition(title)[1]:
            title = f"{title} ({note})"
        artist = _credit(recording)
        isrcs = recording.get("isrcs")
        codes = {row["isrc"] for code in (isrcs if isinstance(isrcs, list) else [])
                 if "isrc" in (row := music_metadata.valid_fields({"isrc": code}))}
        identity = {"musicbrainz_trackid": rid}
        if len(codes) == 1:
            identity["isrc"] = codes.pop()
        # Recording search uses media.track (only the matched recording).
        # An album lookup instead uses media.tracks (the entire disc).
        names = [_text(a.get("name")) for a in recording.get("aliases", [])]
        albums = {}
        for release in recording.get("releases", []):
            for disc in release.get("media", []):
                names.extend(_text(track.get("title")) for track in disc.get("track", []))
            album_id, album = _text(release.get("id")), _text(release.get("title"))
            if _MBID.fullmatch(album_id) and album:
                albums.setdefault(album.casefold(), (album_id, album, _date(release.get("date"))))
                # Preserve evidence from every edition, even those grouped or
                # omitted in the public search results.
                candidates.append(dict(title=title, artist=artist, album=album, musicbrainz_albumid=album_id,
                                       **identity,
                                       **_release_tags(release, recording["title"])))
        if not albums:
            candidates.append(dict(title=title, artist=artist, album="", **identity))
        aliases = [s for s in dict.fromkeys(names) if s and s.casefold() != title.casefold()][:8]
        # Do not let dozens of regional editions crowd out other recordings.
        editions = list(albums.values())[:3] or [("", "", _date(recording.get("first-release-date")))]
        for album_id, album, date in editions:
            page = "release/" + album_id if album_id else "recording/" + rid
            results.append(dict(title=title, artist=artist, album=album, albumId=album_id,
                                aliases=aliases, url="https://musicbrainz.org/" + page, date=date))
            length = recording.get("length")
            if type(length) is int and length > 0:
                results[-1]["durationSeconds"] = max(1, (length + 500) // 1000)
    return results, candidates


def _release_tags(release, title):
    tags = music_metadata.valid_fields({"album_artist": _credit(release), "date": release.get("date")})
    positions = []
    for disc in release.get("media", []):
        for item in disc.get("track", []):
            if item.get("title") and keywords.normalize(_text(item["title"])) != keywords.normalize(title):
                continue
            # Search returns only matching tracks. Their array index is not a track number.
            positions.append(music_metadata.valid_fields({
                "disc": disc.get("position"), "track": item.get("number") or item.get("position")
            }))
    if len(positions) == 1:
        tags.update(positions[0])
    return tags


def _track(artist, title):
    return f"{artist} — {title}" if artist else title


def _mb_tracks(data, album_id):
    if data["id"] != album_id:
        raise ValueError("MusicBrainz returned a different album.")
    result = []
    for disc in _rows(data, "media"):
        for item in disc.get("tracks", []):
            rec = item.get("recording", {})
            title = _text(item.get("title")) or _text(rec.get("title"))
            if title:
                result.append(_track(_credit(item) or _credit(rec), title))
    return result


def _archive_path(query, torrents):
    filters = ["mediatype:audio", "licenseurl:http*creativecommons.org*", "-access-restricted-item:true"]
    if torrents:
        filters.append('format:"Archive BitTorrent"')
    filters.extend(f'"{term}"' for term in _terms(query))
    fields = ["identifier", "title", "creator", "date", "mediatype", "licenseurl",
              "format", "access-restricted-item"]
    return "/advancedsearch.php?" + urlencode({
        "q": " AND ".join(filters), "fl[]": fields, "rows": 25, "output": "json"
    }, doseq=True)


def _values(value):
    return [_text(item) for item in value] if isinstance(value, list) else [_text(value)]


def _license_label(value):
    urls = _values(value)
    if len(urls) != 1 or not (match := _CC_URL.fullmatch(urls[0].lower())):
        return ""
    public, code, version, jurisdiction = match.groups()
    if code:
        return f"CC {code.upper()} {version}" + (f" {jurisdiction.upper()}" if jurisdiction else "")
    if public == "zero":
        return "CC0 1.0"
    return "Public Domain Mark 1.0" if public == "mark" else "Public domain"


def _archive_results(data, torrents):
    # Uploader metadata is evidence, not a guarantee of availability. Recheck
    # the search filters and only expose an item page, never any file URLs.
    results = []
    seen = set()
    for item in _rows(data["response"], "docs")[:25]:
        identifier, title = _text(item.get("identifier")), _text(item.get("title"))
        if not _ARCHIVE_ID.fullmatch(identifier) or identifier in seen or not title:
            continue
        if item.get("mediatype") != "audio" or item.get("access-restricted-item") not in (
                None, False, "false", "0"):
            continue
        license_label = _license_label(item.get("licenseurl"))
        if not license_label:
            continue
        formats = _values(item.get("format"))
        torrent = "Archive BitTorrent" in formats
        if torrents and not torrent:
            continue
        if not any(_AUDIO_FORMAT.fullmatch(fmt) for fmt in formats):
            continue
        artist = ", ".join(filter(None, _values(item.get("creator"))))[:512]
        results.append(dict(title=title, artist=artist, album="", albumId="", aliases=[],
                            date=_date(item.get("date")), torrent=torrent, license=license_label,
                            url="https://archive.org/details/" + identifier))
        seen.add(identifier)
    return results


@lru_cache(maxsize=64)
def _lookup(source, query, album_id="", torrents=False):
    try:
        if source == "musicbrainz":
            if album_id:
                path = f"/ws/2/release/{album_id}?inc=recordings+artist-credits&fmt=json"
                return _mb_tracks(_fetch(source, path), album_id)
            params = {"query": _mb_query(query), "fmt": "json", "limit": 12}
            return _mb_results(_fetch(source, "/ws/2/recording?" + urlencode(params)))
        return _archive_results(_fetch(source, _archive_path(query, torrents)), torrents)
    except (AttributeError, KeyError, TypeError, RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{_LABELS[source]} returned unreadable catalog data.") from exc


def search(source: str, query: str, *, _for_tags=False) -> list[dict]:
    torrents = source == "archive_torrents"
    if torrents:
        source = "archive"
    if not isinstance(source, str) or source not in _HOSTS:
        raise ValueError("Choose MusicBrainz or Internet Archive.")
    if not isinstance(query, str) or not query.strip() or len(query) > 512:
        raise ValueError("Enter 1–512 characters to search for.")
    # The two Archive modes share one rate limit but cache separately.
    with _LOCKS[source]:
        result = _lookup(source, _text(query), torrents=torrents)
        if source == "musicbrainz":
            public, candidates = result
            result = candidates if _for_tags else public
        return deepcopy(result)


def _recording_key(artist, title):
    base, edition = keywords.split_edition(title)
    return keywords.normalize(artist), keywords.normalize(base), keywords.normalize(edition)


def recording_matches(track: dict) -> list[dict]:
    """Return exact credits and edition matches, including IDs absent from the UI."""
    playlist = music_metadata.tags_for(track)
    artist, title = playlist.get("artist", ""), playlist.get("title", "")
    wanted = _recording_key(artist, title)
    if not wanted[0] or not wanted[1]:
        return []
    album = keywords.normalize(playlist.get("album", ""))
    candidates = search("musicbrainz", f"{artist} {title}"[:512], _for_tags=True)
    return [row for row in candidates if _recording_key(row["artist"], row["title"]) == wanted
            and (not album or keywords.normalize(row["album"]) == album)]


def album_tags(track: dict) -> dict:
    """Supply only the release fields on which exact recording matches agree."""
    return agreed_album(recording_matches(track))


def agreed_album(matches):
    matches = [row for row in matches if row.get("album")]
    if not matches or len({keywords.normalize(row["album"]) for row in matches}) != 1:
        return {}
    first = matches[0]
    tags = {"album": first["album"]}
    for field in ("album_artist", "date"):
        if field in first and all(row.get(field) == first[field] for row in matches):
            tags[field] = first[field]
    if len({(row.get("disc"), row.get("track")) for row in matches}) == 1:
        tags.update({key: first[key] for key in ("disc", "track") if key in first})
    return music_metadata.valid_fields(tags)


def tracklist(source: str, album_id: str) -> list[str]:
    if source != "musicbrainz" or not isinstance(album_id, str) or not _MBID.fullmatch(album_id):
        raise ValueError("Choose a valid MusicBrainz album.")
    with _LOCKS[source]:
        return list(_lookup(source, "", album_id))


def clear_cache():
    _lookup.cache_clear()
