"""Exercise the standalone converter offline, with native picker selections stubbed."""

import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

import conversion
from organizer import Organizer


VIDEO = "Ab_01234-X9"
LINK = f"https://youtu.be/{VIDEO}?si=discard&list=private&t=90"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO}"


class LinkFixture(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("link-" + uuid4().hex)
        self.source = self.home / "Input"
        self.nested = self.source / "Nested"
        self.output = self.home / "Output"
        self.nested.mkdir(parents=True)
        self.output.mkdir()
        self.addCleanup(self.cleanup, base)
        self.clip = self.nested / f"North - Harbor [{VIDEO}].mp4"
        self.store = Organizer()
        self.body = dict(source="file", format="best", url=LINK)
        self.enterContext(patch("tkinter.Tk"))
        self.open = self.enterContext(patch("tkinter.filedialog.askopenfilename", return_value=str(self.clip)))
        self.folder = self.enterContext(patch("tkinter.filedialog.askdirectory", return_value=str(self.output)))
        self.ffmpeg = self.enterContext(patch("conversion._ffmpeg", return_value=self.home / "ffmpeg.exe"))
        for method in ("socket.create_connection", "youtube_search.find", "catalogs.album_tags"):
            self.enterContext(patch(method, side_effect=AssertionError("Unexpected online request")))

    def cleanup(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        shutil.rmtree(self.home)


class LinkConversionTests(LinkFixture):
    def setUp(self):
        super().setUp()
        self.clip.touch()
        self.probe = self.enterContext(patch("conversion.probe", return_value={"codec": "aac", "tags": {}}))
        self.write = self.enterContext(patch("conversion.write_audio"))

    def test_bad_links_modes_and_paths_fail_before_opening_dialogs(self):
        bad = [dict(self.body, url=value) for value in (
            None, "not a link", "https://youtube.com/playlist?list=unrelated",
            LINK.replace("youtu.be", "youtu.be.invalid"), CANONICAL + "&v=" + VIDEO, "https://youtu.be/short")]
        bad.extend([dict(self.body, source="folder", url=""), dict(source="reuse", format="best"),
                    dict(self.body, source=str(self.clip)), dict(self.body, format="wav"),
                    dict(self.body, title="x" * 513), dict(self.body, artist=123),
                    dict(self.body, album="one\ntwo"), dict(self.body, enrich=True)])
        for field in ("path", "file", "folder", "destination", "output", "ffmpeg", "videoId", "args"):
            bad.append(self.body | {field: str(self.clip)})
        for body in bad:
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.store.save_link(body)
        self.open.assert_not_called()
        self.folder.assert_not_called()
        self.probe.assert_not_called()

    def test_picker_cancellation_does_not_probe_or_write(self):
        self.open.return_value = ""
        self.assertEqual(self.store.save_link(self.body), {})
        self.open.return_value = str(self.clip)
        self.ffmpeg.side_effect = [None, self.home / "ffmpeg.exe"]
        self.folder.return_value = ""
        self.assertEqual(self.store.save_link(self.body), {})
        self.assertEqual(self.store.save_link(self.body), {})
        self.probe.assert_not_called()
        self.write.assert_not_called()
        self.assertIsNone(self.store.folders)

    def test_optional_link_embedded_fields_and_filename_fallback(self):
        local = dict(source="file", format="mp3")
        saved = self.store.save_link(local)
        self.assertEqual(saved["tags"], {"artist": "North", "title": "Harbor"})
        self.assertEqual(Path(saved["path"]), self.output / "North/North - Harbor.mp3")
        self.assertIsNone(saved["folders"])
        self.probe.return_value["tags"] = {"artist": "Embedded", "title": "Recording", "album": "Night"}
        saved = self.store.save_link(dict(local, url="", title=" ", artist="", album=""))
        self.assertEqual(saved["tags"], self.probe.return_value["tags"])

    def test_explicit_tags_win_and_link_excludes_tracking(self):
        self.probe.return_value["tags"] = dict(title="Old", artist="Old", album="Old", genre="Jazz",
                                                comment="Keep this")
        saved = self.store.save_link(dict(self.body, title="Sunrise", artist="East", album="Morning"))
        self.assertEqual(saved["tags"], dict(title="Sunrise", artist="East", album="Morning", genre="Jazz",
                                            comment="Keep this " + CANONICAL, purl=CANONICAL))
        self.assertEqual(Path(saved["path"]), self.output / "East/Morning/East - Sunrise.m4a")
        self.assertEqual(self.write.call_args.args[1], self.clip)
        self.assertNotIn("private", repr(self.write.call_args))

    def test_only_strip_id_suffixes_and_keep_a_bare_id_intact(self):
        for stem, url, artist, title in (
            (VIDEO, LINK, "", VIDEO),
            ("North - Sun-Celebration", LINK, "", "Sun-Celebration"),
            ("North - Sun (Alternative)", "", "", "Sun (Alternative)"),
            (f"Sun - North ({VIDEO})", LINK, "North", "Sun"),
        ):
            with self.subTest(stem=stem):
                file = self.nested / (stem + ".mp4")
                file.touch()
                self.open.return_value = str(file)
                result = self.store.save_link(dict(self.body, url=url, artist=artist))
                self.assertEqual(result["tags"]["title"], title)

    def test_link_only_matches_exact_id_in_subfolders_and_reuses_grant(self):
        self.folder.side_effect = [str(self.source), str(self.output)]
        saved = self.store.save_link(dict(self.body, source="folder"))
        self.assertEqual(self.probe.call_args.args[1], self.clip)
        self.assertEqual(saved["tags"]["title"], "Harbor")
        session = saved["folders"]["session"]
        other = self.nested / "North - Pier-Bb_01234-X9.webm"
        other.touch()
        reuse = dict(self.body, source="reuse", session=session, url="music.youtube.com/watch?v=Bb_01234-X9")
        result = self.store.save_link(reuse)
        self.assertEqual(result["tags"]["title"], "Pier")
        self.assertEqual(self.probe.call_args.args[1], other)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.store.save_link(dict(reuse, session="stale"))
        with self.assertRaisesRegex(ValueError, "No exact"):
            self.store.save_link(dict(reuse, url=reuse["url"].lower()))
        self.assertEqual(self.folder.call_count, 2)
        self.open.assert_not_called()

    def test_folder_requires_unique_strong_fallback_and_preserves_existing_copy(self):
        self.folder.side_effect = [str(self.source), str(self.source), str(self.output), str(self.source)]
        plain = self.nested / "South - Shore.flac"
        plain.touch()
        body = dict(self.body, source="folder", url="https://youtube.com/shorts/Cb_01234-X9", title="Shore")
        with self.assertRaisesRegex(ValueError, "No exact"):
            self.store.save_link(body)
        expected = self.output / "South/South - Shore.m4a"
        expected.parent.mkdir()
        expected.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.store.save_link(dict(body, artist="South"))
        self.assertEqual(self.probe.call_args.args[1], plain)
        self.assertEqual(expected.read_bytes(), b"keep")
        (self.source / f"Second copy [{VIDEO}].m4a").touch()
        with self.assertRaisesRegex(ValueError, "Several"):
            self.store.save_link(dict(self.body, source="folder"))
        self.write.assert_not_called()
        self.assertIsNone(self.store.folders)


@unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for local codec tests")
class LinkCodecTests(LinkFixture):
    def test_silent_local_mp4_to_all_formats(self):
        exe = Path(os.environ["NEEDLE_TEST_FFMPEG"])
        self.assertTrue(conversion._local(exe) and exe.name.lower() == "ffmpeg.exe")
        self.ffmpeg.return_value = exe
        subprocess.run([str(exe), "-nostdin", "-loglevel", "error", "-n",
                        "-f", "lavfi", "-i", "color=black:size=32x32",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.5",
                        "-c:v", "mpeg4", "-c:a", "aac", "-metadata", "comment=Existing note",
                        "-metadata", "title=Old name", str(self.clip)], check=True, timeout=20)
        original = self.clip.read_bytes()
        for fmt, ext, codec in (("best", "m4a", "aac"), ("mp3", "mp3", "mp3"), ("flac", "flac", "flac")):
            with self.subTest(fmt=fmt):
                saved = self.store.save_link(dict(self.body, format=fmt, artist="北", title="星空", album="夏"))
                path = self.output / f"北/夏/北 - 星空.{ext}"
                self.assertEqual((Path(saved["path"]), saved["format"], saved["codec"]), (path, ext, "aac"))
                audio = conversion.probe(exe, path)
                self.assertEqual(audio["codec"], codec)
                self.assertEqual(audio["tags"]["title"], "星空")
                self.assertIn("Existing note", audio["tags"]["comment"])
                self.assertIn(CANONICAL, audio["tags"].get("purl") or audio["tags"]["comment"])
                self.assertNotIn("private", repr(audio))
                self.assertEqual(self.clip.read_bytes(), original)
