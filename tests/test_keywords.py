import unittest
from unittest.mock import patch

from keywords import _mandarin_reader, describe, duration_seconds, duration_match, normalize, romanize


class KeywordTests(unittest.TestCase):
    def test_mandarin_hints_preserve_original_title_and_need_language_evidence(self):
        reader = {"林海": "lin hai", "月光": "yue guang"}.__getitem__
        with patch("keywords._mandarin_reader", return_value=reader) as service:
            for track in ({"title": "林海《月光》"}, {"title": "月光", "artist": "林海", "language": "zh-Hant"}):
                song = describe(track)
                self.assertEqual((song["artist"], song["title"]), ("林海", "月光"))
                self.assertEqual(song["variants"][0], "林海 月光")
                self.assertIn("lin hai yue guang", song["variants"])
                self.assertIn("linhai yueguang", song["variants"])
            bilingual = describe({"title": "林海《月光 (Yuèguāng)》"})
            self.assertIn("lin hai yue guang", bilingual["variants"])
            self.assertNotIn("lin hai yue guang Yuèguāng", bilingual["variants"])
            service.reset_mock()
            for track in ({"title": "月光"}, {"title": "林海「月光」"},
                          {"title": "林海《月光》", "language": "ja"}, {"title": "あおい《月光》"}):
                self.assertNotIn("lin hai yue guang", describe(track)["variants"])
            service.assert_not_called()

    def test_system_icu_and_graceful_fallback(self):
        if _mandarin_reader() is not None:
            self.assertIn("lin hai yue guang", describe({"title": "林海《月光》"})["variants"])
        with patch("keywords._mandarin_reader", return_value=None):
            self.assertEqual(describe({"title": "林海《月光》"})["variants"][0], "林海 月光")

    def test_hangul_and_explicit_chinese_readings(self):
        for word, hint in [("하늘", "haneul"), ("달빛", "dalbit"), ("서울", "seoul"),
                           ("음악", "eumak"), ("국물", "gungmul"), ("봄날", "bomnal")]:
            self.assertEqual(romanize(word), hint)
        korean = describe({"title": "[MV] 하늘 '달빛 (Moonlight)' Official Video"})
        self.assertEqual(korean["artist"], "하늘")
        self.assertIn("하늘 Moonlight", korean["variants"])
        self.assertIn("haneul dalbit Moonlight", korean["variants"])
        mandarin = describe({"title": "林海《月光 (Yuèguāng)》官方MV"})
        self.assertEqual(mandarin["artist"], "林海")
        self.assertIn("林海 Yuèguāng", mandarin["variants"])
        self.assertIn("林海 月光", mandarin["variants"])
        self.assertEqual(romanize("月光"), "月光")
        self.assertEqual(describe({"title": "《月光》"})["title"], "月光")

    def test_multilingual_edition_and_position(self):
        for label, base, edition in [
            ("【翻唱】林海《月光》", "月光", "翻唱"),
            ("【歌ってみた】空「希望」", "希望", "歌ってみた"),
            ("가수 - 노래 (라이브)", "노래", "라이브"),
            ("가수 - 노래 (리믹스)", "노래", "리믹스"),
            ("林海《月光》伴奏", "月光", "伴奏"),
            ("[Cover] North - Harbor", "Harbor", "Cover"),
            ("North - Harbor (Inst.)", "Harbor", "Inst."),
            ("North - Harbor (Piano Instrumental)", "Harbor", "Piano Instrumental"),
        ]:
            song = describe({"title": label})
            self.assertEqual((song["base"], song["edition"]), (base, edition))

    def test_duration_formats_and_usable_comparisons(self):
        for value, expected in [(240, 240), ("5:09", 309), ("1:05:10", 3910),
                                ("PT3M7.8S", 188), ("120.52", 121), ("PT1H", 3600)]:
            self.assertEqual(duration_seconds(value), expected)
        for value in [None, False, 0, "Live", "3:60", "1:60:00", "PT", "-35", float("nan"), 10**100]:
            self.assertIsNone(duration_seconds(value))
        song = {"durationSeconds": 183}
        self.assertIsNone(duration_match(song, {}))
        self.assertTrue(duration_match(song, {"durationSeconds": "3:00"}))
        self.assertFalse(duration_match(song, {"durationSeconds": 198}))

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
