"""معالج لعبة المحيبس للوضع الإنلاين."""

import logging
from SCR.utils.emojis import E

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_active_games
from SCR.handlers.inline_games._helpers_common import _started_keyboard
from SCR.handlers.inline_games._helpers_duel import (
    _mahabis_guess_keyboard, _mahabis_text_guess, _mahabis_result_text,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("imhb_"))
    async def inline_mahabis_action(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        data = callback.data[len("imhb_"):]
        action_hand = data[-2:]
        room_id = data[:-3]

        action = action_hand[0]
        hand   = action_hand[1]

        game = inline_active_games.get(room_id)
        if not game or game["game_type"] != "mahabis":
            await callback.answer("⚠️ اللعبة انتهت", show_alert=True)
            return

        uid = callback.from_user.id
        p1_id, p2_id = game["p1_id"], game["p2_id"]
        p1_name, p2_name = game["p1_name"], game["p2_name"]
        imid = game["imid"]

        if action == "h":
            if uid != p1_id:
                await callback.answer("🚫 دورك للتخمين لاحقاً", show_alert=True)
                return
            if game.get("hidden"):
                await callback.answer(f"✅ اخترت بالفعل", show_alert=False)
                return
            game["hidden"] = hand
            hand_name = "اليسار 🤲" if hand == "L" else "اليمين 🤲"
            await callback.answer(f"✅ أخفيت الخاتم في {hand_name}", show_alert=False)
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_mahabis_text_guess(p1_name, p2_name),
                    reply_markup=_mahabis_guess_keyboard(room_id),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"mahabis hide edit error: {e}")

        elif action == "g":
            if uid != p2_id:
                await callback.answer("🚫 دورك للإخفاء لاحقاً", show_alert=True)
                return
            if not game.get("hidden"):
                await callback.answer(f"⏳ انتظر حتى يخفي خصمك الخاتم", show_alert=True)
                return
            inline_active_games.pop(room_id, None)
            guessed_correct = (game["hidden"] == hand)
            result = _mahabis_result_text(p1_name, p2_name, game["hidden"], hand,
                                          hider_id=p1_id, guesser_id=p2_id)
            try:
                await bot.edit_message_text(
                    inline_message_id=imid, text=result,
                    reply_markup=_started_keyboard(), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"mahabis guess edit error: {e}")
            if guessed_correct:
                await callback.answer(f"✅ أحسنت! خمّنت صحيح", show_alert=False)
            else:
                await callback.answer(f"❌ خطأ! الخاتم كان في اليد الأخرى", show_alert=False)
