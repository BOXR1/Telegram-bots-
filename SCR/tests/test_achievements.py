"""اختبارات نظام الإنجازات."""
import unittest

from SCR.core.achievements import ACHIEVEMENTS, format_achievement


class TestAchievements(unittest.TestCase):
    def test_codes_have_meta(self):
        for code, meta in ACHIEVEMENTS.items():
            self.assertIn("emoji", meta)
            self.assertIn("title", meta)
            self.assertIn("desc", meta)
            self.assertTrue(meta["title"])

    def test_format_known(self):
        s = format_achievement("first_win")
        self.assertIn("🥇", s)
        self.assertIn("أول فوز", s)

    def test_format_unknown(self):
        self.assertIsNone(format_achievement("nonexistent_xyz"))


if __name__ == "__main__":
    unittest.main()
