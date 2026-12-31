"""Offline integration checks using only synthetic filenames and loopback HTTP."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import threading
import time
import unittest
from unittest.mock import call, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import app
import library


class Workspace(unittest.TestCase):
    def setUp(self):
        # In managed Windows environments inheriting the parent directory's ACL
        # works even when TemporaryDirectory's explicit private ACL does not.
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("library-" + uuid4().hex)
        self.home.mkdir(parents=True)
        self.addCleanup(self.remove_fixture, base)
        self.music = self.home / "Music"
        self.music.mkdir()
        self.form = dict(source="text", library="local", folder=str(self.music),
                         text="North - Harbor\nNorth - Meadow", name="Synthetic playlist")

    def remove_fixture(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        self.assertTrue(self.home.name.startswith("library-"))
        shutil.rmtree(self.home)


class LibraryTests(Workspace):
    def setUp(self):
        super().setUp()
        self.lib = library.Library(self.home / "settings")

    def test_empty_folder_is_valid_only_for_a_completed_batch_scan(self):
        with self.assertRaisesRegex(ValueError, "No supported"):
            self.lib.scan(self.form)
        report = self.lib.scan(dict(self.form, batch=True))
        self.assertEqual([row["status"] for row in report["rows"]], ["missing", "missing"])
        self.assertEqual(report["fileCount"], 0)
        with self.assertRaises(ValueError):
            self.lib.scan(dict(self.form, batch=True, folder=str(self.home / "absent")))
        self.lib.set("drive", True)
        cloud = dict(self.form, batch=True, library="drive", folder="")
        with patch.object(self.lib, "token", return_value="test"), patch.object(library.google_api, "drive_files") as drive:
            drive.return_value = library.MediaFiles()
            result = self.lib.scan(cloud)
            self.assertEqual(result["driveFolder"], "")
            drive.side_effect = ValueError("incomplete")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                self.lib.scan(cloud)
        self.assertEqual(len(self.lib.info()["history"]), 2)

    def test_batch_source_is_not_a_local_export_and_refresh_invalidates_snapshot(self):
        report = self.lib.scan(dict(self.form, batch=True))
        key = report["id"]
        self.assertEqual(self.lib.batch_row(key, 0)[0]["status"], "missing")
        copy = self.home / "Other.flac"
        copy.touch()
        self.lib.record_copy(key, 0, copy)
        display = self.lib.report(key)["rows"][0]
        self.assertEqual((display["status"], display["scanStatus"]), ("found", "missing"))
        self.assertEqual(self.lib.batch_row(key, 0)[0]["status"], "missing")
        (self.music / "North - Harbor.mp3").touch()
        self.lib.refresh(key)
        updated, is_drive = self.lib.batch_row(key, 0)
        self.assertFalse(is_drive)
        self.assertEqual(updated["candidates"][0]["name"], "North - Harbor.mp3")
        self.lib.clear(False)
        with self.assertRaises(ValueError):
            self.lib.batch_row(key, 0)

    def test_drive_download_access_requires_explicit_consent_and_clears_on_reconnect(self):
        config = json.dumps({"installed": {"client_id":"123-test.apps.googleusercontent.com","client_secret":"example"}})
        with patch.object(library.google_api, "authorize", return_value="test") as authorize, \
                patch.object(library, "protect", return_value=b"test"):
            with self.assertRaises(ValueError):
                self.lib.connect(config, False, downloads=True)
            authorize.assert_not_called()
            self.assertTrue(self.lib.connect(config, True, downloads=True)["downloads"])
            self.assertEqual(authorize.call_args.kwargs, {"downloads": True})
            self.assertFalse(self.lib.connect(config, True)["downloads"])
            self.assertEqual(authorize.call_args.kwargs, {"downloads": False})
            self.lib.connect(config, True, downloads=True)
            self.assertFalse(self.lib.clear(True)["downloads"])
            self.assertIsNone(self.lib.setting("downloads"))

    def test_plain_text_tab_and_csv_inputs(self):
        for text in ("青空 — 星屑, Vol. 2\nNorth\tHarbor",
                     '\ufeffArtist Name,Track Name\n青空,"星屑, Vol. 2"\nNorth,Harbor',
                     "Song Title\tArtists\n星屑, Vol. 2\t青空\nHarbor\tNorth"):
            with self.subTest(text=text):
                rows = library.parse_list(text)
                self.assertEqual([(t["artist"], t["title"]) for t in rows],
                                 [("青空", "星屑, Vol. 2"), ("North", "Harbor")])
        for text in ("  ", "Artist,Title\nNorth,", "x" * 513, "A\n" * 10001):
            with self.subTest(length=len(text)), self.assertRaises(ValueError):
                library.parse_list(text)

    def test_offline_names_never_access_files_google_or_network(self):
        self.lib.set("auth", b"unused")
        self.lib.set("drive", True)
        form = dict(self.form, library="names", filenames='\ufeff"Drive/My Music/North - Harbor.flac"\nOther.ogg')
        with patch.object(self.lib, "token", side_effect=AssertionError), \
                patch.object(library.public_playlist, "playlist", side_effect=AssertionError), \
                patch.object(library, "local_files", side_effect=AssertionError), \
                patch.object(library.google_api, "drive_files", side_effect=AssertionError):
            report = self.lib.scan(form)
            self.assertEqual([r["status"] for r in report["rows"]], ["found", "missing"])
            self.assertEqual(report["fileCount"], 2)
            self.assertEqual(report["rows"][0]["candidates"][0]["path"], "Drive/My Music/North - Harbor.flac")
            saved = self.lib.info()["form"]
            self.assertEqual(saved["folder"], "")
            self.assertEqual(self.lib.scan(saved)["rows"], report["rows"])
            for bad in ("", "file.flac\nPending", "https://example.org/track.mp3", "Playlist\nOther.mp3"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.lib.scan(dict(form, filenames=bad))
            self.assertEqual(len(self.lib.info()["history"]), 2)

    def test_public_links_need_no_account_and_do_not_save_incomplete_scans(self):
        (self.music / "North - Harbor.flac").touch()
        form = dict(self.form, source="public", name="", link=(
            "https://music.youtube.com/playlist?list=PLA&si=ignore "
            "https://www.youtube.com/watch?v=abcdef12345&list=PLA "
            "https://youtube.com/playlist?list=PLB"))
        with patch.object(self.lib, "token", side_effect=AssertionError), \
                patch.object(library.google_api, "playlist", side_effect=AssertionError), \
                patch.object(library.public_playlist, "playlist") as read:
            harbor, meadow = library.parse_list("North - Harbor\nNorth - Meadow")
            read.side_effect = [[harbor], [meadow]]
            result = self.lib.scan(form)
            self.assertEqual(read.call_args_list, [call("PLA"), call("PLB")])
            self.assertEqual([r["status"] for r in result["rows"]], ["found", "missing"])
            self.assertEqual(self.lib.info()["form"]["text"], "")
            read.side_effect = [[harbor], ValueError("Use Paste list")]
            with self.assertRaisesRegex(ValueError, "Paste list"):
                self.lib.scan(form)
            with self.assertRaisesRegex(ValueError, "YouTube link"):
                self.lib.scan(dict(form, source="text", text=form["link"]))
            self.assertEqual(len(self.lib.info()["history"]), 1)

    def test_hidden_counts_persist_without_marking_unavailable_or_hidden_entries_missing(self):
        (self.music / "North - Harbor.flac").touch()
        (self.music / "North - Station.flac").touch()
        form = dict(self.form, source="public", link="PLA PLB", batch=True)
        first = library.public_playlist.PlaylistTracks(library.parse_list("North - Harbor\nNorth - Station"))
        first[1]["unavailable"] = True
        first.omitted = 1
        second = library.public_playlist.PlaylistTracks(library.parse_list("North - Willow"))
        for second.omitted, message in ((0, "1 unavailable track."), (2, "3 unavailable tracks."),
                                        (None, "some unavailable tracks.")):
            with self.subTest(message=message), patch.object(library.public_playlist, "playlist",
                                                            side_effect=[first, second]):
                report = self.lib.scan(form)
                self.assertIn(message, report["playlistNotice"])
                self.lib.refresh(report["id"])
                saved = self.lib.report(report["id"])
                self.assertEqual(saved["playlistNotice"], report["playlistNotice"])
                self.assertEqual([r["status"] for r in saved["rows"]], ["found", "unavailable", "missing"])
                self.assertEqual(saved["rows"][1]["candidates"], [])
                self.assertEqual(self.lib.info()["history"][0]["missing"], 1)

    def test_recursive_inventory_ignores_non_media_and_directory_junctions(self):
        album = self.music / "Album"
        album.mkdir()
        song = album / "North - Harbor.FLAC"
        song.touch()
        (album / "notes.txt").touch()
        ignored = self.music / "Redirect"
        ignored.mkdir()
        (ignored / "Skip.mp3").touch()
        with patch.object(library.os.path, "isjunction", side_effect=lambda p: Path(p) == ignored):
            report = self.lib.scan(self.form)
        self.assertEqual(report["fileCount"], 1)
        found, missing = report["rows"]
        self.assertEqual(found["status"], "found")
        self.assertEqual(found["candidates"][0]["path"], str(song))
        self.assertEqual(missing["status"], "missing")
        self.assertEqual(parse_qs(urlsplit(missing["search"]).query)["q"], ["North Meadow"])
        self.assertEqual(self.lib.info()["history"][0]["missing"], 1)
        self.assertEqual(song.stat().st_size, 0)

    def test_every_branch_and_depth_including_empty_folders(self):
        left = self.music / "A" / "B" / "C" / "D" / "Disc 1"
        right = self.music / ".hidden" / "Album"
        for folder in (left, right, self.music / "Empty"):
            folder.mkdir(parents=True)
        for folder in (left, right):
            (folder / "North - Harbor.flac").touch()
        (self.music / "North - Meadow.dsf").touch()
        (self.home / "North - Harbor.flac").touch()  # outside the selected folder
        report = self.lib.scan(self.form)
        self.assertEqual(report["subfolderCount"], 8)
        self.assertEqual(report["fileCount"], 3)
        self.assertEqual([r["status"] for r in report["rows"]], ["duplicate", "found"])
        self.assertEqual(self.lib.report(report["id"]), report)
        self.assertEqual({Path(c["path"]).parent for c in report["rows"][0]["candidates"]},
                         {left, right})

    def test_csv_and_copied_album_are_kept_in_searches(self):
        for text in ["Artist,Title,Album Name\nNorth,Harbor,Coast",
                     "North\tHarbor\tCoast\nSouth - Station"]:
            report = self.lib.scan(dict(self.form, text=text, library="names", filenames="other.mp3"))
            row = report["rows"][0]
            self.assertEqual(row["album"], "Coast")
            self.assertIn("North Coast", row["variants"])
            self.assertNotIn("subfolderCount", report)

    def test_saved_query_is_per_track_and_aliases_are_per_artist(self):
        data = dict(self.form, library="names", filenames="Other.mp3",
                    text="North - Harbor\nNorth - Station\nElse - Harbor")
        report = self.lib.scan(data)
        track = report["rows"][0]
        self.lib.remember(dict(track=track, query="North Coast", aliases=["Norte"]))
        reopened = library.Library(self.home / "settings")
        for updated in (reopened.report(report["id"]), reopened.scan(data)):
            a, b, c = updated["rows"]
            self.assertEqual((a["query"], a["key"]), ("North Coast", track["key"]))
            self.assertEqual(parse_qs(urlsplit(a["search"]).query)["q"], ["North Coast"])
            self.assertEqual(b["query"], "North Station")
            self.assertIn("Norte Station", b["variants"])
            self.assertEqual(c["aliases"], [])
        self.assertEqual(reopened.remember(dict(track=track, query="", aliases=["Norte"]))["query"],
                         "North Harbor")
        reopened.clear(disconnect=False)
        self.assertEqual(reopened.preferences(), {})
        self.assertEqual(reopened.scan(data)["rows"], report["rows"])

    def test_invalid_empty_and_unreadable_folders_do_not_create_false_misses(self):
        notes = self.music / "notes.txt"
        notes.touch()
        for folder in ("", ".", "relative", str(notes), str(self.music / "absent"), str(self.music)):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                self.lib.scan(dict(self.form, folder=folder))

        def fail_walk(root, onerror):
            onerror(PermissionError("fixture"))

        with patch.object(library.os, "walk", side_effect=fail_walk), self.assertRaises(ValueError):
            self.lib.scan(self.form)
        self.assertEqual(self.lib.info()["history"], [])

    @unittest.skipUnless(os.name == "nt", "Windows path handling")
    def test_network_and_device_paths_rejected_before_filesystem_access(self):
        with patch.object(Path, "is_dir", return_value=False) as check:
            for path in (r"\\example.invalid\music", "//example.invalid/music", r"\\?\C:\Music"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    library.local_files(path)
            check.assert_not_called()

    def test_confirm_then_rescan_and_undo_restores_all_original_candidates(self):
        for suffix in ("mp3", "flac"):
            (self.music / f"North - Harbor.{suffix}").touch()
        first = self.lib.scan(self.form)
        original = first["rows"][0]
        self.assertEqual(original["status"], "duplicate")
        chosen = original["candidates"][1]
        picked = dict(key=original["key"], pick=chosen["id"])
        self.lib.report(first["id"], picked)
        reopened = library.Library(self.home / "settings")
        again = reopened.scan(reopened.info()["form"])
        row = again["rows"][0]
        self.assertTrue(row["manual"])
        self.assertEqual(row["status"], "found")
        self.assertEqual(row["candidates"], [chosen])
        reset = reopened.report(again["id"], dict(key=original["key"], pick="reset"))
        self.assertEqual(reset["rows"][0], original)
        self.assertEqual(reopened.report(first["id"])["rows"][0], original)

    def test_reject_and_rescan_invalidates_choices_when_candidates_change(self):
        (self.music / "Harbor.mp3").touch()
        first = self.lib.scan(self.form)
        row = first["rows"][0]
        self.assertEqual(row["status"], "review")
        for key, pick in [("unknown", "missing"), (row["key"], "not-a-candidate")]:
            with self.assertRaises(ValueError):
                self.lib.report(first["id"], dict(key=key, pick=pick))
        self.lib.report(first["id"], dict(key=row["key"], pick="missing"))
        self.assertEqual(self.lib.info()["history"][0]["missing"], 2)
        self.assertEqual(self.lib.scan(self.form)["rows"][0]["status"], "missing")
        (self.music / "North - Harbor.flac").touch()
        changed = self.lib.scan(self.form)["rows"][0]
        self.assertEqual(changed["status"], "found")
        self.assertFalse(changed.get("manual"))

    def test_demo_does_not_persist_and_history_expires(self):
        self.assertTrue(self.lib.scan({}, demo=True)["demo"])
        self.assertEqual(self.lib.info()["history"], [])
        (self.music / "Harbor.mp3").touch()
        ids = [self.lib.scan(self.form)["id"] for _ in range(11)]
        self.assertEqual([r["id"] for r in self.lib.info()["history"]], ids[:0:-1])
        with self.assertRaises(ValueError):
            self.lib.report(ids[0])
        with patch.object(library.time, "time", return_value=time.time() + 29 * 86400):
            self.assertEqual(self.lib.info()["history"], [])
            self.assertEqual(self.lib.info()["form"], {})

    def test_manual_changes_update_all_recent_counts(self):
        (self.music / "Harbor.mp3").touch()
        first, second = self.lib.scan(self.form), self.lib.scan(self.form)
        key = first["rows"][0]["key"]
        for pick, expected in (("missing",2), ("reset",1)):
            self.lib.report(second["id"], dict(key=key, pick=pick))
            self.assertEqual([r['missing'] for r in self.lib.info()['history']], [expected]*2)

    @patch.object(library.google_api, "drive_files")
    @patch.object(library.google_api, "playlist")
    def test_mixed_google_playlists_and_incomplete_drive_inventory(self, playlist, drive):
        form = dict(source="youtube", library="drive", link="PL1 PL2\nPL1", folder="F")
        with self.assertRaises(ValueError):
            self.lib.scan(form)
        self.lib.set("drive", True)
        playlist.side_effect = lambda _, url: library.parse_list("North - " + url)
        drive.return_value = [dict(id="abc", name="North - PL1.mp3", path="Music/North - PL1.mp3")]
        with patch.object(self.lib, "token", return_value="test"):
            result = self.lib.scan(form)
            self.assertEqual([r["status"] for r in result["rows"]], ["found", "missing"])
            self.assertEqual(playlist.call_args_list, [call("test", "PL1"), call("test", "PL2")])
            drive.assert_called_once_with("test", "F")
            drive.side_effect = ValueError("incomplete")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                self.lib.scan(form)
        self.assertEqual(len(self.lib.info()["history"]), 1)

    @unittest.skipUnless(os.name == "nt", "Windows data protection API")
    def test_sign_in_is_protected_and_disconnect_forgets_it(self):
        config = {"client_id": "123-test.apps.googleusercontent.com", "client_secret": "fake-secret"}
        with patch.object(library.google_api, "authorize", return_value="fake-refresh"):
            result = self.lib.connect(json.dumps({"installed": config}), True)
        self.assertTrue(result["connected"] and result["drive"])
        self.assertNotIn(b"fake-refresh", self.lib.path.read_bytes())
        self.assertNotIn(b"fake-secret", self.lib.path.read_bytes())
        self.assertEqual(self.lib.auth(), {"client": config, "refresh": "fake-refresh"})
        self.assertTrue(self.lib.clear(False)["connected"])
        self.assertFalse(self.lib.clear(True)["connected"])
        with self.assertRaises(ValueError):
            self.lib.auth()


class LocalAPITests(Workspace):
    def setUp(self):
        super().setUp()
        self.web = self.home / "web"
        self.web.mkdir()
        (self.web / "index.html").write_text("Fixture", encoding="utf-8")
        self.enterContext(patch.object(app, "WEB", self.web))
        self.server = self.enterContext(app.AppServer(self.home / "api"))
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, path, body=None, method="POST", **headers):
        defaults = {"Origin": self.server.origin, "X-Needle": self.server.secret,
                    "Content-Type": "application/json"}
        payload = json.dumps({} if body is None else body).encode() if method == "POST" else None
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)) as conn:
            conn.request(method, path, payload, defaults | headers)
            response = conn.getresponse()
            data = response.read()
            return response.status, json.loads(data) if method == "POST" else data

    def test_only_unverified_public_playlists_offer_recovery_without_saving_a_report(self):
        form = dict(self.form, source="public", library="names", filenames="Harbor.mp3",
                    link="https://music.youtube.com/playlist?list=PL-demo_&si=discard&drli=1")
        with patch.object(library.public_playlist, "_read", side_effect=TimeoutError):
            code, response = self.request("/api/scan", form)
        self.assertEqual(code, 400)
        self.assertTrue(response["playlistError"])
        self.assertEqual(response["playlistId"], "PL-demo_")
        self.assertIn("too long", response["error"])
        self.assertNotIn("discard", str(response))
        self.assertEqual(self.request("/api/state")[1]["history"], [])
        for invalid in [dict(form, link="https://example.invalid/?list=PL-demo_"), dict(form, filenames="")]:
            code, response = self.request("/api/scan", invalid)
            self.assertEqual(code, 400)
            self.assertNotIn("playlistError", response)

    def test_dashboard_and_session_boundaries(self):
        (self.home / "sibling.js").write_text("Private fixture", encoding="utf-8")
        self.assertEqual(self.request("/", method="GET"), (200, b"Fixture"))
        self.assertEqual(self.request("/../sibling.js", method="GET")[0], 404)
        for headers in ({"Origin": "https://example.invalid"}, {"Host": "example.invalid"},
                        {"X-Needle": ""}, {"Content-Type": "text/plain"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/api/state", **headers)[0], 403)

    def test_api_rejects_invalid_requests_and_busy_scan(self):
        for route, data in [("scan", []), ("scan", {}), ("report", {}), ("report", {"id": 99}), ("unknown", {})]:
            with self.subTest(route=route):
                self.assertEqual(self.request("/api/" + route, data)[0], 400)
        with self.server.busy:
            self.assertEqual(self.request("/api/state")[0], 409)
            self.assertEqual(self.request("/api/ping"), (200, {}))
        self.assertEqual(self.request("/api/state")[0], 200)

    def test_youtube_search_only_uses_account_on_explicit_text_search(self):
        body = {"track": {"artist": "North", "title": "Harbor", "videoId": "123456789ab"}}
        with (patch.object(self.server.lib, "token", return_value="test-token") as token,
              patch("youtube_search._results", return_value=[]) as public,
              patch.object(app.google_api, "search_videos", return_value=[]) as connected):
            code, rows = self.request("/api/youtubeSearch", body | {"account": True})
            self.assertEqual((code, rows[0]["videoId"]), (200, "123456789ab"))
            public.assert_not_called()
            text = body | {"query": "North Harbor"}
            self.assertEqual(self.request("/api/youtubeSearch", text), (200, []))
            public.assert_called_once_with("North Harbor")
            token.assert_not_called()
            connected.assert_not_called()
            self.assertEqual(self.request("/api/youtubeSearch", text | {"account": True}), (200, []))
            token.assert_called_once_with()
            connected.assert_called_once_with("test-token", "North Harbor")

    def test_api_scan_and_open_saved_report_without_external_calls(self):
        (self.music / "North - Harbor.flac").touch()
        with patch.object(app.releases, "lookup", return_value=[]) as lookup:
            code, result = self.request("/api/scan", self.form)
            self.assertEqual(code, 200)
            self.assertEqual(self.request("/api/report", {"id": result["id"]}), (200, result))
            lookup.assert_not_called()
            self.assertEqual(self.request("/api/lookup", {"query": "Meadow", "quality": "any"}),
                             (200, []))
            lookup.assert_called_once_with("Meadow", "any")

    def test_conversion_accepts_only_format_and_requires_native_file_chooser(self):
        with patch.object(app.conversion, "convert", return_value={}) as choose:
            for payload in ({}, {"format":"aac"}, {"format":"mp3", "url":"https://youtube.com/"},
                            {"format":"flac", "path":"C:/file.mp4"}, {"format":"mp3", "args":[] }):
                self.assertEqual(self.request("/api/convert", payload)[0], 400)
            choose.assert_not_called()
            self.assertEqual(self.request("/api/convert", {"format":"flac"}), (200, {}))
            choose.assert_called_once_with("flac")

    def test_discovery_routes_and_invalid_requests(self):
        track = dict(title="Meadow", artist="North")
        body = dict(track=track, query="North Meadow", source="archive")
        with patch("catalogs.search", return_value=[]) as search:
            self.assertEqual(self.request("/api/discover", body)[0], 200)
            search.assert_called_once_with("archive", "North Meadow")
        with patch("catalogs.tracklist", return_value=["North — Meadow"]) as listing:
            self.assertEqual(self.request("/api/tracklist", dict(source="musicbrainz", albumId="12")),
                             (200, ["North — Meadow"]))
            listing.assert_called_once_with("musicbrainz", "12")
        self.assertEqual(self.request("/api/remember", body | {"aliases": ["Norte"]})[0], 200)
        for name in ("discover", "remember", "tracklist"):
            self.assertEqual(self.request("/api/" + name, {})[0], 400)

    def test_cli_uses_isolated_database_and_does_not_open_browser_in_test_mode(self):
        port = self.home / "port.txt"

        def stop(server):
            server.stopping = True
            self.assertEqual(port.read_text(encoding="utf-8"), server.origin + "/#" + server.secret)
            self.assertEqual(server.lib.path.parent, self.home / "test-library")

        with patch("sys.argv", ["Needle", "--test-port-file", str(port)]), \
                patch.object(app.webbrowser, "open") as launch, \
                patch.object(app.AppServer, "handle_request", stop):
            app.main()
            launch.assert_not_called()
            with self.assertRaises(FileExistsError):
                app.main()


if __name__ == "__main__":
    unittest.main()
