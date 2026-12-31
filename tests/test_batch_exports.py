"""Use real scan reports, synthetic input and native picker stubs for batch exports."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

import conversion
from library import Library
from media import MediaFiles
import studio


TRACKS = "artist,title,album\nNorth,Harbor,Sea\nNorth,Pier,Sea"


def candidate(key="drive-1", name="North - Harbor.wav"):
    return dict(id=key, name=name, path="Library/" + name, version="23",
                url=f"https://drive.google.com/file/d/{key}/view")


class BatchFixture(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.home = base / ("batch-" + uuid4().hex)
        self.input, self.other, self.output = (self.home / name for name in ("Input", "Other", "Output"))
        self.clip = self.input / "Album" / "North - Harbor.wav"
        self.clip.parent.mkdir(parents=True)
        self.other.mkdir()
        self.output.mkdir()
        self.addCleanup(self.cleanup, base)
        self.clip.write_bytes(b"synthetic recording")
        self.extra = self.other / "North - Pier.wav"
        self.extra.write_bytes(b"another recording")
        self.lib = Library(self.home / "Data")
        self.engine = studio.Studio(self.lib)
        self.exe = Path(os.environ.get("NEEDLE_TEST_FFMPEG") or self.home / "ffmpeg.exe")
        self.ffmpeg = self.enterContext(patch("conversion._ffmpeg", return_value=self.exe))
        self.choose = self.enterContext(patch("studio._choose", return_value=str(self.output)))
        self.engine.run("studioChoose", {"kind": "output"})
        self.choose.reset_mock()
        self.token = self.enterContext(patch.object(self.lib, "token", return_value="test-token"))
        self.download = self.enterContext(patch("google_api.download_file", side_effect=self.transfer))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected network call")))
        self.enterContext(patch("studio.tempfile.gettempdir", return_value=str(self.home)))
        self.enterContext(patch("studio.tempfile.TemporaryDirectory", side_effect=self.temporary))
        self.report = self.lib.scan(dict(source="text", library="local", folder=str(self.input), text=TRACKS))
        self.body = dict(id=self.report["id"], index=0, format="best", mode="pick", output=str(self.output))

    def cleanup(self, base):
        self.assertEqual(self.home.resolve().parent, base.resolve())
        shutil.rmtree(self.home)

    @contextmanager
    def temporary(self, *, prefix, dir):
        # Keep fixtures under .test-data, including on restricted Windows test runners.
        self.assertEqual(dir, self.home)
        folder = self.home / (prefix + uuid4().hex)
        folder.mkdir()
        try:
            yield str(folder)
        finally:
            shutil.rmtree(folder)

    def transfer(self, token, file_id, destination, *, expected_version=""):
        self.assertEqual(token, "test-token")
        self.assertEqual(destination.parent.parent, self.home)
        self.assertEqual(destination.name, "source.wav")
        self.assertFalse(destination.exists())
        shutil.copyfile(self.clip, destination)
        return destination

    def drive(self, *files):
        self.lib.set("drive", True)
        self.lib.set("downloads", True)
        with patch("google_api.drive_files", return_value=MediaFiles(files or [candidate()])):
            report = self.lib.scan(dict(source="text", library="drive", folder="", text=TRACKS))
        self.token.reset_mock()
        self.assertEqual(report["driveFolder"], "")
        return dict(self.body, id=report["id"], mode="drive")

    def local(self, root, index=0, report=None, *, batch=True):
        report = report or self.report["id"]
        self.choose.return_value = str(root)
        self.engine.run("studioChoose", dict(kind="source", id=report))
        opened = self.engine.run("studioOpen", dict(id=report, batch=batch))
        return dict(self.body, id=report, mode="local", index=index,
                    session=opened["session"], file=opened["matches"][index]["pick"])

    def save(self, body):
        return self.engine.run("studioBatchSave", body)


class BatchTests(BatchFixture):
    def setUp(self):
        super().setUp()
        self.probe = self.enterContext(patch("conversion.probe", return_value={"codec": "aac", "tags": {}}))
        self.write = self.enterContext(patch("conversion.write_audio", side_effect=self.write_copy))

    @staticmethod
    def write_copy(ffmpeg, source, destination, *args, **kwargs):
        with destination.open("xb") as handle:
            handle.write(source.read_bytes())

    def test_choose_folder_distinguishes_cancel_from_reselect(self):
        for kind, root in (("source", self.input), ("output", self.output)):
            body = dict(kind=kind, id=self.report["id"])
            self.choose.return_value = str(root)
            self.assertIs(self.engine.run("studioChoose", body)["chosen"], True)
            self.choose.return_value = ""
            canceled = self.engine.run("studioChoose", body)
            self.assertIs(canceled.pop("chosen"), False)
            self.assertEqual(canceled[kind], str(root))
            self.assertEqual(canceled, self.engine.run("studioConfig", {}))

    def test_validate_report_row_format_and_destination_before_any_source_access(self):
        for field, value in (
            ("id", True), ("id", 0), ("id", 2**63), ("id", "1"), ("id", 9000),
            ("index", True), ("index", -1), ("index", 2), ("index", "1"),
            ("output", ""), ("output", str(self.other)), ("format", "wav"), ("mode", "youtube"),
            ("url", "https://youtu.be/Ab_01234-X9"), ("file", str(self.clip)),
            ("session", "old"), ("path", str(self.clip)), ("edits", {}), ("prefs", {}), ("enrich", True),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.save(self.body | {field: value})
        self.ffmpeg.return_value = None
        with self.assertRaisesRegex(ValueError, "ffmpeg"):
            self.save(self.body)
        self.choose.assert_not_called()
        self.choose.return_value = str(self.other)
        self.engine.run("studioChoose", dict(kind="output"))
        with self.assertRaisesRegex(ValueError, "destination"):
            self.save(self.body)
        self.probe.assert_not_called()
        self.download.assert_not_called()

    def test_pick_missing_track_cancel_unsupported_file_and_existing_copy(self):
        body = dict(self.body, index=1, format="mp3")
        self.choose.side_effect = ["", str(self.lib.path), str(self.extra), str(self.extra)]
        self.assertEqual(self.save(body), {})
        with self.assertRaisesRegex(ValueError, "supported"):
            self.save(body)
        self.probe.assert_not_called()
        self.engine.run("studioPrefs", {"prefs": {"template": "Sorted/{artist}/{title}", "gain": True}})
        original = self.extra.read_bytes()
        saved = self.save(body)
        self.choose.assert_called_with("file")
        self.assertEqual(Path(saved["path"]), self.output / "Sorted/North/Pier.mp3")
        self.assertEqual(saved["tags"], dict(artist="North", title="Pier", album="Sea"))
        self.assertEqual(self.write.call_args.kwargs, {"replaygain": True})
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.save(body)
        self.assertEqual(self.write.call_count, 1)
        self.assertEqual(self.extra.read_bytes(), original)
        self.assertEqual(self.lib.report(body["id"])["rows"][1]["organizedPath"], saved["path"])
        self.assertEqual(self.lib.batch_row(body["id"], 1)[0]["status"], "missing")

    def test_local_requires_fresh_correct_pick_and_no_client_paths(self):
        (self.input / "Unrelated.mp3").touch()
        local = self.local(self.input)
        other = next(key for key in self.engine.files if key != local["file"])
        for bad in (dict(file=other), dict(file=str(self.clip)), dict(file=None), dict(index=1),
                    dict(session="stale"), dict(file=""), dict(output=str(self.other))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.save(local | bad)
        fresh = self.local(self.input)
        with self.assertRaisesRegex(ValueError, "session"):
            self.save(local)
        self.clip.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(fresh)
        self.probe.assert_not_called()

    def test_original_and_alternate_recordings_share_one_batch_only(self):
        primary = self.local(self.input)
        alt = self.local(self.other, index=1)
        with self.assertRaises(ValueError):
            self.save(dict(primary, index=1))
        self.save(primary)
        self.assertEqual(self.probe.call_args.args[1], self.clip)
        self.save(alt)
        self.assertEqual(self.probe.call_args.args[1], self.extra)
        self.clip.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(primary)
        drive = self.drive()
        replacement = self.local(self.other, index=1, report=drive["id"])
        self.save(dict(replacement, format="mp3"))
        for request in (primary, alt):
            with self.assertRaisesRegex(ValueError, "session"):
                self.save(request)
        self.token.assert_not_called()
        self.download.assert_not_called()

    def test_rejected_or_deleted_scan_denies_previously_valid_local_match(self):
        local = self.local(self.input)
        key = self.report["rows"][0]["key"]
        self.lib.report(local["id"], {"key": key, "pick": "missing"})
        with self.assertRaises(ValueError):
            self.save(local)
        self.lib.clear(False)
        with self.assertRaises(ValueError):
            self.save(local)
        self.probe.assert_not_called()

    def test_drive_requires_opt_in_current_access_and_one_verified_candidate(self):
        drive = self.drive()
        for setting in ("downloads", "drive"):
            self.lib.set(setting, False)
            with self.assertRaisesRegex(ValueError, "Drive"):
                self.save(drive)
            self.lib.set(setting, True)
        for body in (dict(drive, index=1), dict(drive, id=self.report["id"]), dict(drive, file="drive-1"),
                     dict(drive, url=candidate()["url"]), dict(drive, session="not-needed")):
            with self.assertRaises(ValueError):
                self.save(body)
        for bad in (
            dict(candidate(), url="https://drive.google.com/file/d/something-else/view"),
            dict(candidate(), url=candidate()["url"] + "?token=private"),
            dict(candidate(), url="https://www.youtube.com/watch?v=Ab_01234-X9"),
            candidate("../escape"), candidate(name="North - Harbor.dff"),
        ):
            with self.subTest(candidate=bad), self.assertRaises(ValueError):
                self.save(self.drive(bad))
        self.token.assert_not_called()
        self.download.assert_not_called()

    def test_drive_honors_fresh_decisions_and_removes_private_files_after_success_or_failure(self):
        request = self.drive(candidate(), candidate("second"))
        row, is_drive = self.lib.batch_row(request["id"], 0)
        self.assertTrue(is_drive)
        self.assertEqual(row["status"], "duplicate")
        with self.assertRaisesRegex(ValueError, "single"):
            self.save(request)
        self.lib.report(request["id"], {"key": row["key"], "pick": "second"})
        saved = self.save(request)
        temporary = self.download.call_args.args[2]
        self.download.assert_called_once_with("test-token", "second", temporary, expected_version="23")
        self.assertFalse(temporary.parent.exists())
        self.assertEqual(Path(saved["path"]), self.output / "North/Sea/North - Harbor.m4a")
        self.assertNotIn(str(temporary), str(saved))
        self.probe.side_effect = ValueError("Cannot decode")
        with self.assertRaisesRegex(ValueError, "decode"):
            self.save(request)
        self.assertFalse(self.download.call_args.args[2].parent.exists())
        self.download.side_effect = ValueError("Recording changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(request)
        self.assertFalse(self.download.call_args.args[2].parent.exists())
        self.lib.report(request["id"], {"key": row["key"], "pick": "missing"})
        with self.assertRaisesRegex(ValueError, "single"):
            self.save(request)
        self.assertEqual(self.download.call_count, 3)


@unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for real codec tests")
class BatchCodecTests(BatchFixture):
    def test_synthetic_wav_from_a_mocked_drive_transfer_to_tagged_flac(self):
        self.assertTrue(conversion._local(self.exe) and self.exe.name.lower() == "ffmpeg.exe")
        self.clip.unlink()
        subprocess.run([str(self.exe), "-nostdin", "-loglevel", "error", "-n", "-f", "lavfi",
                        "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.5", "-metadata", "genre=Test",
                        str(self.clip)], check=True, timeout=20)
        data = self.clip.read_bytes()
        saved = self.save(self.drive())
        self.assertEqual(saved["format"], "flac")
        audio = conversion.probe(self.exe, Path(saved["path"]))
        self.assertEqual(audio["codec"], "flac")
        self.assertEqual(audio["tags"]["genre"], "Test")
        self.assertEqual(audio["tags"]["title"], "Harbor")
        self.assertFalse(self.download.call_args.args[2].parent.exists())
        self.assertEqual(self.clip.read_bytes(), data)
