"""اختبارات نظام XP والمستويات."""
import unittest

from SCR.core.xp import level_from_xp, xp_needed_for_next_level, XP_PER_WIN


class TestXP(unittest.TestCase):
    def test_level_zero(self):
        self.assertEqual(level_from_xp(0), 1)
        self.assertEqual(level_from_xp(-5), 1)

    def test_level_thresholds(self):
        # المستوى 1 ← يحتاج 100 XP لرفع المستوى
        self.assertEqual(level_from_xp(99), 1)
        self.assertEqual(level_from_xp(100), 2)
        self.assertEqual(level_from_xp(299), 2)  # 100+200=300 للمستوى 3
        self.assertEqual(level_from_xp(300), 3)

    def test_xp_needed_positive(self):
        self.assertGreater(xp_needed_for_next_level(0), 0)
        self.assertGreater(xp_needed_for_next_level(50), 0)

    def test_xp_per_win_has_default(self):
        self.assertIn("default", XP_PER_WIN)
        self.assertGreater(XP_PER_WIN["default"], 0)


if __name__ == "__main__":
    unittest.main()
