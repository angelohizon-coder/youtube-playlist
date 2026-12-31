"""Google desktop sign-in and read-only playlist and Drive metadata access."""

import base64
import hashlib
import json
import re
import secrets
import time
import webbrowser
from collections import deque
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import keywords

from media import EXTENSIONS, MediaFiles


_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN = "https://oauth2.googleapis.com/token"
_YOUTUBE = "https://youtube.googleapis.com/youtube/v3/"
_DRIVE = "https://www.googleapis.com/drive/v3/files"
_PLAYLIST_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.metadata.readonly"
_FOLDER = "application/vnd.google-apps.folder"
_ID = re.compile(r"[a-zA-Z0-9_-]{1,256}")


def parse_credentials(raw: str) -> dict:
    """Only accept an installed client. Never take network endpoints from a file."""
    try:
        client = json.loads(raw.lstrip("\ufeff"))["installed"]
        client_id = client["client_id"]
        secret = client.get("client_secret", "")
        if (re.fullmatch(r"[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", client_id)
                and isinstance(secret, str)):
            config = {"client_id": client_id}
            if secret:
                config["client_secret"] = secret
            return config
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        pass
    raise ValueError("Choose the original Google OAuth JSON downloaded for a Desktop app.")


class _NoRedirect(HTTPRedirectHandler):
    # Never forward a bearer token or OAuth body outside the requested endpoint.
    def redirect_request(self, *args, **kwargs):
        return None


def _http_message(error: HTTPError, service: str) -> str:
    try:
        with error:
            body = json.loads(error.read(65536)).get("error")
        reason = body if isinstance(body, str) else body["errors"][0]["reason"]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, HTTPException):
        reason = ""
    if error.code == 429 or reason in ("quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"):
        return f"{service} reached a request limit. Wait before scanning again."
    if reason == "accessNotConfigured":
        return f"Enable the {service} API in the Google Cloud project for this client and try again."
    if reason in ("invalid_client", "unauthorized_client"):
        return "Google rejected the OAuth client. Import the Desktop app credentials again."
    if error.code == 401 or reason == "invalid_grant":
        return "Google authorization has expired or was revoked. Reconnect your Google account."
    if service == "YouTube" and error.code in (400, 403, 404):
        return ("YouTube could not read this playlist. Check the link, signed-in channel and "
                "YouTube Data API v3 access. Some Music mixes are unavailable.")
    if service == "Google Drive" and error.code in (400, 403, 404):
        return ("Google Drive could not read this folder. Check the folder link, sharing "
                "permissions and Drive API access.")
    return f"{service} returned HTTP {error.code}. Check your Google connection and retry."


def _request(url: str, *, token="", params=None, form=None) -> dict:
    service = "YouTube" if url.startswith(_YOUTUBE) else "Google Drive" if url.startswith(_DRIVE) else "Google sign-in"
    if url == _YOUTUBE + "search":
        service = "YouTube search"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if params:
        url += "?" + urlencode(params)
    req = Request(url, urlencode(form).encode("ascii") if form else None, headers)
    try:
        with build_opener(_NoRedirect).open(req, timeout=30) as response:
            payload = json.load(response)
        if isinstance(payload, dict) and "error" not in payload:
            return payload
    except HTTPError as exc:
        raise ValueError(_http_message(exc, service)) from None
    except (OSError, HTTPException):
        raise ValueError(f"Could not reach {service}. Check your internet connection and retry.") from None
    except (ValueError, RecursionError):
        pass
    raise ValueError(f"{service} returned an unreadable response. Retry the request.")


def _browser_code(client_id, scopes, challenge):
    state = secrets.token_urlsafe(32)
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(4)
            super().setup()

        def log_message(self, *args):
            pass  # Never log the authorization code.

        def do_GET(self):
            path, _, query = self.path.partition("?")
            values = parse_qs(query)
            supplied = values.get("state", [""])[0]
            if (path != "/" or self.headers.get("Host") != host or
                    not secrets.compare_digest(state.encode(), supplied.encode())):
                self.send_error(400, "Invalid sign-in callback")
                return
            result["code"] = "" if "error" in values else values.get("code", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Return to the app to check your Google connection. You can close this tab.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        host = f"127.0.0.1:{server.server_port}"
        redirect = "http://" + host
        query = urlencode({
            "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent",
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        })
        if not webbrowser.open(_AUTH + "?" + query):
            raise ValueError("Set a default browser in Windows, then try signing in again.")
        server.timeout = 1
        deadline = time.monotonic() + 180
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if not result:
        raise ValueError("Google sign-in timed out. Reconnect and finish within three minutes.")
    if not result["code"]:
        raise ValueError("Google sign-in was canceled or denied. Try connecting again.")
    return result["code"], redirect


def authorize(config: dict, drive: bool) -> str:
    """Request an offline grant using a fresh loopback port and PKCE verifier."""
    scopes = [_PLAYLIST_SCOPE, _DRIVE_SCOPE] if drive else [_PLAYLIST_SCOPE]
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    try:
        code, redirect = _browser_code(config["client_id"], scopes, challenge.decode("ascii"))
    except (OSError, webbrowser.Error):
        raise ValueError("Could not start Google sign-in. Check your default browser and retry.") from None
    grant = _request(_TOKEN, form={
        **config, "grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect, "code_verifier": verifier,
    })
    if not set(scopes).issubset(grant.get("scope", "").split()):
        raise ValueError("Reconnect Google and approve all requested read-only permissions.")
    if not grant.get("refresh_token"):
        raise ValueError("Google did not grant offline access. Reconnect your Google account.")
    return grant["refresh_token"]


def access_token(config: dict, refresh_token: str) -> str:
    grant = _request(_TOKEN, form={
        **config, "refresh_token": refresh_token, "grant_type": "refresh_token",
    })
    if not grant.get("access_token"):
        raise ValueError("Could not refresh the Google session. Reconnect your account.")
    return grant["access_token"]


def _items(url, token, key, **params):
    visited = set()
    while True:
        page = _request(url, token=token, params=params.copy())
        if page.get("incompleteSearch") or not isinstance(page.get(key), list):
            raise ValueError("Google returned an incomplete listing. Retry or choose a smaller folder.")
        yield from page[key]
        next_token = page.get("nextPageToken")
        if not next_token:
            break
        if next_token in visited:
            raise ValueError("Google repeated a results page. Retry the scan.")
        visited.add(next_token)
        params["pageToken"] = next_token


def search_videos(token: str, query: str) -> list[dict]:
    """Fetch one page of video identities only through the optional connected account."""
    result = _request(_YOUTUBE + "search", token=token, params={
        "part": "snippet", "q": query, "type": "video", "maxResults": 25,
        "fields": "items(id/videoId,snippet(title,channelTitle))",
    })
    items = result.get("items", [])
    if not isinstance(items, list):
        raise ValueError("YouTube search returned unreadable results.")
    return items[:25]


def playlists(token: str) -> list[dict]:
    items = _items(_YOUTUBE + "playlists", token, "items", part="snippet", mine="true",
                   maxResults=50, fields="nextPageToken,items(id,snippet(title))")
    return [{"id": item["id"], "title": item["snippet"]["title"]} for item in items]


def _source_id(value: str, drive=False) -> str:
    """Extract the opaque ID locally. No user-supplied URL is requested."""
    value = value.strip()
    if _ID.fullmatch(value):
        return value
    if drive and not value:
        return "root"
    try:
        url = urlsplit(value if "://" in value else "https://" + value)
        if url.scheme in ("https", "http") and not url.username:
            params = parse_qs(url.query)
            if drive and url.netloc.lower() == "drive.google.com":
                if re.fullmatch(r"/drive/(?:u/\d+/)?my-drive/?", url.path):
                    return "root"
                match = re.fullmatch(r"/(?:drive/)?(?:u/\d+/)?folders/([\w-]+)/?", url.path)
                if match:
                    value = match[1]
                elif url.path == "/open":
                    value = params.get("id", [""])[0]
            elif not drive and url.netloc.lower() in (
                    "youtube.com", "www.youtube.com", "music.youtube.com", "m.youtube.com", "youtu.be"):
                value = params.get("list", [""])[0]
            if _ID.fullmatch(value):
                return value
    except ValueError:
        pass
    if drive:
        raise ValueError("Paste a Google Drive folder link or ID, or leave it blank for My Drive.")
    raise ValueError("Paste a YouTube or YouTube Music playlist link containing list=, or a playlist ID.")


def playlist(token: str, url: str) -> list[dict]:
    items = _items(
        _YOUTUBE + "playlistItems", token, "items", part="snippet",
        playlistId=_source_id(url), maxResults=50,
        fields="nextPageToken,items(snippet(title,videoOwnerChannelTitle,resourceId(videoId)))",
    )
    tracks = []
    for item in items:
        snippet = item.get("snippet") or {}
        title = (snippet.get("title") or "").strip()
        channel = (snippet.get("videoOwnerChannelTitle") or "").strip()
        video_id = (snippet.get("resourceId") or {}).get("videoId", "")
        tracks.append({
            "title": title or "Unavailable video", "channel": channel, "videoId": video_id,
            "artist": channel.removesuffix(" - Topic") if channel.endswith(" - Topic") else "",
            "unavailable": not title or not video_id or title.casefold() in
                           {"private video", "deleted video", "[private video]", "[deleted video]"},
        })
    if not tracks:
        raise ValueError("YouTube returned no items. The playlist may be empty or unsupported.")
    return tracks


def drive_files(token: str, folder: str) -> MediaFiles:
    """Walk real folders in batches, keeping shortcuts outside the selected tree."""
    root = _request(_DRIVE + "/" + _source_id(folder, drive=True), token=token, params={
        "supportsAllDrives": "true", "fields": "id,name,mimeType,trashed,driveId",
    })
    if root.get("trashed") or root.get("mimeType") != _FOLDER:
        raise ValueError("Choose an accessible Google Drive folder outside the trash.")
    corpus = {"corpora": "user"}
    if root.get("driveId"):
        corpus = {"corpora": "drive", "driveId": root["driveId"], "includeItemsFromAllDrives": "true"}
    pending = deque([(root["id"], root["name"])])
    seen = {root["id"]}
    files = MediaFiles()
    while pending:
        batch = dict(pending.popleft() for _ in range(min(30, len(pending))))
        parents = " or ".join(f"'{key}' in parents" for key in batch)
        children = _items(
            _DRIVE, token, "files", **corpus, q=f"trashed = false and ({parents})",
            supportsAllDrives="true", spaces="drive", pageSize=1000,
            fields="nextPageToken,incompleteSearch,files(id,name,mimeType,parents,trashed,videoMediaMetadata(durationMillis))",
        )
        files.subfolder_count += len(batch) - int(root["id"] in batch)
        for item in children:
            file_id = item["id"]
            if item.get("trashed") or file_id in seen:
                continue
            parent = next((key for key in item.get("parents", []) if key in batch), None)
            if not parent:
                raise ValueError("A Drive folder changed during the scan. Please scan again.")
            seen.add(file_id)
            name, mime = item["name"], item.get("mimeType", "")
            path = batch[parent] + "/" + name
            if mime == _FOLDER:
                pending.append((file_id, path))
            elif not mime.startswith("application/vnd.google-apps.") and (
                    mime.startswith(("audio/", "video/")) or name.lower().endswith(EXTENSIONS)):
                entry = {"id": file_id, "name": name, "path": path,
                         "url": f"https://drive.google.com/file/d/{file_id}/view"}
                metadata = item.get("videoMediaMetadata") or {}
                millis = str(metadata.get("durationMillis", "")) if isinstance(metadata, dict) else ""
                if re.fullmatch(r"[0-9]{1,10}", millis) and (seconds := keywords.duration_seconds(int(millis) / 1000)):
                    entry["durationSeconds"] = seconds
                files.append(entry)
    return files
