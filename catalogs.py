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


_HOSTS = {"musicbrainz": "musicbrainz.org", "itunes": "itunes.apple.com"}
_LABELS = {"musicbrainz": "MusicBrainz", "itunes": "iTunes"}
_INTERVAL = {"musicbrainz": 1.05, "itunes": 3.05}
_LOCKS = {source: threading.Lock() for source in _HOSTS}
_NEXT = dict.fromkeys(_HOSTS, 0.0)
_MAX_BYTES = 2 * 1024 * 1024
_MBID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_APPLE_ID = re.compile(r"[1-9][0-9]{0,18}")
_AGENT = "NeedleMusicChecker/1.2 ( https://github.com/angelohizon-coder/youtube-playlist )"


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
        # Apple also serves JSON as text/javascript. Never evaluate the response.
        if response.headers.get_content_type() not in {
            "application/json", "text/javascript", "application/javascript"
        }:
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


def _mb_query(query):
    # The default MusicBrainz field only searches titles. Let keywords in any
    # order match the artist, the recording, alternate names or its releases.
    terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query)))[:12]
    if not terms:
        raise ValueError("Include at least one letter or number in your search.")
    fields = ("artist", "recording", "alias", "release")
    return " AND ".join("(" + " OR ".join(f'{key}:"{term}"' for key in fields) + ")"
                        for term in terms)


def _mb_results(data):
    results = []
    for recording in _rows(data, "recordings"):
        title = _text(recording.get("title"))
        rid = _text(recording.get("id"))
        if not title or not _MBID.fullmatch(rid):
            continue
        note = _text(recording.get("disambiguation"))
        if note and keywords.is_edition(note) and not keywords.split_edition(title)[1]:
            title = f"{title} ({note})"
        artist = _credit(recording)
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
        aliases = [s for s in dict.fromkeys(names) if s and s.casefold() != title.casefold()][:8]
        # Do not let dozens of regional editions crowd out other recordings.
        editions = list(albums.values())[:3] or [("", "", _date(recording.get("first-release-date")))]
        for album_id, album, date in editions:
            page = "release/" + album_id if album_id else "recording/" + rid
            results.append(dict(title=title, artist=artist, album=album, albumId=album_id,
                                aliases=aliases, url="https://musicbrainz.org/" + page, date=date))
    return results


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


def _itunes(data, country, album_id):
    results = []
    for item in _rows(data, "results"):
        # Lookup also returns a collection entry and may include music videos.
        if item.get("kind") != "song":
            continue
        artist, title = _text(item.get("artistName")), _text(item.get("trackName"))
        collection, track = str(item.get("collectionId")), str(item.get("trackId"))
        if not title or not _APPLE_ID.fullmatch(collection) or not _APPLE_ID.fullmatch(track):
            continue
        if album_id:
            if collection == album_id:
                results.append((item.get("discNumber", 1), item.get("trackNumber", 0),
                                _track(artist, title)))
            continue
        # Build a web page URL from the numeric IDs, ignoring any returned URLs.
        url = f"https://music.apple.com/{country.lower()}/album/{collection}?i={track}"
        results.append(dict(title=title, artist=artist, album=_text(item.get("collectionName")),
                            albumId=collection, date=_date(item.get("releaseDate")), url=url, aliases=[]))
    if album_id:
        return [r[2] for r in sorted(results, key=lambda r: r[:2])]
    return results


@lru_cache(maxsize=64)
def _lookup(source, query, country, album_id):
    try:
        if source == "musicbrainz":
            if album_id:
                path = f"/ws/2/release/{album_id}?inc=recordings+artist-credits&fmt=json"
                return _mb_tracks(_fetch(source, path), album_id)
            params = {"query": _mb_query(query), "fmt": "json", "limit": 12}
            return _mb_results(_fetch(source, "/ws/2/recording?" + urlencode(params)))
        params = {"country": country, "entity": "song", "lang": "ja_jp" if country == "JP" else "en_us"}
        if album_id:
            path = "/lookup?" + urlencode(dict(params, id=album_id, limit=200))
        else:
            path = "/search?" + urlencode(dict(params, term=query, media="music", limit=25))
        return _itunes(_fetch(source, path), country, album_id)
    except (AttributeError, KeyError, TypeError, RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{_LABELS[source]} returned unreadable catalog data.") from exc


def _country(source, country):
    if not isinstance(source, str) or source not in _HOSTS:
        raise ValueError("Choose MusicBrainz or iTunes.")
    if not isinstance(country, str) or not re.fullmatch(r"[a-zA-Z]{2}", country):
        raise ValueError("Use a two-letter country code.")
    return country.upper() if source == "itunes" else ""


def search(source: str, query: str, country: str = "JP") -> list[dict]:
    region = _country(source, country)
    if not isinstance(query, str) or not query.strip() or len(query) > 512:
        raise ValueError("Enter 1–512 characters to search for.")
    # Serialize per provider, including cache misses. Other providers can run concurrently.
    with _LOCKS[source]:
        return deepcopy(_lookup(source, _text(query), region, ""))


def tracklist(source: str, album_id: str, country: str = "JP") -> list[str]:
    region = _country(source, country)
    valid = _MBID if source == "musicbrainz" else _APPLE_ID
    if not isinstance(album_id, str) or not valid.fullmatch(album_id):
        raise ValueError("Choose a valid catalog album.")
    with _LOCKS[source]:
        return list(_lookup(source, "", region, album_id))


def clear_cache():
    _lookup.cache_clear()
