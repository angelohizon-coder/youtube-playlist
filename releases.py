"""On-demand searches of public Nyaa audio listings. Only return detail pages."""

import http.client
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode


_HOST = "nyaa.si"
_CATEGORIES = {"any": "2_0", "lossless": "2_1", "lossy": "2_2"}
_MAX_BYTES = 1024 * 1024
_BAD_FEED = "Nyaa returned an unreadable listing feed. Open the search page instead."


def _path(query: str, quality: str, *, feed: bool) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Enter a song, artist or album to search for.")
    if len(query) > 512:
        raise ValueError("Shorten the search to 512 characters or fewer.")
    if not isinstance(quality, str) or quality not in _CATEGORIES:
        raise ValueError("Select any, lossless or lossy audio.")
    params = {"f": "0", "c": _CATEGORIES[quality], "q": query.strip()}
    if feed:
        params["page"] = "rss"
    return "/?" + urlencode(params)


def search_url(query: str, quality: str = "any") -> str:
    """Build a browser link locally, without contacting the index."""
    return f"https://{_HOST}" + _path(query, quality, feed=False)


def _parse_feed(raw: bytes) -> list[dict[str, str]]:
    try:
        # Limit the parser to UTF-8 and exclude DTDs and entity declarations.
        xml = raw.decode("utf-8-sig")
        if "\x00" in xml or "<!DOCTYPE" in xml or "<!ENTITY" in xml:
            raise ValueError(_BAD_FEED)
        root = ET.fromstring(xml)
    except (ET.ParseError, UnicodeError) as exc:
        raise ValueError(_BAD_FEED) from exc
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError(_BAD_FEED)

    results = []
    seen = set()
    for item in root.findall("channel/item"):
        # The RSS link field points at a download. Only the GUID identifies a page.
        url = (item.findtext("guid") or "").strip()
        if not re.fullmatch(r"https://nyaa\.si/view/[0-9]+", url) or url in seen:
            continue
        title = " ".join((item.findtext("title") or "").split())
        if not title or re.search(r"magnet:|https?://", title, re.I):
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate") or "").date().isoformat()
        except (ValueError, OverflowError):
            date = ""
        size = (item.findtext("{*}size") or "").strip()
        seeds = (item.findtext("{*}seeders") or "").strip()
        results.append({
            "title": title[:512],
            "url": url,
            "size": size if re.fullmatch(r"[0-9.,]+ ?(?:[KMGT]i?)?B", size, re.I) else "",
            "date": date,
            "seeders": seeds if re.fullmatch(r"[0-9]+", seeds) else "",
        })
        seen.add(url)
        if len(results) == 20:
            break
    if not results and root.find("channel/item") is not None:
        raise ValueError(_BAD_FEED)
    return results


def lookup(query: str, quality: str = "any") -> list[dict[str, str]]:
    """Fetch just the requested listing feed. HTTPSConnection never follows redirects."""
    path = _path(query, quality, feed=True)
    connection = http.client.HTTPSConnection(_HOST, timeout=10)
    try:
        connection.request("GET", path, headers={
            "User-Agent": "MusicLibraryChecker/1.0",
            "Accept": "application/rss+xml, application/xml, text/xml",
        })
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"Nyaa search returned HTTP {response.status}. Try again later.")
        if response.headers.get_content_type() not in {
            "application/rss+xml", "application/xml", "text/xml"
        }:
            raise ValueError(_BAD_FEED)
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError(_BAD_FEED)
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Could not reach Nyaa. Check your connection or try again later.") from exc
    finally:
        connection.close()
    return _parse_feed(raw)
