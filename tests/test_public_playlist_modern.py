"""Synthetic public playlist layouts. Only the mocked metadata endpoints may be read."""
import io
import json
import unittest
from unittest.mock import patch

import public_playlist as public


PLAYLIST = "PL-sample"
PAGE = "https://www.youtube.com/playlist?list=" + PLAYLIST
BROWSE = "/youtubei/v1/browse"
FIRST, SECOND = "first000001", "other000002"


def metadata(*values):
    return {"contentMetadataViewModel": {"metadataRows": [
        {"metadataParts": [{"text": {"content": value}}]} for value in values
    ]}}


def video(key=FIRST, title="First", channel="North - Topic", **extra):
    model = {"title": {"content": title}, "metadata": metadata(channel, "12 views")}
    badge = {"thumbnailBadgeViewModel": {"text": "3:07"}}
    overlay = {"thumbnailBottomOverlayViewModel": {"badges": [badge]}}
    return {"lockupViewModel": {
        "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "contentId": key,
        "metadata": {"lockupMetadataViewModel": model},
        "contentImage": {"thumbnailViewModel": {"overlays": [overlay], "image": {
            "sources": [{"url": "https://example.invalid/never-fetch.jpg"}]}}},
        **extra,
    }}


def deleted(number):
    return {"playlistVideoRenderer": {
        "index": {"simpleText": str(number)}, "title": {"simpleText": "[Deleted video]"},
        "isPlayable": False,
    }}


def cursor(token="videos-next", **extra):
    command = {"continuationCommand": {"token": token}, **extra}
    return {"continuationItemViewModel": {"continuationCommand": {"innertubeCommand": command}}}


def path(url):
    return {"commandMetadata": {"webCommandMetadata": {"apiUrl": url}}}


def executor(*commands, **extra):
    return {"continuationItemRenderer": {"continuationEndpoint": {
        "commandExecutorCommand": {"commands": [*commands, {"playlistVotingRefreshPopupCommand": {}}]},
        **extra,
    }}}


def page(rows, count=1, *, playlist=PLAYLIST, other=None, legacy=False):
    header = {"pageHeaderRenderer": {"content": {"pageHeaderViewModel": {
        "metadata": metadata("1 video" if count == 1 else f"{count} videos", "9,999 views"),
    }}}}
    if legacy:
        rows = [{"playlistVideoListRenderer": {"playlistId": playlist, "contents": rows}}]
        header = {"playlistHeaderRenderer": {"numVideosText": {"simpleText": str(count)}}}
    sections = [{"itemSectionRenderer": {"contents": rows}}]
    if other is not None:
        sections.append({"itemSectionRenderer": {"contents": other}})
    # The sibling token is for the surrounding section, not the playlist's videos.
    sections.append(cursor("unrelated-section"))
    content = {"sectionListRenderer": {"contents": sections}}
    tabs = [{"tabRenderer": {"selected": True, "content": content}}]
    data = {"contents": {"twoColumnBrowseResultsRenderer": {"tabs": tabs}}, "header": header,
            "microformat": {"microformatDataRenderer": {
                "urlCanonical": "https://www.youtube.com/playlist?list=" + playlist}}}
    return ('<script>ytcfg.set({"INNERTUBE_CLIENT_VERSION":"2.20260914.00.00"});</script>'
            '<script>var ytInitialData = ' + json.dumps(data) + ';</script>')


def continuation(*rows):
    action = {"appendContinuationItemsAction": {"continuationItems": list(rows)}}
    return json.dumps({"onResponseReceivedActions": [action]})


class ModernPlaylistTests(unittest.TestCase):
    def setUp(self):
        self.open = self.enterContext(patch.object(public, "build_opener")).return_value.open

    def respond(self, *pages):
        self.open.reset_mock()
        self.open.side_effect = [io.BytesIO(body.encode()) for body in pages]

    def test_direct_lockup_preserves_title_channel_and_duration_and_ignores_outer_cursor(self):
        self.respond(page([video(title="青空")]))
        track, = public.playlist(PAGE)
        self.assertEqual(track, dict(videoId=FIRST, title="青空", artist="North", channel="North - Topic",
                                     durationSeconds=187, unavailable=False))
        self.open.assert_called_once()

    def test_pages_only_through_inner_tokens_and_preserves_order_duplicates_and_deleted_rows(self):
        self.respond(page([video(), cursor()], 4),
                     continuation(video(SECOND, "Second", "Channel"), deleted(3), cursor("third-page")),
                     continuation(video()))
        tracks = public.playlist("https://music.youtube.com/playlist?list=PL-sample&si=private")
        self.assertEqual([track["videoId"] for track in tracks], [FIRST, SECOND, "", FIRST])
        self.assertEqual([track["unavailable"] for track in tracks], [False, False, True, False])
        self.assertEqual(tracks[0], tracks[-1])
        self.assertEqual(tracks[1]["title"], "Second")
        self.assertEqual(tracks[1]["artist"], "")
        first, *following = [call.args[0] for call in self.open.call_args_list]
        self.assertEqual((first.get_method(), first.full_url), ("GET", PAGE + "&hl=en"))
        self.assertEqual([json.loads(req.data)["continuation"] for req in following],
                         ["videos-next", "third-page"])
        for req in following:
            self.assertEqual((req.get_method(), req.full_url), ("POST", "https://www.youtube.com" + BROWSE))
            self.assertNotIn(b"private", req.data)
        for req in (first, *following):
            self.assertFalse(req.has_header("Authorization") or req.has_header("Cookie"))

    def test_modern_unplayable_card_preserves_title_and_position(self):
        self.respond(page([video(isPlayable=False), video(SECOND, "Second")], 2))
        tracks = public.playlist(PAGE)
        self.assertEqual([(row["title"], row["unavailable"]) for row in tracks],
                         [("First", True), ("Second", False)])

    def test_legacy_executor_token_and_numeric_count(self):
        command = {**path(BROWSE), "continuationCommand": {"token": "nested"}}
        self.respond(page([deleted(1), executor(command)], 2, legacy=True), continuation(video()))
        tracks = public.playlist(PAGE)
        self.assertEqual([track["videoId"] for track in tracks], ["", FIRST])
        self.assertEqual(json.loads(self.open.call_args.args[0].data)["continuation"], "nested")
        self.respond(page([deleted(1), executor(command)], 3, legacy=True), continuation(video()))
        with self.assertRaises(ValueError):
            public.playlist(PAGE)

    def test_rich_reel_and_unavailable_legacy_row_stay_in_position(self):
        short = {"richItemRenderer": {"content": {"reelItemRenderer": {
            "videoId": SECOND, "headline": {"simpleText": "Stage clip"},
        }}}}
        self.respond(page([video(), short, deleted(3)], 3))
        tracks = public.playlist(PAGE)
        self.assertEqual([row["title"] for row in tracks], ["First", "Stage clip", "[Deleted video]"])
        self.assertEqual([row["unavailable"] for row in tracks], [False, False, True])
        self.open.assert_called_once()

    def test_rejects_competing_or_unsafe_commands_before_pagination(self):
        other = "https://example.invalid/never-fetch"
        command = {**path(BROWSE), "continuationCommand": {"token": "nested"}}
        for bad in [cursor(""), cursor(**path(other)), cursor() | executor(command),
                    executor(command, {**command, "continuationCommand": {"token": "other"}}),
                    executor(command, continuationCommand={"token": "direct"}),
                    executor(command, **path(other)), executor({**command, **path(other)})]:
            with self.subTest(bad=bad):
                self.respond(page([video(), bad], 2))
                with self.assertRaises(ValueError):
                    public.playlist(PAGE)
                self.open.assert_called_once()

    def test_repeated_inner_cursor_cannot_return_a_partial_list(self):
        self.respond(page([video(), cursor()], 3), continuation(video(SECOND), cursor()))
        with self.assertRaises(ValueError):
            public.playlist(PAGE)
        self.assertEqual(self.open.call_count, 2)

    def test_rejects_wrong_identity_ambiguous_sections_unknown_rows_and_wrong_count(self):
        wrong = {"commandContext": {"onTap": {"innertubeCommand": {
            "watchEndpoint": {"videoId": FIRST, "playlistId": "PL-other"}}}}}
        cases = {
            "wrong page": page([video()], playlist="PL-other"),
            "wrong row": page([video(rendererContext=wrong)]),
            "conflicting video ID": page([video(SECOND, rendererContext={"commandContext": {
                "onTap": {"innertubeCommand": {"watchEndpoint": {"videoId": FIRST}}}}})]),
            "multiple video sections": page([video()], other=[video(SECOND)]),
            "competing layouts": page([video()], other=[{"playlistVideoListRenderer": {
                "playlistId": PLAYLIST, "contents": [deleted(1)]}}]),
            "unexpected row": page([video(), {"unknown": {}}]),
            "wrong content type": page([video(contentType="LOCKUP_CONTENT_TYPE_PLAYLIST")]),
            "cursor before final video": page([video(), cursor(), video(SECOND)], 2),
            "missing video": page([video()], 2),
            "extra video": page([video(), video(SECOND)]),
        }
        for scenario, html in cases.items():
            with self.subTest(scenario=scenario):
                self.respond(html)
                with self.assertRaises(ValueError):
                    public.playlist(PAGE)
                self.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
