"""Offline service tests. Google, browser launch and token exchange are mocked."""

import base64
import hashlib
from http.client import HTTPConnection
import io
import json
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

import google_api as google


CLIENT = {"client_id": "123-example.apps.googleusercontent.com", "client_secret": "dummy"}
ROOT = {"id": "ROOT", "name": "My Drive", "mimeType": google._FOLDER}


class GoogleTests(unittest.TestCase):
    def test_import_only_installed_credentials_and_ignore_foreign_endpoints(self):
        raw = json.dumps({"installed": {**CLIENT, "token_uri": "https://example.invalid"}})
        self.assertEqual(google.parse_credentials("\ufeff" + raw), CLIENT)
        for bad in ("{", "{}", "[]", json.dumps({"web": CLIENT}),
                    json.dumps({"installed": {"client_id": 123}})):
            with self.assertRaisesRegex(ValueError, "Desktop app"):
                google.parse_credentials(bad)

    @patch.object(google, "_request")
    @patch.object(google.webbrowser, "open")
    def test_desktop_authorization_rejects_wrong_state_and_binds_pkce(self, browser, request):
        calls = []
        scopes = {google._PLAYLIST_SCOPE, google._DRIVE_SCOPE}
        request.return_value = {"refresh_token": "refresh", "scope": " ".join(scopes)}

        def simulate_browser(url):
            params = parse_qs(urlsplit(url).query)
            redirect = urlsplit(params["redirect_uri"][0])
            self.assertEqual(redirect.hostname, "127.0.0.1")
            self.assertEqual(set(params["scope"][0].split()), scopes)
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertNotIn(CLIENT["client_secret"], url)

            def reply():
                for state in ("unrelated", params["state"][0]):
                    conn = HTTPConnection("127.0.0.1", redirect.port, timeout=4)
                    conn.request("GET", "/?" + urlencode({"state": state, "code": "code1"}))
                    calls.append(conn.getresponse().status)
                    conn.close()
            self.worker = Thread(target=reply)
            self.worker.start()
            return True

        browser.side_effect = simulate_browser
        self.assertEqual(google.authorize(CLIENT, True), "refresh")
        self.worker.join(5)
        self.assertEqual(calls, [400, 200])
        params = parse_qs(urlsplit(browser.call_args.args[0]).query)
        form = request.call_args.kwargs["form"]
        self.assertEqual(form["redirect_uri"], params["redirect_uri"][0])
        self.assertEqual(form["code"], "code1")
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), params["code_challenge"][0])

    @patch.object(google, "_browser_code", return_value=("code", "http://127.0.0.1:1234"))
    @patch.object(google, "_request")
    def test_youtube_only_and_partial_consent(self, request, browser):
        request.return_value = {"refresh_token": "refresh", "scope": google._PLAYLIST_SCOPE}
        self.assertEqual(google.authorize(CLIENT, False), "refresh")
        self.assertEqual(browser.call_args.args[1], [google._PLAYLIST_SCOPE])
        with self.assertRaisesRegex(ValueError, "permissions"):
            google.authorize(CLIENT, True)

    @patch.object(google, "build_opener")
    def test_token_refresh_and_safe_errors(self, build):
        opener = build.return_value.open
        opener.return_value = io.BytesIO(b'{"access_token":"refreshed"}')
        self.assertEqual(google.access_token(CLIENT, "dummy-refresh"), "refreshed")
        req = opener.call_args.args[0]
        self.assertEqual(req.full_url, google._TOKEN)
        self.assertEqual(parse_qs(req.data)["refresh_token".encode()], [b"dummy-refresh"])
        opener.side_effect = HTTPError(google._TOKEN, 400, "detail", {},
                                       io.BytesIO(b'{"error":"invalid_grant","error_description":"private"}'))
        with self.assertRaisesRegex(ValueError, "Reconnect") as exc:
            google.access_token(CLIENT, "dummy-refresh")
        self.assertNotIn("private", str(exc.exception))

    @patch.object(google, "_request")
    def test_music_playlist_pagination_repeats_and_unavailable(self, request):
        track = {"snippet": {"title": "Song", "videoOwnerChannelTitle": "Artist - Topic",
                             "resourceId": {"videoId": "abc123"}}}
        request.side_effect = [
            {"items": [track], "nextPageToken": "more"},
            {"items": [track, {"snippet": {"title": "Private video", "resourceId": {"videoId": "private"}}},
                       {"snippet": {"title": "Deleted video"}}, {},
                       {"snippet": {"title": "[Unavailable video]", "resourceId": {"videoId": "blocked"}}}]},
        ]
        tracks = google.playlist("token", "https://music.youtube.com/playlist?list=PL-1_2&si=foo")
        self.assertEqual(len(tracks), 6)
        self.assertEqual(tracks[0], tracks[1])
        self.assertEqual(tracks[0]["artist"], "Artist")
        self.assertEqual([t["unavailable"] for t in tracks], [False, False, True, True, True, True])
        self.assertEqual(request.call_args.kwargs["params"]["pageToken"], "more")
        self.assertEqual(request.call_args.kwargs["params"]["playlistId"], "PL-1_2")

    @patch.object(google, "_request")
    def test_list_owned_playlists_and_no_items(self, request):
        request.return_value = {"items": [{"id": "PL123", "snippet": {"title": "Music"}}]}
        self.assertEqual(google.playlists("token"), [{"id": "PL123", "title": "Music"}])
        self.assertEqual(request.call_args.kwargs["params"]["mine"], "true")
        request.return_value = {"items": []}
        with self.assertRaisesRegex(ValueError, "unsupported"):
            google.playlist("token", "PL123")

    @patch.object(google, "_request")
    def test_invalid_urls_rejected_before_network(self, request):
        for value in ("https://www.youtube.com/watch?v=1234", "https://youtube.com.invalid/?list=1234",
                      "file:///something", "https://music.youtube.com/playlist?list=a%26b"):
            with self.assertRaises(ValueError):
                google.playlist("token", value)
        for value in ("https://drive.google.com/file/d/123/view", "folder' or trashed=true"):
            with self.assertRaises(ValueError):
                google.drive_files("token", value)
        request.assert_not_called()

    @patch.object(google, "_request")
    def test_recursive_metadata_scan_skips_trash_shortcuts_and_non_media(self, request):
        request.side_effect = [
            ROOT,
            {"files": [], "nextPageToken": "more"},
            {"files": [
                {"id": "trash", "trashed": True},
                {"id": "folder", "name": "Music", "parents": ["ROOT"], "mimeType": google._FOLDER},
                {"id": "shortcut", "name": "song.mp3", "parents": ["ROOT"],
                 "mimeType": "application/vnd.google-apps.shortcut"},
                {"id": "text", "name": "notes.txt", "parents": ["ROOT"]},
                {"id": "video", "name": "film", "mimeType": "video/mp4", "parents": ["ROOT"],
                 "videoMediaMetadata": {"durationMillis": "145055"}},
            ]},
            {"files": [
                {"id": "audio", "name": "song.MP3", "parents": ["folder"]},
                {"id": "audio", "name": "song.MP3", "parents": ["folder"]},
            ]},
        ]
        files = google.drive_files("token", "")
        self.assertEqual([f["path"] for f in files], ["My Drive/film", "My Drive/Music/song.MP3"])
        self.assertEqual(files[0]["durationSeconds"], 145)
        self.assertNotIn("durationSeconds", files[1])
        self.assertIn("videoMediaMetadata(durationMillis)", request.call_args.kwargs["params"]["fields"])
        self.assertTrue(request.call_args_list[0].args[0].endswith("/root"))
        self.assertIn("'folder' in parents", request.call_args.kwargs["params"]["q"])
        self.assertEqual(request.call_args_list[2].kwargs["params"]["pageToken"], "more")
        self.assertNotIn("alt", request.call_args.kwargs["params"])

    @patch.object(google, "_request")
    def test_nested_drive_branches_beyond_batch_size_and_empty_folders(self, request):
        def folder(name, parent):
            return dict(id=name, name=name, parents=[parent], mimeType=google._FOLDER)

        request.side_effect = [
            ROOT, {"files": [folder(f"Branch{i}", "ROOT") for i in range(31)]},
            {"files": [folder("Disc", "Branch0")]},
            {"files": [folder("Live", "Disc"), dict(id="s", name="S.mp3", parents=["Branch30"])]},
            {"files": [dict(id="t", name="T.FLAC", parents=["Live"])]},
        ]
        files = google.drive_files("token", "")
        self.assertEqual(files.subfolder_count, 33)
        self.assertEqual([f["path"] for f in files],
                         ["My Drive/Branch30/S.mp3", "My Drive/Branch0/Disc/Live/T.FLAC"])

    @patch.object(google, "_request")
    def test_folder_link_and_incomplete_search(self, request):
        request.side_effect = [{**ROOT, "driveId": "shared"}, {"files": [], "incompleteSearch": True}]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            google.drive_files("token", "https://drive.google.com/drive/u/0/folders/ROOT?usp=sharing")
        self.assertTrue(request.call_args_list[0].args[0].endswith("/ROOT"))
        self.assertEqual(request.call_args.kwargs["params"]["driveId"], "shared")
        request.side_effect = [ROOT, {"files": [], "nextPageToken": "x"}, {"files": [], "nextPageToken": "x"}]
        with self.assertRaisesRegex(ValueError, "repeated"):
            google.drive_files("token", "ROOT")


if __name__ == "__main__":
    unittest.main()
