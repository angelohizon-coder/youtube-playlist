import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from releases import lookup, search_url


def feed(items):
    return f'<rss xmlns:n="https://nyaa.si/xmlns/nyaa"><channel>{items}</channel></rss>'.encode()


class ListingTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("releases.http.client.HTTPSConnection")
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = self.connect.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/rss+xml"
        self.response.read.return_value = feed("")

    def test_local_search_urls_escape_queries_and_keep_audio_filters(self):
        query = "冬 & A+B /?c=9_9#test"
        for quality, category in [("any", "2_0"), ("lossless", "2_1"), ("lossy", "2_2")]:
            url = urlsplit(search_url(query, quality))
            self.assertEqual((url.scheme, url.netloc, url.path), ("https", "nyaa.si", "/"))
            self.assertEqual(parse_qs(url.query), {"q": [query], "f": ["0"], "c": [category]})
        self.connect.assert_not_called()

    def test_invalid_search_never_contacts_the_service(self):
        for query, quality in [(" ", "any"), ("a" * 513, "any"), ("a", "unknown")]:
            with self.assertRaises(ValueError):
                lookup(query, quality)
        self.connect.assert_not_called()

    def test_only_the_listing_feed_is_requested_and_only_page_links_are_returned(self):
        item = """<item><title>Autumn &amp; Winter</title>
            <guid>https://nyaa.si/view/123</guid>
            <link>https://nyaa.si/download/123.torrent</link>
            <description>magnet:ignore</description>
            <pubDate>Fri, 04 Jan 2030 11:30:00 -0000</pubDate>
            <n:seeders>0</n:seeders><n:size>12.3 MiB</n:size></item>"""
        self.response.read.return_value = feed(item * 2)
        self.assertEqual(lookup("winter", "lossless"), [{
            "title": "Autumn & Winter", "url": "https://nyaa.si/view/123",
            "size": "12.3 MiB", "date": "2030-01-04", "seeders": "0",
        }])
        self.connect.assert_called_once_with("nyaa.si", timeout=10)
        self.connection.request.assert_called_once()
        method, path = self.connection.request.call_args.args
        self.assertEqual(method, "GET")
        self.assertEqual(parse_qs(urlsplit(path).query), {
            "page": ["rss"], "c": ["2_1"], "q": ["winter"], "f": ["0"],
        })
        self.connection.close.assert_called_once()

    def test_reject_foreign_download_and_tampered_guids(self):
        self.response.read.return_value = feed("".join(
            f"<item><title>Album</title><guid>{url}</guid></item>" for url in [
                "https://nyaa.si.invalid/view/3", "https://nyaa.si/download/1.torrent",
                "https://nyaa.si/view/1?target=evil", "https://nyaa.si/view/0/../x",
                "magnet:example", "https://nyaa.si/view/123",
            ]
        ))
        self.assertEqual(lookup("winter"), [{
            "title": "Album", "url": "https://nyaa.si/view/123",
            "date": "", "size": "", "seeders": "",
        }])

    def test_no_results_is_distinct_from_invalid_or_oversized_feeds(self):
        self.assertEqual(lookup("winter"), [])
        for body in (
            b"<html/>", b"<rss>", b"\xff", b"a" * (1024 * 1024 + 1),
            b'<!DOCTYPE rss [<!ENTITY x "ok">]><rss><channel>&x;</channel></rss>',
        ):
            self.response.read.return_value = body
            with self.assertRaisesRegex(ValueError, "unreadable"):
                lookup("winter")

    def test_reject_redirects_and_binary_content_without_reading(self):
        self.response.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            lookup("winter")
        self.connection.request.assert_called_once()
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/octet-stream"
        with self.assertRaisesRegex(ValueError, "unreadable"):
            lookup("winter")
        self.response.read.assert_not_called()

    def test_connection_error_is_user_readable(self):
        self.connection.getresponse.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, "Could not reach"):
            lookup("winter")
        self.connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
