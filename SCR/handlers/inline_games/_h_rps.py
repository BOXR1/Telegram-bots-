"""معالج لعبة حجر/ورقة/مقص للوضع الإنلاين."""

import logging
from SCR.utils.emojis import E

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_active_games
from SCR.handlers.inline_games._helpers_common import _started_keyboard
from SCR.handlers.inline_games._helpers_rps import (
    _RPS_CHOICES, _rps_keyboard, _rps_text, _rps_result_text,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("ir_"))
    async def inline_rps_choice(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) < 4:
            await callback.answer()
            return
        choice = parts[-1]
        room_id = "_".join(parts[1:-1])

        game = inline_active_games.get(room_id)
        if not game or game["game_type"] != "rps":
            await callback.answer("⚠️ اللعبة انتهت", show_alert=True)
            return

        uid = callback.from_user.id
        if uid not in (game["p1_id"], game["p2_id"]):
            await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
            return

        is_p1 = uid == game["p1_id"]
        key = "p1_choice" if is_p1 else "p2_choice"

        if game[key]:
            await callback.answer(f"✅ اخترت بالفعل", show_alert=False)
            return

        game[key] = choice
        choice_lbl = _RPS_CHOICES[choice]
        await callback.answer(f"✅ اخترت {choice_lbl}", show_alert=False)

        imid = game["imid"]
        p1_name, p2_name = game["p1_name"], game["p2_name"]

        if game["p1_choice"] and game["p2_choice"]:
            inline_active_games.pop(room_id, None)
            result = _rps_result_text({}, game["p1_id"], p1_name, game["p2_id"], p2_name,
                                      game["p1_choice"], game["p2_choice"])
            try:
                await bot.edit_message_text(
                    inline_message_id=imid, text=result,
                    reply_markup=_started_keyboard(), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"rps result edit error: {e}")
        else:
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_rps_text({}, p1_name, p2_name, game),
                    reply_markup=_rps_keyboard(room_id),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"rps state update error: {e}")
