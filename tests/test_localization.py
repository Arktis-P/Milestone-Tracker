import unittest

from app.localization import auto_localize_name_ex


class TestLocalizationStrengthening(unittest.TestCase):
    def test_single_initial_does_not_transliterate_letter_to_hangul(self):
        ko, origin, src = auto_localize_name_ex("player", "K. Garwood")
        self.assertEqual(src, "ootp_ref")
        self.assertTrue(ko.startswith("K. "), f"Expected 'K. ...', got {ko!r}")
        self.assertNotIn("케이", ko)

        ko2, _, src2 = auto_localize_name_ex("player", "A. Rodriguez")
        self.assertEqual(src2, "ootp_ref")
        self.assertTrue(ko2.startswith("A. "), f"Expected 'A. ...', got {ko2!r}")

    def test_double_initial_names_are_preserved(self):
        ko1, _, src1 = auto_localize_name_ex("player", "A.J. Block")
        self.assertEqual(src1, "ootp_ref")
        self.assertTrue(ko1.startswith("A.J. "), f"Got {ko1!r}")

        ko2, _, src2 = auto_localize_name_ex("player", "AJ Colarusso")
        self.assertEqual(src2, "ootp_ref")
        self.assertTrue(ko2.startswith("AJ "), f"Got {ko2!r}")

    def test_caret_marker_is_normalized(self):
        ko1, _, src1 = auto_localize_name_ex("player", "Carson^ Robinson")
        self.assertIn(src1, ("curated", "ootp_ref"))
        self.assertNotIn("^", ko1)
        self.assertTrue(bool(ko1))

        ko2, _, src2 = auto_localize_name_ex("player", "Devin^ Lee")
        self.assertEqual(src2, "curated")
        self.assertEqual(ko2, "데빈 리")

    def test_added_expansion_teams_are_curated(self):
        ko, origin, src = auto_localize_name_ex("team", "Seoul Yukies")
        self.assertEqual(src, "curated")
        self.assertEqual(origin, "team")
        self.assertEqual(ko, "서울 유키스")


if __name__ == "__main__":
    unittest.main()
