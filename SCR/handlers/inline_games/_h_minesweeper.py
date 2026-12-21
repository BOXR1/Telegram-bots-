"""معالج كاشف الألغام للوضع الإنلاين."""

import html
import logging
import time

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.utils.emojis import E
from SCR.handlers.inline_games._state import inline_ms_games
from SCR.handlers.inline_games._helpers_ms import (
    _IMS_ROWS, _IMS_COLS, _IMS_MINES,
    _ims_place_mines, _ims_flood, _ims_is_won,
    _ims_build_keyboard, _ims_text,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("ims_"))
    async def inline_ms_handler(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        data = callback.data
        if data == "ims_x":
            await callback.answer()
            return

        parts = data.split("_")
        if len(parts) < 3:
            await callback.answer()
            return

        sid    = parts[1]
        action = parts[2]

        g = inline_ms_games.get(sid)
        if not g:
            await callback.answer("⚠️ اللعبة انتهت أو لم تُعثر عليها", show_alert=True)
            return

        if g["player_id"] != callback.from_user.id:
            await callback.answer("🚫 هذه ليست لعبتك", show_alert=True)
            return

        if g["game_over"]:
            await callback.answer("🔚 اللعبة انتهت", show_alert=False)
            return

        if action == "n":
            g.update({
                "mines": set(), "revealed": set(), "flagged": set(),
                "flag_mode": False, "game_over": False, "won": False,
                "start_time": time.time(),
            })
            new_text = (
                f"{E.BOMB} <b>كاشف الألغام</b>\n\n"
                f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                f"{E.CHART} {_IMS_ROWS}×{_IMS_COLS} | {E.BOMB} ألغام: {_IMS_MINES}\n\n"
                f"🟦 = مخفي  |  {E.FLAG2} = علامة\n"
                f"⬜ = آمن  |  {E.BOMB} = لغم\n\n"
                f"{E.BULB} <i>اضغط على أي خلية للبدء</i>"
            )
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"], text=new_text,
                    reply_markup=_ims_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"ims new game error: {e}")
            await callback.answer("جولة جديدة")
            return

        if action == "f":
            g["flag_mode"] = not g["flag_mode"]
            mode = f"مفعّل {E.FLAG2}" if g["flag_mode"] else f"معطّل {E.UNLOCK}"
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"], text=_ims_text(g),
                    reply_markup=_ims_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"ims flag toggle error: {e}")
            await callback.answer(f"وضع العلم: {mode}")
            return

        if action.isdigit() and len(parts) == 4:
            row, col = int(action), int(parts[3])
            cell = (row, col)
            mines    = g["mines"]
            revealed = g["revealed"]
            flagged  = g["flagged"]

            if cell in revealed:
                await callback.answer("هذه الخلية مكشوفة بالفعل")
                return

            if g["flag_mode"]:
                if cell in flagged:
                    flagged.discard(cell)
                    await callback.answer(f"🚩 أُزيلت العلامة")
                else:
                    flagged.add(cell)
                    await callback.answer(f"🚩 وُضعت علامة لغم")
            else:
                if cell in flagged:
                    await callback.answer("أزل العلامة أولاً لكشف هذه الخلية")
                    return
                if not mines:
                    mines = _ims_place_mines(row, col)
                    g["mines"] = mines

                if cell in mines:
                    g["game_over"] = True
                    g["won"] = False
                    revealed.update(mines)
                    elapsed = time.time() - g["start_time"]
                    result_text = (
                        f"{E.EXPLOSION} <b>انفجر اللغم</b>\n\n"
                        f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                        f"{E.BOMB} كانت هناك {_IMS_MINES} ألغام مخفية\n"
                        f"{E.TIMER} الوقت: {elapsed:.1f} ثانية\n\n"
                        f"{E.SAD2} حظ أوفر في المرة القادمة"
                    )
                    try:
                        await bot.edit_message_text(
                            inline_message_id=g["imid"], text=result_text,
                            reply_markup=_ims_build_keyboard(sid, g, exploded=cell),
                            parse_mode="HTML",
                        )
                    except Exception as e:
                        logger.debug(f"ims explode error: {e}")
                    await callback.answer(f"💥 انفجر اللغم", show_alert=True)
                    return
                else:
                    _ims_flood(mines, revealed, row, col)

                if _ims_is_won(mines, revealed):
                    g["game_over"] = True
                    g["won"] = True
                    flagged.update(mines)
                    elapsed = time.time() - g["start_time"]
                    result_text = (
                        f"{E.PARTY} <b>فزت نجحت في تجنب كل الألغام</b>\n\n"
                        f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                        f"{E.BOMB} الألغام: {_IMS_MINES}/{_IMS_MINES}\n"
                        f"{E.TIMER} الوقت: {elapsed:.1f} ثانية\n\n"
                        f"{E.TROPHY} أنت الكاشف"
                    )
                    try:
                        await bot.edit_message_text(
                            inline_message_id=g["imid"], text=result_text,
                            reply_markup=_ims_build_keyboard(sid, g), parse_mode="HTML",
                        )
                    except Exception as e:
                        logger.debug(f"ims win error: {e}")
                    await callback.answer(f"🎉 فزت", show_alert=True)
                    return

            await callback.answer()
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"], text=_ims_text(g),
                    reply_markup=_ims_build_keyboard(sid, g), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"ims cell update error: {e}")
            return

        await callback.answer()
