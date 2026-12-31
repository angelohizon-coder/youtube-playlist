"""Find YouTube video IDs and text metadata, without opening player pages."""

import json
import re
import time
from html import unescape
from http.client import HTTPException
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request

import google_api
import keywords
import music_metadata
import public_playlist


_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_LINK = re.compile(r"://|^//|(?:^|\s)(?:www\.|(?:music\.|m\.)?youtube\.com\b|youtu\.be\b|"
                   r"[\w.-]+\.[a-z]{2,}/|file:|data:|javascript:|magnet:)|[a-z]:[\\/]", re.I)
_BLOCK = re.compile(r'"consentBump(?:V2)?Renderer"\s*:|<form\b[^>]*consent\.(?:google|youtube)\.com/'
                    r'|class=["\x27]g-recaptcha|<title>Before you continue', re.I)
_FALLBACK = "Paste a YouTube or YouTube Music video link instead."


def video_id(url: str) -> str:
    """Extract an ID locally. Ignore playlist, share and tracking parameters."""
    if not isinstance(url, str) or len(url) > 4096:
        return ""
    url = url.strip()
    if re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return ""
    try:
        parsed = urlsplit(url if "://" in url else "https://" + url)
        host = parsed.netloc.lower()
        if parsed.scheme not in {"https", "http"} or host not in _HOSTS | {"youtu.be"}:
            return ""
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=64)
        if host != "youtu.be" and parsed.path == "/watch":
            ids = params.get("v", [])
            return ids[0] if len(ids) == 1 and _ID.fullmatch(ids[0]) else ""
        prefix = "/" if host == "youtu.be" else "/(?:shorts|live|embed)/"
        match = re.fullmatch(prefix + r"([A-Za-z0-9_-]{11})/?", parsed.path)
        if match and "v" not in params:
            return match[1]
    except ValueError:
        pass
    return ""


def _field(track, key):
    value = track.get(key, "")
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("Check the track title, artist and channel.")
    return " ".join(value.split())


def link_metadata(url: str, *, lookup: bool = False) -> dict[str, str]:
    """Validate a single video offline. Only explicit lookup requests public oEmbed text."""
    vid = video_id(url)
    if not vid:
        raise ValueError("Paste a YouTube or YouTube Music link for a single video or song.")
    result = dict(videoId=vid, title="", artist="", channel="", warning="")
    if lookup is not True:
        return result

    # Rebuild from just the ID. Neither the pasted URL nor any embedded HTML,
    # thumbnails or author links in the response are opened.
    params = urlencode({"url": "https://www.youtube.com/watch?v=" + vid, "format": "json"})
    request = Request("https://www.youtube.com/oembed?" + params, headers={"Accept": "application/json"})
    try:
        data = json.loads(public_playlist._read(request, time.monotonic() + 8))
        if not isinstance(data, dict) or data.get("type", "video") != "video" or data.get("error"):
            raise ValueError
        title = unescape(_field(data, "title"))
        channel = unescape(_field(data, "author_name"))
        tags = music_metadata.tags_for({"title": title, "channel": channel})
        if not tags.get("title") or tags["title"].casefold().strip("[]") in (
                "private video", "deleted video", "unavailable video"):
            raise ValueError
        result.update(title=tags["title"], artist=tags.get("artist", ""), channel=channel)
    except (OSError, HTTPException, ValueError, RecursionError):
        result["warning"] = "YouTube details are unavailable. Enter the title and artist manually."
    return result


def _video(item):
    vid = item.get("videoId")
    if not isinstance(vid, str) or not _ID.fullmatch(vid) or item.get("isPlayable") is False:
        return None
    watch = item.get("navigationEndpoint", {}).get("watchEndpoint", {})
    if watch.get("videoId", vid) != vid:
        return None
    title = public_playlist._text(item.get("title", {}))
    owner = item.get("ownerText") or item.get("longBylineText") or item.get("shortBylineText")
    channel = public_playlist._text(owner or {})
    if (not title or len(title) > 512 or len(channel) > 512 or
            title.casefold().strip("[]") in ("private video", "deleted video", "unavailable video")):
        return None
    return dict(videoId=vid, title=title, channel=channel, **public_playlist.duration(item))


def _results(query):
    # Reuse the playlist reader's anonymous, no-redirect request, size limit,
    # single network slot and hard deadline. No continuation or player requests.
    url = "https://www.youtube.com/results?" + urlencode({"search_query": query, "hl": "en"})
    request = Request(url, headers={"Accept": "text/html"})
    html = public_playlist._read(request, time.monotonic() + 12)
    match = public_playlist._INITIAL.search(html)
    if not match or _BLOCK.search(html):
        raise ValueError
    data, _ = json.JSONDecoder().raw_decode(html, match.end())
    if data.get("alerts") or data.get("error"):
        raise ValueError
    # Only primary search rows are relevant. Ignore ads, embedded playlists,
    # recommendations, secondary columns, thumbnails and navigation URLs.
    contents = data["contents"]
    layout = contents.get("twoColumnSearchResultsRenderer") or contents["singleColumnSearchResultsRenderer"]
    primary = layout.get("primaryContents", layout)
    sections = primary["sectionListRenderer"]["contents"]
    if not isinstance(sections, list):
        raise ValueError
    rows = {}
    for section in sections:
        for item in section.get("itemSectionRenderer", {}).get("contents", [section]):
            container = item.get("richItemRenderer", {}).get("content", item)
            video = container.get("videoRenderer") or container.get("videoWithContextRenderer")
            if isinstance(video, dict):
                try:
                    row = _video(video)
                except (AttributeError, KeyError, TypeError):
                    continue
                if row:
                    rows.setdefault(row["videoId"], row)
            if len(rows) >= 30:
                return rows.values()
    return rows.values()


def _account_results(token, query):
    rows = {}
    for item in google_api.search_videos(token, query):
        if not isinstance(item, dict):
            continue
        identity, text = item.get("id"), item.get("snippet")
        if not isinstance(identity, dict) or not isinstance(text, dict):
            continue
        title, channel = text.get("title"), text.get("channelTitle", "")
        if not isinstance(title, str) or not isinstance(channel, str):
            continue
        row = _video({"videoId": identity.get("videoId"), "title": {"simpleText": unescape(title)},
                      "ownerText": {"simpleText": unescape(channel)}})
        if row:
            rows.setdefault(row["videoId"], row)
    return rows.values()


def _spellings(*names):
    return {keywords.normalize(form) for name in names for form in (name, keywords.romanize(name))} - {""}


def _rank(row, target, original_id, artists, titles):
    found = keywords.describe(row)
    row["artist"] = found["artist"]
    channel = keywords.normalize(row["channel"])
    credit = keywords.normalize(found["artist"])
    if not credit and channel in artists:
        credit = channel
        row["artist"] = row["channel"]
    title = keywords.normalize(found["base"])
    if keywords.duration_match(target, row) is False:
        return 25, "The recording length differs. Check whether this is a clip or another version."
    if keywords.normalize(found["edition"]) != keywords.normalize(target["edition"]):
        return 5, "Different or missing recording version. Check for a cover, live version or remix."
    if row["videoId"] == original_id:
        return 100, "This is the playlist's YouTube video ID."
    same_artist = credit in artists or any(keywords.normalize(name) in artists
                                           for name in keywords.alternate_titles(found["artist"]))
    topic = channel == credit + " topic"
    if title in titles or any(keywords.normalize(name) in titles for name in keywords.alternate_titles(found["base"])):
        if same_artist:
            if title != keywords.normalize(target["base"]) or credit != keywords.normalize(target["artist"]):
                return 83, "Alternative title or artist spelling. Check the recording."
            if topic:
                return 98, "Title, artist and version match the artist’s Topic channel."
            if channel in artists or channel in (credit + " official", credit + "vevo"):
                return 92, "Title, artist and version match the channel."
            return 78, "Artist and title match. Check the uploader."
        if artists and credit:
            return 20, "Same title with a different artist."
        return 69 if topic else 62, "Title matches. Check the artist."
    if same_artist and any(sorted(title.split()) == sorted(t.split()) for t in titles):
        return 60, "Artist and title words match in a different order."
    return 15 if same_artist else 0, "Check the artist and title."


def find(track: dict, query: str, account=None, *, auto_fallback=False) -> list[dict]:
    """Handle IDs offline. Only a deliberate account search can request a token."""
    if not isinstance(track, dict) or not isinstance(query, str):
        raise ValueError("Choose a track and enter search terms or a YouTube link.")
    fields = {key: _field(track, key) for key in ("title", "artist", "channel")}
    duration = keywords.duration_seconds(track.get("durationSeconds"))
    original = track.get("videoId")
    if not isinstance(original, str) or not _ID.fullmatch(original):
        original = ""
    query = query.strip()
    vid = video_id(query) if query else original
    if vid:
        if vid == original:
            if duration:
                fields["durationSeconds"] = duration
            return [dict(fields, videoId=vid, level="strong", reason="This is the playlist's YouTube video ID.")]
        return [dict(fields, videoId=vid, channel="", level="possible",
                     reason="Pasted link. Check the track details. The video was not opened.")]
    aliases = track.get("artistAliases", [])
    if not isinstance(aliases, list) or len(aliases) > 8 or any(
            not isinstance(name, str) or len(name) > 128 for name in aliases):
        raise ValueError("Use up to eight artist aliases of at most 128 characters each.")
    fields.update(durationSeconds=duration, album=_field(track, "album"), language=_field(track, "language"))
    target = keywords.describe(fields, aliases)
    if not query and target["variants"]:
        query = target["variants"][0]
    if not query or len(query) > 512 or _LINK.search(query):
        raise ValueError("Enter 1–512 characters or paste a valid YouTube video link.")
    if account is not None:
        videos = _account_results(account(), query)
    else:
        try:
            videos = _results(query)
        except (OSError, HTTPException):
            raise ValueError("Could not reach YouTube. " + _FALLBACK) from None
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise ValueError("YouTube did not provide readable search results. " + _FALLBACK) from None
    artists = _spellings(target["artist"], *keywords.alternate_titles(target["artist"]), *aliases)
    titles = _spellings(target["base"], *keywords.alternate_titles(target["base"]))
    rows = {}

    def collect(items, fallback=""):
        for row in items:
            if row["videoId"] in rows:
                continue
            score, reason = _rank(row, target, original, artists, titles)
            row.update(level="strong" if score >= 90 else "possible" if score >= 50 else "weak", reason=reason)
            if fallback:
                row["fallbackQuery"] = fallback
            rows[row["videoId"]] = (score, row)

    collect(videos)
    if auto_fallback is True and account is None and not any(score >= 50 for score, _ in rows.values()):
        alternate = next((term for term in keywords.alternatives(target, query, aliases)
                          if not _LINK.search(term)), None)
        if alternate:
            try:
                collect(_results(alternate), alternate)
            except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError, RecursionError):
                if not rows:
                    raise ValueError("YouTube could not return the alternate search. " + _FALLBACK) from None
    ranked = list(rows.values())
    ranked.sort(key=lambda entry: -entry[0])
    return [row for _, row in ranked[:12]]
