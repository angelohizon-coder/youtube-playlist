"""Synthetic YouTube pages. No Google account, API or external network."""
import io
import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import public_playlist as public


def track(n=1, **details):
    return {"playlistVideoRenderer": {
        "videoId": "fixture", "index": {"simpleText": str(n)},
        "title": {"runs": [{"text": "青空 "}, {"text": "01"}]},
        "shortBylineText": {"simpleText": "North - Topic"},
        "navigationEndpoint": {"watchEndpoint": {"playlistId": "PL-test"}},
        **details,
    }}


def cursor(token="next-page", path="/youtubei/v1/browse"):
    return {"continuationItemRenderer": {"continuationEndpoint": {
        "commandMetadata": {"webCommandMetadata": {"apiUrl": path}},
        "continuationCommand": {"token": token},
    }}}


def page(rows, count=1, playlist_id="PL-test", **other):
    listing = {"playlistVideoListRenderer": {"contents": rows}}
    if playlist_id:
        listing["playlistVideoListRenderer"]["playlistId"] = playlist_id
    section = {"itemSectionRenderer": {"contents": [listing]}}
    body = {"sectionListRenderer": {"contents": [section]}}
    tabs = [{"tabRenderer": {"selected": True, "content": body}}]
    data = {"contents": {"twoColumnBrowseResultsRenderer": {"tabs": tabs}},
            "header": {"playlistHeaderRenderer": {"numVideosText": {"simpleText": f"{count} videos"}}},
            **other}
    return ('<script>ytcfg.set({"INNERTUBE_CLIENT_VERSION":"2.123.0"});</script>'
            '<script>var ytInitialData = ' + json.dumps(data) + ';</script>')


def continuation(rows):
    action = {"appendContinuationItemsAction": {"continuationItems": rows}}
    return json.dumps({"onResponseReceivedActions": [action]})


def notice(text, kind="INFO"):
    return {"alertWithButtonRenderer": {"type": kind, "text": {"simpleText": text}}}


class PublicPlaylistTests(unittest.TestCase):
    def test_public_playlist_keeps_known_durations_without_video_requests(self):
        self.respond(page([track(lengthSeconds="180"), track(2, lengthText={"simpleText": "2:34"}),
                           track(3, lengthText={"simpleText": "LIVE"})], 3))
        items = public.playlist("PL-test")
        self.assertEqual([row.get("durationSeconds") for row in items], [180, 154, None])
        self.open.assert_called_once()

    def setUp(self):
        self.open = self.enterContext(patch.object(public, "build_opener")).return_value.open

    def respond(self, *pages):
        self.open.side_effect = [io.BytesIO(p.encode()) for p in pages]

    def test_only_playlist_id_sent_and_anonymous_pagination_preserves_duplicates(self):
        self.respond(page([track(), cursor()], 4),
                     continuation([track(2), track(3, title={"simpleText": "[Deleted video]"}, videoId=""),
                                   track(4, isPlayable=False)]))
        tracks = public.playlist("https://music.youtube.com/playlist?list=PL-test&si=private")
        self.assertEqual(tracks[0], dict(title="青空 01", channel="North - Topic", artist="North",
                                         videoId="fixture", unavailable=False))
        self.assertEqual(tracks[1], tracks[0])
        self.assertEqual([t["unavailable"] for t in tracks], [False, False, True, True])
        first, second = [c.args[0] for c in self.open.call_args_list]
        self.assertEqual(first.full_url, "https://www.youtube.com/playlist?list=PL-test&hl=en")
        self.assertEqual(second.full_url, "https://www.youtube.com/youtubei/v1/browse")
        self.assertEqual(json.loads(second.data), {
            "context": {"client": {"clientName": "WEB", "clientVersion": "2.123.0", "hl": "en"}},
            "continuation": "next-page",
        })
        for request in (first, second):
            self.assertFalse(request.has_header("Authorization") or request.has_header("Cookie"))

    def test_youtube_link_and_channel_without_topic_suffix(self):
        self.respond(page([track(shortBylineText={"runs": [{"text": "Example channel"}]})]))
        row, = public.playlist("https://youtu.be/example?list=PL-test")
        self.assertEqual(row["artist"], "")
        self.assertEqual(row["channel"], "Example channel")

    def test_music_share_link_escapes_never_change_the_trailing_underscore(self):
        base = "https://music.youtube.com/playlist?list=PL-mix_"
        shared = base + "&si=private&drli=1"
        escaped = base + r"\&si=private\&drli=1"
        for url in (base, shared, escaped, shared.replace("_", r"\_"), f"[{shared}]({escaped})"):
            self.assertEqual(public.google_api._source_id(url), "PL-mix_")
        with self.assertRaises(ValueError):
            public.playlist(shared + "&list=other")
        self.open.assert_not_called()

    def test_hidden_slots_use_verified_public_placeholders_only(self):
        alert = notice("Unavailable videos are hidden")
        initial = page([track()], count=2, alerts=[alert])
        def expanded(rows, count=2, playlist_id="PL-test"):
            return page(rows, count, playlist_id).split("ytInitialData = ")[1].split(";</script>")[0]
        self.respond(initial, expanded([track(), track(2, title={"simpleText": "[Private video]"}, videoId="")]))
        result = public.playlist("PL-test")
        self.assertEqual([row["unavailable"] for row in result], [False, True])
        self.assertEqual(result.omitted, 0)
        second = self.open.call_args.args[0]
        self.assertEqual(second.full_url, "https://www.youtube.com/youtubei/v1/browse")
        self.assertEqual(json.loads(second.data)["browseId"], "VLPL-test")
        for response in (expanded([track()]), expanded([track()], 1), expanded([track(), track(2)]),
                         expanded([track(), track(2, isPlayable=False)], playlist_id="wrong"),
                         expanded([track(videoId="different"), track(2, isPlayable=False)]),
                         '{"alerts": [{"alertRenderer": {"type": "ERROR"}}]}', "invalid"):
            with self.subTest(response=response[:80]):
                self.respond(initial, response)
                visible = public.playlist("PL-test")
                self.assertEqual(visible, result[:1])
                self.assertEqual(visible.omitted, 1)

    def test_expansion_cannot_replace_visible_repeats_with_unavailable_tracks(self):
        initial = page([track(), track(2)], count=2, alerts=[notice("1 unavailable video is hidden")])
        for last_id, omitted in (("fixture", 0), ("different", 1)):
            with self.subTest(last=last_id):
                expanded = page([track(), track(2, isPlayable=False, videoId=""), track(3, videoId=last_id)], 3)
                self.respond(initial, expanded.split("ytInitialData = ")[1].split(";</script>")[0])
                items = public.playlist("PL-test")
                self.assertEqual(items.omitted, omitted)
                self.assertEqual([row["videoId"] for row in items if not row["unavailable"]], ["fixture", "fixture"])
                self.assertEqual(len(items), 3 - omitted)

    def test_hidden_notice_preserves_visible_pages_order_and_repeats_after_expansion_timeout(self):
        alert = {"alertRenderer": {"type": "WARNING", "text": {"runs": [
            {"text": "2\u00a0unavailable "}, {"text": "videos are hidden."}]}}}
        initial = page([track(), cursor()], count=5, alerts=[alert])
        last = json.loads(continuation([track(3, videoId="other"), track(5)]))
        last["alerts"] = [notice("2 unavailable videos are hidden")]
        with patch.object(public, "_read", side_effect=[initial, TimeoutError(), json.dumps(last)]) as read:
            items = public.playlist("PL-test")
        self.assertEqual(items.omitted, 2)
        self.assertEqual([row["videoId"] for row in items], ["fixture", "other", "fixture"])
        self.assertEqual(json.loads(read.call_args.args[0].data)["continuation"], "next-page")

    def test_hidden_notice_without_expansion_or_count_never_invents_rows(self):
        for message, header, omitted in (
                ("1 unavailable video is hidden", {}, 1),
                ("One unavailable song is hidden.", {}, 1),
                ("4 unavailable videos are hidden", {"playlistHeaderRenderer": {"numVideosText": "1"}}, 4),
                ("Some videos in this playlist are unavailable.", {}, None),
                ("Unavailable videos are hidden", {"playlistHeaderRenderer": {"numVideosText": "1"}}, None)):
            with self.subTest(message=message):
                html = page([track()], header=header, alerts=[notice(message)])
                self.respond(html.replace("INNERTUBE_CLIENT_VERSION", "other"))
                items = public.playlist("PL-test")
                self.assertEqual(len(items), 1)
                self.assertFalse(items[0]["unavailable"])
                self.assertEqual(items.omitted, omitted)

    def test_unplayable_entries_with_and_without_titles_are_unavailable(self):
        self.respond(page([track(isPlayable=False, title={}, videoId=""),
                           track(2, unplayableText={"simpleText": "Not available"}),
                           track(3, title={"simpleText": "[Unavailable video]"}),
                           track(4, title={"simpleText": "Track unavailable"}), track(5)], count=5))
        items = public.playlist("PL-test")
        self.assertEqual([row["unavailable"] for row in items], [True, True, True, True, False])
        self.assertEqual(items[0]["title"], "Unavailable video")
        self.assertEqual(items[1]["title"], items[-1]["title"])
        self.assertEqual(items.omitted, 0)

    def test_hidden_notices_do_not_override_access_errors_or_unexplained_gaps(self):
        alert = notice("1 unavailable video is hidden")
        for html in (page([track()], 2, alerts=[alert], playlist_id="wrong"),
                     page([track()], 2, alerts=[alert, notice("Sign in to continue")]),
                     page([track()], 2, alerts=[notice("1 unavailable video is hidden", "ERROR")]),
                     page([track()], 2, alerts=[notice("This playlist is unavailable")]),
                     page([track()], 2, alerts=[alert, notice("2 unavailable videos are hidden")]),
                     page([track()], 4, alerts=[alert]),
                     page([track(3)], 1, alerts=[alert]),
                     page([track(), track()], 3, alerts=[alert]),
                     page([], 1, alerts=[alert])):
            with self.subTest(html=html[-200:]), self.assertRaises(public.PlaylistError):
                self.respond(html.replace("INNERTUBE_CLIENT_VERSION", "other"))
                public.playlist("PL-test")

        initial = page([track(), cursor()], 3, alerts=[alert])
        for last in (continuation([]), continuation([track(2), cursor()]), '{"error": {}}',
                     json.dumps(dict(json.loads(continuation([track(2)])), alerts=[notice("Sign in")]))):
            with self.subTest(last=last), self.assertRaises(public.PlaylistError):
                self.respond(initial, json.dumps({"alerts": [alert]}), last)
                public.playlist("PL-test")

    def test_hidden_notice_can_first_appear_on_a_later_page(self):
        last = json.loads(continuation([track(3)]))
        last["alerts"] = [notice("1 unavailable video is hidden")]
        self.respond(page([track(), cursor()], 3), json.dumps(last))
        items = public.playlist("PL-test")
        self.assertEqual((len(items), items.omitted), (2, 1))

    def test_only_one_video_append_action_may_supply_a_continuation_page(self):
        payload = json.loads(continuation([track(2)]))
        actions = payload["onResponseReceivedActions"]
        actions.insert(0, {"updateTrackingAction": {}})
        self.respond(page([track(), cursor()], 2), json.dumps(payload))
        self.assertEqual(len(public.playlist("PL-test")), 2)
        actions.append(actions[-1])
        self.respond(page([track(), cursor()], 2), json.dumps(payload))
        with self.assertRaises(public.PlaylistError):
            public.playlist("PL-test")

    def test_legacy_separate_next_page_tokens_and_continuation_contents(self):
        start, obj = page([track()], 2).split("ytInitialData = ")
        data = json.loads(obj.split(";</script>")[0])
        tab = data["contents"]["twoColumnBrowseResultsRenderer"]["tabs"][0]["tabRenderer"]
        group = tab["content"]["sectionListRenderer"]["contents"][0]["itemSectionRenderer"]
        listing = group["contents"][0]["playlistVideoListRenderer"]
        listing["continuations"] = [{"nextContinuationData": {"continuation": "only-token"}}]
        response = {"continuationContents": {"playlistVideoListContinuation": {"contents": [track(2)]}}}
        self.respond(start + "ytInitialData = " + json.dumps(data) + ";</script>", json.dumps(response))
        self.assertEqual(len(public.playlist("PL-test")), 2)
        self.assertEqual(json.loads(self.open.call_args.args[0].data)["continuation"], "only-token")

    def test_modern_playlist_identity_when_renderer_omits_id(self):
        model = {"playlistId": "PL-test", "metadata": {"contentMetadataViewModel": {"metadataRows": [
            {"metadataParts": [{"text": {"content": "1 video"}}, {"text": {"content": "7 views"}}]}
        ]}}}
        header = {"pageHeaderRenderer": {"content": {"pageHeaderViewModel": model}}}
        canonical = {"microformatDataRenderer": {"urlCanonical": "https://www.youtube.com/playlist?list=PL-test"}}
        for source in (dict(header=header), dict(metadata={"playlistMetadataRenderer": {"playlistId": "PL-test"}}),
                       dict(microformat=canonical)):
            self.respond(page([track()], playlist_id=None, **source))
            self.assertEqual(len(public.playlist("PL-test")), 1)
        self.respond(page([track(), track(2)], playlist_id=None, header=header),
                     page([track()], playlist_id="wrong", microformat=canonical),
                     page([track()], playlist_id=None))
        for _ in range(3):
            with self.assertRaisesRegex(ValueError, "Paste list"):
                public.playlist("PL-test")

    def test_bad_urls_never_requested(self):
        for url in ("https://youtube.com.invalid/?list=PL-test", "https://www.youtube.com/watch?v=test",
                    "https://youtube.com@localhost/?list=PL-test", "file:///playlist", "https://music.youtube.com/?list=a%26b"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                public.playlist(url)
        self.open.assert_not_called()

    def test_never_return_partial_wrong_or_unreadable_playlist(self):
        for html in [
            "", "var ytInitialData = {", page([]), page([track()], 2),
            page([track()], playlist_id="other"), page([track(2)]), page([track(), {"unexpected": {}}]),
            page([track()], header={"playlistHeaderRenderer": {"numVideosText": {"simpleText": "2"}}}),
            page([track(title={"simpleText": "x" * 513})]), page([track() | cursor()]),
            page([track(navigationEndpoint={"watchEndpoint": {"playlistId": "wrong"}})]),
            page([track()], alerts=[{"alertRenderer": {"type": "INFO"}}]),
            page([track(), cursor(path="https://other.invalid/")]), page([track(), cursor(token="")]),
        ]:
            with self.subTest(html=html[:80]), self.assertRaisesRegex(ValueError, "Paste list"):
                self.respond(html)
                public.playlist("PL-test")

    def test_an_incomplete_or_repeated_next_page_aborts_the_scan(self):
        for next_page in [continuation([]), continuation([track(2), cursor()]), '{"error":{}}']:
            with self.subTest(response=next_page), self.assertRaisesRegex(ValueError, "Paste list"):
                self.respond(page([track(), cursor()], 3), next_page)
                public.playlist("PL-test")

    def test_limits_redirects_and_network_failures(self):
        with patch.object(public, "_MAX_BYTES", 5), self.assertRaisesRegex(ValueError, "Paste list"):
            self.respond(page([track()]))
            public.playlist("PL-test")
        self.assertIsNone(public.google_api._NoRedirect().redirect_request())
        for failure in (HTTPError("https://example.invalid", 302, "private", {}, io.BytesIO()), TimeoutError()):
            self.open.side_effect = failure
            with self.assertRaisesRegex(ValueError, "Paste list") as raised:
                public.playlist("PL-test")
            self.assertNotIn("private", str(raised.exception))

    def test_stalled_dns_or_open_cannot_block_scan_or_queue_more_connections(self):
        resume = threading.Event()
        started = threading.Event()
        response = io.BytesIO(page([track(), cursor()], 2).encode())

        def stall(*args, **kwargs):
            started.set()
            resume.wait(3)
            return response

        self.open.side_effect = stall
        try:
            before = time.monotonic()
            with patch.object(public, "_PAGE_TIMEOUT", 0.1), self.assertRaisesRegex(ValueError, "Paste list"):
                public.playlist("PL-test")
            self.assertTrue(started.is_set())
            with self.assertRaisesRegex(ValueError, "Paste list"):
                public.playlist("PL-test")
            self.assertLess(time.monotonic() - before, 2)
        finally:
            resume.set()
        self.assertTrue(public._NETWORK.acquire(timeout=2))
        public._NETWORK.release()
        self.assertTrue(response.closed)
        self.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
