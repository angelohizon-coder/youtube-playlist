"""Offline checks for anonymous Openverse music metadata search."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import openverse


IDENTIFIER = "e42bfe29-86d6-4fae-aecc-b7d941bb59f8"
TRACK = {
    "id": IDENTIFIER, "category": "music", "title": " Test   work ", "creator": "Example Artist",
    "license": "by-sa", "license_version": "4.0", "created_on": "2024-01-01",
    "url": "https://example.invalid/audio.mp3", "foreign_landing_url": "https://example.invalid",
    "thumbnail": "https://example.invalid/art.jpg", "peaks": [0.1],
}


class OpenverseTests(unittest.TestCase):
    def test_metadata_duration_is_in_milliseconds(self):
        self.reply(dict(TRACK, duration=158900))
        self.assertEqual(openverse.search("Harbor")[0]["durationSeconds"], 159)
        for bad in (None, 0, -1, "live", True):
            self.reply(dict(TRACK, duration=bad))
            self.assertNotIn("durationSeconds", openverse.search("Rain " + str(bad))[0])

    def setUp(self):
        openverse.clear_cache()
        self.addCleanup(openverse.clear_cache)
        self.enterContext(patch("openverse._NEXT", 0.0))
        self.enterContext(patch("openverse._RETRY_AT", 0.0))
        self.clock = self.enterContext(patch("openverse.time.monotonic", return_value=100.0))
        self.sleep = self.enterContext(patch("openverse.time.sleep"))
        self.connect = self.enterContext(patch("openverse.http.client.HTTPSConnection"))
        self.connection = self.connect.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.reply(TRACK)

    def reply(self, *rows):
        self.response.read.return_value = json.dumps({"results": rows}).encode()

    def test_music_only_anonymous_request_and_safe_detail_link(self):
        self.reply(TRACK, dict(TRACK, id=IDENTIFIER.upper()))
        result = openverse.search("  冬 & category=podcast ")
        self.assertEqual(result, [dict(title="Test work", artist="Example Artist",
                                       album="", albumId="", aliases=[], date="", license="CC BY-SA 4.0",
                                       url="https://openverse.org/audio/" + IDENTIFIER)])
        self.connect.assert_called_once_with("api.openverse.org", timeout=8)
        self.connection.request.assert_called_once()
        method, path = self.connection.request.call_args.args
        self.assertEqual(method, "GET")
        url = urlsplit(path)
        self.assertEqual((url.netloc, url.path), ("", "/v1/audio/"))
        params = parse_qs(url.query)
        self.assertEqual(params["q"], ["冬 & category=podcast"])
        self.assertEqual(params["category"], ["music"])
        self.assertEqual(params["peaks"], ["false"])
        self.assertEqual(set(params["license"][0].split(",")),
                         {"by", "by-nc", "by-sa", "by-nd", "by-nc-sa", "by-nc-nd", "cc0", "pdm"})
        self.assertEqual(set(self.connection.request.call_args.kwargs["headers"]), {"Accept", "User-Agent"})
        self.connection.close.assert_called_once()

    def test_cc0_and_public_domain_marks_without_inventing_creator_or_version(self):
        self.reply(dict(TRACK, license="cc0", license_version="1.0"),
                   dict(TRACK, id=IDENTIFIER[:-1]+"9", license="pdm", license_version=None, creator=None))
        first, second = openverse.search("test")
        self.assertEqual(first["license"], "CC0 1.0")
        self.assertEqual((second["license"], second["artist"]), ("Public Domain Mark", ""))

    def test_excludes_other_audio_malformed_links_and_unsupported_licenses(self):
        self.reply(dict(TRACK, category="podcast"), dict(TRACK, category=None),
                   dict(TRACK, id=IDENTIFIER+"/../"), dict(TRACK, id=None), dict(TRACK, title=" "),
                   dict(TRACK, license="sampling+"), dict(TRACK, license="unknown"),
                   dict(TRACK, license=None), dict(TRACK, license_version="invalid"), None)
        self.assertEqual(openverse.search("test"), [])

    def test_drops_impossible_license_versions_and_truncates_oversized_pages(self):
        self.reply(dict(TRACK, license="cc0", license_version="4.0"),
                   dict(TRACK, license_version=[]), *([None] * 8), TRACK)
        self.assertEqual(openverse.search("test"), [])

    def test_invalid_query_does_not_contact_openverse(self):
        for query in (None, 3, "  ", "a" * 201):
            with self.assertRaisesRegex(ValueError, "Openverse"):
                openverse.search(query)
        self.connect.assert_not_called()

    def test_cached_copies_and_spacing_between_requests(self):
        openverse.search("test   keyword")[0]["aliases"].append("edited")
        self.assertEqual(openverse.search("test keyword")[0]["aliases"], [])
        self.assertEqual(self.connection.request.call_count, 1)
        openverse.clear_cache()
        openverse.search("test keyword")
        self.assertEqual(self.connection.request.call_count, 2)
        self.sleep.assert_called_once_with(2.0)

    def test_anonymous_throttle_honors_retry_after_and_survives_clearing_cache(self):
        self.response.status = 429
        self.response.getheader.return_value = "23"
        with self.assertRaisesRegex(ValueError, "limit"):
            openverse.search("example")
        self.response.status = 200
        openverse.clear_cache()
        self.clock.return_value = 122.5
        with self.assertRaisesRegex(ValueError, "limit"):
            openverse.search("other search")
        self.connection.request.assert_called_once()
        self.sleep.assert_not_called()
        self.clock.return_value = 123
        self.assertTrue(openverse.search("example"))

    def test_retry_after_date_and_missing_header(self):
        with patch("openverse.time.time", return_value=1000):
            self.assertEqual(openverse._retry_seconds("Thu, 01 Jan 1970 00:17:00 GMT"), 20)
        for invalid in (None, "bogus", "-1"):
            self.assertEqual(openverse._retry_seconds(invalid), 60)

    def test_reject_redirect_non_json_or_unbounded_data(self):
        self.response.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            openverse.search("example")
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "audio/mpeg"
        with self.assertRaisesRegex(ValueError, "catalog"):
            openverse.search("example")
        self.response.read.assert_not_called()
        self.response.headers.get_content_type.return_value = "application/json"
        self.response.read.return_value = b" " * (openverse._MAX_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "too much"):
            openverse.search("example")
        self.response.read.assert_called_once_with(openverse._MAX_BYTES + 1)

    def test_bad_data_and_timeout_are_retryable(self):
        for data in (b"\xff", b"not json", b"[]", b"{}", b'{"results":{}}'):
            self.response.read.return_value = data
            with self.assertRaisesRegex(ValueError, "unreadable"):
                openverse.search("test")
        self.connection.request.side_effect = TimeoutError
        with self.assertRaisesRegex(ValueError, "reach Openverse"):
            openverse.search("test")
        self.connection.request.side_effect = None
        self.reply(TRACK)
        self.assertEqual(len(openverse.search("test")), 1)
