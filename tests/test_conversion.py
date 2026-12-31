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

    @patch("conversion.probe", return_value={"codec": "aac", "tags": {}})
    def test_fixed_file_input_single_audio_stream_and_codec(self, _probe):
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

    @patch("conversion.probe", return_value={"codec": "aac", "tags": {}})
    def test_failed_conversion_removes_all_partial_output(self, _probe):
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

    @patch("conversion.probe", return_value={"codec": "aac", "tags": {}})
    def test_never_replace_a_file_created_during_conversion(self, _probe):
        def racing_run(args, **options):
            Path(args[-1]).write_bytes(b"converted")
            self.dest.write_bytes(b"keep")
            return subprocess.CompletedProcess(args, 0)

        with patch("conversion.subprocess.run", racing_run), self.assertRaisesRegex(ValueError, "already exists"):
            conversion.convert("mp3")
        self.assertEqual(self.dest.read_bytes(), b"keep")
        self.assert_untouched()

    def test_probe_and_write_reject_remote_missing_or_misnamed_files(self):
        info = {"codec": "aac", "tags": {}}
        with patch("conversion.subprocess.run") as run:
            for path in ("https://example.invalid/song.mp4", "relative.wav", r"\\host\share\song.mp4"):
                with self.assertRaises(ValueError):
                    conversion.probe(self.exe, Path(path))
                with self.assertRaises(ValueError):
                    conversion.write_audio(self.exe, Path(path), self.dest, "mp3", info, {})
            for fmt in ("best", "-y", "ogg"):
                with self.assertRaises(ValueError):
                    conversion.write_audio(self.exe, self.source, self.dest, fmt, info, {})
            run.assert_not_called()

    def test_probe_normalizes_container_and_first_stream_tags(self):
        prober = self.exe.with_name("ffprobe.exe")
        prober.touch()
        response = '{"format":{"tags":{"ARTIST":"North","ALBUMARTIST":"Team","encoder":"raw"}},' \
                   '"streams":[{"codec_name":"opus","tags":{"artist":"South","TRACKNUMBER":"2/10"}}]}'
        with patch("conversion._inspect", return_value=(response, "")) as inspect:
            result = conversion.probe(self.exe, self.source)
        command = inspect.call_args.args[0]
        self.assertEqual(command[0], str(prober))
        self.assertEqual(command[command.index("-select_streams") + 1], "a:0")
        self.assertEqual(command[command.index("-protocol_whitelist") + 1], "file")
        self.assertEqual(result, {"codec": "opus", "tags": {
            "artist": "South", "album_artist": "Team", "track": "2/10"}})

    def test_probe_fallback_uses_metadata_only_and_handles_escapes(self):
        self.exe.with_name("ffprobe.exe").touch()
        text = (";FFMETADATA1\ntitle=A\\=B\\#C\\;D\ncomment=One\\\nTwo\nARTIST=Default\n"
                "album=Unknown Album\ntrack=9/1\n[STREAM]\nartist=Arc\npurl=file:///private.txt")
        log = "  Stream #0:1[0x2](und): Audio: aac (LC), 44100 Hz, stereo\n"
        with patch("conversion._inspect", side_effect=[OSError(), (text, log)]) as inspect:
            result = conversion.probe(self.exe, self.source)
        self.assertEqual(result, {"codec": "aac", "tags": {
            "title": "A=B#C;D", "comment": "One Two", "artist": "Arc"}})
        command = inspect.call_args.args[0]
        self.assertEqual(command[0], str(self.exe))
        self.assertEqual(command[command.index("-map") + 1], "0:a:0")
        self.assertEqual(command[command.index("-frames:a") + 1], "0")
        self.assertEqual(command[-2:], ["ffmetadata", "pipe:1"])

    def test_best_preserves_streams_and_only_writes_known_single_line_metadata(self):
        def fake_run(args, **options):
            self.assertEqual(args[args.index("-c:a") + 1], encoder)
            self.assertEqual(args[args.index("-map") + 1], "0:a:0")
            self.assertEqual(args[args.index("-map_metadata:s:a") + 1], "-1")
            fields = dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "-metadata")
            self.assertEqual(fields, {"title": "Song = Test", "album": "Album", "artist": "A" * 512,
                                      "purl": "https://example.invalid/source", "comment": "Keep notes"})
            self.assertNotIn("-y", args)
            Path(args[-1]).write_bytes(b"audio")
            return subprocess.CompletedProcess(args, 0)

        for codec, ext in (("aac", "m4a"), ("opus", "opus"), ("alac", "m4a"), ("mp3", "mp3"),
                           ("flac", "flac"), ("vorbis", "ogg"), ("pcm_s16le", "flac")):
            with self.subTest(codec=codec), patch("conversion.subprocess.run", fake_run):
                encoder = "flac" if codec == "pcm_s16le" else "copy"
                self.assertEqual(conversion.best_format(codec), ext)
                dest = self.folder / f"copy-{codec}.{ext}"
                info = {"codec": codec, "tags": {"TITLE": "Old", "album": "Album", "genre": "Unknown",
                                                 "comment": "Keep notes", "artist": "A" * 800, "junk": "X"}}
                tags = {"title": "Song\n=\x00Test", "artist": "", "genre": None,
                        "-metadata": "-y", "purl": "https://example.invalid/source"}
                conversion.write_audio(self.exe, self.source, dest, "best", info, tags)
                self.assertEqual(dest.read_bytes(), b"audio")
        self.assert_untouched()

    @unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for local codec tests")
    def test_best_stream_copy_on_real_silent_mp4_and_webm(self):
        exe = Path(os.environ["NEEDLE_TEST_FFMPEG"])
        self.assertTrue(conversion._local(exe) and exe.name.lower() == "ffmpeg.exe")
        for container, video, audio, codec, ext in (
            ("mp4", "mpeg4", "aac", "aac", "m4a"),
            ("webm", "libvpx-vp9", "libopus", "opus", "opus"),
        ):
            with self.subTest(container=container):
                clip = self.folder / ("テスト & 夏." + container)
                subprocess.run([str(exe), "-nostdin", "-loglevel", "error", "-n",
                                "-f", "lavfi", "-i", "color=black:size=32x32",
                                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                                "-t", "0.4", "-c:v", video, "-c:a", audio, "-metadata", "artist=北の音",
                                "-metadata", "album=Summer", "-metadata", "title=Old", str(clip)],
                               check=True, timeout=20)
                original = clip.read_bytes()
                with patch("conversion._inspect", wraps=conversion._inspect) as inspect:
                    info = conversion.probe(exe, clip)
                self.assertEqual(inspect.call_count, 1)
                prober = exe.with_name("ffprobe.exe")
                self.assertEqual(inspect.call_args.args[0][0], str(prober if prober.is_file() else exe))
                self.assertEqual(info["codec"], codec)
                self.assertEqual(info["tags"]["artist"], "北の音")
                dest = self.folder / ("新しい曲." + ext)
                fields = {"title": "坂 & Moon #1; A=B", "track": "1/8", "disc": "1/2", "date": "2024",
                          "album_artist": "North", "genre": "Other", "composer": "Jane",
                          "purl": "https://example.invalid/source?v=abc"}
                conversion.write_audio(exe, clip, dest, "best", info, fields)
                self.assertEqual(clip.read_bytes(), original)
                saved = conversion.probe(exe, dest)
                self.assertEqual(saved["codec"], codec)
                expected = dict(fields, album="Summer", artist="北の音")
                if ext == "m4a":
                    expected["comment"] = expected.pop("purl")
                self.assertEqual(saved["tags"], expected)
                # A byte-identical compressed audio stream rules out lossy re-encoding.
                def packets(path):
                    return subprocess.check_output(
                        [str(exe), "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
                         "-f", conversion._INPUT[path.suffix], "-i", str(path), "-map", "0:a:0",
                         "-c:a", "copy", "-f", "data", "pipe:1"], timeout=20)
                original_audio = packets(clip)
                self.assertTrue(original_audio)
                self.assertEqual(original_audio, packets(dest))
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
