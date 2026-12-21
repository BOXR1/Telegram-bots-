"""معالج «من سيربح المليون» للوضع الإنلاين."""

import html
import logging
import random
import time

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.utils.emojis import E
from SCR.handlers.inline_games._state import inline_mill_games
from SCR.handlers.inline_games._helpers_mill import (
    _imill_build_keyboard, _imill_text, _imill_safe_prize, _expire_mill_game,
)
from SCR.handlers.inline_games._helpers_common import _started_keyboard

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("imill_"))
    async def inline_mill_handler(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        data  = callback.data
        parts = data.split("_")
        if len(parts) < 3:
            await callback.answer()
            return

        sid    = parts[1]
        action = parts[2]

        g = inline_mill_games.get(sid)
        if not g:
            await callback.answer("⚠️ اللعبة انتهت أو لم تُعثر عليها", show_alert=True)
            return

        if g["player_id"] != callback.from_user.id:
            await callback.answer("🚫 هذه ليست لعبتك", show_alert=True)
            return

        question = g["questions"][g["level"] - 1]

        if action == "wk":
            prize = question.get("prize", "$0")
            task = g.get("expiry_task")
            if task:
                task.cancel()
            inline_mill_games.pop(sid, None)
            elapsed = time.time() - g["start_time"]
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=(
                        f"{E.MONEY} <b>من سيربح المليون</b>\n\n"
                        f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                        f"{E.PERSON} انسحب في المستوى {g['level']}/15\n"
                        f"{E.MONEY} الجائزة: <b>{prize}</b>\n"
                        f"{E.TIMER} الوقت: {elapsed:.1f} ثانية\n\n"
                        f"{E.STAR_GLOW} قرار حكيم"
                    ),
                    reply_markup=_started_keyboard(),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"imill walkaway error: {e}")
            await callback.answer(f"💰 أخذت {prize}")
            return

        if action == "5050":
            if "5050" in g["used_lifelines"]:
                await callback.answer("⚠️ استخدمت هذه المساعدة بالفعل", show_alert=True)
                return
            g["used_lifelines"].append("5050")
            correct = question.get("answer", 0)
            wrong = [i for i in range(4) if i != correct and i not in g["removed_options"]]
            random.shuffle(wrong)
            g["removed_options"].extend(wrong[:2])
            await callback.answer(f"✂️ تم حذف نصف الإجابات الخاطئة")
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=_imill_text(g, f"{E.SCISSORS} <i>تم حذف إجابتين خاطئتين</i>"),
                    reply_markup=_imill_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"imill 5050 error: {e}")
            return

        if action == "ph":
            if "phone" in g["used_lifelines"]:
                await callback.answer("⚠️ استخدمت هذه المساعدة بالفعل", show_alert=True)
                return
            g["used_lifelines"].append("phone")
            correct = question.get("answer", 0)
            opts = question.get("options", [])
            note = (
                f"{E.BELL} <i>صديقك يقول: «أعتقد أن الإجابة هي "
                f"<b>{chr(65+correct)}: {html.escape(str(opts[correct]))}</b>»</i>"
            )
            await callback.answer("📞 اتصل بصديقك")
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=_imill_text(g, note),
                    reply_markup=_imill_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"imill phone error: {e}")
            return

        if action == "au":
            if "audience" in g["used_lifelines"]:
                await callback.answer("⚠️ استخدمت هذه المساعدة بالفعل", show_alert=True)
                return
            g["used_lifelines"].append("audience")
            correct = question.get("answer", 0)
            active_opts = [i for i in range(4) if i not in g["removed_options"]]
            base = 100 // len(active_opts)
            percs = {i: random.randint(2, max(3, base - 5)) for i in active_opts if i != correct}
            percs[correct] = 100 - sum(percs.values())
            lines = "  ".join(f"{chr(65+i)}: {percs[i]}%" for i in sorted(active_opts))
            note = f"{E.PEOPLE} <i>رأي الجمهور:\n{lines}</i>"
            await callback.answer(f"👥 رأي الجمهور")
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=_imill_text(g, note),
                    reply_markup=_imill_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"imill audience error: {e}")
            return

        if action.isdigit():
            chosen_i = int(action)
            correct  = question.get("answer", 0)
            opts     = question.get("options", [])

            if chosen_i in g["removed_options"]:
                await callback.answer("⚠️ هذه الإجابة محذوفة", show_alert=True)
                return

            if chosen_i == correct:
                prize = question.get("prize", "")
                if g["level"] >= 15:
                    task = g.get("expiry_task")
                    if task:
                        task.cancel()
                    inline_mill_games.pop(sid, None)
                    elapsed = time.time() - g["start_time"]
                    try:
                        await bot.edit_message_text(
                            inline_message_id=g["imid"],
                            text=(
                                f"{E.PARTY}{E.TROPHY} <b>ربحت المليون</b>\n\n"
                                f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                                f"{E.MONEY} الجائزة: <b>{prize}</b>\n"
                                f"{E.CHECK} المستوى: 15/15\n"
                                f"{E.TIMER} الوقت: {elapsed:.1f} ثانية\n\n"
                                f"{E.STAR_GLOW} أنت نجم البرنامج"
                            ),
                            reply_markup=_started_keyboard(),
                            parse_mode="HTML",
                        )
                    except Exception as e:
                        logger.debug(f"imill win error: {e}")
                    await callback.answer(f"🎉 ربحت المليون", show_alert=True)
                    return

                g["level"] += 1
                g["removed_options"] = []
                safe_mark = f" {E.SHIELD}" if g["questions"][g["level"] - 1].get("is_safe_haven") else ""
                await callback.answer(f"✅ صح المستوى {g['level']}{safe_mark}")
                try:
                    await bot.edit_message_text(
                        inline_message_id=g["imid"],
                        text=_imill_text(g, f"{E.CHECK} <i>إجابة صحيحة انتقلت للمستوى {g['level']}</i>"),
                        reply_markup=_imill_build_keyboard(sid, g), parse_mode="HTML",
                    )
                except Exception as e:
                    logger.debug(f"imill next level error: {e}")
            else:
                safe_prize = _imill_safe_prize(g["level"])
                task = g.get("expiry_task")
                if task:
                    task.cancel()
                inline_mill_games.pop(sid, None)
                elapsed = time.time() - g["start_time"]
                try:
                    await bot.edit_message_text(
                        inline_message_id=g["imid"],
                        text=(
                            f"{E.CROSS} <b>إجابة خاطئة</b>\n\n"
                            f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                            f"{E.QUESTION} {html.escape(question['question'])}\n\n"
                            f"{E.CHECK} الصواب: <b>{chr(65+correct)}: {html.escape(str(opts[correct]))}</b>\n"
                            f"{E.CROSS} اخترت: <b>{chr(65+chosen_i)}: {html.escape(str(opts[chosen_i]))}</b>\n\n"
                            f"{E.MONEY} الجائزة المضمونة: <b>{safe_prize}</b>\n"
                            f"{E.TIMER} الوقت: {elapsed:.1f} ثانية\n\n"
                            f"{E.SAD2} حظ أوفر في المرة القادمة"
                        ),
                        reply_markup=_started_keyboard(),
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.debug(f"imill wrong error: {e}")
                await callback.answer(f"❌ إجابة خاطئة", show_alert=True)
            return

        await callback.answer()
