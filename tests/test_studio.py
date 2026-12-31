"""Studio integration through a real loopback server and simulated native pickers."""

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
import studio


class StudioTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("studio-" + uuid4().hex)
        self.source, self.output = self.home / "Source", self.home / "Output"
        self.clip = self.source / "Nested" / "North - Harbor.flac"
        self.clip.parent.mkdir(parents=True)
        self.clip.write_bytes(b"local fixture")
        self.output.mkdir()
        self.addCleanup(self.cleanup, base)
        self.exe = Path(os.environ.get("NEEDLE_TEST_FFMPEG") or self.home / "ffmpeg.exe")
        self.enterContext(patch("conversion._ffmpeg", return_value=self.exe))
        self.choose = self.enterContext(patch("studio._choose", return_value=""))
        self.server = self.enterContext(app.AppServer(self.home / "api"))
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)
        # A pasted filename is never a grant to read a recording.
        report = self.post("scan", dict(source="text", library="names", filenames="Unrelated.mp3",
                                        text="North - Harbor\nNorth - Pier\nSunrise"))
        self.report = {"id": report["id"]}

    def cleanup(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        shutil.rmtree(self.home)

    def post(self, action, body=None, status=200, mime="application/json"):
        headers = {"Origin": self.server.origin, "X-Needle": self.server.secret, "Content-Type": "application/json"}
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)) as conn:
            conn.request("POST", "/api/" + action, json.dumps(body or {}).encode(), headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, (action, data[:250]))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("Content-Type"), mime)
            return json.loads(data) if mime == "application/json" else data

    def open(self):
        self.choose.side_effect = [str(self.source), str(self.output)]
        for kind in ("source", "output"):
            self.post("studioChoose", dict(self.report, kind=kind))
        opened = self.post("studioOpen", self.report)
        self.action = dict(session=opened["session"], file=opened["matches"][0]["pick"])
        self.assertTrue(self.action["file"])
        return opened

    def test_settings_folder_grants_and_clear(self):
        self.open()
        settings = dict(remember=True, format="flac", layout="grid", template="{artist}/{title}", gain=True)
        with patch("studio.protect") as protect:
            protect.return_value = b"sealed folders"
            changed = self.post("studioPrefs", {"prefs": settings})
            saved = protect.call_args.args[0]
            self.assertEqual(self.server.lib.setting("studioFolders"), b"sealed folders")
            protect.return_value = saved
            restored = studio.Studio(self.server.lib)
            self.assertEqual(restored.config(), changed)
            protect.assert_called_with(b"sealed folders", decrypt=True)
        for invalid in ({"source": str(self.source)}, {"format": "wav"}, {"gain": 1},
                        {"template": "../{title}"}, {"layout": "unsupported"}):
            self.post("studioPrefs", {"prefs": invalid}, 400)
        self.post("studioPrefs", {"prefs": dict(settings, remember=False)})
        self.assertIsNone(self.server.lib.setting("studioFolders"))
        self.assertEqual(studio.Studio(self.server.lib).config()["source"], "")
        self.post("clear")
        self.assertEqual(self.post("studioConfig")["prefs"], studio.DEFAULTS)
        self.post("studioMatches", self.action, 400)

    def test_native_grant_required_and_stale_or_replaced_files_are_denied(self):
        self.post("studioOpen", dict(self.report, source=str(self.source)), 400)
        self.assertEqual(self.post("studioChoose", dict(self.report, kind="source"))["source"], "")
        self.open()
        self.post("studioOpen", self.report)
        with patch("analysis.preview") as play:
            self.post("studioPlay", self.action, 400)
            fresh = self.post("studioOpen", self.report)
            body = dict(self.action, session=fresh["session"])
            for file in (str(self.clip), str(self.home / "private.mp3"), "not-a-file-id", None):
                self.post("studioPlay", dict(body, file=file), 400)
            self.clip.write_bytes(b"recording changed after the picker returned")
            for action in ("studioPlay", "studioCover", "studioAnalyze", "studioWrite", "studioIdentify"):
                self.post(action, dict(body, index=0), 400)
            play.assert_not_called()

    def test_prepare_multiple_rows_skip_weak_matches_and_preview_without_writes(self):
        (self.source / "North - Pier.wav").touch()
        (self.source / "Sunrise.mp3").touch()
        opened = self.open()
        self.assertEqual(opened["subfolders"], 1)
        self.assertEqual([bool(m["pick"]) for m in opened["matches"]], [True, True, False])
        with patch("conversion.probe", return_value={"codec": "aac", "tags": {}}), \
                patch("conversion.write_audio") as write, patch("enrichment.musicbrainz") as enrich:
            for i, title in enumerate(("Harbor", "Pier")):
                request = dict(self.action, index=i, file=opened["matches"][i]["pick"], preview=True)
                preview = self.post("studioWrite", request)
                self.assertEqual(Path(preview["relative"]), Path("North") / f"North - {title}.m4a")
                self.assertNotIn("path", preview)
            for bad in (True, -1, 3):
                self.post("studioWrite", dict(self.action, index=bad), 400)
            write.assert_not_called()
            enrich.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_overrides_template_clears_gain_and_verified_copy_in_reopened_report(self):
        self.open()
        prefs = dict(year=True, template="Sorted/{artist}/{album}/{number} {title}.{ext}", gain=True)
        edits = dict(genre="", title="New title", date="2023", track="3")
        request = dict(self.action, index=0, edits=edits, prefs=prefs)
        audio = {"codec": "flac", "tags": dict(genre="Clear me", album="Autumn", track="1")}
        target = self.output / "Sorted/North/[2023] Autumn/03 New title.flac"

        def write(exe, source, dest, fmt, info, tags, *, replaygain):
            self.assertEqual((source, dest, fmt), (self.clip, target, "best"))
            self.assertTrue(replaygain)
            self.assertIsNone(tags["genre"])
            with dest.open("xb") as stream:
                stream.write(b"exported fixture")

        with patch("conversion.probe", return_value=audio), patch("conversion.write_audio", side_effect=write):
            saved = self.post("studioWrite", request)
            self.assertEqual(Path(saved["path"]), target)
            self.assertNotIn("genre", saved["tags"])
            self.post("studioWrite", request, 400)
        row = self.post("report", self.report)["rows"][0]
        self.assertEqual((row["status"], row["organizedPath"]), ("found", str(target)))
        target.write_bytes(b"changed")
        row = self.post("report", self.report)["rows"][0]
        self.assertEqual(row["status"], "missing")
        self.assertNotIn("organizedPath", row)

    def test_analysis_cache_private_audio_and_duplicate_preference(self):
        other = self.source / "Different title.mp3"
        other.touch()
        opened = self.open()
        audio = dict(tags={}, duration=120, score=90, fingerprint="private-signature")
        with patch("analysis.analyze", side_effect=[audio, dict(audio, score=38)]), \
                patch("analysis.similarity", return_value=.94):
            second = next(f["id"] for f in opened["files"] if f["name"] == other.name)
            for key in (self.action["file"], second):
                self.assertNotIn("fingerprint", self.post("studioAnalyze", dict(self.action, file=key)))
            matches = self.post("studioMatches", self.action)
            self.assertEqual(matches["duplicates"]["pairs"][0]["best"], self.action["file"])
            other.write_bytes(b"changed")
            reload = self.post("studioOpen", self.report)
            stats = {f["id"]: f["stats"] for f in reload["files"]}
            self.assertEqual(stats[self.action["file"]]["score"], 90)
            self.assertIsNone(stats[second])
            self.assertNotIn("private-signature", json.dumps(reload))
        request = dict(self.action, session=reload["session"])
        with patch("analysis.preview", return_value=(b"audio-sentinel", "audio/mpeg")), \
                patch("analysis.thumbnail", return_value=(b"image-sentinel", "image/jpeg")), \
                patch("analysis.identify", return_value=[]) as identify:
            self.assertEqual(self.post("studioPlay", request, mime="audio/mpeg"), b"audio-sentinel")
            self.assertEqual(self.post("studioCover", request, mime="image/jpeg"), b"image-sentinel")
            self.post("studioIdentify", dict(request, key="app-secret", userKey="user-secret"))
            identify.assert_called_once_with(self.exe, self.clip, "app-secret", "user-secret")
        database = self.server.lib.path.read_bytes()
        for item in (b"private-signature", b"audio-sentinel", b"image-sentinel", b"app-secret", b"user-secret"):
            self.assertNotIn(item, database)

    @unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for the local workflow")
    def test_real_silent_recording_analysis_playback_and_write(self):
        self.assertTrue(conversion._local(self.exe) and self.exe.name.lower() == "ffmpeg.exe")
        self.clip.unlink()
        subprocess.run([str(self.exe), "-nostdin", "-loglevel", "error", "-n", "-f", "lavfi",
                        "-i", "anullsrc=r=44100:cl=stereo", "-t", "2", "-metadata", "genre=Delete",
                        str(self.clip)], check=True, timeout=20)
        self.open()
        audio = self.post("studioAnalyze", self.action)
        self.assertTrue(audio["lossless"])
        self.assertEqual(audio["sampleRate"], 44100)
        data = self.post("studioPlay", self.action, mime="audio/mpeg")
        self.assertGreater(len(data), 10000)
        self.assertNotIn(data[:512], self.server.lib.path.read_bytes())
        request = dict(self.action, index=0, prefs={"gain": True}, edits={"genre": "", "title": "夜空"})
        saved = self.post("studioWrite", request)
        destination = self.output / "North/North - 夜空.flac"
        self.assertEqual(Path(saved["path"]), destination)
        tags = conversion.probe(self.exe, destination)["tags"]
        self.assertNotIn("genre", tags)
        self.assertEqual(tags["title"], "夜空")
        self.assertIn("replaygain_track_gain", tags)
