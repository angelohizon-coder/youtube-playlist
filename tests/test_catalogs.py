"""Offline checks for the two metadata-only catalogs."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import catalogs


RECORDING = "18d7e002-e45e-420c-8b31-0182dd603ccb"
RELEASE = "0008001b-79a4-49f3-a9d5-737819989ad1"
SONG = {"kind": "song", "trackName": "Harbor", "artistName": "North",
        "collectionName": "Coast", "collectionId": 102, "trackId": 204,
        "trackViewUrl": "https://example.com/invalid", "previewUrl": "https://example.com/music.m4a",
        "releaseDate": "2020-04-12T12:00:00Z"}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        catalogs.clear_cache()
        self.addCleanup(catalogs.clear_cache)
        self.connect = self.enterContext(patch("catalogs.http.client.HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.enterContext(patch.dict(catalogs._NEXT, musicbrainz=0, itunes=0))
        self.enterContext(patch("catalogs.time.monotonic", return_value=100.0))
        self.sleep = self.enterContext(patch("catalogs.time.sleep"))

    def reply(self, data):
        self.response.read.return_value = json.dumps(data).encode()

    def request(self):
        method, path = self.conn.request.call_args.args
        self.assertEqual(method, "GET")
        url = urlsplit(path)
        self.assertFalse(url.netloc)
        return url.path, parse_qs(url.query)

    def test_musicbrainz_matches_across_fields_and_extracts_real_track_aliases(self):
        release = {"title": "First", "id": RELEASE, "date": "2018-01",
                   "media": [{"track": [{"title": "冬"}, {"title": "Winter"}]}]}
        self.reply({"recordings": [
            {"id": RECORDING, "title": "冬", "aliases": [{"name": "Fuyu"}],
             "artist-credit": [{"artist": {"name": "North"}, "joinphrase": " & "}, {"name": "East"}],
             "releases": [release, release]},
            {"id": "https://example.com", "title": "skip"},
        ]})
        matches = catalogs.search("musicbrainz", 'North 冬 /"?')
        self.assertEqual(matches, [dict(title="冬", artist="North & East", aliases=["Fuyu", "Winter"],
                                        album="First", date="2018-01", albumId=RELEASE,
                                        url="https://musicbrainz.org/release/" + RELEASE)])
        path, params = self.request()
        self.assertEqual(path, "/ws/2/recording")
        self.assertIn('artist:"North"', params["query"][0])
        self.assertIn('recording:"冬"', params["query"][0])
        self.assertIn('release:"冬"', params["query"][0])
        self.assertNotIn("?", params["query"][0])
        self.connect.assert_called_once_with("musicbrainz.org", timeout=8)

    def test_musicbrainz_edition_notes_count_even_when_title_is_plain(self):
        self.reply({"recordings": [{"title": "Harbor", "id": RECORDING,
                                    "disambiguation": "live at East Concert Hall"}]})
        row, = catalogs.search("musicbrainz", "Harbor")
        self.assertEqual(row["title"], "Harbor (live at East Concert Hall)")

    def test_musicbrainz_without_album_still_has_a_recording_page(self):
        self.reply({"recordings": [{"title": "Harbor", "id": RECORDING, "first-release-date": "2019"}]})
        row, = catalogs.search("musicbrainz", "Harbor")
        self.assertEqual((row["albumId"], row["date"]), ("", "2019"))
        self.assertEqual(row["url"], "https://musicbrainz.org/recording/" + RECORDING)

    def test_musicbrainz_all_discs_and_credits(self):
        self.reply({"id": RELEASE, "media": [
            {"tracks": [{"title": "Night", "artist-credit": [{"name": "North"}]}]},
            {"tracks": [{"recording": {"title": "Dawn", "artist-credit": [{"name": "East"}]}},
                        {"title": "Encore"}]},
        ]})
        self.assertEqual(catalogs.tracklist("musicbrainz", RELEASE), ["North — Night", "East — Dawn", "Encore"])
        path, params = self.request()
        self.assertEqual(path, "/ws/2/release/" + RELEASE)
        self.assertEqual(params["inc"], ["recordings artist-credits"])

    def test_itunes_region_urls_and_metadata_only(self):
        self.response.headers.get_content_type.return_value = "text/javascript"
        self.reply({"results": [SONG, dict(SONG, kind="music-video"), dict(SONG, trackId="../../invalid")]})
        row, = catalogs.search("itunes", "North & Harbor?country=GB", "us")
        self.assertEqual(row, dict(title="Harbor", artist="North", album="Coast", albumId="102",
                                   url="https://music.apple.com/us/album/102?i=204", aliases=[], date="2020-04-12"))
        self.connect.assert_called_once_with("itunes.apple.com", timeout=8)
        path, params = self.request()
        self.assertEqual(path, "/search")
        self.assertEqual(params["country"], ["US"])
        self.assertEqual(params["term"], ["North & Harbor?country=GB"])
        self.assertEqual(params["entity"], ["song"])
        self.conn.request.assert_called_once()

    def test_itunes_tracklist_stays_within_selected_album_and_sorts_disc_then_track(self):
        self.reply({"results": [
            {"wrapperType": "collection", "collectionId": 102},
            dict(SONG, trackName="Encore", discNumber=2, trackNumber=1),
            dict(SONG, trackName="Open", discNumber=1, trackNumber=1),
            dict(SONG, trackNumber=2), dict(SONG, collectionId=103),
        ]})
        self.assertEqual(catalogs.tracklist("itunes", "102"), ["North — Open", "North — Harbor", "North — Encore"])
        path, params = self.request()
        self.assertEqual(path, "/lookup")
        self.assertEqual(params["id"], ["102"])
        self.assertEqual(params["country"], ["JP"])

    def test_cache_isolated_by_country_and_mutation_and_clearable(self):
        self.reply({"results": [SONG]})
        catalogs.search("itunes", "Harbor")[0]["title"] = "Changed by caller"
        row, = catalogs.search("itunes", " Harbor ")
        self.assertEqual(row["title"], "Harbor")
        self.assertEqual(self.conn.request.call_count, 1)
        self.sleep.assert_not_called()
        catalogs.search("itunes", "Harbor", "GB")
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertGreaterEqual(self.sleep.call_args.args[0], 3)
        catalogs.clear_cache()
        catalogs.search("itunes", "Harbor")
        self.assertEqual(self.conn.request.call_count, 3)

    def test_bad_input_never_sent(self):
        for args in [("invalid", "x"), ("itunes", "x", "JP&limit=99"),
                     ("itunes", []), ("musicbrainz", " "), ("itunes", "a" * 513)]:
            with self.assertRaises(ValueError):
                catalogs.search(*args)
        for args in [("musicbrainz", "https://example.com"), ("itunes", "102?x"),
                     ("musicbrainz", RELEASE + "/"), ("itunes", 123)]:
            with self.assertRaises(ValueError):
                catalogs.tracklist(*args)
        self.connect.assert_not_called()

    def test_empty_is_distinct_from_malformed_and_failed_requests_are_not_cached(self):
        for body in [b"<html/>", b"[]", b"{}", b'{"recordings":{}}', b"\xff", b" " * (catalogs._MAX_BYTES + 1)]:
            self.response.read.return_value = body
            with self.assertRaises(ValueError):
                catalogs.search("musicbrainz", "Harbor")
        self.reply({"recordings": []})
        self.assertEqual(catalogs.search("musicbrainz", "Harbor"), [])
        self.assertEqual(self.conn.close.call_count, 7)

    def test_errors_do_not_follow_redirects_or_expose_payloads(self):
        self.response.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            catalogs.search("itunes", "Harbor")
        self.conn.request.assert_called_once()
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "audio/mpeg"
        with self.assertRaisesRegex(ValueError, "catalog data"):
            catalogs.search("itunes", "Harbor")
        self.response.read.assert_not_called()
        self.conn.getresponse.side_effect = TimeoutError("private data")
        with self.assertRaisesRegex(ValueError, "Could not reach MusicBrainz") as caught:
            catalogs.search("musicbrainz", "Harbor")
        self.assertNotIn("private data", str(caught.exception))
        self.assertEqual(self.conn.close.call_count, 3)


if __name__ == "__main__":
    unittest.main()
