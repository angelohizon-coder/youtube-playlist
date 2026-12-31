"""Playlist input stays local and retains available metadata without inventing tags."""

import unittest
from unittest.mock import patch

import library
import matcher


ID = "aBcD-9_1234"
LINK = "https://www.youtube.com/watch?v=" + ID
MUSIC = "https://music.youtube.com/watch?v=" + ID + "&si=private&list=secret"


class PlaylistImportTests(unittest.TestCase):
    def test_legacy_records_retain_their_exact_shape_and_track_header(self):
        for source in ("North - Harbor", "North\tHarbor", "Artist,Track\nNorth,Harbor",
                       "Artist,Title,Album,Year,Track\nNorth,Harbor,,,"):
            with self.subTest(source=source):
                self.assertEqual(library.parse_list(source), [
                    dict(artist="North", title="Harbor", channel="", videoId="", unavailable=False)])

    def test_youtube_clipboard_keeps_only_the_video_id_and_matches_a_renamed_file(self):
        raw = "\n".join(("North - Harbor\t" + LINK, "North\tHarbor\t" + MUSIC,
                         "North\tHarbor\tCoast\t" + LINK, "Harbor\t" + LINK))
        with patch("public_playlist._read", side_effect=AssertionError):
            rows = library.parse_list(raw)
        self.assertEqual([row["videoId"] for row in rows], [ID] * 4)
        self.assertEqual([(r["artist"], r["title"]) for r in rows],
                         [("North", "Harbor")] * 3 + [("", "Harbor")])
        self.assertEqual(rows[2]["album"], "Coast")
        self.assertNotIn("private", str(rows))
        files = library.listed_files("Other name [" + ID + "].flac")
        self.assertEqual([r["status"] for r in matcher.match_tracks(rows, files)], ["found"] * 4)

    def test_headered_csv_includes_optional_tags_and_track_number_when_title_is_separate(self):
        source = ('Artist,Title,Album Name,Album Artist,Video ID,Track,Disc Number,Release Date,Genre,Composer,Channel\n'
                  'North,Harbor,Coast,"North, East",' + ID + ',02/11,1/2,2024-02-29,Pop,"East, Ann",North - Topic')
        row, = library.parse_list(source)
        self.assertEqual(row, dict(artist="North", title="Harbor", album="Coast", album_artist="North, East",
                                   track="02/11", disc="1/2", date="2024-02-29", genre="Pop", composer="East, Ann",
                                   videoId=ID, channel="North - Topic", unavailable=False))

    def test_album_preserved_from_tab_rows_even_without_an_artist(self):
        no_artist, labeled = library.parse_list("\tHarbor\tCoast\t" + LINK + "\nNorth - Harbor\tCoast\t" + LINK)
        self.assertEqual((no_artist["artist"], labeled["artist"]), ("", "North"))
        for row in (no_artist, labeled):
            self.assertEqual((row["title"], row["album"], row["videoId"]), ("Harbor", "Coast", ID))

    def test_tsv_urls_aliases_and_numeric_metadata_preserve_source_values(self):
        for key, url in (("YouTube", MUSIC), ("url", "https://youtu.be/" + ID), ("videoId", ID),
                         ("YouTube URL", LINK)):
            source = (f"Track name\tArtist Name\tTrack #\tDisk\tYear\t{key}\n"
                      f"Harbor\tNorth\t3\t1\t2012\t{url}")
            row, = library.parse_list(source)
            self.assertEqual(row["videoId"], ID)
            self.assertEqual((row["track"], row["disc"], row["date"]), ("3", "1", "2012"))

    def test_unreliable_optional_metadata_is_omitted_and_conflicts_are_rejected(self):
        row, = library.parse_list("Title,Date,Disc,Track,URL\nHarbor,2021-02-29,-1,7/3,https://example.com/" + ID)
        self.assertEqual(row, dict(title="Harbor", artist="", channel="", videoId="", unavailable=False))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            library.parse_list("Title,VideoId,URL\nHarbor,otherID1234," + MUSIC)
        for bad in (LINK, "North\tHarbor\thttps://example.org/", "North - Harbor\thttps://youtu.be/short",
                    "Artist,Title,Channel\nNorth,Harbor," + "x" * 513):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                library.parse_list(bad)


if __name__ == "__main__":
    unittest.main()
