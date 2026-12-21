"""
مساعدات لعبة إكس أو 8×8 الـ Inline
"""

import html
import SCR.config as _cfg
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

_XO8_SIZE  = 8
_XO8_WIN   = 5
_XO8_EMPTY = "·"


def _xo8_link(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{html.escape(name or "لاعب")}</a>'


def _xo8_keyboard(short_id: str, board: list) -> InlineKeyboardMarkup:
    rows = []
    for r in range(_XO8_SIZE):
        row = []
        for c in range(_XO8_SIZE):
            pos = r * _XO8_SIZE + c
            row.append(InlineKeyboardButton(text=board[pos], callback_data=f"ixo8_{short_id}_{pos}",
            style="primary"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🏳️ استسلام", callback_data=f"ixo8_{short_id}_resign",
            style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _xo8_keyboard_finished(short_id: str, board: list,
                            winner_sym: str | None = None) -> InlineKeyboardMarkup:
    """
    لوحة 8×8 النهائية — الأزرار بألوان الفائز/الخاسر + أزرار إجراءات.
    • الفائز  → success (أخضر)
    • الخاسر  → danger  (أحمر)
    • فارغة   → primary (أزرق)
    • تعادل / بدون فائز → كل الأزرار أزرق
    """
    loser_sym = None
    if winner_sym:
        loser_sym = "⭕" if winner_sym == "❌" else "❌"
    rows = []
    for r in range(_XO8_SIZE):
        row = []
        for c in range(_XO8_SIZE):
            pos = r * _XO8_SIZE + c
            cell = board[pos]
            if winner_sym and cell == winner_sym:
                style = "success"
            elif loser_sym and cell == loser_sym:
                style = "danger"
            else:
                style = "primary"
            row.append(InlineKeyboardButton(
                text=cell, callback_data=f"ixo8_{short_id}_{pos}", style=style
            ))
        rows.append(row)
    rows.append([
        InlineKeyboardButton(text="🎮 العب مرة أخرى",
                             switch_inline_query="xo8", style="primary"),
        InlineKeyboardButton(text="🏠 القائمة",
                             url=f"https://t.me/{_cfg.BOT_USERNAME}?start=menu",
                             style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _xo8_text(g: dict, notice: str = "") -> str:
    p1 = _xo8_link(g["p1_id"], g["p1_name"])
    p2 = _xo8_link(g["p2_id"], g["p2_name"])
    turn = p1 if g["current_turn"] == g["p1_id"] else p2
    extra = f"\n\n{notice}" if notice else ""
    return (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"<blockquote>{E.CROSS} {p1}\n"
        f"⭕ {p2}</blockquote>\n\n"
        f"{E.TARGET} الفوز: <b>{_XO8_WIN}</b> رموز متتالية\n"
        f"{E.REFRESH} الدور: {turn}{extra}"
    )


def _xo8_winner(board: list, last_pos: int, symbol: str) -> bool:
    row, col = divmod(last_pos, _XO8_SIZE)
    directions = ((1, 0), (0, 1), (1, 1), (1, -1))
    for dr, dc in directions:
        count = 1
        for sign in (1, -1):
            rr = row + dr * sign
            cc = col + dc * sign
            while 0 <= rr < _XO8_SIZE and 0 <= cc < _XO8_SIZE and board[rr * _XO8_SIZE + cc] == symbol:
                count += 1
                rr += dr * sign
                cc += dc * sign
        if count >= _XO8_WIN:
            return True
    return False


import asyncio as _asyncio
import logging as _logging

_XO8_INACTIVITY_TIMEOUT = 10 * 60   # 10 دقائق بلا نشاط
_logger_xo8_timeout = _logging.getLogger(__name__)


async def _xo8_timeout_handler(short_id: str, bot) -> None:
    """ينظّف اللعبة المتروكة بعد 10 دقائق خمول ويُحرر الذاكرة."""
    await _asyncio.sleep(_XO8_INACTIVITY_TIMEOUT)
    from SCR.handlers.inline_games._state import inline_xo8_games
    g = inline_xo8_games.pop(short_id, None)
    if not g:
        return
    _logger_xo8_timeout.info(f"[inline-xo8] تنظيف لعبة متروكة: {short_id}")
    try:
        await bot.edit_message_text(
            inline_message_id=g["imid"],
            text=(
                "❎ <b>إكس أو 8×8</b>\n\n"
                "⏱️ <b>انتهت اللعبة بسبب انعدام النشاط (10 دقائق)</b>\n\n"
                f"<blockquote>❌ {_xo8_link(g['p1_id'], g['p1_name'])}\n"
                f"⭕ {_xo8_link(g['p2_id'], g['p2_name'])}</blockquote>"
            ),
            reply_markup=_xo8_keyboard_finished(short_id, g["board"]),
            parse_mode="HTML",
        )
    except Exception as e:
        _logger_xo8_timeout.debug(f"[inline-xo8] فشل تعديل رسالة المهلة: {e}")


def _xo8_start_timeout(short_id: str, bot) -> None:
    """يبدأ مؤقت الخمول ويحفظ الـ task في حالة اللعبة."""
    from SCR.handlers.inline_games._state import inline_xo8_games
    g = inline_xo8_games.get(short_id)
    if not g:
        return
    task = _asyncio.create_task(
        _xo8_timeout_handler(short_id, bot),
        name=f"xo8_timeout_{short_id}",
    )
    g["timeout_task"] = task


def _xo8_reset_timeout(short_id: str, bot) -> None:
    """يلغي المؤقت القديم ويبدأ واحداً جديداً بعد كل حركة."""
    from SCR.handlers.inline_games._state import inline_xo8_games
    g = inline_xo8_games.get(short_id)
    if not g:
        return
    old = g.get("timeout_task")
    if old and not old.done():
        old.cancel()
    _xo8_start_timeout(short_id, bot)


def _xo8_cancel_timeout(short_id: str) -> None:
    """يلغي المؤقت عند انتهاء اللعبة (فوز / تعادل / استسلام)."""
    from SCR.handlers.inline_games._state import inline_xo8_games
    g = inline_xo8_games.get(short_id)
    if not g:
        return
    task = g.get("timeout_task")
    if task and not task.done():
        task.cancel()


def _xo8_final_text(g: dict, winner_id: int | None, resigned_name: str = "") -> str:
    p1 = _xo8_link(g["p1_id"], g["p1_name"])
    p2 = _xo8_link(g["p2_id"], g["p2_name"])
    board_lines = []
    for r in range(_XO8_SIZE):
        board_lines.append(" ".join(g["board"][r * _XO8_SIZE:(r + 1) * _XO8_SIZE]))
    board_text = "\n".join(board_lines)
    if winner_id:
        winner = p1 if winner_id == g["p1_id"] else p2
        result = f"{E.TROPHY} <b>الفائز: {winner}</b>"
        if resigned_name:
            result = f"{E.WHITE_FLAG} <b>{html.escape(resigned_name)}</b> استسلم\n{result}"
    else:
        result = f"{E.HANDSHAKE} <b>تعادل امتلأت اللوحة بدون فائز.</b>"
    return (
        f"❎ <b>إكس أو 8×8 انتهت</b>\n\n"
        f"<code>{board_text}</code>\n\n"
        f"{result}\n\n"
        f"<blockquote>{E.CROSS} {p1}\n⭕ {p2}</blockquote>"
    )
