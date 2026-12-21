"""اختبارات وحدة بسيطة للوظائف الأساسية والمنطق المستقر."""
from __future__ import annotations

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestHelpers(unittest.TestCase):
    def test_is_group_chat_true(self):
        from SCR.utils.helpers import is_group_chat
        self.assertTrue(is_group_chat(chat_id=-1001234567890, user_id=12345))

    def test_is_group_chat_false_in_private(self):
        from SCR.utils.helpers import is_group_chat
        self.assertFalse(is_group_chat(chat_id=12345, user_id=12345))

    def test_create_user_mention_basic(self):
        from SCR.utils.helpers import create_user_mention
        result = create_user_mention("Ali", 7777)
        self.assertIn("tg://user?id=7777", result)
        self.assertIn("Ali", result)

    def test_create_user_mention_none_name(self):
        from SCR.utils.helpers import create_user_mention
        result = create_user_mention(None, 7777)
        self.assertIn("7777", result)

    def test_get_game_name_arabic_known(self):
        from SCR.utils.helpers import get_game_name_arabic
        self.assertIn("إكس أو", get_game_name_arabic("tictactoe"))
        self.assertIn("المبارزة", get_game_name_arabic("duel"))

    def test_get_game_name_arabic_unknown(self):
        from SCR.utils.helpers import get_game_name_arabic
        self.assertEqual(get_game_name_arabic("unknown_game"), "unknown_game")

    def test_ai_supported_games(self):
        from SCR.utils.helpers import AI_SUPPORTED_GAMES
        self.assertIn("duel", AI_SUPPORTED_GAMES)
        self.assertIn("tictactoe", AI_SUPPORTED_GAMES)
        self.assertIn("rps", AI_SUPPORTED_GAMES)
        self.assertIn("mahabis", AI_SUPPORTED_GAMES)

    def test_is_group_chat_aliased_in_common(self):
        """is_group_chat يجب أن يكون متاحاً من SCR.games.common كـ re-export."""
        from SCR.games.common import is_group_chat as alias
        from SCR.utils.helpers import is_group_chat as original
        self.assertIs(alias, original)


class TestModels(unittest.TestCase):
    def test_game_session_to_from_dict_roundtrip(self):
        from SCR.models import GameSession
        s = GameSession(session_id="abc", game="duel", player_id=1, chat_id=2, answer=42)
        d = s.to_dict()
        s2 = GameSession.from_dict("abc", d)
        self.assertEqual(s2.player_id, 1)
        self.assertEqual(s2.answer, 42)
        self.assertEqual(s2.game, "duel")

    def test_game_session_extra_fields_preserved(self):
        from SCR.models import GameSession
        s = GameSession.from_dict("xyz", {"game": "rps", "player_id": 1, "chat_id": 2, "rounds": 5, "score": 3})
        self.assertEqual(s.extra.get("rounds"), 5)
        self.assertEqual(s.extra.get("score"), 3)

    def test_match_player_display_name(self):
        from SCR.models import MatchPlayer
        p = MatchPlayer(user_id=1, username="alice", first_name="Alice", joined_at=0.0)
        self.assertEqual(p.display_name, "Alice")
        p2 = MatchPlayer(user_id=2, username="bob", first_name="", joined_at=0.0)
        self.assertEqual(p2.display_name, "bob")


class TestImports(unittest.TestCase):
    """يتحقق من عدم كسر الواجهات الجديدة."""
    def test_import_decorators(self):
        from SCR.utils.decorators import private_only, group_only, require_subscription, require_group_admin  # noqa
    def test_import_common_buttons(self):
        from SCR.keyboards.common_buttons import main_menu_button, back_button  # noqa
    def test_import_repositories(self):
        from SCR.repositories import StatsRepository, ConfessionRepository  # noqa
    def test_import_core(self):
        from SCR.core import BaseGame, get_logger  # noqa


if __name__ == "__main__":
    unittest.main()
