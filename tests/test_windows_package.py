"""Check the actual Windows download independently of the local FFmpeg installation."""
from hashlib import file_digest
from unittest import TestCase
from zipfile import ZipFile

from tools import package


class WindowsPackageTests(TestCase):
    def test_download_contains_real_ffmpeg_beside_launcher_with_matching_notices(self):
        with ZipFile(package.ROOT / "dist/Needle-Windows.zip") as archive:
            self.assertIn("Needle/Needle.exe", archive.namelist())
            self.assertIn("Needle/ffmpeg.exe", package.FFMPEG_FILES)
            self.assertEqual(len([name for name in package.FFMPEG_FILES if name.endswith(".dll")]), 7)
            for name, expected in package.FFMPEG_FILES.items():
                with self.subTest(member=name):
                    self.assertEqual(archive.namelist().count(name), 1)
                    with archive.open(name) as stream:
                        self.assertEqual(file_digest(stream, "sha256").hexdigest(), expected)
