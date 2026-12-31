"""Openverse music metadata only. Never follow provider-supplied media URLs."""

from copy import deepcopy
from email.utils import parsedate_to_datetime
from functools import lru_cache
import http.client
import json
import re
import threading
import time
from urllib.parse import urlencode

import keywords


_AGENT = "NeedleMusicChecker/1.7 ( https://github.com/angelohizon-coder/youtube-playlist )"
_MAX_BYTES = 2 * 1024 * 1024
_PAGE_SIZE = 10
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.ASCII | re.I)
# Active licenses from Openverse's api/api/constants/licenses.py.
_LICENSES = {"by": "CC BY", "by-sa": "CC BY-SA", "by-nd": "CC BY-ND", "by-nc": "CC BY-NC",
             "by-nc-sa": "CC BY-NC-SA", "by-nc-nd": "CC BY-NC-ND",
             "cc0": "CC0", "pdm": "Public Domain Mark"}
_LOCK = threading.Lock()
_NEXT = 0.0
_RETRY_AT = 0.0
_LIMIT = "Openverse's anonymous search limit was reached. Try again later or open the search page."


def _retry_seconds(value):
    # Retry-After can be a delay in seconds or an HTTP date.
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]{1,10}", value):
            return max(1, int(value))
        try:
            return max(1, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OSError, OverflowError):
            pass
    return 60


def _fetch(query):
    global _NEXT, _RETRY_AT
    now = time.monotonic()
    if now < _RETRY_AT:
        raise ValueError(_LIMIT)
    if _NEXT > now:
        time.sleep(_NEXT - now)
    _NEXT = time.monotonic() + 2.0
    params = {"q": query, "category": "music", "license": ",".join(_LICENSES),
              "page_size": _PAGE_SIZE, "peaks": "false"}
    connection = http.client.HTTPSConnection("api.openverse.org", timeout=8)
    try:
        connection.request("GET", "/v1/audio/?" + urlencode(params),
                           headers={"Accept": "application/json", "User-Agent": _AGENT})
        response = connection.getresponse()
        if response.status == 429:
            _RETRY_AT = time.monotonic() + _retry_seconds(response.getheader("Retry-After"))
            raise ValueError(_LIMIT)
        if response.status != 200:
            raise ValueError(f"Openverse returned HTTP {response.status}. Try again later.")
        if response.headers.get_content_type() != "application/json":
            raise ValueError("Openverse did not return catalog data.")
        payload = response.read(_MAX_BYTES + 1)
        if len(payload) > _MAX_BYTES:
            raise ValueError("Openverse returned too much data. Try a narrower search.")
        try:
            return json.loads(payload.decode("utf-8-sig"))
        except (ValueError, RecursionError) as exc:
            raise ValueError("Openverse returned unreadable catalog data.") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Could not reach Openverse. Try again later.") from exc
    finally:
        connection.close()


def _text(value):
    return " ".join(value.split())[:512] if isinstance(value, str) else ""


@lru_cache(maxsize=64)
def _lookup(query):
    data = _fetch(query)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("Openverse returned unreadable catalog data.")
    rows = {}
    for item in data["results"][:_PAGE_SIZE]:
        if not isinstance(item, dict) or item.get("category") != "music":
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not _UUID.fullmatch(identifier):
            continue
        title = _text(item.get("title"))
        code = _text(item.get("license")).lower()
        label = _LICENSES.get(code)
        if not title or not label:
            continue
        version = item.get("license_version")
        if version not in (None, ""):
            versions = ("1.0",) if code in ("cc0", "pdm") else ("1.0", "2.0", "2.1", "2.5", "3.0", "4.0")
            if version not in versions:
                continue
            label += " " + version
        # The source's creation date can be its upload date, not the release date.
        identifier = identifier.lower()
        rows[identifier] = dict(title=title, artist=_text(item.get("creator")), album="", albumId="",
                                aliases=[], date="", license=label,
                                url="https://openverse.org/audio/" + identifier)
        millis = item.get("duration")
        if type(millis) is int and 0 < millis <= 604800000:
            if seconds := keywords.duration_seconds(millis / 1000):
                rows[identifier]["durationSeconds"] = seconds
    return list(rows.values())


def search(query: str) -> list[dict]:
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise ValueError("Use 1–200 characters to search Openverse.")
    with _LOCK:
        return deepcopy(_lookup(" ".join(query.split())))


def clear_cache():
    # Erasing previous searches must not discard the provider's retry window.
    _lookup.cache_clear()
