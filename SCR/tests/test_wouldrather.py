import unittest

from SCR.games.wouldrather.data import QUESTIONS, pick_question
from SCR.games.wouldrather.game import _new_room, poll_keyboard, render_poll
from SCR.handlers.inline_wouldrather import _parse_next_callback, _parse_vote_callback


class WouldRatherContentTests(unittest.TestCase):
    def test_questions_are_varied_and_have_unique_ids(self):
        ids = [question.id for question in QUESTIONS]
        categories = {question.category for question in QUESTIONS}
        self.assertGreaterEqual(len(QUESTIONS), 30)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(categories), 10)

    def test_picker_avoids_recent_question_when_possible(self):
        first = pick_question()
        second = pick_question({first.id})
        self.assertNotEqual(first.id, second.id)


class WouldRatherPollTests(unittest.TestCase):
    def test_inline_callbacks_keep_room_ids_with_underscores(self):
        self.assertEqual(
            _parse_vote_callback("wri_vote_wouldrather_abc123_a"),
            ("wouldrather_abc123", "a"),
        )
        self.assertEqual(
            _parse_next_callback("wri_next_wouldrather_abc123"),
            "wouldrather_abc123",
        )
        self.assertIsNone(_parse_vote_callback("wri_vote_room_c"))
        self.assertIsNone(_parse_next_callback("wri_vote_wouldrather_abc123_a"))

    def test_render_has_live_counts_and_bars(self):
        room = _new_room(-100, 42)
        room["votes"] = {1: "a", 2: "a", 3: "b"}
        text = render_poll(room)
        self.assertIn("👥 3 مشارك", text)
        self.assertIn("2 صوت", text)
        self.assertIn("1 صوت", text)
        self.assertIn("█", text)
        self.assertIn("░", text)
        self.assertIn("🅰️", text)
        self.assertIn("🅱️", text)
        self.assertIn("كل شخص يختار مرة واحدة", text)
        self.assertNotIn("(مقتبس)", text)

    def test_each_prompt_side_has_its_own_quote_without_comma(self):
        room = _new_room(-100, 42)
        room["question"] = {
            "prompt": "تتقن لغة واحدة كأنها لغتك الأم، أو تتحدث خمس لغات بمستوى جيد؟",
            "option_a": "إتقان لغة واحدة",
            "option_b": "خمس لغات بمستوى جيد",
            "quote": "العمق والاتساع طريقان مختلفان للمعرفة.",
            "category": "التعلم",
        }
        text = render_poll(room)
        self.assertIn("«تتقن لغة واحدة كأنها لغتك الأم»", text)
        self.assertIn("«تتحدث خمس لغات بمستوى جيد؟»", text)
        self.assertNotIn("الأم،", text)

    def test_a_user_can_have_only_one_current_vote(self):
        room = _new_room(-100, 42)
        room["votes"][7] = "a"
        room["votes"][7] = "b"
        text = render_poll(room)
        self.assertIn("👥 1 مشارك", text)
        self.assertEqual(text.count("1 صوت"), 1)
        self.assertIn("0 صوت", text)

    def test_keyboard_contains_signed_room_callbacks(self):
        room = _new_room(-100, 42)
        rows = poll_keyboard(room).inline_keyboard
        vote_buttons = [row[0] for row in rows[:2]]
        callbacks = [
            button.callback_data
            for row in rows
            for button in row
            if button.callback_data
        ]
        self.assertIn(f"wr_vote_{room['id']}_a", callbacks)
        self.assertIn(f"wr_vote_{room['id']}_b", callbacks)
        self.assertIn(f"wr_next_{room['id']}", callbacks)
        self.assertTrue(all(button.style == "danger" for button in vote_buttons))


if __name__ == "__main__":
    unittest.main()