"""لعبة أربعة على التوالي في رسائل Telegram Inline."""

from __future__ import annotations

import asyncio
import html
import logging
import secrets
import time

from aiogram import F
from aiogram.types import (
    CallbackQuery,
    ChosenInlineResult,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

logger = logging.getLogger(__name__)

ROWS = 6
COLUMNS = 7
EMPTY = 0
PLAYER_ONE = 1
PLAYER_TWO = 2
PLAYER_EMOJIS = {PLAYER_ONE: "🔴", PLAYER_TWO: "🟡"}
LOBBY_TIMEOUT = 120
TURN_TIMEOUT = 90

inline_c4_rooms: dict[str, dict] = {}
_inline_c4_locks: dict[str, asyncio.Lock] = {}


def _new_board() -> list[list[int]]:
    return [[EMPTY for _ in range(COLUMNS)] for _ in range(ROWS)]


def _room_id() -> str:
    return secrets.token_hex(5)


def _mention(user_id: int | None, name: str | None) -> str:
    if not user_id:
        return "بانتظار اللاعب الثاني..."
    safe_name = html.escape(name or "لاعب")
    return f'<a href="tg://user?id={user_id}">{safe_name}</a>'


def _player_number(room: dict, user_id: int) -> int | None:
    if user_id == room.get("player1"):
        return PLAYER_ONE
    if user_id == room.get("player2"):
        return PLAYER_TWO
    return None


def _winning_line(
    board: list[list[int]], row: int, column: int, player: int
) -> list[tuple[int, int]] | None:
    for row_step, col_step in ((0, 1), (1, 0), (1, 1), (1, -1)):
        line = [(row, column)]
        for sign in (-1, 1):
            next_row = row + row_step * sign
            next_col = column + col_step * sign
            while (
                0 <= next_row < ROWS
                and 0 <= next_col < COLUMNS
                and board[next_row][next_col] == player
            ):
                line.append((next_row, next_col))
                next_row += row_step * sign
                next_col += col_step * sign
        if len(line) >= 4:
            return line
    return None


def _drop_piece(room: dict, column: int) -> tuple[int, int] | None:
    for row in range(ROWS - 1, -1, -1):
        if room["board"][row][column] == EMPTY:
            room["board"][row][column] = room["current_player"]
            return row, column
    return None


def _board_full(board: list[list[int]]) -> bool:
    return all(cell != EMPTY for row in board for cell in row)


def _status_line(room: dict) -> str:
    status = room["status"]
    if status == "waiting":
        return "⏳ في انتظار لاعب ثانٍ... اضغط «انضم للعبة»"
    if status == "playing":
        current = room["current_player"]
        current_id = room.get(f"player{current}")
        current_name = room.get(f"player{current}_name")
        return f"🎮 الدور الآن: {PLAYER_EMOJIS[current]} {_mention(current_id, current_name)}"
    if status == "won":
        winner = room["winner"]
        winner_id = room.get(f"player{winner}")
        winner_name = room.get(f"player{winner}_name")
        return f"🏆 الفائز: {PLAYER_EMOJIS[winner]} {_mention(winner_id, winner_name)}"
    if status == "draw":
        return "🤝 تعادل — امتلأت اللوحة دون أربعة متتالية."
    if status == "resigned":
        winner = room["winner"]
        winner_id = room.get(f"player{winner}")
        winner_name = room.get(f"player{winner}_name")
        return f"🏆 الفائز بالاستسلام: {_mention(winner_id, winner_name)}"
    return "❌ انتهت اللعبة."


def _render(room: dict) -> str:
    return (
        "🎯 <b>أربعة على التوالي</b>\n\n"
        f"🔴 اللاعب الأول: {_mention(room.get('player1'), room.get('player1_name'))}\n"
        f"🟡 اللاعب الثاني: {_mention(room.get('player2'), room.get('player2_name'))}\n\n"
        f"{_status_line(room)}\n"
        "<blockquote>اختر عمودًا من اللوحة لإسقاط قطعتك.</blockquote>"
    )


def _keyboard(room: dict) -> InlineKeyboardMarkup:
    room_id = room["id"]
    status = room["status"]
    winning_cells = set(room.get("winning_line") or [])
    rows: list[list[InlineKeyboardButton]] = []

    for row in range(ROWS):
        row_buttons = []
        for column in range(COLUMNS):
            cell = room["board"][row][column]
            text = PLAYER_EMOJIS.get(cell, "⚪")
            callback = (
                f"c4i_m_{room_id}_{column}"
                if status == "playing"
                else f"c4i_n_{room_id}"
            )
            style = "success" if (row, column) in winning_cells else "primary"
            row_buttons.append(
                InlineKeyboardButton(
                    text=text, callback_data=callback, style=style
                )
            )
        rows.append(row_buttons)

    if status == "waiting":
        rows.append(
            [
                InlineKeyboardButton(
                    text="👥 انضم للعبة",
                    callback_data=f"c4i_j_{room_id}",
                    style="success",
                )
            ]
        )
    elif status == "playing":
        rows.append(
            [
                InlineKeyboardButton(
                    text="🏳️ استسلام",
                    callback_data=f"c4i_r_{room_id}",
                    style="danger",
                )
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📤 مشاركة مرة أخرى",
                    switch_inline_query="",
                    style="primary",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_inline_connectfour_result(room_id: str | None = None) -> InlineQueryResultArticle:
    """ينشئ نتيجة Inline وفق نظام الغرف العام في البوت."""
    room_id = room_id or _room_id()
    return InlineQueryResultArticle(
        id=room_id,
        title="🎯 أربعة على التوالي — العب مع صديق",
        description="أرسل لوحة قابلة للعب في أي محادثة",
        input_message_content=InputTextMessageContent(
            message_text=(
                "🎯 <b>أربعة على التوالي</b>\n\n"
                "👥 في انتظار لاعب ثانٍ للانضمام...\n"
                "اضغط «انضم للعبة» لبدء المباراة."
            ),
            parse_mode="HTML",
            disable_web_page_preview=True,
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="👥 انضم للعبة",
                        callback_data=f"ig_join_{room_id}",
                        style="success",
                    )
                ]
            ]
        ),
        thumbnail_url="https://i.imgur.com/Qdq3Bkd.png",
        thumbnail_width=72,
        thumbnail_height=72,
    )


async def _edit(room: dict, bot) -> None:
    inline_message_id = room.get("inline_message_id")
    if not inline_message_id:
        return
    try:
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=_render(room),
            reply_markup=_keyboard(room),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.warning("تعذر تحديث لوحة أربعة على التوالي inline: %s", exc)


async def _cancel_timers(room: dict) -> None:
    for key in ("lobby_timer", "turn_timer"):
        task = room.get(key)
        if task and not task.done():
            task.cancel()
        room[key] = None


async def _lobby_timeout(room_id: str, bot) -> None:
    await asyncio.sleep(LOBBY_TIMEOUT)
    room = inline_c4_rooms.get(room_id)
    if room and room["status"] == "waiting":
        room["status"] = "closed"
        await _edit(room, bot)


async def _turn_timeout(room_id: str, bot) -> None:
    await asyncio.sleep(TURN_TIMEOUT)
    room = inline_c4_rooms.get(room_id)
    if not room or room["status"] != "playing":
        return
    current = room["current_player"]
    room["resigned_by"] = current
    room["winner"] = PLAYER_TWO if current == PLAYER_ONE else PLAYER_ONE
    room["status"] = "resigned"
    await _edit(room, bot)


def _start_lobby_timer(room: dict, bot) -> None:
    room["lobby_timer"] = asyncio.create_task(_lobby_timeout(room["id"], bot))


def _start_turn_timer(room: dict, bot) -> None:
    old_task = room.get("turn_timer")
    if old_task and not old_task.done():
        old_task.cancel()
    room["turn_timer"] = asyncio.create_task(_turn_timeout(room["id"], bot))


def _create_room(room_id: str, inline_message_id: str | None = None) -> dict:
    return {
        "id": room_id,
        "inline_message_id": inline_message_id,
        "player1": None,
        "player1_name": None,
        "player2": None,
        "player2_name": None,
        "board": _new_board(),
        "current_player": PLAYER_ONE,
        "status": "waiting",
        "winner": None,
        "resigned_by": None,
        "winning_line": [],
        "lobby_timer": None,
        "turn_timer": None,
        "created_at": time.time(),
    }


async def _ensure_room(callback: CallbackQuery, bot, room_id: str) -> dict | None:
    room = inline_c4_rooms.get(room_id)
    if room:
        return room
    if not callback.inline_message_id:
        return None
    room = _create_room(room_id, callback.inline_message_id)
    room["player1"] = callback.from_user.id
    room["player1_name"] = callback.from_user.first_name or "لاعب"
    inline_c4_rooms[room_id] = room
    _start_lobby_timer(room, bot)
    return room


async def _join(callback: CallbackQuery, bot, room_id: str) -> None:
    room = await _ensure_room(callback, bot, room_id)
    if not room:
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return
    if room["status"] != "waiting":
        await callback.answer("اكتمل عدد اللاعبين أو انتهت اللعبة.", show_alert=True)
        return
    user = callback.from_user
    if user.id == room.get("player1"):
        await callback.answer("أنت اللاعب الأول بالفعل.", show_alert=True)
        return

    room["player2"] = user.id
    room["player2_name"] = user.first_name or "لاعب"
    room["status"] = "playing"
    await _cancel_timers(room)
    _start_turn_timer(room, bot)
    await _edit(room, bot)
    await callback.answer("تم انضمامك! الدور الآن للاعب الأحمر.")


async def _move(callback: CallbackQuery, bot, room_id: str, column: int) -> None:
    room = inline_c4_rooms.get(room_id)
    if not room or room["status"] != "playing":
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return

    lock = _inline_c4_locks.setdefault(room_id, asyncio.Lock())
    async with lock:
        player = _player_number(room, callback.from_user.id)
        if player is None:
            await callback.answer("لست أحد لاعبي هذه المباراة.", show_alert=True)
            return
        if player != room["current_player"]:
            await callback.answer("ليس دورك الآن.", show_alert=True)
            return
        if not 0 <= column < COLUMNS:
            await callback.answer("عمود غير صالح.", show_alert=True)
            return

        position = _drop_piece(room, column)
        if position is None:
            await callback.answer("هذا العمود ممتلئ.", show_alert=True)
            return

        row, col = position
        winning_line = _winning_line(room["board"], row, col, player)
        if winning_line:
            room["status"] = "won"
            room["winner"] = player
            room["winning_line"] = winning_line
            await _cancel_timers(room)
            answer = "🎉 فزت! أربعة على التوالي."
        elif _board_full(room["board"]):
            room["status"] = "draw"
            await _cancel_timers(room)
            answer = "🤝 انتهت الجولة بالتعادل."
        else:
            room["current_player"] = PLAYER_TWO if player == PLAYER_ONE else PLAYER_ONE
            _start_turn_timer(room, bot)
            answer = "تم إسقاط القطعة."

        await _edit(room, bot)
        await callback.answer(answer)


async def _resign(callback: CallbackQuery, bot, room_id: str) -> None:
    room = inline_c4_rooms.get(room_id)
    if not room or room["status"] != "playing":
        await callback.answer("انتهت اللعبة.", show_alert=True)
        return
    player = _player_number(room, callback.from_user.id)
    if player is None:
        await callback.answer("لست أحد لاعبي هذه المباراة.", show_alert=True)
        return
    room["resigned_by"] = player
    room["winner"] = PLAYER_TWO if player == PLAYER_ONE else PLAYER_ONE
    room["status"] = "resigned"
    await _cancel_timers(room)
    await _edit(room, bot)
    await callback.answer("تم تسجيل استسلامك.")


def register_inline_connectfour_callbacks(dp, bot) -> None:
    """يسجّل أزرار اللوحة فقط؛ اللوبي يمر عبر معالجات inline العامة."""

    @dp.callback_query(F.data.startswith("c4i_m_"))
    async def inline_connectfour_move(callback: CallbackQuery):
        payload = callback.data.removeprefix("c4i_m_")
        try:
            room_id, column_text = payload.rsplit("_", 1)
        except ValueError:
            await callback.answer("حركة غير صالحة.", show_alert=True)
            return
        try:
            column = int(column_text)
        except ValueError:
            await callback.answer("عمود غير صالح.", show_alert=True)
            return
        await _move(callback, bot, room_id, column)

    @dp.callback_query(F.data.startswith("c4i_r_"))
    async def inline_connectfour_resign(callback: CallbackQuery):
        await _resign(callback, bot, callback.data.removeprefix("c4i_r_"))

    @dp.callback_query(F.data.startswith("c4i_n_"))
    async def inline_connectfour_noop(callback: CallbackQuery):
        await callback.answer("انتهت هذه الجولة. اضغط «مشاركة مرة أخرى» لبدء مباراة جديدة.")