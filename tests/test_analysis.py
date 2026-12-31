"""No recordings or AcoustID credentials are needed by these checks."""

import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from uuid import uuid4

import analysis
import conversion


class AnalysisTests(unittest.TestCase):
    def test_stream_properties_ignore_video_bitrate_and_lossy_decoder_bit_depth(self):
        log = ("  Duration: 00:03:15.25, start: 0.000000, bitrate: 4096 kb/s\n"
               "  Stream #0:1(und): Audio: aac (LC), 32000 Hz, stereo, fltp, 82 kb/s\n")
        with patch("conversion._probe_details", return_value=({"codec": "aac", "tags": {}}, {}, {}, log)):
            info = analysis.analyze(None, None, fingerprint=False)
        self.assertEqual((info["bitrate"], info["duration"], info["sampleRate"]), (82, 195.25, 32000))
        self.assertFalse(info["lossless"])
        self.assertIsNone(info["bitDepth"])
        self.assertEqual(info["flags"], ["Low bitrate", "Low sample rate"])
        self.assertEqual(info["fingerprint"], "")

    def test_ffprobe_fields_and_unknown_data(self):
        stream = dict(bits_per_raw_sample="24", sample_rate="96000", duration="214.08", bit_rate="850000")
        with patch("conversion._probe_details", return_value=({"codec": "alac", "tags": {}}, stream, {}, "")):
            a = analysis.analyze(None, None, fingerprint=False)
        with patch("conversion._probe_details", return_value=({"codec": "unknown", "tags": {}}, {}, {}, "")), \
                patch("analysis._measure", return_value=(None, None)):
            b = analysis.analyze(None, None, fingerprint=False)
        self.assertEqual((a["lossless"], a["bitDepth"], a["sampleRate"], a["bitrate"]), (True, 24, 96000, 850))
        self.assertGreater(a["score"], b["score"])
        for field in ("bitrate", "sampleRate", "bitDepth", "duration", "lossless"):
            self.assertIsNone(b[field])

    def test_preview_bounds_and_source_guards(self):
        with patch("conversion._input_args", return_value=[]), patch("analysis._render", return_value=b"mp3") as render:
            self.assertEqual(analysis.preview(None, None), (b"mp3", "audio/mpeg"))
            args = render.call_args.args[2]
            self.assertEqual(args[args.index("-t") + 1], "900")
            self.assertEqual(render.call_args.args[3], 24 * 1024 * 1024)
            self.assertIn("-map_metadata", args)
        for func in (analysis.preview, analysis.thumbnail, analysis.analyze):
            with self.assertRaises(ValueError):
                func(Path("ffmpeg.exe"), Path("https://example.invalid/private.mp3"))

    def test_identification_requires_opt_in_and_does_not_send_local_data(self):
        recording = dict(id="00000000-1234-1234-1234-000000000012", title="Harbor",
                         artists=[{"name": "North"}], releasegroups=[{"title": "Evening"}])
        with patch("analysis.http.client.HTTPSConnection") as connect, \
                patch("analysis._fpcalc", return_value=None) as calc, \
                patch("analysis._technical", return_value={"duration": 186.4}), \
                patch("analysis._chromaprint", return_value="AQAAexample"), \
                patch("analysis._next_request", 0):
            source = Path("Secret folder/Local filename.mp3")
            for key in ("", "bad\r\nkey", "valid_key"):
                with self.assertRaises(ValueError):
                    analysis.identify(None, source, key)
            connect.assert_not_called()
            calc.return_value = Path("fpcalc.exe")
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(dict(status="ok", results=[
                dict(score=.7, recordings=[recording]), dict(score=.97, recordings=[recording])])).encode()
            self.assertEqual(analysis.identify(None, source, "test_key", "person_key"),
                             [dict(id=recording["id"], title="Harbor", artist="North", album="Evening", score=.97)])
            connect.assert_called_once_with("api.acoustid.org", timeout=10)
            self.assertEqual(conn.request.call_args.args, ("POST", "/v2/lookup"))
            args = conn.request.call_args.kwargs
            self.assertEqual(args["headers"]["Acoustid-App-Key"], "test_key")
            self.assertEqual(args["headers"]["Acoustid-User-Key"], "person_key")
            self.assertEqual(parse_qs(gzip.decompress(args["body"]).decode()),
                             dict(duration=["186"], fingerprint=["AQAAexample"], format=["json"],
                                  meta=["recordings releasegroups"]))
            conn.close.assert_called_once()

    def test_rate_limit_and_invalid_user_key(self):
        with patch("analysis.http.client.HTTPSConnection") as connect, patch("analysis._backoff", 0), \
                patch("analysis._next_request", 0):
            response = connect.return_value.getresponse.return_value
            response.status = 400
            response.read.return_value = b'{"status":"error","error":{"code":21}}'
            with self.assertRaisesRegex(ValueError, "user key"):
                analysis._lookup("synthetic", 120, "example", "")
            response.status = 429
            analysis._next_request = 0
            with self.assertRaisesRegex(ValueError, "rate limit"):
                analysis._lookup("synthetic", 120, "example", "")
            with self.assertRaisesRegex(ValueError, "busy"):
                analysis._lookup("synthetic", 120, "example", "")
            self.assertEqual(connect.call_count, 2)

    def test_fpcalc_receives_only_pcm_on_stdin(self):
        def run(command, timeout, *, stdin, stdout):
            self.assertEqual(command[-1], "-")
            self.assertNotIn("secret.mp3", str(command))
            self.assertEqual(stdin.read(), b"raw pcm")
            stdout.write(b'{"fingerprint":"AQAAexample"}')
            return subprocess.CompletedProcess(command, 0)
        with patch("conversion._input_args", return_value=[]), patch("analysis._render", return_value=b"raw pcm"), \
                patch("conversion._run", run):
            self.assertEqual(analysis._chromaprint(None, Path("secret.mp3"), Path("fpcalc.exe")), "AQAAexample")


@unittest.skipUnless(os.environ.get("NEEDLE_TEST_FFMPEG"), "Set NEEDLE_TEST_FFMPEG for local media tests")
class LocalMediaTests(unittest.TestCase):
    def setUp(self):
        self.exe = Path(os.environ["NEEDLE_TEST_FFMPEG"])
        self.assertTrue(conversion._local(self.exe) and self.exe.name.lower() == "ffmpeg.exe")
        base = Path(__file__).resolve().parents[1] / ".test-data"
        self.folder = base / ("analysis-" + uuid4().hex)
        self.folder.mkdir(parents=True)
        self.addCleanup(self.cleanup, base)

    def cleanup(self, base):
        self.assertEqual(self.folder.resolve().parent, base.resolve())
        shutil.rmtree(self.folder)

    def generate(self, name, *args):
        path = self.folder / name
        subprocess.run([str(self.exe), "-nostdin", "-loglevel", "error", "-n", *args, str(path)],
                       check=True, timeout=20)
        return path

    def test_real_previews_folder_and_embedded_art(self):
        clip = self.generate("silence.mp3", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "6")
        self.assertEqual(analysis.analyze(self.exe, clip)["fingerprint"], "")
        audio, mime = analysis.preview(self.exe, clip)
        self.assertEqual(mime, "audio/mpeg")
        player = self.folder / "player.mp3"
        player.write_bytes(audio)
        self.assertEqual(conversion.probe(self.exe, player)["codec"], "mp3")
        self.assertEqual(analysis.thumbnail(self.exe, clip)[0], b"")
        art = self.generate("cover.jpg", "-f", "lavfi", "-i", "color=blue:s=64x64", "-frames:v", "1")
        self.assertTrue(analysis.thumbnail(self.exe, clip)[0].startswith(b"\xff\xd8"))
        embedded = self.generate("covered.mp3", "-i", str(clip), "-i", str(art), "-map", "0:a:0",
                                 "-map", "1:v:0", "-c", "copy", "-disposition:v", "attached_pic")
        art.unlink()
        self.assertTrue(analysis.thumbnail(self.exe, embedded)[0].startswith(b"\xff\xd8"))

    def test_renamed_reencoded_audio_and_gain_tags_without_signal_change(self):
        files = [self.generate(f"noise-{seed}.flac", "-f", "lavfi", "-i",
                               f"anoisesrc=color=pink:r=44100:seed={seed}", "-t", "9") for seed in (1, 2)]
        copy = self.generate("different name.mp3", "-i", str(files[0]), "-af", "volume=0.75", "-b:a", "128k")
        source, other, lossy = (analysis.analyze(self.exe, f) for f in (*files, copy))
        self.assertGreater(source["score"], lossy["score"])
        self.assertGreaterEqual(analysis.similarity(source, lossy), .75)
        self.assertEqual(analysis.similarity(source, source), 1)
        self.assertLess(analysis.similarity(source, other), .75)
        self.assertEqual(analysis.similarity(source, dict(source, duration=45)), 0)
        self.assertEqual(analysis.similarity("", ""), 0)
        gain = self.folder / "gain.flac"
        conversion.write_audio(self.exe, files[0], gain, "best", source, {}, replaygain=True)
        fields = conversion.probe(self.exe, gain)["tags"]
        self.assertRegex(fields["replaygain_track_gain"], r"dB$")
        self.assertGreater(float(fields["replaygain_track_peak"]), 0)

        def packets(path):
            return subprocess.check_output([str(self.exe), "-nostdin", "-loglevel", "error",
                                            *conversion._input_args(self.exe, path), "-map", "0:a:0",
                                            "-c:a", "copy", "-f", "data", "pipe:1"], timeout=20)
        self.assertEqual(packets(files[0]), packets(gain))
