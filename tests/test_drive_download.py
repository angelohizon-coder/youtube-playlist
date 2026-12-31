"""Exercise Drive downloads with synthetic bytes, without a browser or Google account."""

import hashlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import google_api as google


FILE = {"id": "d-1_2", "name": "Recording.MP3", "mimeType": "audio/mpeg", "trashed": False,
        "size": "4", "version": "231", "capabilities": {"canDownload": True}}


class Response(io.BytesIO):
    def __init__(self, data, mime="audio/mpeg", status=200):
        super().__init__(data)
        self.headers = {"Content-Type": mime}
        self.status = status
        self.reads = []

    def read(self, count=-1):
        if not 0 < count <= google._CHUNK_SIZE:
            raise AssertionError("Media reads must be bounded")
        self.reads.append(count)
        return super().read(count)


class DrivePermissionTests(unittest.TestCase):
    @patch.object(google, "_browser_code", return_value=("code", "http://127.0.0.1:1234"))
    @patch.object(google, "_request")
    def test_download_access_requires_explicit_drive_consent(self, request, browser):
        client = {"client_id": "client"}
        for options, scope in [({}, "drive.metadata.readonly"), ({"downloads": True}, "drive.readonly")]:
            scopes = [google._PLAYLIST_SCOPE, "https://www.googleapis.com/auth/" + scope]
            request.return_value = {"scope": " ".join(scopes), "refresh_token": "token"}
            self.assertEqual(google.authorize(client, True, **options), "token")
            self.assertEqual(browser.call_args.args[1], scopes)
        request.return_value = {"scope": google._PLAYLIST_SCOPE + " " + google._DRIVE_SCOPE}
        with self.assertRaisesRegex(ValueError, "permissions"):
            google.authorize(client, True, downloads=True)
        browser.reset_mock()
        for drive, downloads in [(False, True), (True, "true"), (True, 1)]:
            with self.assertRaises(ValueError):
                google.authorize(client, drive, downloads=downloads)
        browser.assert_not_called()

    @patch.object(google, "_request")
    def test_scan_retains_optional_version_without_requesting_content(self, request):
        root = {"id": "root", "name": "Drive", "mimeType": google._FOLDER}
        request.side_effect = [root, {"files": [
            {**FILE, "parents": ["root"]}, {"id": "other", "name": "test.wav", "parents": ["root"]},
        ]}]
        files = google.drive_files("token", "")
        self.assertEqual(files[0]["version"], "231")
        self.assertNotIn("version", files[1])
        params = request.call_args.kwargs["params"]
        self.assertIn("version", params["fields"])
        self.assertNotIn("alt", params)


class DriveDownloadTests(unittest.TestCase):
    def setUp(self):
        folder = Path(__file__).resolve().parents[1] / ".test-data" / ("drive-" + uuid4().hex)
        folder.mkdir(parents=True)
        self.addCleanup(folder.rmdir)
        self.path = folder / "source.mp3"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.build = self.enterContext(patch.object(google, "build_opener"))
        self.open = self.build.return_value.open

    def fetch(self, **kwargs):
        return google.download_file("token", FILE["id"], self.path, **kwargs)

    def test_only_bounded_authenticated_drive_requests(self):
        data = b"x" * (google._CHUNK_SIZE + 11)
        item = {**FILE, "size": str(len(data)), "sha256Checksum": hashlib.sha256(data).hexdigest(),
                "webContentLink": "https://example.invalid/never-use"}
        response = Response(data, "application/octet-stream")
        response.headers["Content-Length"] = str(len(data))
        self.open.side_effect = [io.BytesIO(json.dumps(item).encode()), response]
        self.assertEqual(self.fetch(expected_version="231"), self.path)
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(response.reads, [google._CHUNK_SIZE, 12, 1])
        self.assertEqual(self.open.call_count, 2)
        for index, call in enumerate(self.open.call_args_list):
            self.assertEqual(self.build.call_args_list[index].args, (google._NoRedirect,))
            req = call.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.get_header("Authorization"), "Bearer token")
            url = urlsplit(req.full_url)
            self.assertEqual((url.scheme, url.netloc, url.path),
                             ("https", "www.googleapis.com", "/drive/v3/files/d-1_2"))
            params = parse_qs(url.query)
            if index == 0:
                self.assertNotIn("alt", params)
                self.assertIn("capabilities(canDownload)", params["fields"][0])
            else:
                self.assertEqual(params, {"alt": ["media"], "supportsAllDrives": ["true"]})

    @patch.object(google, "_request")
    def test_video_without_checksum_or_version(self, request):
        request.return_value = {**FILE, "name": "Recording.MP4", "mimeType": "video/mp4"}
        self.open.return_value = Response(b"test", "video/mp4")
        video = self.path.with_suffix(".mp4")
        self.addCleanup(video.unlink, missing_ok=True)
        self.assertEqual(google.download_file("token", FILE["id"], video).read_bytes(), b"test")

    def test_rejects_bad_inputs_and_existing_files_before_network(self):
        for key in ["", "../other", "id?alt=media", "https://example.invalid", None, "x" * 257]:
            with self.assertRaises(ValueError):
                google.download_file("token", key, self.path)
        for token in ("", "bad\r\na: b", None):
            with self.assertRaises(ValueError):
                google.download_file(token, FILE["id"], self.path)
        self.path.write_bytes(b"existing")
        for path in [self.path, Path("relative.mp3"), self.path.with_suffix(".m3u8"),
                     self.path.parent / ".." / "other.mp3"]:
            with self.assertRaises(ValueError):
                google.download_file("token", FILE["id"], path)
        self.assertEqual(self.path.read_bytes(), b"existing")
        self.build.assert_not_called()

    @patch.object(google, "_request")
    def test_rechecks_metadata_before_requesting_any_bytes(self, request):
        invalid = [
            {"id": "different"}, {"trashed": True}, {"trashed": None}, {"version": "232"},
            {"version": None}, {"capabilities": {}}, {"capabilities": {"canDownload": False}},
            {"capabilities": {"canDownload": "true"}}, {"name": "other.wav"}, {"name": "song.mp3.exe"},
            {"mimeType": "application/vnd.google-apps.shortcut"}, {"mimeType": "application/vnd.google-apps.document"},
            {"mimeType": "audio/x-mpegurl"}, {"mimeType": "text/html"}, {"size": None}, {"size": "0"},
            {"size": "-1"}, {"size": "1.5"}, {"size": str(google._DOWNLOAD_LIMIT + 1)}, {"sha256Checksum": "bad"},
        ]
        for override in invalid:
            with self.subTest(override=override), self.assertRaises(ValueError):
                request.return_value = {**FILE, **override}
                self.fetch(expected_version=FILE["version"])
        self.open.assert_not_called()
        self.assertFalse(self.path.exists())

    @patch.object(google, "_request", return_value=FILE)
    def test_rejects_partial_changed_and_wrong_content_and_cleans_up(self, request):
        wrong_length = Response(b"test")
        wrong_length.headers["Content-Length"] = "42"
        for response in [wrong_length, Response(b"abc"), Response(b"abcde"), Response(b"test", status=206),
                         Response(b"test", "text/html"), Response(b"test", status=302)]:
            self.open.return_value = response
            with self.assertRaises(ValueError):
                self.fetch()
            self.assertFalse(self.path.exists())
        request.return_value = {**FILE, "sha256Checksum": "0" * 64}
        self.open.return_value = Response(b"test")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.fetch()
        self.assertFalse(self.path.exists())

    @patch.object(google, "_request", return_value=FILE)
    def test_interrupted_download_and_external_redirect(self, request):
        response = Response(b"")
        response.read = Mock(side_effect=[b"ab", TimeoutError("private")])
        self.open.return_value = response
        with self.assertRaisesRegex(ValueError, "connection"):
            self.fetch()
        self.assertFalse(self.path.exists())
        self.open.reset_mock()
        self.open.side_effect = HTTPError(google._DRIVE, 302, "private", {"Location": "https://example.invalid"},
                                          io.BytesIO(b"private"))
        with self.assertRaisesRegex(ValueError, "302") as error:
            self.fetch()
        self.assertNotIn("private", str(error.exception))
        self.open.assert_called_once()
        self.assertFalse(self.path.exists())

    @patch.object(google, "_request", return_value=FILE)
    def test_download_refused_does_not_retry_or_expose_response(self, request):
        for code, message in [(401, "Reconnect"), (403, "read-only Drive file access")]:
            self.open.reset_mock()
            self.open.side_effect = HTTPError(google._DRIVE, code, "private", {}, io.BytesIO(b"private"))
            with self.assertRaisesRegex(ValueError, message) as error:
                self.fetch()
            self.assertNotIn("private", str(error.exception))
            self.open.assert_called_once()
            self.assertFalse(self.path.exists())

    @patch.object(google, "_request", return_value=FILE)
    def test_reports_failed_cleanup_of_interrupted_file(self, request):
        self.open.return_value = Response(b"ab")
        with patch.object(Path, "unlink", side_effect=OSError("private")):
            with self.assertRaisesRegex(ValueError, "remove the incomplete"):
                self.fetch()
        self.assertEqual(self.path.read_bytes(), b"ab")

    @patch.object(google, "_request")
    def test_never_overwrites_or_removes_a_file_created_during_request(self, request):
        def create_file(*args, **kwargs):
            self.path.write_bytes(b"existing")
            return FILE
        request.side_effect = create_file
        self.open.return_value = Response(b"test")
        with self.assertRaises(ValueError):
            self.fetch()
        self.assertEqual(self.path.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
