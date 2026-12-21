"""معالج المسابقة متعددة الجولات للوضع الإنلاين."""

import logging
import time
from SCR.utils.emojis import E
from SCR.utils.emojis import strip_custom_emojis

from aiogram import F
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_multiquiz_games
from SCR.handlers.inline_games._quiz_db import _update_inline_quiz_score
from SCR.handlers.inline_games._helpers_multiquiz import (
    _IMQUIZ_LABELS, _IMQUIZ_MEDALS,
    _imquiz_clean_name, _imquiz_question_text, _imquiz_question_kb,
    _imquiz_calc_points,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("imqz_"))
    async def inline_multiquiz_answer(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        data = callback.data[len("imqz_"):]
        parts = data.rsplit("_", 1)
        if len(parts) != 2:
            await callback.answer()
            return
        sid, chosen = parts[0], parts[1]

        if chosen == "x":
            await callback.answer(f"⏳ انتظر الجولة القادمة", show_alert=False)
            return

        g = inline_multiquiz_games.get(sid)
        if not g:
            await callback.answer(f"⌛ انتهت المسابقة", show_alert=False)
            return
        if g.get("finished"):
            await callback.answer(f"⌛ انتهت المسابقة", show_alert=False)
            return

        uid  = callback.from_user.id
        user = callback.from_user

        # ── قفل لمنع race condition عند تسجيل الإجابة ──
        from SCR.handlers.inline_games._state import get_imquiz_lock
        async with get_imquiz_lock(sid):
            # إعادة جلب الحالة بعد الحصول على القفل
            g = inline_multiquiz_games.get(sid)
            if not g or g.get("finished"):
                await callback.answer("⌛ انتهت المسابقة", show_alert=False)
                return

            if uid in g["current_answers"]:
                prev = _IMQUIZ_LABELS.get(g["current_answers"][uid]["answer"], "")
                await callback.answer(f"✋ أجبت بالفعل بـ ({prev}) — لا يمكن التغيير.", show_alert=True)
                return

            q           = g["questions"][g["current_round"] - 1]
            correct_key = q["answer"]
            elapsed     = time.time() - (g.get("round_start", g.get("start_time", time.time())))
            is_correct  = chosen == correct_key
            points      = _imquiz_calc_points(elapsed) if is_correct else 0

            g["current_answers"][uid] = {
                "answer": chosen,
                "time":   round(elapsed, 2),
                "name":   _imquiz_clean_name(user.first_name or user.full_name or "مجهول", 40),
                "points": points,
            }
        await _update_inline_quiz_score(
            user_id=uid,
            first_name=user.first_name or user.full_name or "مجهول",
            username=user.username or "",
            correct=is_correct,
            points=points,
            speed=round(elapsed, 2),
        )

        q_cur = g["questions"][g["current_round"] - 1]
        try:
            await bot.edit_message_text(
                inline_message_id=g["imid"],
                text=_imquiz_question_text(g),
                reply_markup=_imquiz_question_kb(sid, q_cur),
                parse_mode="HTML",
            )
        except Exception as e:
            err = str(e).lower()
            if isinstance(e, TelegramRetryAfter):
                pass
            elif any(x in err for x in ("message is not modified", "too many requests", "message_id_invalid", "query is too old", "query id is invalid")):
                pass
            else:
                logger.warning(f"imquiz answer update error ({sid}): {e}")

        chosen_lbl  = _IMQUIZ_LABELS.get(chosen, chosen)
        chosen_text = q["options"].get(chosen, chosen)

        # Telegram's callback.answer() popup hard limit is 200 characters.
        # Build the text then truncate the variable-length tail if needed.
        _MAX = 200
        if is_correct:
            rank      = sum(1 for a in g["current_answers"].values() if a["answer"] == correct_key)
            medal     = _IMQUIZ_MEDALS.get(rank, f"#{rank}")
            speed_msg = f"{E.ZAP} سريع جداً" if elapsed <= 5 else f"{E.TARGET} ممتاز" if elapsed <= 15 else f"{E.THUMBS_UP} جيد"
            answer_text = strip_custom_emojis(f"{E.CHECK} إجابة صحيحة {speed_msg}\n{medal} المرتبة {rank} · +{points} نقطة")
        else:
            # Truncate chosen_text first since it's the unbounded variable.
            _prefix = strip_custom_emojis(f"{E.CROSS} إجابة خاطئة\nاخترت: {chosen_lbl}) ")
            _available = _MAX - len(_prefix)
            _ct = chosen_text if len(chosen_text) <= _available else chosen_text[:max(0, _available - 1)] + "…"
            answer_text = _prefix + _ct

        if len(answer_text) > _MAX:
            answer_text = answer_text[:_MAX - 1] + "…"

        await callback.answer(answer_text, show_alert=True)
