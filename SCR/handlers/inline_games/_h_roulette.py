"""معالجات روليت السحب للوضع الإنلاين."""

import asyncio
import logging
import random
import time
from SCR.utils.emojis import E

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_roulette_games
from SCR.handlers.inline_games._helpers_roulette import (
    _iroul_keyboard, _iroul_text_open, _iroul_text_winner,
    _iroul_text_cancelled, _iroul_format_name,
)

logger = logging.getLogger(__name__)

# قفل لكل غرفة لمنع التسابق عند انضمام عدة مستخدمين في وقت واحد
_iroul_locks: dict[str, asyncio.Lock] = {}

def _get_iroul_lock(sid: str) -> asyncio.Lock:
    if sid not in _iroul_locks:
        _iroul_locks[sid] = asyncio.Lock()
    return _iroul_locks[sid]

# حذف الغرف المعلّقة (imid=None) التي مضى عليها أكثر من 120 ثانية
def _cleanup_stale_rooms():
    now = time.time()
    stale = [
        sid for sid, g in list(inline_roulette_games.items())
        if g.get("imid") is None and now - g.get("created_at", now) > 120
    ]
    for sid in stale:
        inline_roulette_games.pop(sid, None)
        _iroul_locks.pop(sid, None)
        logger.debug(f"iroul cleanup: حذفنا غرفة معلّقة {sid}")


def register(dp, bot):
    @dp.callback_query(F.data.startswith("iroul_join_"))
    async def iroul_join(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        _cleanup_stale_rooms()
        sid = callback.data[len("iroul_join_"):]
        game = inline_roulette_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("imid") is None:
            await callback.answer("⏳ جارٍ التجهيز، حاول مجدداً بعد لحظة.", show_alert=True)
            return
        if game.get("drawn"):
            await callback.answer("⏳ تم سحب الفائز بالفعل.", show_alert=True)
            return

        async with _get_iroul_lock(sid):
            # إعادة جلب بعد القفل
            game = inline_roulette_games.get(sid)
            if not game or game.get("drawn"):
                await callback.answer("⏳ انتهى الروليت.", show_alert=True)
                return
            uid = callback.from_user.id
            if uid in game["participants"]:
                await callback.answer("✅ أنت مشارك بالفعل", show_alert=False)
                return
            game["participants"][uid] = callback.from_user.first_name or "لاعب"
            try:
                await bot.edit_message_text(
                    inline_message_id=game["imid"],
                    text=_iroul_text_open(game),
                    reply_markup=_iroul_keyboard(sid),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                err = str(e).lower()
                if "message is not modified" not in err:
                    logger.debug(f"iroul join edit error: {e}")
        await callback.answer("🎉 تم انضمامك للروليت")

    @dp.callback_query(F.data.startswith("iroul_leave_"))
    async def iroul_leave(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iroul_leave_"):]
        game = inline_roulette_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("imid") is None:
            await callback.answer("⏳ جارٍ التجهيز، حاول مجدداً بعد لحظة.", show_alert=True)
            return
        if game.get("drawn"):
            await callback.answer("⏳ انتهى الروليت.", show_alert=True)
            return
        uid = callback.from_user.id
        if uid not in game["participants"]:
            await callback.answer("ℹ️ أنت لست مشاركاً أصلاً.", show_alert=False)
            return
        game["participants"].pop(uid, None)
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=_iroul_text_open(game),
                reply_markup=_iroul_keyboard(sid),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            err = str(e).lower()
            if "message is not modified" not in err:
                logger.debug(f"iroul leave edit error: {e}")
        await callback.answer("🚪 تم انسحابك من الروليت.")

    @dp.callback_query(F.data.startswith("iroul_draw_"))
    async def iroul_draw(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iroul_draw_"):]
        game = inline_roulette_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("imid") is None:
            await callback.answer("⏳ جارٍ التجهيز، حاول مجدداً بعد لحظة.", show_alert=True)
            return
        if game.get("drawn"):
            await callback.answer("⏳ تم سحب الفائز بالفعل.", show_alert=True)
            return
        if callback.from_user.id != game["creator_id"]:
            await callback.answer("⛔ فقط منشئ الروليت يستطيع سحب الفائز", show_alert=True)
            return
        if len(game["participants"]) < 2:
            await callback.answer("👥 يجب أن يكون هناك مشاركان على الأقل لسحب الفائز.", show_alert=True)
            return
        winner_uid = random.choice(list(game["participants"].keys()))
        winner_name = game["participants"][winner_uid]
        game["drawn"] = True
        game["winner"] = winner_uid
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=_iroul_text_winner(game, winner_name, winner_uid=winner_uid),
                reply_markup=_iroul_keyboard(sid, drawn=True),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.debug(f"iroul draw edit error: {e}")
        await callback.answer(f"🏆 الفائز: {_iroul_format_name(winner_name)}", show_alert=True)

    @dp.callback_query(F.data.startswith("iroul_cancel_"))
    async def iroul_cancel(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iroul_cancel_"):]
        game = inline_roulette_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("imid") is None:
            await callback.answer("⏳ جارٍ التجهيز، حاول مجدداً بعد لحظة.", show_alert=True)
            return
        if game.get("drawn"):
            await callback.answer("⏳ انتهى الروليت بالفعل.", show_alert=True)
            return
        if callback.from_user.id != game["creator_id"]:
            await callback.answer("⛔ فقط منشئ الروليت يستطيع الإلغاء", show_alert=True)
            return
        game["drawn"] = True
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=_iroul_text_cancelled(game),
                reply_markup=_iroul_keyboard(sid, drawn=True),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.debug(f"iroul cancel edit error: {e}")
        inline_roulette_games.pop(sid, None)
        _iroul_locks.pop(sid, None)
        await callback.answer("❌ تم إلغاء الروليت.")
