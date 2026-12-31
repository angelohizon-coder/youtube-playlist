"""Read playlist metadata from a public YouTube page without account access."""
import json
import queue
import re
import threading
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

import google_api
import keywords


_HOST = "https://www.youtube.com"
_BROWSE = "/youtubei/v1/browse"
_MAX_BYTES = 8 * 1024 * 1024
_PAGE_TIMEOUT = 15
_NETWORK = threading.Lock()
_INITIAL = re.compile(r"""(?:\bytInitialData|window\[['"]ytInitialData['"]\])\s*=\s*(?=\{)""")
_VERSION = re.compile(r'"INNERTUBE_(?:CONTEXT_)?CLIENT_VERSION"\s*:\s*"([0-9.]{1,48})"')
_FALLBACK = "Use Paste list to import the track names instead."


# urllib's timeout applies separately to each address and socket operation.
# Bound caller wait even during DNS resolution. A stalled connection cannot
# launch a second request or prevent the Windows app from exiting.
def _open(request, until):
    if not _NETWORK.acquire(blocking=False):
        raise TimeoutError
    try:
        timeout = until - time.monotonic()
        if timeout <= 0:
            raise TimeoutError
        with build_opener(google_api._NoRedirect).open(request, timeout=timeout) as response:
            if time.monotonic() >= until:
                raise TimeoutError
            return response.read(_MAX_BYTES + 1)
    except HTTPError as error:
        error.close()
        raise ValueError from None
    finally:
        _NETWORK.release()


def _read(request, deadline):
    until = min(deadline, time.monotonic() + _PAGE_TIMEOUT)
    result = queue.Queue(maxsize=1)

    def fetch():
        try:
            result.put(_open(request, until))
        except Exception as error:
            result.put(error)

    threading.Thread(target=fetch, daemon=True).start()
    try:
        raw = result.get(timeout=max(0, until - time.monotonic()))
    except queue.Empty:
        raise TimeoutError from None
    if isinstance(raw, Exception):
        raise raw
    if len(raw) > _MAX_BYTES:
        raise ValueError
    return raw.decode("utf-8")


def _text(value):
    return (value.get("simpleText") or "".join(run["text"] for run in value.get("runs", []))).strip()


def duration(item):
    seconds = keywords.duration_seconds(item.get("lengthSeconds"))
    if not seconds:
        text = item.get("lengthText")
        if isinstance(text, dict):
            try:
                seconds = keywords.duration_seconds(_text(text))
            except (KeyError, AttributeError, TypeError):
                pass
    return {"durationSeconds": seconds} if seconds else {}


def _track(item, playlist_id, number):
    watch = item.get("navigationEndpoint", {}).get("watchEndpoint", {})
    if watch.get("playlistId", playlist_id) != playlist_id:
        raise ValueError
    index = _text(item.get("index", {})).replace(",", "")
    if index and index != str(number):
        raise ValueError
    title = _text(item.get("title", {}))
    channel = _text(item.get("shortBylineText") or item.get("longBylineText") or {})
    video_id = item.get("videoId") or ""
    if (not title and not video_id) or len(title) + len(channel) > 512:
        raise ValueError
    if video_id and not google_api._ID.fullmatch(video_id):
        raise ValueError
    return dict(title=title or "Unavailable video", videoId=video_id, channel=channel, **duration(item),
                artist=channel.removesuffix(" - Topic") if channel.endswith(" - Topic") else "",
                unavailable=not title or not video_id or item.get("isPlayable") is False or
                title.casefold() in {"private video", "deleted video", "[private video]", "[deleted video]"})


def _verify_identity(data, listing, playlist_id):
    # YouTube sometimes identifies the playlist only in the page header or
    # canonical URL. Never infer the identity from recommendations or ads.
    header = data.get("header", {})
    modern = header.get("pageHeaderRenderer", {})
    model = modern.get("content", {}).get("pageHeaderViewModel", {})
    metadata = data.get("metadata", {}).get("playlistMetadataRenderer", {})
    sources = (listing, header.get("playlistHeaderRenderer", {}), modern, model, metadata)
    ids = {source["playlistId"] for source in sources if "playlistId" in source}
    canonical = data.get("microformat", {}).get("microformatDataRenderer", {}).get("urlCanonical")
    if canonical:
        ids.add(google_api._source_id(canonical))
    if ids != {playlist_id}:
        raise ValueError
    return model


def _expected_count(data, model):
    header = data.get("header", {}).get("playlistHeaderRenderer", {})
    counts = [_text(header.get("numVideosText", {}))]
    sidebar = data.get("sidebar", {}).get("playlistSidebarRenderer", {})
    for item in sidebar.get("items", []):
        stats = item.get("playlistSidebarPrimaryInfoRenderer", {}).get("stats", [])
        if stats:
            counts.append(_text(stats[0]))
    metadata = model.get("metadata", {}).get("contentMetadataViewModel", {})
    for row in metadata.get("metadataRows", []):
        for part in row.get("metadataParts", []):
            counts.append(part.get("text", {}).get("content", ""))
    totals = set()
    for i, count in enumerate(counts):
        total = re.fullmatch(r"([0-9,]+)\s*(?:videos?|songs?|tracks?)", count.strip(), re.I)
        if total:
            totals.add(int(total[1].replace(",", "")))
        elif i == 0 and count:
            # Some legacy headers expose only the number in numVideosText.
            totals.add(int(count.replace(",", "")))
    if len(totals) > 1:
        raise ValueError
    return totals.pop() if totals else None


def _first_page(html, playlist_id):
    # Decode only the JSON object. Never execute page scripts or follow page links.
    match = _INITIAL.search(html)
    if not match:
        raise ValueError
    data, _ = json.JSONDecoder().raw_decode(html, match.end())
    if data.get("alerts") or data.get("error"):
        raise ValueError
    contents = data["contents"]
    browse = contents.get("twoColumnBrowseResultsRenderer") or contents["singleColumnBrowseResultsRenderer"]
    lists = []
    for tab in browse["tabs"]:
        page = tab.get("tabRenderer", {})
        if page.get("selected") is False:
            continue
        for section in page.get("content", {}).get("sectionListRenderer", {}).get("contents", []):
            for item in section.get("itemSectionRenderer", {}).get("contents", []):
                if "playlistVideoListRenderer" in item:
                    lists.append(item["playlistVideoListRenderer"])
    listing, = lists
    if listing.get("continuations"):
        raise ValueError
    model = _verify_identity(data, listing, playlist_id)
    return listing["contents"], _expected_count(data, model)


def _next_page(cursor, version, deadline):
    # Only use an anonymous next-page cursor for the fixed playlist browse endpoint.
    body = {"context": {"client": {"clientName": "WEB", "clientVersion": version, "hl": "en"}},
            "continuation": cursor}
    request = Request(_HOST + _BROWSE, data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    page = json.loads(_read(request, deadline))
    if page.get("alerts") or page.get("error"):
        raise ValueError
    action, = page.get("onResponseReceivedActions") or page["onResponseReceivedEndpoints"]
    return action["appendContinuationItemsAction"]["continuationItems"]


def _collect(playlist_id):
    deadline = time.monotonic() + 90
    params = urlencode({"list": playlist_id, "hl": "en"})
    request = Request(_HOST + "/playlist?" + params, headers={"Accept": "text/html"})
    html = _read(request, deadline)
    rows, total = _first_page(html, playlist_id)
    version = _VERSION.search(html)
    tracks = []
    seen = set()
    while True:
        cursor = None
        if not isinstance(rows, list) or not rows:
            raise ValueError
        for i, row in enumerate(rows):
            if "playlistVideoRenderer" in row:
                if "continuationItemRenderer" in row or len(tracks) >= 10000:
                    raise ValueError
                tracks.append(_track(row["playlistVideoRenderer"], playlist_id, len(tracks) + 1))
            else:
                endpoint = row["continuationItemRenderer"]["continuationEndpoint"]
                path = endpoint["commandMetadata"]["webCommandMetadata"]["apiUrl"]
                if not i or i != len(rows) - 1 or path != _BROWSE:
                    raise ValueError
                cursor = endpoint["continuationCommand"]["token"]
                if not isinstance(cursor, str) or not 0 < len(cursor) <= 16384:
                    raise ValueError
        if cursor is None:
            if total is not None and total != len(tracks):
                raise ValueError
            return tracks
        if not version or cursor in seen or len(seen) >= 99:
            raise ValueError
        seen.add(cursor)
        rows = _next_page(cursor, version[1], deadline)


def playlist(url: str) -> list[dict]:
    """Read the entire anonymous playlist or fail before saving any matches."""
    playlist_id = google_api._source_id(url)
    try:
        return _collect(playlist_id)
    except (OSError, HTTPException):
        raise ValueError("Could not reach YouTube. Check your connection or try again. " + _FALLBACK) from None
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    raise ValueError("YouTube did not show the full playlist without signing in. " + _FALLBACK)
