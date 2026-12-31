"""Native selections are simulated. File traversal, matching and naming are real."""

from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

import app
import conversion
from library import local_files
import matcher
import organizer


class OrganizerFixture(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("organizer-" + uuid4().hex)
        self.home.mkdir(parents=True)
        self.addCleanup(self.cleanup, base)
        self.source = self.home / "Recordings"
        self.nested = self.source / ".hidden" / "Show" / "Disc 1"
        self.nested.mkdir(parents=True)
        self.output = self.home / "Music"
        self.output.mkdir()
        self.store = organizer.Organizer()
        self.track = dict(artist="North", title="Harbor")
        self.body = dict(source="folder", format="best", track=self.track)
        self.enterContext(patch("tkinter.Tk"))
        self.open = self.enterContext(patch("tkinter.filedialog.askopenfilename", return_value=""))
        self.directory = self.enterContext(patch("tkinter.filedialog.askdirectory",
                                                 side_effect=[str(self.source), str(self.output)]))
        self.ffmpeg = self.enterContext(patch("conversion._ffmpeg", return_value=self.home / "ffmpeg.exe"))
        self.search = self.enterContext(patch("catalogs.search", return_value=[]))

    def cleanup(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        shutil.rmtree(self.home)


class OrganizerTests(OrganizerFixture):
    def setUp(self):
        super().setUp()
        self.probe = self.enterContext(patch("conversion.probe", return_value={"codec": "opus", "tags": {}}))
        self.write = self.enterContext(patch("conversion.write_audio"))

    def test_recursive_match_reuse_and_stale_selection(self):
        first = self.nested / "North - Harbor (Official Audio).webm"
        first.touch()
        self.track.update(album="Twilight", track="3/12", disc="2")
        saved = self.store.save(self.body)
        self.assertEqual(self.probe.call_args.args[1], first)
        self.assertEqual(Path(saved["path"]), self.output / "North/Twilight/2-03 - North - Harbor.opus")
        self.assertTrue(Path(saved["path"]).parent.is_dir())
        self.assertEqual(self.store.info(self.track)["folders"], saved["folders"])
        Path(saved["path"]).touch()
        match, = matcher.match_tracks([self.track], local_files(self.output))
        self.assertEqual(match["status"], "found")
        second = self.source / "North - Pier.mp4"
        second.touch()
        reuse = dict(self.body, source="reuse", track=dict(artist="North", title="Pier"))
        for session in (None, "old-selection"):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.store.save(dict(reuse, session=session))
        self.store.save(dict(reuse, session=saved["folders"]["session"]))
        self.assertEqual(self.probe.call_args.args[1], second)
        self.assertEqual(self.directory.call_count, 2)
        self.assertEqual(self.write.call_count, 2)
        self.search.assert_not_called()

    def test_video_id_matches_without_artist_and_beats_title_guess(self):
        video_id = "Ab_01234-X9"
        exact = self.nested / f"Different label [{video_id}].mp4"
        exact.touch()
        (self.source / "Harbor.mp3").touch()
        self.store.save(dict(self.body, track={"title": "Harbor", "videoId": video_id}))
        self.assertEqual(self.probe.call_args.args[1], exact)

    def test_duplicate_weak_and_ambiguous_matches_require_manual_choice(self):
        for names, track, error in [
            (["North - Harbor.mp3", "North - Harbor.flac"], self.track, "Several"),
            (["Harbor.mp3"], {"title": "Harbor"}, "No exact"),
            (["North - Harbor.mp3"], {"title": "Harbor", "channel": "North"}, "No exact"),
            (["North - Harbor (Live).flac"], self.track, "No exact"),
            (["North - Harboor.webm"], self.track, "No exact"),
            (["Other - Harbor.webm"], self.track, "No exact"),
        ]:
            with self.subTest(names=names, track=track):
                self.directory.side_effect = [str(self.source)]
                for name in names:
                    (self.nested / name).touch()
                with self.assertRaisesRegex(ValueError, error):
                    self.store.save(dict(self.body, track=track))
                for name in names:
                    (self.nested / name).unlink()
        self.probe.assert_not_called()
        self.assertIsNone(self.store.folders)

    def test_file_picker_cancellation_and_user_selected_file(self):
        file = self.nested / "Personal recording.m4a"
        file.touch()
        body = dict(self.body, source="file", format="flac")
        self.open.side_effect = ["", str(file), str(file)]
        self.directory.side_effect = ["", str(self.output)]
        self.assertEqual(self.store.save(body), {})
        self.assertEqual(self.store.save(body), {})
        self.probe.assert_not_called()
        saved = self.store.save(body)
        self.assertIsNone(saved["folders"])
        self.assertEqual(saved["format"], "flac")
        self.assertEqual(self.write.call_args.args[1:4], (file, self.output / "North/North - Harbor.flac", "flac"))

    def test_only_playlist_terms_go_to_musicbrainz_and_failures_are_nonfatal(self):
        file = self.nested / "Private recording.webm"
        file.touch()
        self.open.return_value = str(file)
        self.directory.side_effect = [str(self.output)] * 3
        self.probe.return_value["tags"] = {"composer": "Local only", "comment": str(file)}
        self.search.side_effect = [ValueError("MusicBrainz timed out."), [], [
            dict(artist="North", title="Harbor", album="Evening", track="8", date="2024")]]
        body = dict(self.body, source="file", enrich=True)
        for warning in ("timed out", "No unique"):
            saved = self.store.save(body)
            self.assertIn(warning, saved["warning"])
            self.assertNotIn("album", saved["tags"])
        enriched = self.store.save(body)
        self.assertEqual(enriched["warning"], "")
        self.assertEqual(enriched["tags"]["composer"], "Local only")
        self.assertEqual(Path(enriched["path"]), self.output / "North/Evening/08 - North - Harbor.opus")
        self.assertEqual(self.write.call_count, 3)
        for request in self.search.call_args_list:
            self.assertEqual(request.args, ("musicbrainz", "North Harbor"))
            self.assertEqual(request.kwargs, {"_for_tags": True})

    def test_redirected_subfolders_are_skipped_and_output_redirects_rejected(self):
        (self.nested / "North - Harbor.webm").touch()
        with patch("os.path.isjunction", side_effect=lambda path: Path(path) == self.nested):
            with self.assertRaisesRegex(ValueError, "No exact"):
                self.store.save(self.body)
        self.directory.side_effect = [str(self.source), str(self.output)]
        redirected = self.output / "North"
        redirected.mkdir()
        with patch.object(Path, "is_junction", lambda path: path == redirected):
            with self.assertRaisesRegex(ValueError, "junction"):
                self.store.save(self.body)
        self.write.assert_not_called()
        self.assertIsNone(self.store.folders)

    def test_never_overwrite_or_create_an_overlong_absolute_path(self):
        (self.nested / "North - Harbor.webm").touch()
        original = self.output / "North/North - Harbor.opus"
        original.parent.mkdir()
        original.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.store.save(self.body)
        self.assertEqual(original.read_bytes(), b"keep")
        deep = self.output / ("X" * 80)
        deep.mkdir()
        self.directory.side_effect = [str(self.source), str(deep)]
        self.probe.return_value["tags"] = {"title": "長" * 220}
        with self.assertRaisesRegex(ValueError, "shorter"):
            self.store.save(self.body)
        self.assertEqual(list(deep.iterdir()), [])
        self.write.assert_not_called()
        self.assertIsNone(self.store.folders)

    def test_loopback_api_rejects_paths_and_invalidates_reuse_on_clear(self):
        server = self.enterContext(app.AppServer(self.home / "api"))
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)

        def request(route, data):
            headers = {"Origin": server.origin, "X-Needle": server.secret, "Content-Type": "application/json"}
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as conn:
                conn.request("POST", "/api/" + route, json.dumps(data).encode(), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())

        for key in ("source", "file", "folder", "path", "destination", "output", "url", "ffmpeg"):
            with self.subTest(key=key):
                payload = self.body | {key: str(self.home / "untrusted")}
                self.assertEqual(request("organize", payload)[0], 400)
        self.directory.assert_not_called()
        self.open.assert_not_called()
        self.probe.assert_not_called()
        (self.nested / "North - Harbor.webm").touch()
        status, saved = request("organize", self.body)
        self.assertEqual(status, 200)
        self.assertEqual(request("audioInfo", self.body)[1]["folders"], saved["folders"])
        self.assertEqual(request("clear", {})[0], 200)
        self.assertIsNone(request("audioInfo", self.body)[1]["folders"])
        stale = dict(self.body, source="reuse", session=saved["folders"]["session"])
        self.assertEqual(request("organize", stale)[0], 400)
        self.write.assert_called_once()


@unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for local codec tests")
class OrganizerCodecTests(OrganizerFixture):
    def test_folder_to_tagged_audio_from_silent_synthetic_clip(self):
        exe = Path(os.environ["NEEDLE_TEST_FFMPEG"])
        self.assertTrue(conversion._local(exe) and exe.name.lower() == "ffmpeg.exe")
        self.ffmpeg.return_value = exe
        video = self.nested / "Original [Ab_01234-X9].mp4"
        subprocess.run([str(exe), "-nostdin", "-loglevel", "error", "-n",
                        "-f", "lavfi", "-i", "color=black:size=32x32",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                        "-t", "0.4", "-c:v", "mpeg4", "-c:a", "aac",
                        "-metadata", "title=北 - 星空", "-metadata", "artist=北", str(video)],
                       check=True, timeout=20)
        original = video.read_bytes()
        track = dict(artist="北", title="星空", videoId="Ab_01234-X9", album="夏", track="2")
        saved = self.store.save(dict(self.body, track=track))
        destination = self.output / "北/夏/02 - 北 - 星空.m4a"
        self.assertEqual(Path(saved["path"]), destination)
        self.assertEqual(conversion.probe(exe, destination), {"codec": "aac", "tags": {
            "title": "北 - 星空", "artist": "北", "album": "夏", "track": "2",
            "comment": "https://www.youtube.com/watch?v=Ab_01234-X9"}})
        self.assertEqual(video.read_bytes(), original)
        self.search.assert_not_called()
