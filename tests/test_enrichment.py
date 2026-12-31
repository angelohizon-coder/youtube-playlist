"""Only synthetic metadata and mocked archive responses. No live network calls."""
import json
import os
from pathlib import Path
from uuid import uuid4
import unittest
from unittest.mock import patch

import catalogs
import enrichment
import music_metadata


RECORDING = "18d7e002-e45e-420c-8b31-0182dd603ccb"
RELEASE = "0008001b-79a4-49f3-a9d5-737819989ad1"
TRACK = {"artist": "North", "title": "Beacon"}
DISC = {"id": RELEASE, "title": "Lights", "date": "2019",
        "media": [{"position": 1, "track": [{"title": "Beacon", "number": "7"}]}]}
ROW = {"id": RECORDING, "title": "Beacon", "artist-credit": [{"name": "North"}],
       "releases": [DISC], "isrcs": ["US-A1B-19-01234"], "length": 154700}
# Bounded synthetic frame and scan markers for the metadata-only archive checks.
FRAME = (b"\xff\xd8\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
         b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x01\xff\xd9")


class NamingTests(unittest.TestCase):
    def test_default_and_optional_year(self):
        tags = dict(TRACK, album="Lights", date="2019-06-12", track="7/12", disc="1")
        default = music_metadata.relative_path(tags, "flac")
        self.assertEqual(default, music_metadata.relative_path(tags, ".flac", music_metadata.DEFAULT_TEMPLATE))
        self.assertEqual(music_metadata.relative_path(tags, "flac", year=True),
                         Path("North", "[2019] Lights", "1-07 - North - Beacon.flac"))
        self.assertEqual(music_metadata.relative_path(dict(tags, date="unknown"), "flac", year=True), default)
        self.assertEqual(music_metadata.relative_path(tags, "flac", "{album}/{album} - {title}", True),
                         Path("[2019] Lights", "Lights - Beacon.flac"))

    def test_tokens_missing_fields_and_literals(self):
        pattern = r"Library\{album_artist}\[{year}] {album}\{track} - {title}.{ext}"
        tags = dict(TRACK, album_artist="West", album="Lights", track=7, date="2019")
        self.assertEqual(music_metadata.relative_path(tags, ".m4a", pattern, True),
                         Path("Library/West/[2019] Lights/07 - Beacon.m4a"))
        self.assertEqual(music_metadata.relative_path(TRACK, "mp3", pattern), Path("Library/Beacon.mp3"))
        self.assertEqual(music_metadata.relative_path(TRACK, "opus", "{artist} - {genre} - {title}"),
                         Path("North - Beacon.opus"))
        path = music_metadata.relative_path(dict(TRACK, title="{artist}"), "flac", "{title}")
        self.assertEqual(path.name, "{artist}.flac")

    def test_reject_unsafe_invalid_or_executable_templates(self):
        for invalid in (None, 1, "/root/{title}", "C:/{title}", r"..\{title}", "\\\\host\\{title}",
                        "{artist}//{title}", "{artist}/.. /{title}", "{title}\noutput", "a/" * 6 + "{title}",
                        "{album.__class__}", "{title!a}", "{date:>1000000}", "{bad}", "{title", "{ext}", "constant"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                music_metadata.validate_template(invalid)
        with self.assertRaises(ValueError):
            music_metadata.relative_path(TRACK, "flac", "{album}")

    def test_substitution_is_one_safe_component_per_path_part(self):
        tags = dict(TRACK, artist=r"\\host\share", album="..", genre="AUX", title="😀" * 400)
        path = music_metadata.relative_path(tags, "flac", "{artist}/{album}/{genre}/{title}")
        self.assertFalse(path.anchor)
        self.assertEqual(len(path.parts), 4)
        self.assertNotIn("..", path.parts)
        self.assertIn("_AUX", path.parts)
        self.assertLessEqual(len(str(path).encode("utf-16-le")) // 2, 180)

    def test_overrides_clear_tags_and_reject_invalid_or_unknown_fields(self):
        edits = {"title": "New", "artist": "", "track": " 2 / 8 ", "genre": "Ambient",
                 "isrc": "us-a1b-19-01234", "musicbrainz_trackid": RECORDING.upper()}
        result = music_metadata.tags_for(TRACK, {"title": "Old", "artist": "Other"}, overrides=edits)
        self.assertEqual(result, dict(title="New", track="2/8", genre="Ambient", isrc="USA1B1901234",
                                     musicbrainz_trackid=RECORDING))
        self.assertEqual(music_metadata.valid_fields({"Language": "und", "MusicBrainz Album Id": RELEASE}),
                         {"musicbrainz_albumid": RELEASE})
        for bad in ({"title": ""}, {"title": "x" * 513}, {"genre": "line\nbreak"}, {"disc": "0"},
                    {"date": "2024-02-30"}, {"purl": "https://example.org"}, {"track": 6},
                    {"isrc": "broken"}, {"musicbrainz_albumid": "../unsafe"}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                music_metadata.validate_overrides(bad)


class CatalogEnrichmentTests(unittest.TestCase):
    def setUp(self):
        catalogs.clear_cache()
        enrichment.clear_cache()
        self.addCleanup(catalogs.clear_cache)
        self.addCleanup(enrichment.clear_cache)
        self.connect = self.enterContext(patch("enrichment.http.client.HTTPSConnection"))
        self.response = self.connect.return_value.getresponse.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.enterContext(patch("enrichment._DISCOGS_NEXT", 0.0))
        self.enterContext(patch("enrichment.time.sleep"))

    def test_unique_verified_metadata_applies_recording_and_release_details(self):
        details = {"id": RECORDING, "genres": [{"name": "Ambient", "count": 2}, {"name": "Spam", "count": -1}],
                   "relations": [{"type": "performance", "work": {"relations": [
                       {"type": "composer", "artist": {"name": "Kai"}}]}},
                                 {"type": "producer", "artist": {"name": "West"}}]}
        album = {"id": RELEASE, "artist-credit": [{"name": "North"}],
                 "label-info": [{"catalog-number": "N-049", "label": {"name": "Northern"}}]}
        with patch("catalogs._fetch", side_effect=[{"recordings": [ROW]}, details, album]) as fetch:
            expected = dict(album="Lights", date="2019", track="7", disc="1", album_artist="North",
                            musicbrainz_trackid=RECORDING, musicbrainz_albumid=RELEASE, isrc="USA1B1901234",
                            genre="Ambient", producer="West", composer="Kai", catalog_number="N-049", publisher="Northern")
            self.assertEqual(enrichment.musicbrainz(TRACK), expected)
            self.assertEqual(enrichment.musicbrainz(TRACK), expected)
            self.assertEqual(catalogs.search("musicbrainz", "North Beacon")[0]["durationSeconds"], 155)
            self.assertEqual(fetch.call_count, 3)
            self.assertIn("/recording/" + RECORDING, fetch.call_args_list[1].args[1])
            self.assertIn("/release/" + RELEASE, fetch.call_args_list[2].args[1])

    def test_conflicting_identifiers_and_mismatched_versions_are_not_enriched(self):
        other = dict(ROW, id=RECORDING[:-1]+"0", releases=[dict(DISC, id=RELEASE[:-1]+"2")])
        with patch("catalogs._fetch", return_value={"recordings": [ROW, other]}) as fetch:
            tags = enrichment.musicbrainz(TRACK)
            self.assertEqual(tags, dict(album="Lights", date="2019", track="7", disc="1"))
            fetch.assert_called_once()
            self.assertEqual(enrichment.musicbrainz(dict(TRACK, title="Beacon (Live)")), {})
            self.assertEqual(enrichment.musicbrainz({"title": "Beacon"}), {})

    def test_verified_id_without_album_and_failing_secondary_request(self):
        row = dict(ROW, releases=[], isrcs=["USA1B1901234", "USA1B1901235"])
        with patch("catalogs._fetch", side_effect=[{"recordings": [row]}, ValueError("offline")]):
            self.assertEqual(enrichment.musicbrainz(TRACK), {"musicbrainz_trackid": RECORDING})

    def test_discogs_one_matching_track_and_no_media_or_private_data(self):
        data = {"id": 42, "title": "Lights", "year": 2019, "artists": [{"name": "North (2)"}],
                "genres": ["Ambient"], "labels": [{"name": "Northern", "catno": "N-049"}],
                "images": [{"uri": "https://example.invalid/cover.jpg"}], "lowest_price": 15,
                "tracklist": [{"title": "Beacon", "position": "1-07",
                               "extraartists": [{"role": "Composed By", "name": "Kai"}]}]}
        self.response.read.return_value = json.dumps(data).encode()
        url = "https://www.discogs.com/release/42-North-Lights"
        self.assertEqual(enrichment.discogs_url(url), "https://www.discogs.com/release/42")
        self.assertEqual(enrichment.discogs(TRACK, url),
                         dict(album="Lights", album_artist="North", date="2019", disc="1", track="07",
                              genre="Ambient", composer="Kai", catalog_number="N-049", publisher="Northern"))
        self.connect.assert_called_once_with("api.discogs.com", timeout=8)
        self.assertEqual(self.connect.return_value.request.call_args.args, ("GET", "/releases/42"))
        self.assertEqual(enrichment.discogs(dict(TRACK, title="Beacon (Remix)"), "42"), {})
        data["tracklist"] *= 2
        self.response.read.return_value = json.dumps(data).encode()
        self.assertEqual(enrichment.discogs(TRACK, "42"), {})

    def test_discogs_bad_ids_untrusted_responses_and_rate_limit(self):
        for value in ("", "https://evil.invalid/release/42", "../42", "https://www.discogs.com/master/42"):
            with self.assertRaises(ValueError):
                enrichment.discogs(TRACK, value)
        self.connect.assert_not_called()
        self.response.read.return_value = b'{"id":2}'
        with self.assertRaisesRegex(ValueError, "different release"):
            enrichment.discogs(TRACK, "42")
        self.response.status = 429
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "request limit"):
                enrichment.discogs(TRACK, "42")
        self.assertEqual(self.connect.call_count, 2)

    def test_vgmdb_label_paste_tolerates_tabs_and_ignores_conflicts(self):
        text = ("Album Title: Lights\nCatalog Number\tN-049\nRelease Date: Jan 30, 2021\n"
                "作曲：北\nGenre: Ambient\nGenre: Pop\nURL: https://example.invalid\nPrice: 1000")
        self.assertEqual(enrichment.vgmdb(text), {"album": "Lights", "catalog_number": "N-049",
                                                 "date": "2021-01-30", "composer": "北"})
        self.connect.assert_not_called()


class CoverTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(__file__).resolve().parents[1] / ".test-data" / ("cover-" + uuid4().hex)
        self.folder.mkdir(parents=True)
        self.addCleanup(self.folder.rmdir)
        self.connect = self.enterContext(patch("enrichment.http.client.HTTPSConnection"))
        self.response = self.connect.return_value.getresponse.return_value
        self.response.headers.get_content_type.return_value = "image/jpeg"
        self.response.read.return_value = FRAME
        self.response.status = 200
        self.path = self.folder / "cover.jpg"
        self.addCleanup(self.path.unlink, missing_ok=True)

    def test_cover_never_overwrites_and_uses_only_expected_image(self):
        self.assertTrue(enrichment.save_cover(self.folder, RELEASE))
        self.assertEqual(self.path.read_bytes(), FRAME)
        self.assertFalse(enrichment.save_cover(self.folder, RELEASE))
        self.connect.assert_called_once_with("coverartarchive.org", timeout=6)
        self.assertEqual(self.connect.return_value.request.call_args.args, ("GET", f"/release/{RELEASE}/front-500"))
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_redirects_confined_to_verified_jpeg_for_same_release(self):
        good = f"archive.org/download/mbid-{RELEASE}/mbid-{RELEASE}-123-500.jpg"
        host, _ = enrichment._archive_redirect("http://" + good, RELEASE)
        self.assertEqual(host, "archive.org")
        for path in ("evil.example/file.jpg", good.replace(RELEASE, RECORDING), good + "?x=1",
                     good.replace("archive.org", "archive.org@evil.test"), good.replace(".jpg", ".mp3")):
            with self.assertRaises(ValueError):
                enrichment._archive_redirect("https://" + path, RELEASE)

    def test_missing_symlink_and_invalid_artwork(self):
        with self.assertRaises(ValueError):
            enrichment.save_cover(self.folder, "../bad")
        with patch("conversion._local", return_value=False), self.assertRaises(ValueError):
            enrichment.save_cover(self.folder, RELEASE)
        self.connect.assert_not_called()
        self.response.status = 404
        self.assertFalse(enrichment.save_cover(self.folder, RELEASE))
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "audio/mpeg"
        with self.assertRaises(ValueError):
            enrichment.save_cover(self.folder, RELEASE)
        self.response.read.assert_not_called()
        self.response.headers.get_content_type.return_value = "image/jpeg"
        for raw in (b"not a jpeg", b"\xff\xd8\xff\xd9", FRAME[:-2], b"x" * (enrichment._MAX_COVER + 1)):
            self.response.read.return_value = raw
            with self.assertRaises(ValueError):
                enrichment.save_cover(self.folder, RELEASE)
        self.assertFalse(self.path.exists())

    def test_racing_destination_survives_and_no_temporary_file_remains(self):
        def race(*args):
            self.path.write_bytes(b"keep")
            return FRAME

        self.response.read.side_effect = race
        self.assertFalse(enrichment.save_cover(self.folder, RELEASE))
        self.assertEqual(self.path.read_bytes(), b"keep")
        self.assertEqual(list(self.folder.iterdir()), [self.path])
