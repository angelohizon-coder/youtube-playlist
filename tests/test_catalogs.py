"""Offline checks for the two metadata-only catalogs."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import catalogs


RECORDING = "18d7e002-e45e-420c-8b31-0182dd603ccb"
RELEASE = "0008001b-79a4-49f3-a9d5-737819989ad1"
SONG = {"identifier": "north_Harbor-1.0", "mediatype": "audio", "title": "Harbor",
        "creator": "North", "licenseurl": "https://creativecommons.org/licenses/by-sa/4.0/",
        "format": ["VBR MP3", "Metadata", "Archive BitTorrent"], "date": "2020-04-12T12:00:00Z"}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        catalogs.clear_cache()
        self.addCleanup(catalogs.clear_cache)
        self.connect = self.enterContext(patch("catalogs.http.client.HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.enterContext(patch.dict(catalogs._NEXT, musicbrainz=0, archive=0))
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

    def test_album_tags_use_cached_recording_search_and_preserve_public_results(self):
        release = {"id": RELEASE, "title": "First", "date": "2018-01", "artist-credit": [{"name": "Various Artists"}],
                   "media": [{"position": 2, "track": [{"title": "Winter", "number": "7"}]}]}
        self.reply({"recordings": [{"id": RECORDING, "title": "Winter", "artist-credit": [{"name": "North"}],
                                    "releases": [release]}]})
        original = catalogs.search("musicbrainz", "North Winter")
        tags = catalogs.album_tags({"title": "North - Winter [Official MV]"})
        self.assertEqual(tags, {"album": "First", "date": "2018-01", "album_artist": "Various Artists",
                                "track": "7", "disc": "2"})
        self.assertEqual(original, catalogs.search("musicbrainz", "North Winter"))
        self.assertNotIn("track", original[0])
        self.conn.request.assert_called_once()

    def test_album_tags_require_artist_title_and_exact_recording_edition(self):
        for track in ({"title": "Winter", "channel": "Music Uploads"}, {"artist": "North"},
                      {"title": "Winter", "channel": "Soundtracks Official Channel"},
                      {"title": "Unknown Artist - Winter"},
                      {"artist": "Unknown Artist", "title": "Winter"}):
            self.assertEqual(catalogs.album_tags(track), {})
        self.connect.assert_not_called()
        self.reply({"recordings": [{"id": RECORDING, "title": "Winter", "artist-credit": [{"name": "North"}],
                                    "disambiguation": "Live at Dawn",
                                    "releases": [{"id": RELEASE, "title": "Tour"}]}]})
        for word in ("North - Winter", "West - Winter (Live at Dawn)", "North - Winters (Live at Dawn)",
                     "North - Winter (Live)", "North - Winter (Remix)"):
            self.assertEqual(catalogs.album_tags({"title": word}), {})
        self.assertEqual(catalogs.album_tags({"title": "Winter (Live at Dawn)", "channel": "North - Topic"}),
                         {"album": "Tour"})

    def test_album_tags_consider_all_releases_without_inventing_missing_numbers(self):
        releases = [{"id": RELEASE[:-1] + str(i), "title": album, "date": "2022"}
                    for i, album in enumerate(["One", "Two", "Three", "Four"])]
        self.reply({"recordings": [{"id": RECORDING, "title": "Winter", "artist-credit": [{"name": "North"}],
                                    "releases": releases}]})
        self.assertEqual(catalogs.album_tags({"title": "North - Winter"}), {})
        self.assertEqual(catalogs.album_tags({"title": "North - Winter", "album": "Unknown Edition"}), {})
        self.assertEqual(catalogs.album_tags({"title": "North - Winter", "album": "FOUR"}),
                         {"album": "Four", "date": "2022"})
        self.conn.request.assert_called_once()

    def test_album_tags_same_title_reissues_disagree_on_date_and_position(self):
        first = {"id": RELEASE, "title": "First", "date": "2021", "artist-credit": [{"name": "North"}],
                 "media": [{"position": 1, "track": [{"number": "1"}]}]}
        second = dict(first, id=RECORDING, date="2022", media=[{"position": 2, "track": [{"number": "7"}]}])
        self.reply({"recordings": [{"id": RECORDING, "title": "Winter", "artist-credit": [{"name": "North"}],
                                    "releases": [first, second]}]})
        self.assertEqual(catalogs.album_tags({"title": "North - Winter"}),
                         {"album": "First", "album_artist": "North"})

    def test_album_tags_no_release_and_network_failure(self):
        self.response.status = 503
        with self.assertRaisesRegex(ValueError, "MusicBrainz returned HTTP 503"):
            catalogs.album_tags({"title": "North - Winter"})
        self.response.status = 200
        self.reply({"recordings": [{"id": RECORDING, "title": "Winter", "artist-credit": [{"name": "North"}],
                                    "first-release-date": "2023"}]})
        self.assertEqual(catalogs.album_tags({"title": "North - Winter"}), {})

    def test_archive_returns_only_validated_item_pages_and_quotes_all_keywords(self):
        self.reply({"response": {"docs": [dict(SONG, url="https://example.com/file.torrent"), SONG]}})
        row, = catalogs.search("archive", 'North & Harbor") OR mediatype:movies')
        self.assertEqual(row, dict(title="Harbor", artist="North", album="", albumId="",
                                   url="https://archive.org/details/north_Harbor-1.0", torrent=True,
                                   aliases=[], date="2020-04-12", license="CC BY-SA 4.0"))
        self.connect.assert_called_once_with("archive.org", timeout=8)
        path, params = self.request()
        self.assertEqual(path, "/advancedsearch.php")
        self.assertEqual(params["output"], ["json"])
        self.assertEqual(params["rows"], ["25"])
        self.assertIn("format", params["fl[]"])
        self.assertIn("licenseurl", params["fl[]"])
        self.assertIn("access-restricted-item", params["fl[]"])
        self.assertIn("mediatype:audio", params["q"][0])
        self.assertIn("licenseurl:http*creativecommons.org*", params["q"][0])
        self.assertIn("-access-restricted-item:true", params["q"][0])
        self.assertIn('"North" AND "Harbor" AND "OR" AND "mediatype" AND "movies"', params["q"][0])
        self.assertNotIn("Archive BitTorrent", params["q"][0])
        self.conn.request.assert_called_once()

    def test_torrent_filter_requires_exact_format_even_if_server_ignores_it(self):
        self.reply({"response": {"docs": [
            dict(SONG, identifier="music-1", format="FLAC"),
            dict(SONG, identifier="music-2", format=["Ogg Vorbis", "Archive BitTorrent (unavailable)"]),
            SONG,
        ]}})
        normal = catalogs.search("archive", "Harbor")
        self.assertEqual([r["torrent"] for r in normal], [False, False, True])
        self.assertEqual(catalogs.search("archive_torrents", "Harbor"), [normal[-1]])
        self.assertIn('format:"Archive BitTorrent"', self.request()[1]["q"][0])

    def test_archive_refuses_unlicensed_restricted_non_audio_or_malformed_entries(self):
        bad = [dict(SONG, licenseurl=license_url) for license_url in (
            "", None, "https://creativecommons.org.invalid/licenses/by/4.0/",
            "https://example.com/creativecommons.org/licenses/by/4.0/",
            "https://creativecommons.org/about/", "https://creativecommons.org/licenses/by/4.0/../",
        )]
        bad.extend(dict(SONG, identifier=item) for item in (
            "https://example.com/item", "../item", "music#1", "item?other", "a" * 101))
        bad.extend([dict(SONG, **{"access-restricted-item": "true"}),
                    dict(SONG, **{"access-restricted-item": True}),
                    dict(SONG, mediatype="movies"), dict(SONG, format=["Archive BitTorrent", "Metadata"]),
                    dict(SONG, format=["MP3 Sample", "Flac FingerPrint", "Ogg Video", "VBR M3U"])])
        self.reply({"response": {"docs": bad}})
        self.assertEqual(catalogs.search("archive", "Harbor"), [])

    def test_archive_public_domain_and_ported_cc_licenses_and_multiple_creators(self):
        licenses = ["http://creativecommons.org/publicdomain/zero/1.0/",
                    "https://creativecommons.org/publicdomain/mark/1.0",
                    "http://creativecommons.org/licenses/publicdomain/",
                    "https://creativecommons.org/licenses/by-nc-nd/3.0/it/"]
        self.reply({"response": {"docs": [
            dict(SONG, identifier=f"music-{i}", licenseurl=url, creator=["North", "East"])
            for i, url in enumerate(licenses)]}})
        rows = catalogs.search("archive", "North")
        self.assertEqual([r["artist"] for r in rows], ["North, East"] * len(licenses))
        self.assertEqual([r["license"] for r in rows], [
            "CC0 1.0", "Public Domain Mark 1.0", "Public domain", "CC BY-NC-ND 3.0 IT"])

    def test_archive_full_audio_format_labels(self):
        formats = ["Windows Media Audio", "WAVE", "Ogg Vorbis", "VBR MP3", "Shorten",
                   "MP3", "Flac", "AIFF", "Advanced Audio Coding", "128Kbps MP3"]
        self.reply({"response": {"docs": [
            dict(SONG, identifier=f"audio-{i}", format=fmt, licenseurl=[SONG["licenseurl"]])
            for i, fmt in enumerate(formats)]}})
        self.assertEqual(len(catalogs.search("archive", "Harbor")), len(formats))

    def test_cache_isolated_by_mode_and_mutation_but_shares_rate_limit(self):
        self.reply({"response": {"docs": [SONG]}})
        catalogs.search("archive", "Harbor")[0]["title"] = "Changed by caller"
        row, = catalogs.search("archive", " Harbor ")
        self.assertEqual(row["title"], "Harbor")
        self.assertEqual(self.conn.request.call_count, 1)
        self.sleep.assert_not_called()
        catalogs.search("archive_torrents", "Harbor")
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertGreaterEqual(self.sleep.call_args.args[0], 3)
        catalogs.clear_cache()
        catalogs.search("archive", "Harbor")
        self.assertEqual(self.conn.request.call_count, 3)

    def test_bad_input_never_sent(self):
        for args in [("invalid", "x"), ("archive", "(*)"), ("archive", []),
                     ("musicbrainz", " "), ("archive_torrents", "a" * 513)]:
            with self.assertRaises(ValueError):
                catalogs.search(*args)
        for args in [("musicbrainz", "https://example.com"), ("archive", RELEASE),
                     ("musicbrainz", RELEASE + "/"), ("archive_torrents", 123)]:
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
            catalogs.search("archive", "Harbor")
        self.conn.request.assert_called_once()
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "audio/mpeg"
        with self.assertRaisesRegex(ValueError, "catalog data"):
            catalogs.search("archive", "Harbor")
        self.response.read.assert_not_called()
        self.conn.getresponse.side_effect = TimeoutError("private data")
        with self.assertRaisesRegex(ValueError, "Could not reach MusicBrainz") as caught:
            catalogs.search("musicbrainz", "Harbor")
        self.assertNotIn("private data", str(caught.exception))
        self.assertEqual(self.conn.close.call_count, 3)


if __name__ == "__main__":
    unittest.main()
