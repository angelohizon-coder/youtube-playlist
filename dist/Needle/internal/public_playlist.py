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
_VIDEOS = {"playlistVideoRenderer", "lockupViewModel", "richItemRenderer"}
_CURSORS = {"continuationItemRenderer", "continuationItemViewModel"}
_HIDDEN = re.compile(
    r"(?:(?P<count>one|[1-9]\d{0,4}|[1-9]\d?,\d{3}) |some )?"
    r"(?:unavailable (?:videos?|songs?|tracks?) (?:is|are) hidden"
    r"|(?:videos?|songs?|tracks?)(?: in this playlist)? (?:is|are) unavailable)"
)


class PlaylistTracks(list):
    """Actual returned rows only. None means YouTube hid an unspecified number."""
    omitted: int | None = 0


class PlaylistError(ValueError):
    """Report only a safe diagnosis and the validated playlist ID to the UI."""

    def __init__(self, playlist_id, detail):
        self.playlist_id = playlist_id
        super().__init__(detail + " " + _FALLBACK)


class _ResponseError(ValueError):
    def __init__(self, status):
        self.status = status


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
        raise _ResponseError(error.code) from None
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
    if isinstance(value, str):
        return value.strip()
    return (value.get("simpleText") or value.get("content") or
            "".join(run["text"] for run in value.get("runs", []))).strip()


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


def _lockup(item):
    """Map a modern video card to the same fields used by playlistVideoRenderer."""
    if item.get("contentType") != "LOCKUP_CONTENT_TYPE_VIDEO":
        raise ValueError
    model = item.get("metadata", {}).get("lockupMetadataViewModel", {})
    rows = model.get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", [])
    parts = rows[0].get("metadataParts", []) if rows else []
    channel = parts[0].get("text", {}) if parts else {}
    tap = item.get("rendererContext", {}).get("commandContext", {}).get("onTap", {})
    endpoint = tap.get("innertubeCommand", {})
    video = dict(videoId=item.get("contentId"), title=model.get("title", {}), shortBylineText=channel,
                 navigationEndpoint=endpoint, isPlayable=item.get("isPlayable", True),
                 unplayableText=item.get("unplayableText"))
    image = item.get("contentImage", {}).get("thumbnailViewModel", {})
    for overlay in image.get("overlays", []):
        for badge in overlay.get("thumbnailBottomOverlayViewModel", {}).get("badges", []):
            label = badge.get("thumbnailBadgeViewModel", {}).get("text")
            if label and (seconds := keywords.duration_seconds(_text(label))):
                video["lengthSeconds"] = seconds
                return video
    return video


def _video(row):
    if "richItemRenderer" in row:
        row = row["richItemRenderer"]["content"]
        if "reelItemRenderer" in row:
            reel = row["reelItemRenderer"]
            return dict(reel, title=reel.get("headline", {}))
    if "lockupViewModel" in row:
        return _lockup(row["lockupViewModel"])
    return row["playlistVideoRenderer"]


def _track(item, playlist_id):
    watch = item.get("navigationEndpoint", {}).get("watchEndpoint", {})
    if watch.get("playlistId", playlist_id) != playlist_id:
        raise ValueError
    title = _text(item.get("title", {}))
    channel = _text(item.get("shortBylineText") or item.get("longBylineText") or {})
    video_id = item.get("videoId") or ""
    blocked = item.get("isPlayable") is False or bool(item.get("unplayableText"))
    if (not title and not video_id and not blocked) or len(title) + len(channel) > 512:
        raise ValueError
    if watch.get("videoId", video_id) != video_id or (video_id and not google_api._ID.fullmatch(video_id)):
        raise ValueError
    return dict(title=title or "Unavailable video", videoId=video_id, channel=channel, **duration(item),
                artist=channel.removesuffix(" - Topic") if channel.endswith(" - Topic") else "",
                unavailable=blocked or not title or not video_id or google_api.unavailable_title(title))


def _verify_identity(data, listing, playlist_id, tab):
    # YouTube sometimes identifies the playlist only in the page header or
    # canonical URL. Never infer the identity from recommendations or ads.
    header = data.get("header", {})
    modern = header.get("pageHeaderRenderer", {})
    model = modern.get("content", {}).get("pageHeaderViewModel", {})
    metadata = data.get("metadata", {}).get("playlistMetadataRenderer", {})
    sources = (listing, header.get("playlistHeaderRenderer", {}), modern, model, metadata)
    ids = {source["playlistId"] for source in sources if "playlistId" in source}
    browse_id = tab.get("endpoint", {}).get("browseEndpoint", {}).get("browseId", "")
    if browse_id.startswith("VL"):
        ids.add(browse_id[2:])
    canonical = data.get("microformat", {}).get("microformatDataRenderer", {}).get("urlCanonical")
    if canonical:
        ids.add(google_api._source_id(canonical))
    if ids != {playlist_id}:
        raise PlaylistError(playlist_id, "Needle could not verify the playlist ID on YouTube’s page.")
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
        total = re.fullmatch(r"([0-9]+(?:[,\s][0-9]{3})*)\s*(?:videos?|songs?|tracks?)", count.strip(), re.I)
        if total:
            totals.add(int(re.sub(r"[,\s]", "", total[1])))
        elif i == 0 and count:
            # Some legacy headers expose only the number in numVideosText.
            totals.add(int(count.replace(",", "")))
    if len(totals) > 1:
        raise ValueError
    return totals.pop() if totals else None


def _alerts(page, playlist_id, hidden=None):
    """Return None for no notice, zero for unspecified omissions, or a stated count."""
    if "error" in page:
        raise PlaylistError(playlist_id, "YouTube returned an error while reading the public playlist.")
    for item in page.get("alerts", []):
        alert = item.get("alertRenderer") or item.get("alertWithButtonRenderer", {})
        message = " ".join(_text(alert.get("text", {})).casefold().split()).rstrip(".")
        notice = _HIDDEN.fullmatch(message)
        if not notice or alert.get("type") not in ("INFO", "WARNING"):
            raise PlaylistError(playlist_id, "YouTube flagged this playlist as unavailable or incomplete.")
        count = 1 if notice["count"] == "one" else int((notice["count"] or "0").replace(",", ""))
        if hidden and count and hidden != count:
            raise PlaylistError(playlist_id, "YouTube changed the number of hidden tracks during the scan.")
        hidden = hidden or count
    return hidden


def _listing(data, playlist_id):
    contents = data["contents"]
    browse = contents.get("twoColumnBrowseResultsRenderer") or contents["singleColumnBrowseResultsRenderer"]
    lists = []
    for tab in browse["tabs"]:
        page = tab.get("tabRenderer", {})
        if page.get("selected") is False:
            continue
        # Only the video section's own continuation belongs to the playlist.
        # A sibling continuation at the section-list level can load other content.
        for section in page.get("content", {}).get("sectionListRenderer", {}).get("contents", []):
            group = section.get("itemSectionRenderer", {})
            items = group.get("contents", [])
            if any(_VIDEOS.intersection(item) for item in items):
                lists.append((group, page, True))
            else:
                for item in items:
                    if "playlistVideoListRenderer" in item:
                        lists.append((item["playlistVideoListRenderer"], page, False))
    if len(lists) != 1:
        raise PlaylistError(playlist_id, "Needle could not identify a single track list on this YouTube page.")
    listing, tab, direct = lists[0]
    model = _verify_identity(data, listing, playlist_id, tab)
    total = _expected_count(data, model)
    rows = _rows(listing)
    if direct and total is None and "playlistId" not in listing:
        # A page can also contain unrelated video cards. Without a count,
        # require the video endpoints to reference this exact playlist.
        for row in rows:
            if _VIDEOS.intersection(row):
                watch = _video(row).get("navigationEndpoint", {}).get("watchEndpoint", {})
                if watch.get("playlistId") != playlist_id:
                    raise PlaylistError(playlist_id, "YouTube did not identify which videos belong to the playlist.")
    return rows, total


def _rows(listing):
    rows = listing["contents"]
    if listing.get("continuations"):
        # Older playlist sections store their next-page token beside the rows.
        continuation, = listing["continuations"]
        token = continuation["nextContinuationData"]["continuation"]
        rows = [*rows, {"continuationItemRenderer": {"continuationEndpoint": {
            "continuationCommand": {"token": token}}}}]
    return rows


def _browse(version, deadline, **fields):
    body = {"context": {"client": {"clientName": "WEB", "clientVersion": version, "hl": "en"}}, **fields}
    request = Request(_HOST + _BROWSE, data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    return json.loads(_read(request, deadline))


def _first_page(html, playlist_id):
    # Decode only the JSON object. Never execute page scripts or follow page links.
    match = _INITIAL.search(html)
    if not match:
        raise PlaylistError(playlist_id, "YouTube returned a page without public playlist data.")
    data, _ = json.JSONDecoder().raw_decode(html, match.end())
    hidden = _alerts(data, playlist_id)
    rows, total = _listing(data, playlist_id)
    return rows, total, hidden


def _next_page(cursor, version, deadline, playlist_id, hidden):
    page = _browse(version, deadline, continuation=cursor)
    hidden = _alerts(page, playlist_id, hidden)
    # Unrelated response actions (e.g. tracking updates) are not track pages.
    pages = []
    for field in ("onResponseReceivedActions", "onResponseReceivedEndpoints", "onResponseReceivedCommands"):
        for action in page.get(field, []):
            if "appendContinuationItemsAction" in action:
                pages.append(action["appendContinuationItemsAction"]["continuationItems"])
    continuation = page.get("continuationContents", {}).get("playlistVideoListContinuation")
    if continuation is not None:
        if continuation.get("playlistId", playlist_id) != playlist_id:
            raise ValueError
        pages.append(_rows(continuation))
    rows, = pages
    return rows, hidden


def _cursor(row):
    # Never use a URL from the page. Only extract one unambiguous browse token.
    if "continuationItemViewModel" in row:
        wrapper = row["continuationItemViewModel"]["continuationCommand"]
        endpoint = wrapper["innertubeCommand"]
    else:
        wrapper = {}
        endpoint = row["continuationItemRenderer"]["continuationEndpoint"]
    commands = endpoint.get("commandExecutorCommand", {}).get("commands", [])
    tokens = []
    for command in (wrapper, endpoint, *commands):
        if "continuationCommand" not in command and command is not endpoint and command is not wrapper:
            continue
        meta = command.get("commandMetadata", {}).get("webCommandMetadata", {})
        if meta.get("apiUrl", _BROWSE) != _BROWSE:
            raise ValueError
        if "continuationCommand" in command:
            tokens.append(command["continuationCommand"]["token"])
    token, = tokens
    if not isinstance(token, str) or not token.strip() or len(token) > 16384:
        raise ValueError
    return token


def _includes_visible_tracks(full, rows, hidden, playlist_id):
    """An expanded view must add unavailable slots and retain the visible songs in order."""
    visible = [_track(_video(row), playlist_id) for row in rows if _VIDEOS.intersection(row)]
    minimum = max(1, hidden)
    if len(full) < len(visible) + minimum or sum(t["unavailable"] for t in full) < minimum:
        return False
    # Consume each ID once so repeated songs cannot collapse into one.
    ids = (track["videoId"] for track in full if not track["unavailable"])
    return all(item["videoId"] in ids for item in visible if not item["unavailable"])


def _collect(playlist_id):
    deadline = time.monotonic() + 90
    params = urlencode({"list": playlist_id, "hl": "en"})
    request = Request(_HOST + "/playlist?" + params, headers={"Accept": "text/html", "Accept-Language": "en"})
    html = _read(request, deadline)
    match = _VERSION.search(html)
    version = match[1] if match else None
    rows, total, hidden = _first_page(html, playlist_id)
    if hidden is not None and version:
        # Prefer actual unavailable entries at their original positions. The
        # optional expanded view may itself be missing or still hide tracks.
        # Never mix its rows or cursors into the original public listing.
        try:
            expanded = _browse(version, deadline, browseId="VL" + playlist_id, params="wgYCCAA%3D")
            if _alerts(expanded, playlist_id) is None:
                expanded_rows, expanded_total = _listing(expanded, playlist_id)
                expected = expanded_total if expanded_total is not None else total
                if expected is not None and (total is None or expected in (total, total + hidden)):
                    full = _read_pages(playlist_id, expanded_rows, expected, None, version, deadline)
                    if full.omitted == 0 and _includes_visible_tracks(full, rows, hidden, playlist_id):
                        return full
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            # The independently verified visible page is still useful. It must
            # complete every page and satisfy the checks below before returning.
            pass
    return _read_pages(playlist_id, rows, total, hidden, version, deadline)


def _read_pages(playlist_id, rows, total, hidden, version, deadline):
    if total is not None and total > 10000:
        raise PlaylistError(playlist_id, "The playlist exceeds Needle’s limit of 10,000 tracks.")
    tracks = PlaylistTracks()
    position = 0
    seen = set()
    while True:
        cursor = None
        if not isinstance(rows, list) or not rows:
            raise PlaylistError(playlist_id, f"YouTube returned no more tracks after {len(tracks)} entries.")
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or len((_VIDEOS | _CURSORS).intersection(row)) != 1:
                raise ValueError
            if _VIDEOS.intersection(row):
                if len(tracks) >= 10000:
                    raise PlaylistError(playlist_id, "The playlist exceeds Needle’s limit of 10,000 tracks.")
                item = _video(row)
                index = _text(item.get("index", {})).replace(",", "")
                if index and not re.fullmatch(r"[1-9][0-9]{0,4}", index):
                    raise ValueError
                number = int(index) if index else position + 1
                # Some pages renumber the visible tracks and others leave gaps.
                # Only an explicit availability notice can explain a forward gap.
                if number <= position or number > 10000 or (hidden is None and number != position + 1):
                    raise ValueError
                position = number
                tracks.append(_track(item, playlist_id))
            else:
                if not i or i != len(rows) - 1:
                    raise ValueError
                cursor = _cursor(row)
        if cursor is None:
            difference = total - len(tracks) if total is not None else 0
            gaps = position - len(tracks)
            if difference < 0 or (difference and hidden not in (0, difference)):
                raise PlaylistError(playlist_id, f"YouTube listed {total} tracks but returned {len(tracks)}.")
            if (hidden and gaps > hidden) or (difference and gaps > difference):
                raise PlaylistError(playlist_id, "YouTube skipped more entries than it reported.")
            if hidden is not None:
                # The header sometimes counts only visible items. Do not invent
                # placeholders or silently label a visible-only import complete.
                tracks.omitted = hidden or difference or None
            return tracks
        if not version or cursor in seen or len(seen) >= 99:
            raise PlaylistError(playlist_id, f"YouTube did not provide a usable next page after {len(tracks)} tracks.")
        seen.add(cursor)
        rows, hidden = _next_page(cursor, version, deadline, playlist_id, hidden)


def playlist(url: str) -> PlaylistTracks:
    """Read every public page and distinguish hidden entries from failed imports."""
    playlist_id = google_api._source_id(url)
    try:
        return _collect(playlist_id)
    except PlaylistError:
        raise
    except _ResponseError as error:
        detail = f"YouTube did not serve the public playlist (HTTP {error.status})."
    except TimeoutError:
        detail = "YouTube took too long to return the playlist. Try again."
    except (OSError, HTTPException):
        detail = "Could not reach YouTube. Check your connection or try again."
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        detail = "Needle could not verify the order or format of all YouTube playlist entries."
    raise PlaylistError(playlist_id, detail) from None
