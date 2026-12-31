"""Offline music tag precedence, recording identity and Windows path checks."""

from pathlib import Path, PureWindowsPath
import unittest

from music_metadata import relative_path, tags_for


class MusicTagTests(unittest.TestCase):
    def test_playlist_title_cleanup_keeps_recording_editions(self):
        for edition in ("Live at Dawn", "Acoustic", "Remix", "Instrumental", "feat. Gale", "TV Size"):
            with self.subTest(edition=edition):
                track = {"title": f"North - Pier ({edition}) [Official Video] [HD]",
                         "channel": "Music Uploads"}
                self.assertEqual(tags_for(track), {"title": f"Pier ({edition})", "artist": "North"})

    def test_artist_and_album_are_not_guessed_from_uploads(self):
        self.assertEqual(tags_for({"title": "Winter [Lyrics]", "channel": "Upload Station",
                                   "publishedAt": "2026-10-31", "playlist": "Top hits"}),
                         {"title": "Winter"})
        self.assertEqual(tags_for({"title": "冬", "channel": "北 - Topic"}),
                         {"title": "冬", "artist": "北"})
        self.assertEqual(tags_for({"title": "北「冬」Official Music Video【星空】"}),
                         {"title": "冬", "artist": "北"})

    def test_embedded_tags_win_without_mutating_sources(self):
        track = {"title": "North - Pier", "album": "Dusk", "genre": "Pop"}
        embedded = {"TITLE": "Pier (Acoustic)", "ARTIST": "North & West", "ALBUM": "Dusk",
                    "ALBUM ARTIST": "North", "TrackNumber": "03/15", "year": 2020,
                    "genre": "Folk", "comment": " Source\n liner  notes ", "encoder": "Other app"}
        catalog = {"title": "Pier", "artist": "North", "album": "Dusk", "track": 8,
                   "discNumber": 2, "date": "2020-10-25", "album_artist": "Various Artists",
                   "composer": "West", "copyright": "Example", "albumId": "internal"}
        original = tuple(item.copy() for item in (track, embedded, catalog))
        self.assertEqual(tags_for(track, embedded, catalog), {
            "title": "Pier (Acoustic)", "artist": "North & West", "album": "Dusk",
            "album_artist": "North", "track": "03/15", "disc": "2", "genre": "Folk",
            "date": "2020", "comment": "Source liner notes", "composer": "West",
            "copyright": "Example",
        })
        self.assertEqual((track, embedded, catalog), original)

    def test_known_album_rejects_numbering_and_dates_from_other_releases(self):
        track = {"title": "North - Pier", "album": "Dusk"}
        catalog = {"album": "Tour Highlights", "track": 9, "disc": 2, "date": "2025",
                   "albumArtist": "Various Artists"}
        self.assertEqual(tags_for(track, catalog=catalog), {"title": "Pier", "artist": "North", "album": "Dusk"})
        self.assertEqual(tags_for(track, {"album": "First Pressing"}, catalog),
                         {"title": "Pier", "artist": "North", "album": "First Pressing"})

    def test_precise_release_fields_and_canonical_source(self):
        track = {"title": "北 - 冬", "videoId": "abc-DEF_123"}
        catalog = {"album": "星空", "albumArtist": "北", "track": "2 / 10", "disc": 1,
                   "date": "2020-02-29T11:11:00Z", "url": "https://example.invalid"}
        self.assertEqual(tags_for(track, catalog=catalog), {
            "title": "冬", "artist": "北", "album": "星空", "album_artist": "北",
            "track": "2/10", "disc": "1", "date": "2020-02-29",
            "purl": "https://www.youtube.com/watch?v=abc-DEF_123",
        })
        for identifier in ("", "bad/leng_th", "abc-DEF_123&list=test", None, 123):
            self.assertNotIn("purl", tags_for({"videoId": identifier}))

    def test_missing_placeholders_and_malformed_tags_do_not_block_known_fields(self):
        embedded = {"Artist": "Unknown Artist", "Album": "Unknown Album", "date": "2021-02-29",
                    "disc": "0", "track": "7/4", "comment": 5, "composer": ["bad"], "genre": None}
        self.assertEqual(tags_for({"title": "North - Pier"}, embedded,
                                  {"album": "First", "date": "2021-09", "track": 7}),
                         {"title": "Pier", "artist": "North", "album": "First", "date": "2021-09", "track": "7"})
        self.assertEqual(tags_for({}, {"DATE": "0000", "track": True, "disc": "-1", "title": " "}), {})

    def test_text_is_bounded_and_single_line(self):
        tags = tags_for({"title": "A\x00B\nC"}, {"comment": "😀" * 1024, "genre": "A\u202eB"})
        self.assertEqual(tags["title"], "A B C")
        self.assertEqual(tags["genre"], "A B")
        self.assertEqual(len(tags["comment"]), 512)


class MusicPathTests(unittest.TestCase):
    def test_embedded_artist_prefix_does_not_repeat_in_filename(self):
        tags = tags_for({}, {"title": "North — Pier (Live)", "artist": "North"})
        self.assertEqual(tags["title"], "North — Pier (Live)")
        self.assertEqual(relative_path(tags, "mp3"), Path("North", "North - Pier (Live).mp3"))
        self.assertEqual(relative_path({"title": "Northbound", "artist": "North"}, "mp3"),
                         Path("North", "North - Northbound.mp3"))

    def test_folders_tracks_discs_and_extensions(self):
        tags = {"artist": "北", "album": "星空", "track": "3/15", "disc": "02/02", "title": "冬 (Live)"}
        for fmt in ("mp3", ".FLAC", ".m4a", "Opus", "ogg"):
            self.assertEqual(relative_path(tags, fmt),
                             Path("北", "星空", "2-03 - 北 - 冬 (Live)." + fmt.lower().lstrip(".")))
        self.assertEqual(relative_path({"title": "Pier", "disc": 2}, "mp3"), Path("Disc 2 - Pier.mp3"))

    def test_missing_fields_skip_unknown_folders(self):
        self.assertEqual(relative_path({"title": "Pier"}, "flac"), Path("Pier.flac"))
        self.assertEqual(relative_path({"title": "Pier", "artist": "North"}, ".mp3"),
                         Path("North", "North - Pier.mp3"))
        self.assertEqual(relative_path({"title": "Pier", "album": "Dusk", "track": "1"}, "mp3"),
                         Path("Dusk", "01 - Pier.mp3"))
        self.assertEqual(relative_path({"album_artist": "North", "title": "Pier", "album": "Dusk"}, "ogg"),
                         Path("North", "Dusk", "Pier.ogg"))
        self.assertEqual(relative_path({"artist": "Unknown Artist", "album": "Unknown", "title": "Pier"}, "mp3"),
                         Path("Pier.mp3"))

    def test_unsafe_paths_cannot_escape_root(self):
        for text in ("..", ".", r"\\host\share", "../outside", r"C:\music\..\elsewhere",
                     "a:b", "a*?<>\"b|c", "\x00..\x01 ", "a  .  ", "a\u202eexe"):
            with self.subTest(text=text):
                path = relative_path({"artist": text, "album": text, "title": text}, "mp3")
                win = PureWindowsPath(*path.parts)
                self.assertFalse(win.anchor)
                self.assertEqual(len(win.parts), 3)
                for part in win.parts:
                    self.assertNotIn(part, ("", ".", ".."))
                    self.assertEqual(part, part.rstrip(" ."))
                    self.assertNotRegex(part, r'[\\/:*?"<>|\x00-\x1f\u202e]')

    def test_windows_device_names_are_escaped_even_with_extensions(self):
        for reserved in ("CON", "nul.txt", "Lpt1", "com²", "conout$", "aux .x", "Prn", "CONIN$"):
            with self.subTest(name=reserved):
                path = relative_path({"title": reserved, "album": reserved}, ".flac")
                self.assertTrue(all(part.startswith("_") for part in path.parts))
        self.assertEqual(relative_path({"title": "Concert"}, "flac"), Path("Concert.flac"))

    def test_length_bound_counts_utf16_units_and_keeps_edition(self):
        tags = {"artist": "😀" * 200, "title": "旅😀" * 220 + " (Live)", "album": "冬" * 500, "track": 115}
        path = relative_path(tags, "flac")
        self.assertLessEqual(len(str(path).encode("utf-16-le")) // 2, 180)
        self.assertTrue(path.name.startswith("115 - "))
        self.assertTrue(path.name.endswith("(Live).flac"))

    def test_title_and_safe_music_extension_required(self):
        with self.assertRaisesRegex(ValueError, "title"):
            relative_path({"artist": "North"}, "mp3")
        for value in (None, "", ".exe", "mp3.exe", r"..\evil.mp3", "mp3:stream", "mp3 "):
            with self.assertRaisesRegex(ValueError, "extension"):
                relative_path({"title": "Pier"}, value)
