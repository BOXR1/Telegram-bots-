"""معالج ألعاب الفِكاهة (نسب وقياسات) للوضع الإنلاين."""

import logging

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._helpers_fun import (
    FUN_BY_KIND, inline_fun_rooms,
    fun_replay_keyboard, fun_result_text, compute_fun_percent,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("funp_"))
    async def fun_play(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        # callback_data = "funp_<kind>_<short>"
        try:
            payload = callback.data[len("funp_"):]
            fkind, short = payload.split("_", 1)
        except ValueError:
            await callback.answer("⚠️ بيانات غير صحيحة.", show_alert=True)
            return

        game = FUN_BY_KIND.get(fkind)
        if not game:
            await callback.answer("⚠️ هذه اللعبة غير متاحة.", show_alert=True)
            return

        room_id = f"fun_{fkind}_{short}"
        room = inline_fun_rooms.get(room_id)

        if not room:
            creator_id = callback.from_user.id
            creator_name = callback.from_user.first_name or "؟"
            inline_message_id = callback.inline_message_id
        else:
            creator_id = room["creator_id"]
            creator_name = room["creator_name"]
            inline_message_id = room.get("inline_message_id") or callback.inline_message_id

        partner_id = callback.from_user.id
        partner_name = callback.from_user.first_name or "؟"

        if not game.get("pair"):
            percent = compute_fun_percent(fkind, partner_id, partner_id)
            text = fun_result_text(game, partner_name, partner_name, percent)
        else:
            percent = compute_fun_percent(fkind, creator_id, partner_id)
            text = fun_result_text(game, creator_name, partner_name, percent)

        try:
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=text,
                reply_markup=fun_replay_keyboard(fkind),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.debug(f"fun edit error ({fkind}): {e}")

        if room is not None:
            room["finished"] = True

        await callback.answer(f"{game['emoji']} {percent}%")
