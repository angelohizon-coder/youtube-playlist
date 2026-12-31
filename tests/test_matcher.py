import unittest

from matcher import match_tracks


def inventory(*names):
    return [{"id": str(i), "name": name, "path": f"Music/{name}"}
            for i, name in enumerate(names)]


def compare(title, *files, **details):
    return match_tracks([{"title": title, **details}], inventory(*files))[0]


class MatcherTests(unittest.TestCase):
    def test_multi_disc_organized_names_are_recognized_on_rescan(self):
        for prefix in ("2-03", "Disc 2", "03", "11-111"):
            name = f"{prefix} - North - Harbor.m4a"
            self.assertEqual(compare("Harbor", name, artist="North")["status"], "found")
        self.assertNotEqual(compare("Harbor", "1999 - Harbor.m4a")["status"], "found")

    def test_user_workflow_preserves_playlist_order_and_repetitions(self):
        tracks = [
            {"title": "Artist A - One Day (Official Music Video)"},
            {"title": "Artist B - Memories (Lyrics)"},
            {"title": "Artist C - Sunrise"},
            {"title": "Artist D - Forever"},
            {"title": "Artist E - Home"},
            {"title": "Artist F - Ocean (Live)"},
            {"title": "Artist C - Sunrise"},
        ]
        files = inventory("01. artist_a - one day.mp3", "Memories - Artist B.flac",
                          "Sunrise.m4a", "Artist E - Home.ogg", "Artist E - Home.wav",
                          "Artist F - Ocean.mp3")
        results = match_tracks(iter(tracks), iter(files))
        self.assertEqual([r["status"] for r in results],
                         ["found", "found", "review", "missing", "duplicate", "review", "review"])
        self.assertIs(results[1]["candidates"][0], files[1])
        self.assertEqual(results[4]["candidates"], files[3:5])
        self.assertTrue(all(r["reason"] for r in results))

    def test_matching_video_id_has_priority_over_title(self):
        for fmt in ["old name [{}].flac", "old name-{}.ogg", "{}.webm"]:
            with self.subTest(fmt=fmt):
                video_id = "Aa_Bc-12345"
                files = inventory(fmt.format(video_id), "Bright Shore.mp3")
                row = match_tracks([{"title": "Bright Shore", "videoId": video_id}], files)[0]
                self.assertEqual(row["status"], "found")
                self.assertEqual(row["candidates"], [files[0]])

    def test_video_id_case_and_boundaries(self):
        for wrong in ["AA_Bc-12345", "xAa_Bc-12345", "Aa_Bc-12345x"]:
            with self.subTest(wrong=wrong):
                row = compare("Bright Shore", f"Archive [{wrong}].opus", videoId="Aa_Bc-12345")
                self.assertEqual(row["status"], "missing")

    def test_conflicting_video_id_preserves_title_evidence_only_for_review(self):
        title = "North - Harbor"
        file = "North - Harbor (Official Audio) [aA_b4567wxt].mp3"
        for tracks in [
            [{"title": title, "videoId": "xX_yy-45678"}],
            [{"title": title, "videoId": "xX_yy-45678"},
             {"title": title, "videoId": "aA_b4567wxt"}],
        ]:
            self.assertEqual(match_tracks(tracks, inventory(file))[0]["status"], "review")

    def test_plain_number_ambiguous_boundary_and_accent_need_review(self):
        for title, name in [
            ("Harbor", "10 Harbor.ogg"), ("AB - CD", "A - BCD.flac"),
            ("Sunrise", "Sunrise - Live.mp3"), ("Café", "Cafe.wav"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(compare(title, name)["status"], "review")
        self.assertEqual(compare("Sunrise", "Sunrise.mp3", artist="Sun")["status"], "review")

    def test_unavailable_or_deleted_items_do_not_count_as_missing(self):
        tracks = [{"title": "Private video"}, {"title": "[Deleted video]"},
                  {"title": "Known title", "unavailable": True}, {"title": ""}]
        for row in match_tracks(tracks, inventory("Known title.mp3")):
            self.assertEqual(row["status"], "unavailable")
            self.assertEqual(row["candidates"], [])

    def test_same_drive_id_is_counted_once(self):
        files = inventory("Orion - Blue.mp3")
        row = match_tracks([{"title": "Orion - Blue"}], files + files)[0]
        self.assertEqual(row["status"], "found")

    def test_match_complete_unicode_names_in_both_orders(self):
        fixtures = [
            ("青空「星屑」(Official MV)", "星屑 - 青空.flac"),
            ("夜空／朝日", "朝日 - 夜空.mp3"),
            ("Ｄｒｅａｍ – Café [Lyrics] [HD]", "02 Cafe\u0301 - Dream.ogg"),
            ("South — Shore featuring Gale", "shore ft. Gale - South.aac"),
            ("붉은 달 - 항해", "항해 - 붉은 달.m4a"),
        ]
        for title, file in fixtures:
            with self.subTest(file=file):
                self.assertEqual(compare(title, file)["status"], "found")

    def test_topic_channel_and_manual_artist(self):
        self.assertEqual(compare("Sunset", "North - Sunset.mp3",
                                 channel="North - Topic")["status"], "found")
        self.assertEqual(compare("Sunset", "Sunset - North.mp3", artist="North")["status"],
                         "found")
        self.assertEqual(compare("North - Sunset", "Sunset - North.mp3",
                                 channel="Upload Station")["status"], "found")

    def test_artist_or_edition_evidence_is_insufficient(self):
        for title, file in [
            ("North - Pier", "Pier.mp3"), ("North - Pier", "South - Pier.mp3"),
            ("North - Pier", "North - Pier (Echo Remix).mp3"),
            ("North - Pier (Live at Sunrise)", "North - Pier.mp3"),
            ("North - Pier", "North - Pier (Instrumental).mp3"),
            ("North - Pier (feat. Bay)", "North - Pier.mp3"),
            ("North - Pier", "North - Pier (Acoustic).mp3"),
        ]:
            with self.subTest(title=title, file=file):
                self.assertEqual(compare(title, file)["status"], "review")

    def test_title_collision_does_not_count_as_duplicate(self):
        row = compare("Twilight", "South - Twilight.mp3", "North - Twilight.mp3")
        self.assertEqual(row["status"], "review")
        self.assertEqual(len(row["candidates"]), 2)
        row = compare("Twilight", "South - Twilight.mp3", "North - Twilight.mp3", artist="North")
        self.assertEqual(row["status"], "found")
        self.assertEqual(row["candidates"][0]["id"], "1")

    def test_no_false_positive_for_artist_alone(self):
        row = compare("Incredible Ensemble - Dusk", "Incredible Ensemble - Dawn.mp3")
        self.assertEqual(row["status"], "missing")
        self.assertEqual(compare("North - Live Forever", "North - Today.flac")["status"], "missing")

    def test_near_spelling_needs_review_and_numbered_sequels_stay_distinct(self):
        self.assertEqual(compare("North - Sunrise", "North - Sunrize.mp3")["status"], "review")
        self.assertEqual(compare("North - Sunrise 2", "North - Sunrise 1.mp3")["status"], "missing")

    def test_weak_candidate_list_is_bounded(self):
        row = compare("Interlude", *(f"{n} Band - Interlude.ogg" for n in range(20)))
        self.assertEqual(row["status"], "review")
        self.assertEqual(len(row["candidates"]), 5)

    def test_flexible_matches_remain_review_only(self):
        for title, name in [
            ("North - Bright Lights", "North - Lights Bright.flac"),
            ("North - Bright Lights", "lights north bright.mp3"),
            ("North - ひかり", "North - Hikari.ogg"),
            ("North - Hikari", "North - ひかり.ogg"),
            ("North - アイドル (Idol)", "North - Idol.flac"),
            ("North - Summer", "North - 夏 (Summer).m4a"),
            ("North - Pier (TV Size)", "North - Pier.mp3"),
            ("North - Pier | Blue Water OP 2", "North - Pier.mp3"),
        ]:
            with self.subTest(title=title, file=name):
                self.assertEqual(compare(title, name)["status"], "review")

    def test_supplied_alias_can_outrank_a_common_title(self):
        files = [f"Band {i} - Song.mp3" for i in range(8)] + ["Other Name - Song.flac"]
        result = compare("Song", *files, artist="Original", artistAliases=["Other Name"])
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["candidates"][0]["name"], "Other Name - Song.flac")
        self.assertEqual(len(result["candidates"]), 5)
        self.assertEqual(compare("Pier", "North - Harbor.mp3", artist="North",
                                 titleAliases=["Harbor"])["status"], "review")
        row = compare("Song (Live)", "Other Name - Song.mp3", "Other Name - Song (Live).mp3",
                      artist="Original", artistAliases=["Other Name"])
        self.assertEqual(row["status"], "review")
        self.assertEqual(row["candidates"][0]["name"], "Other Name - Song (Live).mp3")

    def test_empty_library_and_empty_playlist(self):
        self.assertEqual(match_tracks([], []), [])
        self.assertEqual(compare("Skyline")["status"], "missing")

    def test_supplied_tag_evidence_and_duration_conflicts(self):
        track = dict(title="Harbor", artist="North", durationSeconds=180)
        files = inventory("0001.flac", "North - Harbor.mp3")
        files[0].update(tags={"artist": "North", "title": "Harbor"}, durationSeconds=182)
        files[1]["durationSeconds"] = 216
        row, = match_tracks([track], files)
        self.assertEqual((row["status"], row["candidates"]), ("found", [files[0]]))
        row, = match_tracks([track], files[1:])
        self.assertEqual(row["status"], "review")
        self.assertIn("length", row["reason"])
        files[1].update(durationSeconds=180, tags={"artist": "North", "title": "Harbor (Cover)"})
        self.assertEqual(match_tracks([track], files[1:])[0]["status"], "review")
        self.assertEqual(match_tracks([track], files[1:], exact_only=True)[0]["status"], "missing")
        files[0].update(tags={"purl": "https://music.youtube.com/watch?v=Aa_Bc-12345"})
        identified = match_tracks([dict(track, videoId="Aa_Bc-12345")], files[:1])[0]
        self.assertEqual(identified["status"], "found")

    def test_alternate_spellings_and_edition_flags_do_not_auto_confirm(self):
        for title, filename in [("가수 - 노래", "Gasu - Norae.flac"),
                                ("林海《月光 (Yuèguāng)》", "林海 - Yueguang.flac"),
                                ("【翻唱】林海《月光》", "林海 - 月光.flac"),
                                ("North - Harbor", "[Cover] North - Harbor.flac")]:
            with self.subTest(title=title):
                self.assertEqual(compare(title, filename)["status"], "review")


if __name__ == "__main__":
    unittest.main()
