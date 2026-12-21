"""معالجات روليت الأحكام للوضع الإنلاين."""

import asyncio
import logging
import random
from SCR.utils.emojis import E

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_ahkam_games
from SCR.handlers.inline_games._helpers_ahkam import (
    ahkam_keyboard, ahkam_text_open, ahkam_text_result,
    ahkam_text_cancelled, pick_verdict,
)

logger = logging.getLogger(__name__)

_AHKAM_MAX_PARTICIPANTS = 100
_AHKAM_RECENT_VERDICTS: dict = {}  # sid -> list[str] (آخر 10 أحكام لتجنّب التكرار)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("iahk_join_"))
    async def iahk_join(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iahk_join_"):]
        game = inline_ahkam_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("finished"):
            await callback.answer(f"⏳ تم إصدار الحكم بالفعل.", show_alert=True)
            return
        if game.get("spinning"):
            await callback.answer("🌀 العجلة تدور… انتظر النتيجة", show_alert=False)
            return
        uid = callback.from_user.id
        if uid in game["participants"]:
            await callback.answer(f"✅ أنت مشارك بالفعل", show_alert=False)
            return
        if len(game["participants"]) >= _AHKAM_MAX_PARTICIPANTS:
            await callback.answer("🚫 وصل الروليت للحد الأقصى من المشاركين.", show_alert=True)
            return
        game["participants"][uid] = callback.from_user.first_name or "لاعب"
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=ahkam_text_open(game),
                reply_markup=ahkam_keyboard(sid),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            err = str(e).lower()
            if "message is not modified" not in err:
                logger.debug(f"iahk join edit error: {e}")
        await callback.answer(f"🎉 تم انضمامك لروليت الأحكام")

    @dp.callback_query(F.data.startswith("iahk_leave_"))
    async def iahk_leave(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iahk_leave_"):]
        game = inline_ahkam_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("finished"):
            await callback.answer(f"⏳ انتهى الروليت.", show_alert=True)
            return
        uid = callback.from_user.id
        if uid not in game["participants"]:
            await callback.answer("ℹ️ أنت لست مشاركاً أصلاً.", show_alert=False)
            return
        if uid == game["creator_id"]:
            await callback.answer("⛔ لا يمكن للمنشئ الانسحاب — استخدم زر الإلغاء.", show_alert=True)
            return
        game["participants"].pop(uid, None)
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=ahkam_text_open(game),
                reply_markup=ahkam_keyboard(sid),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            err = str(e).lower()
            if "message is not modified" not in err:
                logger.debug(f"iahk leave edit error: {e}")
        await callback.answer("🚪 تم انسحابك من الروليت.")

    @dp.callback_query(F.data.startswith("iahk_spin_"))
    async def iahk_spin(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iahk_spin_"):]
        game = inline_ahkam_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("finished"):
            await callback.answer(f"⏳ تم إصدار الحكم بالفعل.", show_alert=True)
            return
        if game.get("spinning"):
            await callback.answer("🌀 العجلة تدور بالفعل…", show_alert=False)
            return
        if callback.from_user.id != game["creator_id"]:
            await callback.answer("⛔ فقط منشئ الروليت يستطيع تدوير العجلة", show_alert=True)
            return
        if len(game["participants"]) < 2:
            await callback.answer(f"👥 يجب أن يكون هناك مشاركان على الأقل لإصدار حكم", show_alert=True)
            return

        game["spinning"] = True
        await callback.answer("🌀 العجلة تدور…")

        try:
            try:
                spinning_text = (
                    "⚖️ <b>روليت الأحكام</b>\n\n"
                    f"{E.PEOPLE} عدد المشاركين: <b>{len(game['participants'])}</b>\n\n"
                    "🌀 <b>العجلة تدور…</b>\n"
                    "<i>لحظات وسيظهر الفائز والمحكوم عليه</i>"
                )
                await bot.edit_message_text(
                    inline_message_id=game["imid"],
                    text=spinning_text,
                    reply_markup=None,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                logger.debug(f"iahk spinning edit error: {e}")

            await asyncio.sleep(1.5)

            uids = list(game["participants"].keys())
            winner_uid = random.choice(uids)
            loser_pool = [u for u in uids if u != winner_uid]
            target_uid = random.choice(loser_pool) if loser_pool else winner_uid

            recent = _AHKAM_RECENT_VERDICTS.get(sid, [])
            verdict = pick_verdict(exclude=recent)
            recent.append(verdict)
            _AHKAM_RECENT_VERDICTS[sid] = recent[-10:]

            game["winner_id"] = winner_uid
            game["winner_name"] = game["participants"][winner_uid]
            game["target_id"] = target_uid
            game["target_name"] = game["participants"][target_uid]
            game["verdict"] = verdict
            game["finished"] = True

            try:
                await bot.edit_message_text(
                    inline_message_id=game["imid"],
                    text=ahkam_text_result(game),
                    reply_markup=ahkam_keyboard(sid, finished=True),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                logger.debug(f"iahk result edit error: {e}")

            _AHKAM_RECENT_VERDICTS.pop(sid, None)
        finally:
            game["spinning"] = False

    @dp.callback_query(F.data.startswith("iahk_cancel_"))
    async def iahk_cancel(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        sid = callback.data[len("iahk_cancel_"):]
        game = inline_ahkam_games.get(sid)
        if not game:
            await callback.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return
        if game.get("finished"):
            await callback.answer(f"⏳ انتهى الروليت بالفعل.", show_alert=True)
            return
        if callback.from_user.id != game["creator_id"]:
            await callback.answer("⛔ فقط منشئ الروليت يستطيع الإلغاء", show_alert=True)
            return
        game["finished"] = True
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=ahkam_text_cancelled(game),
                reply_markup=ahkam_keyboard(sid, finished=True),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.debug(f"iahk cancel edit error: {e}")
        inline_ahkam_games.pop(sid, None)
        _AHKAM_RECENT_VERDICTS.pop(sid, None)
        await callback.answer(f"❌ تم إلغاء الروليت.")
