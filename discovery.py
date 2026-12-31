"""On-demand release discovery. The scan itself never contacts a catalog."""

from difflib import SequenceMatcher
import queue
import re
import threading
import time

import catalogs
import keywords
import openverse
import releases

_SOURCES = {"archive": "Internet Archive", "archive_torrents": "Internet Archive",
            "openverse": "Openverse", "musicbrainz": "MusicBrainz", "nyaa": "Nyaa"}
_GROUPS = {"all": ("archive", "openverse", "musicbrainz", "nyaa"),
           "free": ("archive", "openverse"), "torrents": ("archive_torrents", "nyaa")}
_BUSY = {source: threading.Lock() for source in _SOURCES}
_BUSY["archive_torrents"] = _BUSY["archive"]
_TIMEOUT = 12


def terms(value, *, allow_empty=False):
    if not isinstance(value, str) or len(value) > 512 or (not allow_empty and not value.strip()):
        raise ValueError("Enter 1–512 characters to search for.")
    return " ".join(value.split())


def artist_aliases(values):
    if not isinstance(values, list) or len(values) > 8 or any(
            not isinstance(a, str) or not a.strip() or len(a) > 128 for a in values):
        raise ValueError("Use up to eight artist aliases of 1–128 characters each.")
    return list(dict.fromkeys(terms(a) for a in values))


def track_info(raw):
    if not isinstance(raw, dict):
        raise ValueError("Choose a track to search for.")
    track = {key: terms(raw.get(key, ""), allow_empty=key != "title")
             for key in ("title", "artist", "channel", "album")}
    if duration := keywords.duration_seconds(raw.get("durationSeconds")):
        track["durationSeconds"] = duration
    if raw.get("language"):
        track["language"] = terms(raw["language"])
    return track


def _parallel(jobs):
    # One bounded worker per source. DNS resolution and multi-address socket
    # timeouts must not indefinitely block the other results or the desktop UI.
    completed = queue.Queue()
    pending = set(jobs)
    data, errors = {}, {}

    def run(source, job):
        try:
            response = (source, job(), None)
        except ValueError as exc:
            response = (source, [], str(exc))
        except Exception:
            response = (source, [], f"{_SOURCES[source]} returned unreadable data.")
        finally:
            _BUSY[source].release()
        completed.put(response)

    deadline = time.monotonic() + _TIMEOUT
    for source, job in jobs.items():
        if _BUSY[source].acquire(blocking=False):
            threading.Thread(target=run, args=(source, job), daemon=True).start()
        else:
            pending.remove(source)
            errors[source] = f"{_SOURCES[source]} is still responding to an earlier request."
    while pending:
        try:
            source, rows, error = completed.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            for source in pending:
                errors[source] = f"{_SOURCES[source]} timed out. Try again later."
            break
        pending.remove(source)
        if error:
            errors[source] = error
        else:
            data[source] = rows
    return data, errors


def tracklist(body):
    source = body.get("source")
    if source != "musicbrainz":
        raise ValueError("Choose a MusicBrainz album.")
    data, errors = _parallel({source: lambda: catalogs.tracklist(source, body.get("albumId"))})
    if errors:
        raise ValueError(errors[source])
    return data[source]


def clear_cache():
    catalogs.clear_cache()
    openverse.clear_cache()


def _fetch(source, query, quality):
    if source == "nyaa":
        return releases.lookup(query, quality)
    if source == "openverse":
        return openverse.search(query)
    return catalogs.search(source, query)


def _spellings(*names):
    return {keywords.normalize(form) for name in names for form in (name, keywords.romanize(name))
            if form.strip()} - {""}


def _contains(phrase, text):
    # Use word boundaries so that e.g. "Sun" cannot match "Sunrise".
    return bool(phrase) and f" {phrase} " in f" {text} "


def _similar(a, b):
    if not a or not b or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    if sorted(a.split()) == sorted(b.split()):
        return True
    return (min(len(a), len(b)) >= 5 and abs(len(a) - len(b)) <= max(len(a), len(b)) * .25
            and SequenceMatcher(None, a, b).ratio() >= .82)


def _rank(item, source, meta, artists, titles, albums):
    title = keywords.clean_label(item["title"])
    base, edition = keywords.split_edition(title)
    actual = keywords.normalize(base)
    full = keywords.normalize(title)
    credit = keywords.normalize(item.get("artist", ""))
    version_ok = keywords.normalize(meta["edition"]) == keywords.normalize(edition)
    original = keywords.normalize(meta["base"])
    alias = any(keywords.normalize(name) in titles for name in item.get("aliases", []))

    if source == "nyaa" or (source.startswith("archive") and actual not in titles
                            and (not credit or any(_contains(t, full) for t in titles))):
        # Listing titles are free text. A matching album name does not prove
        # that the listed edition contains this recording.
        artist = credit in artists or any(_contains(a, full) for a in artists)
        song = any(_contains(t, full) for t in titles)
        if song and artist and version_ok:
            return 76, "Artist and song appear in the listing. Check the recording version."
        if artist and any(_contains(a, full) for a in albums):
            return 68, "Artist and album match. Check the tracklist."
        if song:
            return 52, "The listing mentions this title. Check the artist and version."
        return 22 if artist else 10, "Only some search terms appear in the listing."

    artist = credit in artists or any(keywords.normalize(name) in artists
                                     for name in keywords.alternate_titles(item.get("artist", "")))
    song = actual in titles or alias or any(keywords.normalize(name) in titles
                                            for name in keywords.alternate_titles(base))
    if song and keywords.duration_match(meta, item) is False:
        return 43, "The title matches but the recording length differs."
    if artist and song and not version_ok:
        return 56, "Artist and base title match, but the recording version differs or is missing."
    if artist and song:
        if actual == original and credit == keywords.normalize(meta["artist"]):
            return 100, "The credited artist, title and recording version match."
        return 84, "An alternate name or spelling matches the artist and song."
    if song:
        if not artists or not credit:
            return 60, "Title matches. The artist could not be confirmed."
        return 32, "Same title with a different artist."
    if artist and any(_similar(t, actual) for t in titles):
        return 66, "The artist matches and the title has similar words or spelling."
    if artist and keywords.normalize(item.get("album", "")) in albums:
        return 38, "Same artist and album, different track."
    return 20 if artist else 5, "Only the artist matches." if artist else "Check the artist and title."


def _analyze(rows, meta, aliases):
    artists = _spellings(meta["artist"], *keywords.alternate_titles(meta["artist"]), *aliases)
    titles = _spellings(meta["base"], *keywords.alternate_titles(meta["base"]))
    albums = _spellings(meta["album"])
    verified = set()
    extra = []
    # Only expand a search from catalog evidence for the intended recording.
    # Do not let the first unrelated match seed further queries.
    for source, item in rows:
        if source != "musicbrainz":
            continue
        score, _ = _rank(item, source, meta, artists, titles, albums)
        if score >= 84:
            names = [item["title"], *item.get("aliases", [])]
            for name in names:
                base, edition = keywords.split_edition(name)
                if not edition or keywords.normalize(edition) == keywords.normalize(meta["edition"]):
                    verified.update(_spellings(base))
            for name in [*names, item.get("album", "")]:
                if name:
                    extra.append((item["artist"] + " " + name).strip()[:512])
            albums.update(_spellings(item.get("album", "")))

    titles.update(verified)
    groups = {}
    for source, item in rows:
        score, reason = _rank(item, source, meta, artists, titles, albums)
        key = tuple(keywords.normalize(item.get(k, "")) for k in ("artist", "title", "album"))
        if not key[0] or not key[1]:
            key = (item["url"], key[1])
        link = dict(source="archive" if source == "archive_torrents" else source, url=item["url"])
        if source == "nyaa" or item.get("torrent"):
            link["torrent"] = True
        if item.get("license"):
            link["license"] = item["license"]
        if item.get("albumId"):
            link["albumId"] = item["albumId"]
        if key not in groups:
            groups[key] = dict(title=item["title"], artist=item.get("artist", ""),
                               album=item.get("album", ""), date=item.get("date", ""),
                               size=item.get("size", ""), seeders=item.get("seeders", ""),
                               links=[], score=score, reason=reason)
        result = groups[key]
        if score > result["score"]:
            result.update(score=score, reason=reason)
        if score == result["score"] and (duration := keywords.duration_seconds(item.get("durationSeconds"))):
            result["durationSeconds"] = duration
        if link not in result["links"]:
            result["links"].append(link)
    ordered = sorted(groups.values(), key=lambda row: -row["score"])[:60]
    for result in ordered:
        score = result.pop("score")
        result["level"] = "strong" if score >= 90 else "possible" if score >= 50 else "weak"
    return ordered, list(dict.fromkeys(extra))[:8]


def discover(body):
    query = terms(body.get("query"))
    source = body.get("source", "all")
    quality = body.get("quality", "any")
    if source not in (*_GROUPS, *_SOURCES):
        raise ValueError("Choose a supported search source.")
    if quality not in ("any", "lossless", "lossy"):
        raise ValueError("Choose a supported audio quality.")
    track = track_info(body.get("track"))
    aliases = artist_aliases(body["track"].get("aliases", []))
    meta = keywords.describe(track, aliases)
    selected = _GROUPS.get(source, (source,))
    searched, rows, errors = [], [], {}
    variants = list(meta["variants"])

    def fetch(phrase):
        # Preserve the Openverse anonymous quota for new searches when
        # other providers can handle the additional searches.
        jobs = {s: lambda s=s: _fetch(s, phrase, quality) for s in selected if s not in errors
                and not (s == "openverse" and searched and len(selected) > 1)}
        if not jobs:
            return
        searched.append(phrase)
        data, failed = _parallel(jobs)
        errors.update(failed)
        for name in selected:
            rows.extend((name, item) for item in data.get(name, []))

    fetch(query)
    results, extra = _analyze(rows, meta, aliases)
    broaden = body.get("broaden") is True
    if broaden or body.get("autoFallback") is True:
        # Keep automatic alternatives within the same provider selection.
        # Never retry a failed provider or fan out after a good match.
        for phrase in keywords.alternatives(meta, query, aliases, extra):
            if len(searched) >= 3 or len(errors) == len(selected):
                break
            if not broaden and results and results[0]["level"] != "weak":
                break
            fetch(phrase)
            results, extra = _analyze(rows, meta, aliases)
    return dict(results=results, errors=list(errors.values()), searched=searched,
                variants=list(dict.fromkeys([*variants, *extra])))
