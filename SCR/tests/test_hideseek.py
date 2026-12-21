"""اختبارات منطق الغميضة دون الاتصال بتيليجرام."""
import unittest

from SCR.games.hideseek.game import (
    HideSeekGame,
    HideSeekPhase,
    bind_inline_message,
    _decode_chat_id,
    _encode_chat_id,
    _gid,
)


class TestHideSeekLogic(unittest.TestCase):
    def test_group_chat_id_roundtrip(self):
        chat_id = -1001234567890
        self.assertEqual(_decode_chat_id(_encode_chat_id(chat_id)), chat_id)

    def test_callback_id_is_safe_for_negative_group_ids(self):
        game = HideSeekGame(-1001234567890, 12, 777, "المنشئ")
        self.assertEqual(_gid(game), "m1001234567890_777")
        self.assertNotIn("__", _gid(game))

    def test_start_assigns_one_seeker_for_small_game(self):
        game = HideSeekGame(-1001, 1, 1, "الأول")
        game.add_player(2, "الثاني", "")
        game.start_hiding()

        self.assertEqual(game.phase, HideSeekPhase.HIDING)
        self.assertEqual(len(game.seeker_ids), 1)
        self.assertEqual(len(game.hider_ids), 1)
        self.assertEqual(game.required_found(), 1)

    def test_start_assigns_two_seekers_at_threshold(self):
        game = HideSeekGame(-1001, 1, 1, "الأول")
        for user_id in range(2, 21):
            game.add_player(user_id, f"لاعب {user_id}", "")
        game.start_hiding()

        self.assertEqual(len(game.players), 20)
        self.assertEqual(len(game.seeker_ids), 1)

        full_game = HideSeekGame(-1001, 1, 1, "الأول")
        for user_id in range(2, 22):
            full_game.add_player(user_id, f"لاعب {user_id}", "")
        full_game.start_hiding()
        self.assertEqual(len(full_game.players), 21)
        self.assertEqual(len(full_game.seeker_ids), 2)

    def test_inline_message_can_be_bound_by_first_callback(self):
        game = HideSeekGame(0, 0, 1, "المنشئ")
        game.inline_key = "abc12345"
        self.assertFalse(game.inline_msg_id)

        self.assertTrue(bind_inline_message(game, "AA-inline-message"))
        self.assertEqual(game.inline_msg_id, "AA-inline-message")

        # A later callback must not move the game to a different message.
        self.assertFalse(bind_inline_message(game, "another-message"))
        self.assertEqual(game.inline_msg_id, "AA-inline-message")


if __name__ == "__main__":
    unittest.main()