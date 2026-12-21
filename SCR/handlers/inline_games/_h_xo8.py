"""معالج إكس-أو 8×8 للوضع الإنلاين."""

import html
import logging
from SCR.utils.emojis import E

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_xo8_games
from SCR.handlers.inline_games._helpers_xo8 import (
    _XO8_SIZE, _XO8_EMPTY,
    _xo8_keyboard, _xo8_text, _xo8_winner, _xo8_link,
    _xo8_keyboard_finished, _xo8_cancel_timeout, _xo8_reset_timeout,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("ixo8_"))
    async def inline_xo8_action(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) != 3:
            await callback.answer()
            return

        short_id = parts[1]
        action = parts[2]
        g = inline_xo8_games.get(short_id)
        if not g:
            await callback.answer("⚠️ اللعبة انتهت أو غير موجودة", show_alert=True)
            return

        uid = callback.from_user.id
        if uid not in (g["p1_id"], g["p2_id"]):
            await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
            return

        if action == "resign":
            winner_id  = g["p2_id"] if uid == g["p1_id"] else g["p1_id"]
            winner_sym = "❌" if winner_id == g["p1_id"] else "⭕"
            p1 = _xo8_link(g["p1_id"], g["p1_name"])
            p2 = _xo8_link(g["p2_id"], g["p2_name"])
            winner_link   = p1 if winner_id == g["p1_id"] else p2
            resigner_name = html.escape(callback.from_user.first_name or "لاعب")
            board_snap    = g["board"]
            imid          = g["imid"]
            _xo8_cancel_timeout(short_id)   # إلغاء مؤقت الخمول
            inline_xo8_games.pop(short_id, None)
            try:
                await callback.answer("🏳️ تم الاستسلام")
            except Exception:
                pass
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=(
                        f"❎ <b>إكس أو 8×8 انتهت</b>\n\n"
                        f"🏳️ <b>{resigner_name}</b> استسلم\n"
                        f"🏆 <b>الفائز: {winner_link}</b>\n\n"
                        f"<blockquote>❌ {p1}\n⭕ {p2}</blockquote>"
                    ),
                    reply_markup=_xo8_keyboard_finished(short_id, board_snap, winner_sym),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"xo8 resign edit error: {e}")
            return

        if uid != g["current_turn"]:
            await callback.answer(f"⏳ ليس دورك", show_alert=True)
            return

        try:
            pos = int(action)
        except ValueError:
            await callback.answer()
            return

        if pos < 0 or pos >= _XO8_SIZE * _XO8_SIZE:
            await callback.answer(f"❌ خانة غير صحيحة", show_alert=True)
            return

        if g["board"][pos] != _XO8_EMPTY:
            await callback.answer("🚫 هذه الخانة محجوزة", show_alert=True)
            return

        symbol = "❌" if uid == g["p1_id"] else "⭕"
        g["board"][pos] = symbol
        g["moves"] += 1

        if _xo8_winner(g["board"], pos, symbol):
            winner_id   = uid
            winner_sym  = symbol
            p1 = _xo8_link(g["p1_id"], g["p1_name"])
            p2 = _xo8_link(g["p2_id"], g["p2_name"])
            winner_link = p1 if uid == g["p1_id"] else p2
            board_snap  = g["board"]
            imid        = g["imid"]
            _xo8_cancel_timeout(short_id)   # إلغاء مؤقت الخمول
            inline_xo8_games.pop(short_id, None)
            try:
                await callback.answer("🏆 فزت")
            except Exception:
                pass
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=(
                        f"❎ <b>إكس أو 8×8 انتهت</b>\n\n"
                        f"🏆 <b>الفائز: {winner_link}</b>\n\n"
                        f"<blockquote>❌ {p1}\n⭕ {p2}</blockquote>"
                    ),
                    reply_markup=_xo8_keyboard_finished(short_id, board_snap, winner_sym),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"xo8 finish edit error: {e}")
            return

        if g["moves"] >= _XO8_SIZE * _XO8_SIZE:
            p1 = _xo8_link(g["p1_id"], g["p1_name"])
            p2 = _xo8_link(g["p2_id"], g["p2_name"])
            board_snap = g["board"]
            imid       = g["imid"]
            _xo8_cancel_timeout(short_id)   # إلغاء مؤقت الخمول
            inline_xo8_games.pop(short_id, None)
            try:
                await callback.answer("🤝 تعادل")
            except Exception:
                pass
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=(
                        f"❎ <b>إكس أو 8×8 انتهت</b>\n\n"
                        f"🤝 <b>تعادل! امتلأت اللوحة بدون فائز.</b>\n\n"
                        f"<blockquote>❌ {p1}\n⭕ {p2}</blockquote>"
                    ),
                    reply_markup=_xo8_keyboard_finished(short_id, board_snap),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"xo8 draw edit error: {e}")
            return

        g["current_turn"] = g["p2_id"] if uid == g["p1_id"] else g["p1_id"]
        # إعادة ضبط مؤقت الخمول — 10 دقائق جديدة من آخر حركة
        _xo8_reset_timeout(short_id, bot)
        try:
            await callback.answer(f"✅ تم وضع العلامة")
        except Exception:
            pass
        try:
            await bot.edit_message_text(
                inline_message_id=g["imid"],
                text=_xo8_text(g),
                reply_markup=_xo8_keyboard(short_id, g["board"]),
                parse_mode="HTML",
            )
        except Exception as e:
            if "message is not modified" not in str(e).lower():
                logger.debug(f"xo8 move edit error: {e}")
