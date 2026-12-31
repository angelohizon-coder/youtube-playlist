"""No external traffic. Exercise ranking, bounded broadening and failure isolation."""
import threading
import unittest
from unittest.mock import patch

import discovery


def recording(title="Station", artist="Aki", album="Eastbound", **more):
    return dict(title=title, artist=artist, album=album, date="2020",
                url="https://musicbrainz.org/release/1", albumId="1", aliases=[], **more)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.catalog = self.enterContext(patch.object(discovery.catalogs, "search", return_value=[]))
        self.openverse = self.enterContext(patch.object(discovery.openverse, "search", return_value=[]))
        self.nyaa = self.enterContext(patch.object(discovery.releases, "lookup", return_value=[]))
        self.track = dict(title="Station (Official Audio)", artist="Aki", channel="Music Label")
        self.body = dict(track=self.track, source="all", query="Aki Station", quality="lossless")

    def search(self, **options):
        return discovery.discover(self.body | options)

    def test_sources_are_independent_and_do_not_receive_local_metadata(self):
        self.catalog.side_effect = lambda name, query: [recording()] if name == 'musicbrainz' else []
        self.nyaa.side_effect = ValueError("Nyaa timed out.")
        result = self.search(query="custom terms", track=self.track | {"path": "private", "aliases": ["Other"]})
        self.assertEqual(result["errors"], ["Nyaa timed out."])
        self.assertEqual(result["results"][0]["level"], "strong")
        self.assertEqual(result["searched"], ["custom terms"])
        self.nyaa.assert_called_once_with("custom terms", "lossless")
        self.assertCountEqual([a.args for a in self.catalog.call_args_list],
                              [(s, "custom terms") for s in ("musicbrainz", "archive")])
        self.openverse.assert_called_once_with("custom terms")

    def test_selected_provider_only_and_empty_is_not_an_error(self):
        result = self.search(source="nyaa")
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["results"], [])
        self.catalog.assert_not_called()
        self.nyaa.assert_called_once()
        self.nyaa.reset_mock()
        self.search(source="archive")
        self.catalog.assert_called_once_with("archive", "Aki Station")
        self.openverse.assert_not_called()
        self.nyaa.assert_not_called()

    def test_opt_in_alternate_search_stops_at_match_and_respects_source_and_privacy(self):
        self.catalog.side_effect = [[], [recording()]]
        result = self.search(source="musicbrainz", autoFallback=True,
                             track=self.track | {"path": "private", "aliases": ["Autumn"]})
        self.assertEqual(result["searched"], ["Aki Station", "Autumn Station"])
        self.assertEqual(result["results"][0]["level"], "strong")
        self.assertEqual([call.args for call in self.catalog.call_args_list],
                         [("musicbrainz", "Aki Station"), ("musicbrainz", "Autumn Station")])
        self.openverse.assert_not_called()
        self.nyaa.assert_not_called()

    def test_automatic_fallback_after_unrelated_results_is_bounded(self):
        self.catalog.return_value = [recording(artist="Unrelated")]
        result = self.search(source="archive", track=dict(title="달빛", artist="하늘"),
                             query="하늘 달빛", autoFallback=True)
        self.assertEqual(result["searched"][:2], ["하늘 달빛", "haneul dalbit"])
        self.assertLessEqual(len(result["searched"]), 3)
        self.catalog.side_effect = ValueError("Temporarily blocked")
        result = self.search(source="archive", autoFallback=True)
        self.assertEqual(result["searched"], ["Aki Station"])

    def test_duration_mismatch_never_seeds_extra_catalog_aliases(self):
        self.catalog.return_value = [recording(durationSeconds=20), recording(album="Coast", durationSeconds=185)]
        result = self.search(source="musicbrainz", track=self.track | {"durationSeconds": 182})
        self.assertEqual([r["level"] for r in result["results"]], ["strong", "weak"])
        self.assertEqual(result["results"][0]["durationSeconds"], 185)
        self.assertNotIn("Aki Eastbound", result["variants"])
        self.assertIn("length", result["results"][1]["reason"])


    def test_torrents_use_only_torrent_providers_and_keep_links_to_detail_pages(self):
        self.catalog.return_value = [recording() | dict(url="https://archive.org/details/artist", torrent=True,
                                                         albumId="", license="CC BY")]
        self.nyaa.return_value = [dict(title="Aki Station", url="https://nyaa.si/view/42")]
        results = self.search(source="torrents")["results"]
        self.catalog.assert_called_once_with("archive_torrents", "Aki Station")
        self.openverse.assert_not_called()
        self.nyaa.assert_called_once_with("Aki Station", "lossless")
        self.assertEqual([r["links"][0]["source"] for r in results], ["archive", "nyaa"])
        self.assertTrue(all(r["links"][0]["torrent"] for r in results))
        self.assertEqual(results[0]["links"][0]["license"], "CC BY")

    def test_free_music_skips_metadata_and_nyaa_and_keeps_working_sources(self):
        self.catalog.side_effect = ValueError("Internet Archive unavailable")
        self.openverse.return_value = [recording() | dict(url="https://openverse.org/audio/xyz/",
                                                           albumId="", license="CC0")]
        result = self.search(source="free")
        self.catalog.assert_called_once_with("archive", "Aki Station")
        self.nyaa.assert_not_called()
        self.assertEqual(result["errors"], ["Internet Archive unavailable"])
        self.assertEqual(result["results"][0]["links"][0]["source"], "openverse")
        self.assertEqual(result["results"][0]["links"][0]["license"], "CC0")

    def test_rank_version_artist_spelling_and_deduplicate_across_providers(self):
        self.catalog.side_effect = lambda name, *_: (
            [recording(artist="Other"), recording("Station (Live)"), recording("Staton"),
             recording("Station 2"), recording(), recording()]
            if name == "musicbrainz" else [recording() | {"url": "https://archive.org/details/Station","albumId":""}])
        self.nyaa.return_value = [dict(title="Aki - Eastbound [FLAC]", url="https://nyaa.si/view/1")]
        rows = self.search()["results"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["level"], "strong")
        self.assertEqual([link["source"] for link in rows[0]["links"]], ["archive", "musicbrainz"])
        self.assertTrue(all(row["reason"] for row in rows))
        levels = {(r["artist"], r["title"]):r["level"] for r in rows}
        self.assertEqual(levels["Aki", "Station (Live)"], "possible")
        self.assertEqual(levels["Other", "Station"], "weak")
        self.assertEqual(levels["Aki", "Staton"], "possible")
        self.assertEqual(levels["Aki", "Station 2"], "weak")
        self.assertEqual(levels["", "Aki - Eastbound [FLAC]"], "possible")

    def test_album_and_alternate_query_evidence_is_scoped_to_matches(self):
        self.catalog.return_value = [recording(artist="Else", album="Ignore"),
                                     recording("駅") | {"aliases": ["Station"]}]
        result = self.search(source="musicbrainz", broaden=True)
        self.assertIn("Aki Eastbound", result["searched"])
        self.assertIn("Aki 駅", result["searched"])
        self.assertNotIn("Else Ignore", result["variants"])
        self.assertEqual(result["results"][0]["level"], "possible")
        self.assertEqual(len(result["results"]), 2)
        self.assertLessEqual(len(result["searched"]), 3)
        self.nyaa.assert_not_called()

    def test_alternate_title_is_used_across_providers(self):
        self.catalog.side_effect = lambda name, *_: (
            [recording() | {"aliases": ["Eki"]}] if name == "musicbrainz" else [recording("Eki")])
        self.nyaa.return_value = [dict(title="Aki Eki", url="https://nyaa.si/view/3")]
        self.assertEqual([r["level"] for r in self.search()["results"]], ["strong", "possible", "possible"])

    def test_extra_terms_keep_edition_and_do_not_retry_broken_source(self):
        self.nyaa.side_effect = ValueError("Could not reach Nyaa.")
        result = self.search(track=dict(title="Station (Live)", artist="Aki", album="Eastbound"),
                             query="Aki Station Live", broaden=True)
        self.assertEqual(result["searched"], ["Aki Station Live", "Aki Station", "Aki Eastbound"])
        self.nyaa.assert_called_once()
        self.openverse.assert_called_once_with("Aki Station Live")
        self.assertEqual(len(result["errors"]), 1)

    def test_artist_aliases_kana_reordering_and_version_do_not_become_strong(self):
        for track, title in [
            (dict(title="Station", artist="秋", aliases=["Aki"]), "Station"),
            (dict(title="ひかり", artist="Aki"), "Hikari"),
            (dict(title="ひかり (Light)", artist="Aki"), "Light"),
            (dict(title="Red Blue", artist="Aki"), "Blue Red"),
            (dict(title="Station (Live)", artist="Aki"), "Station"),
            (dict(title="Station"), "Station"),
        ]:
            with self.subTest(track=track):
                self.catalog.return_value = [recording(title)]
                results = self.search(track=track, source="musicbrainz")["results"]
                self.assertEqual(results[0]["level"], "possible")

    def test_reject_invalid_input_before_any_search(self):
        for bad in [dict(query=" "), dict(source="else"), dict(source="itunes"), dict(quality="HD"),
                    dict(track=None), dict(track={"title": "A", "aliases": ["x"] * 9})]:
            with self.assertRaises(ValueError):
                self.search(**bad)
        self.catalog.assert_not_called()
        self.openverse.assert_not_called()
        self.nyaa.assert_not_called()

    def test_slow_provider_does_not_block_other_results(self):
        release = threading.Event()
        self.nyaa.side_effect = lambda *_: release.wait(1)
        self.catalog.return_value = [recording()]
        try:
            with patch.object(discovery, "_TIMEOUT", 0.2):
                result = self.search()
                self.assertEqual(result["results"][0]["level"], "strong")
                self.assertIn("Nyaa timed out", result["errors"][0])
                self.assertIn("earlier request", self.search(source="nyaa")["errors"][0])
        finally:
            release.set()
            with discovery._BUSY["nyaa"]:
                pass


if __name__ == "__main__":
    unittest.main()
