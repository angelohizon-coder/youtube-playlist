import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

import conversion


class ConversionTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.folder = base / ("conversion-" + uuid4().hex)
        self.folder.mkdir(parents=True)
        self.addCleanup(self.cleanup, base)
        self.source = self.folder / "坂 & friends (1).MP4"
        self.source.write_bytes(b"local recording")
        self.dest = self.folder / "new audio.mp3"
        self.exe = self.folder / "ffmpeg.exe"
        self.exe.touch()
        self.enterContext(patch.object(conversion, "_LAUNCHER", self.folder / "launcher"))
        self.enterContext(patch.object(conversion, "_SELECTED", None))
        self.enterContext(patch.dict(os.environ, FFMPEG_PATH=str(self.exe), PATH=""))
        self.root = self.enterContext(patch("tkinter.Tk")).return_value
        self.open = self.enterContext(patch("tkinter.filedialog.askopenfilename", return_value=str(self.source)))
        self.save = self.enterContext(patch("tkinter.filedialog.asksaveasfilename", return_value=str(self.dest)))

    def cleanup(self, base):
        self.assertEqual(self.folder.resolve().parent, base.resolve())
        shutil.rmtree(self.folder)

    def assert_untouched(self):
        self.assertEqual(self.source.read_bytes(), b"local recording")
        self.assertEqual(list(self.folder.glob(".needle-*")), [])

    def test_only_supported_formats_can_start_a_picker(self):
        for value in (None, "wav", "mp3 -y", ".flac", ["mp3"]):
            with self.assertRaisesRegex(ValueError, "MP3 or FLAC"):
                conversion.convert(value)
        self.open.assert_not_called()

    def test_cancel_at_any_step_runs_nothing(self):
        self.open.side_effect = ["", str(self.source), "", str(self.source), str(self.exe)]
        self.save.return_value = ""
        with patch.dict(os.environ, FFMPEG_PATH=""), patch("conversion.subprocess.run") as run:
            for _ in range(3):
                self.assertEqual(conversion.convert("mp3"), {})
            run.assert_not_called()
            self.assertEqual(conversion._ffmpeg(), self.exe)
        self.save.assert_called_once()
        self.assertEqual(self.root.destroy.call_count, 3)
        self.assert_untouched()

    def test_executable_priority_and_no_implicit_search(self):
        launcher = conversion._LAUNCHER
        launcher.mkdir()
        bundled = launcher / "ffmpeg.exe"
        bundled.touch()
        with patch.dict(os.environ, PATH=str(self.folder)):
            self.assertEqual(conversion._ffmpeg(), self.exe)
            os.environ["FFMPEG_PATH"] = "ffmpeg.exe"
            self.assertEqual(conversion._ffmpeg(), bundled)
            bundled.unlink()
            self.assertEqual(conversion._ffmpeg(), self.exe)
            os.environ["PATH"] = "."
            self.assertIsNone(conversion._ffmpeg())
            with self.assertRaisesRegex(ValueError, "trusted local"):
                conversion._ffmpeg(lambda: str(self.source))

    def test_reject_playlists_remote_paths_and_unusable_input(self):
        playlist = self.folder / "input.m3u8"
        playlist.touch()
        for name in (str(playlist), "https://example.invalid/recording.mp4", "relative.mp4",
                     r"\\host\share\file.mp3", str(self.folder / "missing.mp3")):
            self.open.return_value = name
            with self.assertRaisesRegex(ValueError, "local drive"):
                conversion.convert("mp3")
        self.save.assert_not_called()

    def test_new_local_output_required(self):
        self.dest.write_bytes(b"keep")
        self.open.return_value = str(self.dest)
        with patch("conversion.subprocess.run") as run:
            for name in (str(self.dest), "song.mp3", str(self.source), str(self.folder / "wrong.flac")):
                self.save.return_value = name
                with self.assertRaises(ValueError):
                    conversion.convert("mp3")
            self.assertEqual(self.save.call_args.kwargs["initialfile"], "new audio (audio).mp3")
            run.assert_not_called()
        self.assertEqual(self.dest.read_bytes(), b"keep")
        self.assert_untouched()

    def test_fixed_file_input_single_audio_stream_and_codec(self):
        def fake_run(args, **options):
            self.assertEqual(args[0], str(self.exe))
            self.assertEqual(args[args.index("-protocol_whitelist") + 1], "file")
            self.assertEqual(args[args.index("-f") + 1], "mov")
            self.assertEqual(args[args.index("-i") + 1], str(self.source))
            self.assertEqual(args[args.index("-map") + 1], "0:a:0")
            self.assertEqual(args[args.index("-c:a") + 1], "libmp3lame")
            self.assertIn("-n", args)
            self.assertFalse(options["shell"])
            self.assertTrue(0 < options["timeout"] <= 600)
            self.assertNotIn("FFREPORT", options["env"])
            self.assertNotEqual(Path(args[-1]), self.dest)
            Path(args[-1]).write_bytes(b"new")
            return subprocess.CompletedProcess(args, 0)

        with patch("conversion.subprocess.run", fake_run), patch.dict(os.environ, FFREPORT="file=bad.log"):
            self.assertEqual(conversion.convert("mp3"), {"path": str(self.dest)})
        self.assertEqual(self.dest.read_bytes(), b"new")
        self.assert_untouched()

    def test_failed_conversion_removes_all_partial_output(self):
        def failed_run(args, **options):
            Path(args[-1]).write_bytes(b"partial" if error != 0 else b"")
            if isinstance(error, Exception):
                raise error
            return subprocess.CompletedProcess(args, error)

        with patch("conversion.subprocess.run", failed_run):
            for error in (1, 0, OSError(), subprocess.TimeoutExpired("ffmpeg", 600)):
                with self.subTest(error=error), self.assertRaises(ValueError):
                    conversion.convert("mp3")
                self.assertFalse(self.dest.exists())
                self.assert_untouched()

    def test_never_replace_a_file_created_during_conversion(self):
        def racing_run(args, **options):
            Path(args[-1]).write_bytes(b"converted")
            self.dest.write_bytes(b"keep")
            return subprocess.CompletedProcess(args, 0)

        with patch("conversion.subprocess.run", racing_run), self.assertRaisesRegex(ValueError, "already exists"):
            conversion.convert("mp3")
        self.assertEqual(self.dest.read_bytes(), b"keep")
        self.assert_untouched()

    @unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for local codec tests")
    def test_local_silent_video_to_mp3_and_flac(self):
        exe = Path(os.environ["NEEDLE_TEST_FFMPEG"])
        self.assertTrue(conversion._local(exe) and exe.name.lower() == "ffmpeg.exe")
        clip = self.folder / "synthetic silent clip.mp4"
        subprocess.run([str(exe), "-nostdin", "-loglevel", "error", "-n",
                        "-f", "lavfi", "-i", "color=black:size=32x32",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                        "-t", "0.4", "-c:v", "mpeg4", "-c:a", "aac", str(clip)],
                       check=True, timeout=20)
        original = clip.read_bytes()
        self.open.return_value = str(clip)
        with patch.dict(os.environ, FFMPEG_PATH=str(exe)):
            for fmt in ("mp3", "flac"):
                output = self.dest.with_suffix("." + fmt)
                self.save.return_value = str(output)
                self.assertEqual(conversion.convert(fmt), {"path": str(output)})
                self.assertEqual(clip.read_bytes(), original)
                subprocess.run([str(exe), "-nostdin", "-loglevel", "error", "-xerror",
                                "-protocol_whitelist", "file", "-f", fmt, "-i", str(output),
                                "-map", "0:a:0", "-f", "null", "-"], check=True, timeout=20)
            # A concat script renamed to .mp4 must not be followed, even for local files.
            renamed = self.folder / "playlist.mp4"
            renamed.write_text(f"ffconcat version 1.0\nfile '{clip.name}'\n", encoding="ascii")
            self.open.return_value = str(renamed)
            self.save.return_value = str(self.folder / "unexpected.mp3")
            with self.assertRaisesRegex(ValueError, "could not convert"):
                conversion.convert("mp3")
            self.assertFalse((self.folder / "unexpected.mp3").exists())
        self.assert_untouched()


if __name__ == "__main__":
    unittest.main()
