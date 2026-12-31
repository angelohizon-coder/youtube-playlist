import unittest

from keywords import describe, normalize, romanize


class KeywordTests(unittest.TestCase):
    def test_layered_labels_artist_and_album(self):
        song = describe({"title": "Yuzu Moon - Sunroom (Live) [Official MV] [HD]",
                         "album": "Evening", "channel": "Upload Station"})
        self.assertEqual((song["artist"], song["title"], song["base"], song["edition"]),
                         ("Yuzu Moon", "Sunroom (Live)", "Sunroom", "Live"))
        self.assertEqual(song["variants"][:3],
                         ["Yuzu Moon Sunroom Live", "Yuzu Moon Sunroom", "Yuzu Moon Evening"])
        self.assertIn("Sunroom", song["variants"])
        self.assertIn("Yuzu Moon", song["variants"])
        self.assertNotIn("Upload Station", " ".join(song["variants"]))

    def test_japanese_title_with_context_preserves_original_and_kana_spelling(self):
        song = describe({"title": "YOASOBI「アイドル」Official Music Video【推しの子】"})
        self.assertEqual((song["artist"], song["title"]), ("YOASOBI", "アイドル"))
        self.assertEqual(song["variants"][0], "YOASOBI アイドル")
        self.assertIn("YOASOBI aidoru", song["variants"])
        self.assertIn("推しの子", song["variants"])
        self.assertIn("YOASOBI 推しの子", song["variants"])
        self.assertNotRegex(" ".join(song["variants"]), r"(?i)\b(?:op|idol|opening|official)\b")

    def test_supplied_series_and_theme_searches(self):
        for title, context in [
            ("Aki - Station | Night Train OP 2", "Night Train OP 2"),
            ("Aki - Station [Night Train Ending]", "Night Train Ending"),
            ("Night Train ED3 | Aki - Station", "Night Train ED3"),
            ("Aki - Station (TVアニメ『星空』OPテーマ)", "TVアニメ 星空 OPテーマ"),
        ]:
            with self.subTest(title=title):
                song = describe({"title": title})
                self.assertEqual(song["variants"][0], "Aki Station")
                self.assertIn(context, song["variants"])

    def test_explicit_names_and_artist_channels(self):
        for track, expected in [
            ({"artist": "Sun", "title": "Sunrise"}, "Sun Sunrise"),
            ({"artist": "Sun", "title": "Sun - Sunrise"}, "Sun Sunrise"),
            ({"artist": "Sun", "title": "Sunrise - Sun"}, "Sun Sunrise"),
            ({"channel": "Sun - Topic", "title": "Sunrise"}, "Sun Sunrise"),
            ({"channel": "SunVEVO", "title": "Sunrise"}, "Sun Sunrise"),
            ({"channel": "Sun Official Artist Channel", "title": "Sunrise"}, "Sun Sunrise"),
            ({"channel": "Music Uploads", "title": "Sunrise"}, "Sunrise"),
        ]:
            with self.subTest(track=track):
                self.assertEqual(describe(track)["variants"][0], expected)
        self.assertIn("North Harbor", describe({"channel": "North", "title": "Harbor"})["variants"])

    def test_meaningful_editions_survive_cleanup(self):
        for edition in ("Live at Dawn", "Echo Remix", "TV Size", "Instrumental", "Acoustic",
                        "Cover", "feat. Gale", "Karaoke", "2018 Remastered", "Piano Version",
                        "2018 Remaster"):
            with self.subTest(edition=edition):
                song = describe({"title": f"North - Pier ({edition}) [Lyrics] [4K]"})
                self.assertEqual(song["edition"], edition)
                self.assertEqual(song["variants"][:2], [f"North Pier {edition}", "North Pier"])
        song = describe({"title": "North - Pier - Live"})
        self.assertEqual((song["artist"], song["base"], song["edition"]), ("North", "Pier", "Live"))
        song = describe({"title": "North - Pier (feat. Gale) [Live]"})
        self.assertEqual(song["edition"], "feat. Gale Live")
        self.assertIn("North Pier", describe({"title": "North feat. Gale - Pier"})["variants"])

    def test_ordinary_song_and_artist_names_are_not_context(self):
        for label in ("North - Happy Ending", "North - Live Forever", "Ed North - Station"):
            with self.subTest(title=label):
                song = describe({"title": label})
                self.assertEqual((song["artist"], song["base"]), tuple(label.split(" - ")))
                self.assertEqual(song["edition"], "")

    def test_bilingual_titles_and_supplied_aliases(self):
        song = describe({"artist": "North", "title": "ひかり (Light)", "titleAliases": ["Beacon"]})
        for suggestion in ("North ひかり", "North Light", "North Beacon"):
            self.assertIn(suggestion, song["variants"])
        aliases = [f"Artist {i}" for i in range(8)]
        song = describe({"artist": "North", "title": "Pier"}, aliases)
        for alias in aliases:
            self.assertIn(alias + " Pier", song["variants"])
        self.assertEqual(song, describe({"artist": "North", "title": "Pier", "artistAliases": aliases}))

    def test_variants_are_nonempty_unique_and_bounded(self):
        song = describe({"artist": "Yuzu", "title": "Z" * 512, "artistAliases": ["YUZU", "yuzu"]})
        queries = song["variants"]
        self.assertEqual(len(queries), len(set(q.casefold() for q in queries)))
        self.assertTrue(all(0 < len(q) <= 512 for q in queries))
        self.assertEqual(describe({"title": ""})["variants"], [])

    def test_romanization_and_normalization(self):
        self.assertEqual(romanize("ｷｬｯﾄ・スーパー"), "kyatto・suupaa")
        self.assertEqual(romanize("ひかり きょう 東京"), "hikari kyou 東京")
        self.assertEqual(romanize("Latin 2025"), "Latin 2025")
        self.assertEqual(normalize("Ｃａｆｅ́ — 旅_がっこう"), "cafe 旅 がっこう")
        self.assertNotEqual(normalize("か"), normalize("が"))


if __name__ == "__main__":
    unittest.main()
