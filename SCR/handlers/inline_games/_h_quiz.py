"""معالج «سؤال اليوم» للوضع الإنلاين."""

import logging
import time
from SCR.utils.emojis import E
from SCR.utils.emojis import strip_custom_emojis

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.handlers.inline_games._state import inline_quiz_games
from SCR.handlers.inline_games._quiz_db import _update_inline_quiz_score
from SCR.handlers.inline_games._helpers_quiz import (
    _IQUIZ_DURATION, _IQUIZ_OPTION_LABELS, _IQUIZ_RANK_MEDALS,
    _iquiz_calc_points, _iquiz_build_question_text,
    _iquiz_build_question_keyboard,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("icquiz_ans:"))
    async def inline_quiz_answer(callback: CallbackQuery):
        parts = callback.data.split(":")
        if len(parts) != 3:
            await callback.answer()
            return
        _, sid, chosen = parts
        user = callback.from_user
        uid  = user.id

        game = inline_quiz_games.get(sid)
        if not game:
            await callback.answer(f"⌛ انتهت الجولة", show_alert=False)
            return
        if game.get("finished"):
            await callback.answer(f"⌛ انتهت الجولة", show_alert=False)
            return

        if uid in game["answers"]:
            prev_label = _IQUIZ_OPTION_LABELS.get(game["answers"][uid]["answer"], "")
            await callback.answer(
                f"✋ أجبت بالفعل بـ ({prev_label}) — لا يمكن التغيير.",
                show_alert=True,
            )
            return

        elapsed      = time.time() - game["start_time"]
        correct_key  = game["question"]["answer"]
        is_correct   = chosen == correct_key
        points       = _iquiz_calc_points(elapsed) if is_correct else 0

        game["answers"][uid] = {
            "answer": chosen,
            "time":   round(elapsed, 2),
            "name":   user.first_name or "مجهول",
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

        count = len(game["answers"])
        secs_left = max(0, int(_IQUIZ_DURATION - elapsed))
        try:
            await bot.edit_message_text(
                inline_message_id=game["imid"],
                text=_iquiz_build_question_text(game["question"], count, secs_left),
                reply_markup=_iquiz_build_question_keyboard(sid, game["question"]),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception:
            pass

        chosen_label = _IQUIZ_OPTION_LABELS.get(chosen, chosen)
        chosen_text  = game["question"]["options"].get(chosen, chosen)
        if is_correct:
            rank = sum(1 for i in game["answers"].values() if i["answer"] == correct_key)
            medal = _IQUIZ_RANK_MEDALS.get(rank, f"#{rank}")
            speed_msg = f"{E.ZAP} سريع جداً" if elapsed <= 5 else f"{E.TARGET} ممتاز" if elapsed <= 15 else f"{E.THUMBS_UP} جيد"
            await callback.answer(
                strip_custom_emojis(f"{E.CHECK} إجابة صحيحة {speed_msg}\n{medal} المرتبة {rank} · +{points} نقطة"),
                show_alert=True,
            )
        else:
            await callback.answer(
                strip_custom_emojis(f"{E.CROSS} إجابة خاطئة\nاخترت: {chosen_label}) {chosen_text}"),
                show_alert=True,
            )
