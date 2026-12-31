"""Local monitoring, automatic refresh and safe album-cover routing."""
from contextlib import closing
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

import app
import library


class RefreshTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("refresh-" + uuid4().hex)
        self.folder = self.home / "Source"
        self.folder.mkdir(parents=True)
        self.addCleanup(self.cleanup, base)
        self.song = self.folder / "River - Day.flac"
        self.song.touch()
        self.app = self.enterContext(app.AppServer(self.home / "db"))
        self.lib = self.app.lib
        self.form = dict(source="text", library="local", folder=str(self.folder), text="River - Day\nRiver - Night")
        self.report = self.lib.scan(self.form)
        self.id = self.report["id"]

    def cleanup(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        self.assertTrue(self.home.name.startswith("refresh-"))
        shutil.rmtree(self.home)

    def test_watch_refreshes_nested_add_remove_and_empty_without_history_growth(self):
        first = self.lib.refresh(self.id)
        self.assertEqual(first["report"], self.report)
        same = self.lib.refresh(self.id, first["signature"])
        self.assertNotIn("report", same)
        added = self.folder / "Hidden" / "Deep" / "River - Night.mp3"
        added.parent.mkdir(parents=True)
        added.touch()
        second = self.lib.refresh(self.id, first["signature"])
        self.assertEqual(second["report"]["subfolderCount"], 2)
        self.assertEqual(second["report"]["rows"][1]["status"], "found")
        self.assertEqual(len(self.lib.info()["history"]), 1)
        self.assertEqual(self.lib.info()["history"][0]["missing"], 0)
        added.write_bytes(b"updated")
        third = self.lib.refresh(self.id, second["signature"])
        self.assertNotEqual(second["signature"], third["signature"])
        added.unlink()
        self.song.unlink()
        refreshed = self.lib.refresh(self.id, third["signature"])["report"]
        self.assertEqual(refreshed["fileCount"], 0)
        self.assertEqual(self.lib.info()["history"][0]["missing"], 2)

    def test_no_repeat_network_or_reading_pasted_media(self):
        with patch("public_playlist.playlist", return_value=library.parse_list("River - Day")) as public:
            report = self.lib.scan(dict(self.form, source="public", link="https://youtube.com/playlist?list=PLvalid_playlistID123"))
            self.lib.refresh(report["id"])
            public.assert_called_once()
        names = self.lib.scan(dict(self.form, library="names", filenames=str(self.song)))
        with patch("library.local_files", side_effect=AssertionError):
            self.assertEqual(self.lib.refresh(names["id"])["report"], names)

    def test_saved_copy_is_verified_and_pruned_when_missing(self):
        file = self.home / "Organized.mp3"
        file.write_bytes(b"copy")
        row = self.report["rows"][1]
        with patch("organizer.Organizer.save", return_value={"path":str(file)}):
            self.app.run("organize", {"report":self.id, "row":row["key"], "track":row})
        updated = self.lib.refresh(self.id)["report"]
        self.assertEqual(updated["rows"][1]["organizedPath"], str(file))
        self.assertEqual(updated["rows"][1]["status"], "found")
        self.assertEqual(updated["fileCount"], 2)
        self.assertEqual(self.lib.report(self.id)["fileCount"], 2)
        file.unlink()
        self.assertEqual(self.lib.refresh(self.id)["report"]["rows"][1]["status"], "missing")
        self.app.run("clear", {})
        with closing(self.lib.db()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM organized").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            self.lib.refresh(self.id)

    def test_csv_credits_and_song_duration(self):
        row, = library.parse_list("Artist,Title,Duration,Language,Publisher,ISRC\nRiver,Night,3:12,zh,North,USAA12312345")
        self.assertEqual((row["language"],row["durationSeconds"],row["isrc"],row["publisher"]),
                         ("zh",192,"USAA12312345","North"))
        self.assertEqual(app.organizer.track_info(row)["durationSeconds"], 192)

    def test_cover_requires_matching_release_in_album_folder(self):
        studio = self.app.studio
        studio.grant(self.folder)
        studio.output = self.home
        opened = studio.run("studioOpen", {"id": self.id})
        body = dict(index=0, session=opened["session"], file=opened["matches"][0]["pick"], artwork=True,
                    enrich=True, prefs={"template":"{artist}/{title}"})
        mbid = "12345678-1234-1234-1234-123456789abc"
        with patch("conversion._ffmpeg", return_value=self.home/"ffmpeg.exe"), \
             patch("conversion.probe",return_value=dict(codec="flac",tags={})), \
             patch("conversion.write_audio"), patch.object(self.lib, "record_copy"), \
             patch("enrichment.musicbrainz",return_value=dict(album="Light",musicbrainz_albumid=mbid)), \
             patch("enrichment.save_cover",return_value=True) as save:
            self.assertIn("Cover skipped", studio.run("studioWrite", body)["warning"])
            body["prefs"] = {}
            self.assertIn("Cover skipped", studio.run("studioWrite", dict(body,edits={"album":"Other"}))["warning"])
            self.assertIn("Cover skipped", studio.run("studioWrite", dict(body,edits={"musicbrainz_albumid":""}))["warning"])
            save.assert_not_called()
            self.assertTrue(studio.run("studioWrite", body)["cover"])
            save.assert_called_once_with(self.home / "River" / "Light",mbid)
