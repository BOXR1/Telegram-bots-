"""
مساعدات لعبة من سيربح المليون الـ Inline
"""

import asyncio
import html
import logging

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)

_MILL_TIMEOUT_SECONDS = 600


async def _expire_mill_game(sid: str, bot) -> None:
    """ينتظر مدة معيّنة ثم يُغلق لعبة المليون الإنلاين المهجورة."""
    await asyncio.sleep(_MILL_TIMEOUT_SECONDS)
    from SCR.handlers.inline_games._state import inline_mill_games
    from SCR.handlers.inline_games._helpers_common import _started_keyboard
    g = inline_mill_games.pop(sid, None)
    if not g:
        return
    imid = g.get("imid")
    if not imid:
        return
    try:
        await bot.edit_message_text(
            inline_message_id=imid,
            text=(
                f"{E.MONEY} <b>من سيربح المليون</b>\n\n"
                f"{E.TIMER} انتهى وقت اللعبة\n\n"
                f"<blockquote>{E.PERSON} <b>{html.escape(g.get('player_name') or 'لاعب')}</b>\n"
                f"توقّفت اللعبة بعد 10 دقائق من الخمول</blockquote>\n\n"
                f"{E.SAD2} حظ أوفر في المرة القادمة"
            ),
            reply_markup=_started_keyboard(),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.debug(f"imill expire error ({sid}): {e}")


def _imill_build_keyboard(sid: str, g: dict) -> InlineKeyboardMarkup:
    question = g["questions"][g["level"] - 1]
    removed  = g.get("removed_options", [])
    rows = []
    for i in range(4):
        if i in removed:
            continue
        rows.append([InlineKeyboardButton(
            text=f"{chr(65+i)}: {question['options'][i]}",
            callback_data=f"imill_{sid}_{i}",
            style="primary"
        )])
    lifeline_row = []
    if "5050" not in g["used_lifelines"]:
        lifeline_row.append(InlineKeyboardButton(text="✂️ 50:50", callback_data=f"imill_{sid}_5050",
            style="primary"))
    if "phone" not in g["used_lifelines"]:
        lifeline_row.append(InlineKeyboardButton(text="📞 صديق", callback_data=f"imill_{sid}_ph",
            style="primary"))
    if lifeline_row:
        rows.append(lifeline_row)
    row2 = []
    if "audience" not in g["used_lifelines"]:
        row2.append(InlineKeyboardButton(text="👥 جمهور", callback_data=f"imill_{sid}_au",
            style="primary"))
    row2.append(InlineKeyboardButton(text="💰 انسحب", callback_data=f"imill_{sid}_wk",
            style="primary"))
    rows.append(row2)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _imill_text(g: dict, note: str = "") -> str:
    question = g["questions"][g["level"] - 1]
    prize_text = f"المستوى {g['level']}/15 — الجائزة: {question['prize']}"
    if question.get("is_safe_haven"):
        prize_text += f" {E.SHIELD}"
    text = (
        f"{E.MONEY} <b>من سيربح المليون</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
        f"{prize_text}</blockquote>\n"
    )
    if note:
        text += f"\n{note}\n"
    text += f"\n{E.QUESTION} {question['question']}"
    return text


def _imill_safe_prize(level: int) -> str:
    if level >= 10:
        return "$32,000"
    elif level >= 5:
        return "$1,000"
    return "$0"
