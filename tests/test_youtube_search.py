"""Synthetic public search responses. No YouTube pages or media are accessed."""

import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import public_playlist
import youtube_search as search


ID = "aBcD-9_1234"
TRACK = dict(title="Harbor", artist="North", channel="North - Topic", videoId=ID)


def video(vid=ID, title="Harbor", owner="North - Topic", **extra):
    return {"videoRenderer": {
        "videoId": vid, "title": {"runs": [{"text": title}]},
        "ownerText": {"simpleText": owner}, "navigationEndpoint": {"watchEndpoint": {"videoId": vid}},
        **extra,
    }}


def page(items, **other):
    sections = [{"itemSectionRenderer": {"contents": items}}, {"continuationItemRenderer": {}}]
    data = {"contents": {"twoColumnSearchResultsRenderer": {
        "primaryContents": {"sectionListRenderer": {"contents": sections}},
        "secondaryContents": video("secondary01"),
    }}, **other}
    return '<script>var ytInitialData = ' + json.dumps(data) + ';</script>'


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.open = self.enterContext(patch.object(public_playlist, "build_opener")).return_value.open

    def respond(self, html):
        self.open.return_value = io.BytesIO(html.encode("utf-8"))

    def test_single_link_validation_is_offline_unless_explicitly_requested(self):
        for url in ("https://music.youtube.com/watch?list=PL1&v=" + ID, "youtu.be/" + ID + "?si=private",
                    "https://www.youtube.com/watch?v=" + ID + "&list=PL1&t=20"):
            expected = dict(videoId=ID, title="", artist="", channel="", warning="")
            self.assertEqual(search.link_metadata(url), expected)
            self.assertEqual(search.link_metadata(url, lookup="false"), expected)
        for invalid in (None, "", ID, "https://youtube.com/playlist?list=PL1",
                        "https://www.youtube.com/watch?v=" + ID + "&v=otherID1234",
                        "https://music.youtube.com@untrusted.invalid/watch?v=" + ID):
            with self.assertRaises(ValueError):
                search.link_metadata(invalid, lookup=True)
        self.open.assert_not_called()

    def test_single_link_requests_only_canonical_oembed_text(self):
        for host in ("www.youtube.com", "music.youtube.com"):
            self.open.reset_mock()
            self.respond(json.dumps({"type": "video", "title": "Harbor &amp; Coast (Official Audio)",
                                     "author_name": "North - Topic",
                                     "author_url": "https://example.invalid/channel",
                                     "thumbnail_url": "https://example.invalid/image",
                                     "html": '<iframe src="https://example.invalid/player"></iframe>'}))
            url = f"https://{host}/watch?list=private&v={ID}&si=secret&t=2"
            row = search.link_metadata(url, lookup=True)
            self.assertEqual(row, dict(TRACK, title="Harbor & Coast", warning=""))
            self.open.assert_called_once()
            request = self.open.call_args.args[0]
            path = urlsplit(request.full_url)
            self.assertEqual((path.scheme, path.netloc, path.path), ("https", "www.youtube.com", "/oembed"))
            self.assertEqual(parse_qs(path.query), {"url": ["https://www.youtube.com/watch?v=" + ID],
                                                   "format": ["json"]})
            self.assertEqual(request.header_items(), [("Accept", "application/json")])
            self.assertIsNone(request.data)
            self.assertLessEqual(self.open.call_args.kwargs["timeout"], 8)

    def test_uploader_name_is_not_an_artist_credit(self):
        for label, expected in (("North - Harbor (Live) [Official MV]", ("North", "Harbor (Live)")),
                                ("Harbor (Live)", ("", "Harbor (Live)"))):
            self.respond(json.dumps({"title": label, "author_name": "Music Uploads Official"}))
            row = search.link_metadata("https://youtu.be/" + ID, lookup=True)
            self.assertEqual((row["artist"], row["title"]), expected)
            self.assertEqual(row["channel"], "Music Uploads Official")

    def test_single_link_keeps_id_on_offline_blocked_and_unusable_responses(self):
        bodies = ["", "<html/>", "{}", "[]", '{"title":null}', '{"title":"[Deleted video]"}',
                  json.dumps({"title": "x"*513})]
        responses = [io.BytesIO(raw.encode()) for raw in bodies]
        responses.extend([TimeoutError("secret"), HTTPError("https://example.invalid", 302, "secret", {}, io.BytesIO())])
        self.open.side_effect = responses
        for _ in responses:
            row = search.link_metadata("https://youtu.be/" + ID, lookup=True)
            self.assertEqual((row["videoId"], row["title"], row["artist"], row["channel"]), (ID, "", "", ""))
            self.assertIn("manually", row["warning"])
            self.assertNotIn("secret", row["warning"])
        self.assertEqual(self.open.call_count, len(responses))

    def test_connected_search_only_requests_text_fields_after_validation(self):
        token = self.enterContext(patch("library.Library.token", return_value="fake"))
        api = self.enterContext(patch("google_api._request"))
        search.find(TRACK, "", token)
        search.find(TRACK, "https://music.youtube.com/watch?v=" + ID, token)
        with self.assertRaises(ValueError):
            search.find(TRACK, "https://example.org/private", token)
        token.assert_not_called()
        api.assert_not_called()
        hit = {"id": {"videoId": ID}, "snippet": {"title": "Rain &amp; Wind", "channelTitle": "North - Topic"}}
        api.return_value = {"items": [hit, hit, None, {"id": {}}, {"snippet": {"title": None}}]}
        row, = search.find({"title": "Rain & Wind", "artist": "North"}, "North Rain", token)
        self.assertEqual((row["videoId"], row["title"], row["level"]), (ID, "Rain & Wind", "strong"))
        token.assert_called_once_with()
        api.assert_called_once_with("https://youtube.googleapis.com/youtube/v3/search", token="fake",
            params={"part": "snippet", "q": "North Rain", "type": "video", "maxResults": 25,
                    "fields": "items(id/videoId,snippet(title,channelTitle))"})
        api.side_effect = ValueError("Account expired")
        with self.assertRaisesRegex(ValueError, "Account expired"):
            search.find(TRACK, "Harbor", token)
        self.open.assert_not_called()

    def test_extract_valid_video_ids_locally_and_preserve_case(self):
        for url in (
            "https://youtube.com/watch?v=" + ID, "http://www.youtube.com/watch?list=PL1&v=" + ID,
            "https://music.youtube.com/watch?v=" + ID + "&si=private",
            "https://m.youtube.com/watch?v=" + ID + "#t=3",
            "youtu.be/" + ID + "?t=3", "https://www.youtube.com/shorts/" + ID,
            "https://youtube.com/live/" + ID, "https://www.youtube.com/embed/" + ID,
        ):
            with self.subTest(url=url):
                self.assertEqual(search.video_id(url), ID)
                row, = search.find(TRACK, url)
                self.assertEqual(row["level"], "strong")
                self.assertEqual(row["videoId"], ID)
        self.open.assert_not_called()

    def test_reject_untrusted_and_ambiguous_urls_without_forwarding_them_to_search(self):
        for bad in (
            "https://youtube.com.invalid/watch?v=" + ID, "https://youtube.com@localhost/watch?v=" + ID,
            "https://name@youtube.com/watch?v=" + ID, "https://youtu.be:443/" + ID,
            "https://youtube.com/watch?v=short", "https://youtube.com/watch?v=" + ID + "!",
            "https://youtube.com/watch?v=" + ID + "&v=otherID1234",
            "https://youtube.com/playlist?list=" + ID, "https://youtube.com/watch?v=" + ID + "%2Fx",
            "https://youtu.be/" + ID + "/more", "https://youtu.be/" + ID + "?v=anotherID01",
            "file:///music/file", "javascript:alert(1)", "https://[bad/", "youtu.be/short",
            "https://youtube.com/wat\nch?v=" + ID, "https://example.com/?secret=private",
        ):
            with self.subTest(bad=bad):
                self.assertEqual(search.video_id(bad), "")
                with self.assertRaises(ValueError):
                    search.find(TRACK, bad)
        self.assertEqual(search.video_id(None), "")
        self.assertEqual(search.video_id(ID), "")
        self.open.assert_not_called()

    def test_original_video_and_different_pasted_id_stay_offline(self):
        original, = search.find(TRACK, "")
        self.assertEqual(original["level"], "strong")
        for key, value in TRACK.items():
            self.assertEqual(original[key], value)
        other, = search.find(TRACK, "https://music.youtube.com/watch?v=otherID1234&list=private")
        self.assertEqual(other["videoId"], "otherID1234")
        self.assertEqual(other["channel"], "")
        self.assertEqual(other["level"], "possible")
        self.assertIn("not opened", other["reason"])
        self.open.assert_not_called()

    def test_explicit_words_only_request_one_anonymous_results_page_without_following_links(self):
        self.respond(page([
            {"adSlotRenderer": video("ad000000000")}, {"playlistRenderer": video("playlist001")},
            video(title="North - Harbor (Official Music Video)", owner="North",
                  thumbnail={"thumbnails": [{"url": "https://example.invalid/asset"}]}),
            video(), video("x"), video("unavailable", isPlayable=False),
            video("conflict123", navigationEndpoint={"watchEndpoint": {"videoId": "wrongID1234"}}),
        ]))
        query = "冬 & Harbor + 100% ?v=123"
        track = dict(TRACK, folder="private-path", secret="sensitive")
        row, = search.find(track, query)
        self.assertEqual(set(row), {"title", "artist", "videoId", "channel", "level", "reason"})
        self.assertEqual(row["videoId"], ID)
        self.assertEqual(row["artist"], "North")
        self.assertEqual(row["level"], "strong")
        self.open.assert_called_once()
        request = self.open.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "www.youtube.com", "/results"))
        self.assertEqual(parse_qs(url.query), {"search_query": [query], "hl": ["en"]})
        self.assertIsNone(request.data)
        self.assertFalse(request.has_header("Authorization") or request.has_header("Cookie"))
        self.assertLessEqual(self.open.call_args.kwargs["timeout"], 12)

    def test_known_artist_topic_channel_ranks_above_unverified_uploads_and_other_editions(self):
        self.respond(page([
            video("wrongID1234", "Harbor", "Someone - Topic"),
            video("coverID1234", "Harbor (Piano Cover)"),
            video("liveID01234", "Harbor (Live)"),
            video("matchID1234", "North - Harbor [Official MV]", "Fan uploads"),
            video("artist12345", "Harbor [HD]", "North"),
            video(),
        ]))
        rows = search.find({"title": "North - Harbor (Official Video)"}, "")
        self.assertEqual([r["videoId"] for r in rows[:3]], [ID, "artist12345", "matchID1234"])
        self.assertEqual([r["level"] for r in rows], ["strong", "strong", "possible", "weak", "weak", "weak"])
        self.assertEqual(rows[0]["artist"], "North")
        query = parse_qs(urlsplit(self.open.call_args.args[0].full_url).query)
        self.assertEqual(query["search_query"], ["North Harbor"])

    def test_requested_live_edition_and_title_only_uncertainty(self):
        self.respond(page([video(), video("liveID01234", "Harbor (Live)")]))
        live, plain = search.find({"artist": "North", "title": "Harbor (Live)"}, "Harbor")
        self.assertEqual((live["level"], plain["level"]), ("strong", "weak"))
        self.respond(page([video()]))
        unknown, = search.find({"title": "Harbor"}, "Harbor")
        self.assertEqual(unknown["level"], "possible")

    def test_duration_reorders_candidates_and_does_not_require_additional_metadata(self):
        self.respond(page([
            video(lengthText={"simpleText": "0:23"}),
            video("otherID1234", lengthText={"simpleText": "3:01"}),
        ]))
        rows = search.find({"title": "Harbor", "artist": "North", "durationSeconds": 180}, "Harbor")
        self.assertEqual([(r["durationSeconds"], r["level"]) for r in rows], [(181, "strong"), (23, "weak")])
        self.open.assert_called_once()

    def test_alternate_public_terms_are_opt_in_and_bounded(self):
        self.open.side_effect = [io.BytesIO(page([]).encode()), io.BytesIO(page([video()]).encode())]
        track = {"title": "Harbor", "artist": "North", "artistAliases": ["Norte"]}
        row, = search.find(track, "North Harbor", auto_fallback=True)
        self.assertEqual(row["fallbackQuery"], "Norte Harbor")
        self.assertEqual(row["level"], "strong")
        self.assertEqual(self.open.call_count, 2)
        with patch("google_api.search_videos", return_value=[]) as api:
            self.assertEqual(search.find(track, "Harbor", lambda: "fake", auto_fallback=True), [])
            api.assert_called_once_with("fake", "Harbor")
        self.assertEqual(self.open.call_count, 2)

    def test_single_column_and_rich_rows_skip_invalid_metadata(self):
        items = [video("broken00001", title=None),
                 {"richItemRenderer": {"content": video()}},
                 {"videoWithContextRenderer": video("otherID1234", "Harbor (Cover)")["videoRenderer"]}]
        data = {"contents": {"singleColumnSearchResultsRenderer": {"sectionListRenderer": {
            "contents": [{"itemSectionRenderer": {"contents": items}}]}}}}
        self.respond("<script>window['ytInitialData'] = " + json.dumps(data) + ";</script>")
        rows = search.find({"title": "Harbor", "artist": "North"}, "Harbor")
        self.assertEqual([r["level"] for r in rows], ["strong", "weak"])

    def test_limits_and_empty_results(self):
        for track, query in (({}, ""), (None, "North"), (TRACK, "a"*513), (TRACK, None)):
            with self.assertRaises(ValueError):
                search.find(track, query)
        self.open.assert_not_called()
        self.respond(page([{"messageRenderer": {}}]))
        self.assertEqual(search.find(TRACK, "Harbor"), [])
        self.respond(page([video(str(i).zfill(11)) for i in range(50)]))
        self.assertEqual(len(search.find(TRACK, "Harbor")), 12)

    def test_blocked_pages_timeouts_and_redirects_have_no_retries(self):
        for html in ("", "var ytInitialData = {", page([video()], alerts=[{}]),
                     '<form action="https://consent.youtube.com/save">' + page([video()])):
            self.respond(html)
            with self.assertRaisesRegex(ValueError, "Paste a YouTube"):
                search.find(TRACK, "Harbor")
        with patch.object(public_playlist, "_MAX_BYTES", 8):
            self.respond(page([video()]))
            with self.assertRaisesRegex(ValueError, "Paste a YouTube"):
                search.find(TRACK, "Harbor")
        for status in (302, 429):
            self.open.side_effect = HTTPError("https://example.invalid", status, "private", {}, io.BytesIO())
            with self.assertRaisesRegex(ValueError, "Paste a YouTube"):
                search.find(TRACK, "Harbor")
        self.open.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, "Could not reach"):
            search.find(TRACK, "Harbor")
        self.assertEqual(self.open.call_count, 8)


if __name__ == "__main__":
    unittest.main()
