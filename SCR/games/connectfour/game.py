from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any, Union

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from SCR.config import FORCE_CHANNEL, GAME_TIMEOUTS
from SCR.games.common import (
    check_bot_admin,
    check_private_chat_access,
    check_subscription,
    cleanup_user_sessions,
    create_subscription_keyboard,
    create_user_mention,
    get_bot,
    is_group_chat,
    send_private_block_required,
    update_game_stats,
)
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)
router = Router(name="connectfour")

ROWS = 6
COLUMNS = 7
EMPTY = 0
PLAYER_ONE = 1
PLAYER_TWO = 2
PLAYER_EMOJIS = {PLAYER_ONE: "🔴", PLAYER_TWO: "🟡"}
LOBBY_TIMEOUT = 120
TURN_TIMEOUT = GAME_TIMEOUTS.get("connectfour", 90)

# تُحفظ بنفس طريقة بقية الألعاب، وتلتقطها آلية حفظ الحالة العامة في البوت.
connectfour_rooms: dict[str, dict[str, Any]] = {}


def _new_board() -> list[list[int]]:
    return [[EMPTY for _ in range(COLUMNS)] for _ in range(ROWS)]


def _room_id() -> str:
    return secrets.token_hex(4)


def _room_player(room: dict[str, Any], player_number: int) -> tuple[int, str] | None:
    user_id = room.get(f"player{player_number}")
    if not user_id:
        return None
    return user_id, room.get(f"player{player_number}_name") or "لاعب"


def _mention(room: dict[str, Any], player_number: int) -> str:
    player = _room_player(room, player_number)
    if not player:
        return "بانتظار اللاعب الثاني..."
    return create_user_mention(player[1], player[0])


def _other_player(room: dict[str, Any], user_id: int) -> int | None:
    if user_id == room.get("player1"):
        return room.get("player2")
    if user_id == room.get("player2"):
        return room.get("player1")
    return None


def _player_number(room: dict[str, Any], user_id: int) -> int | None:
    if user_id == room.get("player1"):
        return PLAYER_ONE
    if user_id == room.get("player2"):
        return PLAYER_TWO
    return None


def _winning_line(board: list[list[int]], row: int, column: int, player: int) -> list[tuple[int, int]] | None:
    directions = ((0, 1), (1, 0), (1, 1), (1, -1))
    for row_step, col_step in directions:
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


def _drop_piece(room: dict[str, Any], column: int) -> tuple[int, int] | None:
    board = room["board"]
    for row in range(ROWS - 1, -1, -1):
        if board[row][column] == EMPTY:
            board[row][column] = room["current_player"]
            return row, column
    return None


def _board_full(board: list[list[int]]) -> bool:
    return all(cell != EMPTY for row in board for cell in row)


def _quote(text: str) -> str:
    return f"<blockquote>«{text}»</blockquote>"


def render_game(room: dict[str, Any]) -> str:
    status = room["status"]
    lines = [
        "🎯 <b>أربعة على التوالي</b>",
        "",
        "🔴 اللاعب الأول: " + _mention(room, PLAYER_ONE),
        "🟡 اللاعب الثاني: " + _mention(room, PLAYER_TWO),
    ]

    if status == "waiting":
        lines.extend(
            [
                "",
                "⏳ بانتظار لاعب ثانٍ للانضمام.",
                _quote("أربع قطع متتالية تبدأ بخطوة واحدة."),
            ]
        )
    elif status == "playing":
        current = room["current_player"]
        lines.extend(
            [
                "",
                f"🎮 الدور الآن: {PLAYER_EMOJIS[current]} {_mention(room, current)}",
                f"⏱️ المهلة: {TURN_TIMEOUT} ثانية",
                _quote("خطّط لحركتك؛ فالقطعة الواحدة قد تغيّر مسار المباراة."),
            ]
        )
    elif status == "won":
        winner = room["winner"]
        loser = PLAYER_TWO if winner == PLAYER_ONE else PLAYER_ONE
        lines.extend(
            [
                "",
                "🏆 <b>انتهت اللعبة!</b>",
                f"🎉 الفائز: {PLAYER_EMOJIS[winner]} {_mention(room, winner)}",
                f"💔 الخاسر: {PLAYER_EMOJIS[loser]} {_mention(room, loser)}",
                _quote("الفوز لمن يرى الطريق قبل أن يراه الآخر."),
            ]
        )
    elif status == "draw":
        lines.extend(
            [
                "",
                "🤝 <b>تعادل!</b>",
                "امتلأت اللوحة دون تكوين أربعة متتالية.",
                _quote("حين تمتلئ اللوحة، يبقى الذكاء هو الفائز."),
            ]
        )
    elif status == "resigned":
        resigned_by = room["resigned_by"]
        winner = room["winner"]
        lines.extend(
            [
                "",
                "🏳️ <b>انتهت اللعبة بالاستسلام.</b>",
                f"🏆 الفائز: {PLAYER_EMOJIS[winner]} {_mention(room, winner)}",
                f"🏳️ المستسلم: {PLAYER_EMOJIS[resigned_by]} {_mention(room, resigned_by)}",
                _quote("الانسحاب من جولة لا يعني نهاية المنافسة."),
            ]
        )
    elif status == "closed":
        lines.extend(["", "❌ <b>أُغلقت اللعبة.</b>", _quote("لكل مباراة نهاية، ولكل نهاية جولة جديدة.")])
    return "\n".join(lines)


def _game_keyboard(room: dict[str, Any]) -> InlineKeyboardMarkup:
    room_id = room["id"]
    status = room["status"]
    winning_cells = set(room.get("winning_line") or [])
    rows: list[list[InlineKeyboardButton]] = []

    for row in range(ROWS):
        buttons = []
        for column in range(COLUMNS):
            cell = room["board"][row][column]
            text = PLAYER_EMOJIS.get(cell, "⚪")
            style = "success" if (row, column) in winning_cells else "primary"
            callback = (
                f"c4_col_{room_id}_{column}"
                if status == "playing"
                else f"c4_noop_{room_id}"
            )
            buttons.append(InlineKeyboardButton(text=text, callback_data=callback, style=style))
        rows.append(buttons)

    if status == "waiting":
        rows.append(
            [
                InlineKeyboardButton(
                    text="👥 انضم إلى اللعبة",
                    callback_data=f"c4_join_{room_id}",
                    style="success",
                )
            ]
        )
    elif status == "playing":
        rows.append(
            [
                InlineKeyboardButton(
                    text="🏳️ استسلام",
                    callback_data=f"c4_resign_{room_id}",
                    style="danger",
                )
            ]
        )
    elif status in {"won", "draw", "resigned"}:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔄 جولة جديدة",
                    callback_data=f"c4_new_{room_id}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🏠 القائمة",
                    callback_data="main_menu",
                    style="danger",
                ),
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔄 لعبة جديدة",
                    callback_data="game_connectfour",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🏠 القائمة",
                    callback_data="main_menu",
                    style="danger",
                ),
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def cancel_room_timer(room_id: str) -> None:
    room = connectfour_rooms.get(room_id)
    if not room:
        return
    for key in ("lobby_timer", "turn_timer"):
        task = room.get(key)
        if task and not task.done():
            task.cancel()
        room[key] = None


async def _record_finished_game(room: dict[str, Any], draw: bool = False) -> None:
    if room.get("stats_recorded") or not room.get("player2"):
        return
    room["stats_recorded"] = True
    try:
        if draw:
            await update_game_stats(room["player1"], room["chat_id"], "connectfour", False)
            await update_game_stats(room["player2"], room["chat_id"], "connectfour", False)
        else:
            winner = room["winner"]
            loser = room["player2"] if winner == PLAYER_ONE else room["player1"]
            await update_game_stats(winner, room["chat_id"], "connectfour", True)
            await update_game_stats(loser, room["chat_id"], "connectfour", False)
    except Exception:
        logger.exception("تعذر تسجيل إحصاءات لعبة أربعة على التوالي")


async def _edit_room_message(room: dict[str, Any]) -> None:
    message_id = room.get("message_id")
    if not message_id:
        return
    try:
        bot = get_bot()
        await bot.edit_message_text(
            chat_id=room["chat_id"],
            message_id=message_id,
            text=render_game(room),
            reply_markup=_game_keyboard(room),
            parse_mode="HTML",
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.debug("تعذر تحديث لوحة أربعة على التوالي: %s", exc)


async def _lobby_timeout(room_id: str) -> None:
    room = connectfour_rooms.get(room_id)
    if not room:
        return
    await asyncio.sleep(LOBBY_TIMEOUT)
    room = connectfour_rooms.get(room_id)
    if room and room["status"] == "waiting":
        room["status"] = "closed"
        await _edit_room_message(room)


async def _turn_timeout(room_id: str) -> None:
    room = connectfour_rooms.get(room_id)
    if not room or room["status"] != "playing":
        return
    await asyncio.sleep(TURN_TIMEOUT)
    room = connectfour_rooms.get(room_id)
    if not room or room["status"] != "playing":
        return
    room["resigned_by"] = room["current_player"]
    room["winner"] = PLAYER_TWO if room["current_player"] == PLAYER_ONE else PLAYER_ONE
    room["status"] = "resigned"
    await _record_finished_game(room)
    await _edit_room_message(room)


def _start_lobby_timer(room: dict[str, Any]) -> None:
    room["lobby_timer"] = asyncio.create_task(_lobby_timeout(room["id"]))


def _start_turn_timer(room: dict[str, Any]) -> None:
    old_task = room.get("turn_timer")
    if old_task and not old_task.done():
        old_task.cancel()
    room["turn_timer"] = asyncio.create_task(_turn_timeout(room["id"]))


async def _remove_user_rooms(user_id: int, chat_id: int) -> None:
    for room_id, room in list(connectfour_rooms.items()):
        if room.get("chat_id") == chat_id and user_id in (room.get("player1"), room.get("player2")):
            await cancel_room_timer(room_id)
            connectfour_rooms.pop(room_id, None)


async def _private_explanation(event: Union[Message, CallbackQuery]) -> None:
    message = event.message if isinstance(event, CallbackQuery) else event
    if message is None:
        return
    from SCR.games.common import get_bot_username

    bot_username = await get_bot_username()
    text = (
        "🎯 <b>أربعة على التوالي</b>\n\n"
        "لعبة جماعية بين لاعبين على لوحة 6×7.\n"
        "أسقط قطعك في الأعمدة، وكن أول من يصنع أربعة رموز متتالية.\n\n"
        "📍 للبدء: أضف البوت إلى مجموعة ثم اكتب:\n"
        "<code>أربعة على التوالي</code>\n\n"
        + _quote("التخطيط الجيد يصنع الفوز قبل الحركة الأخيرة.")
    )
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ أضف البوت إلى مجموعة",
                    url=f"https://t.me/{bot_username}?startgroup=true",
                    style="success",
                )
            ],
            [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
        ]
    )
    if isinstance(event, CallbackQuery):
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        await event.answer()
    else:
        await message.answer(text, reply_markup=keyboard, parse_mode="HTML")


async def connectfour_command(event: Union[Message, CallbackQuery]) -> None:
    message = event.message if isinstance(event, CallbackQuery) else event
    user = event.from_user
    if message is None or user is None:
        return

    if not is_group_chat(message.chat.id, user.id):
        await _private_explanation(event)
        return

    if not await check_private_chat_access(user.id, message.chat.id):
        await send_private_block_required(message, create_user_mention(user.first_name, user.id))
        return

    if not await check_bot_admin(message.chat.id):
        answer = "يجب رفع البوت مشرفاً في المجموعة أولاً."
        if isinstance(event, CallbackQuery):
            await event.answer(answer, show_alert=True)
        else:
            await message.answer(answer)
        return

    if not await check_subscription(user.id):
        text = (
            f"{E.LOCK} {create_user_mention(user.first_name, user.id)}\n\n"
            f"اشترك في القناة لاستخدام اللعبة:\n{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            "ثم اضغط «تحقق من الاشتراك»."
        )
        if isinstance(event, CallbackQuery):
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    await cleanup_user_sessions(user.id, message.chat.id)
    await _remove_user_rooms(user.id, message.chat.id)

    room_id = _room_id()
    room = {
        "id": room_id,
        "chat_id": message.chat.id,
        "message_id": None,
        "player1": user.id,
        "player1_name": user.full_name or "اللاعب الأول",
        "player2": None,
        "player2_name": None,
        "board": _new_board(),
        "current_player": PLAYER_ONE,
        "status": "waiting",
        "winner": None,
        "resigned_by": None,
        "winning_line": [],
        "stats_recorded": False,
        "created_at": time.time(),
        "lobby_timer": None,
        "turn_timer": None,
    }
    connectfour_rooms[room_id] = room

    sent: Message | None = None
    if isinstance(event, CallbackQuery):
        try:
            sent = await message.edit_text(
                render_game(room),
                reply_markup=_game_keyboard(room),
                parse_mode="HTML",
            )
        except Exception:
            sent = await message.answer(render_game(room), reply_markup=_game_keyboard(room), parse_mode="HTML")
        await event.answer()
    else:
        sent = await message.answer(render_game(room), reply_markup=_game_keyboard(room), parse_mode="HTML")

    room["message_id"] = sent.message_id if sent else message.message_id
    _start_lobby_timer(room)


async def join_connectfour(callback: CallbackQuery) -> None:
    if not callback.data or callback.message is None:
        await callback.answer()
        return
    room_id = callback.data.removeprefix("c4_join_")
    room = connectfour_rooms.get(room_id)
    if not room:
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return
    if room["status"] != "waiting":
        await callback.answer("اكتمل عدد اللاعبين.", show_alert=True)
        return
    if callback.from_user.id == room["player1"]:
        await callback.answer("أنت منشئ اللعبة بالفعل.", show_alert=True)
        return

    room["player2"] = callback.from_user.id
    room["player2_name"] = callback.from_user.full_name or "اللاعب الثاني"
    room["status"] = "playing"
    await cancel_room_timer(room_id)
    await _edit_room_message(room)
    _start_turn_timer(room)
    await callback.answer("تم الانضمام! الدور الآن للاعب الأول.")


async def move_connectfour(callback: CallbackQuery) -> None:
    if not callback.data or callback.message is None:
        await callback.answer()
        return
    parts = callback.data.split("_")
    if len(parts) != 4:
        await callback.answer("حركة غير صالحة.", show_alert=True)
        return
    room = connectfour_rooms.get(parts[2])
    try:
        column = int(parts[3])
    except ValueError:
        await callback.answer("عمود غير صالح.", show_alert=True)
        return

    if not room:
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return
    if room["status"] != "playing":
        await callback.answer("انتهت اللعبة.", show_alert=True)
        return
    player_number = _player_number(room, callback.from_user.id)
    if player_number is None:
        await callback.answer("لست أحد لاعبي هذه اللعبة.", show_alert=True)
        return
    if player_number != room["current_player"]:
        await callback.answer("ليس دورك الآن.", show_alert=True)
        return
    if not 0 <= column < COLUMNS:
        await callback.answer("هذا العمود غير صالح.", show_alert=True)
        return

    position = _drop_piece(room, column)
    if position is None:
        await callback.answer("هذا العمود ممتلئ، اختر عموداً آخر.", show_alert=True)
        return

    row, col = position
    winning_line = _winning_line(room["board"], row, col, player_number)
    if winning_line:
        room["status"] = "won"
        room["winner"] = player_number
        room["winning_line"] = winning_line
        await cancel_room_timer(room["id"])
        await _record_finished_game(room)
        answer = "🎉 فزت! أربعة على التوالي."
    elif _board_full(room["board"]):
        room["status"] = "draw"
        await cancel_room_timer(room["id"])
        await _record_finished_game(room, draw=True)
        answer = "🤝 انتهت الجولة بالتعادل."
    else:
        room["current_player"] = PLAYER_TWO if player_number == PLAYER_ONE else PLAYER_ONE
        _start_turn_timer(room)
        answer = "تم إسقاط القطعة."

    await _edit_room_message(room)
    await callback.answer(answer)


async def resign_connectfour(callback: CallbackQuery) -> None:
    if not callback.data or callback.message is None:
        await callback.answer()
        return
    room = connectfour_rooms.get(callback.data.removeprefix("c4_resign_"))
    if not room:
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return
    if room["status"] != "playing":
        await callback.answer("انتهت اللعبة.", show_alert=True)
        return
    player_number = _player_number(room, callback.from_user.id)
    if player_number is None:
        await callback.answer("لست أحد لاعبي هذه اللعبة.", show_alert=True)
        return

    room["resigned_by"] = player_number
    room["winner"] = PLAYER_TWO if player_number == PLAYER_ONE else PLAYER_ONE
    room["status"] = "resigned"
    await cancel_room_timer(room["id"])
    await _record_finished_game(room)
    await _edit_room_message(room)
    await callback.answer("تم تسجيل استسلامك.")


async def new_connectfour(callback: CallbackQuery) -> None:
    if not callback.data or callback.message is None:
        await callback.answer()
        return
    room = connectfour_rooms.get(callback.data.removeprefix("c4_new_"))
    if not room:
        await callback.answer("انتهت صلاحية هذه اللعبة.", show_alert=True)
        return
    if callback.from_user.id not in (room["player1"], room["player2"]):
        await callback.answer("هذه الجولة للاعبَي اللعبة فقط.", show_alert=True)
        return
    await cancel_room_timer(room["id"])
    room.update(
        {
            "board": _new_board(),
            "current_player": PLAYER_ONE,
            "status": "playing",
            "winner": None,
            "resigned_by": None,
            "winning_line": [],
            "stats_recorded": False,
        }
    )
    await _edit_room_message(room)
    _start_turn_timer(room)
    await callback.answer("بدأت جولة جديدة!")


async def noop_connectfour(callback: CallbackQuery) -> None:
    await callback.answer("هذه الجولة انتهت. اضغط «جولة جديدة».")


def register(dp) -> None:
    router.message.register(
        connectfour_command,
        F.text.in_(["أربعة على التوالي", "اربعة على التوالي", "أربعة", "اربعة"]),
    )
    router.callback_query.register(connectfour_command, F.data == "game_connectfour")
    router.callback_query.register(join_connectfour, F.data.startswith("c4_join_"))
    router.callback_query.register(move_connectfour, F.data.startswith("c4_col_"))
    router.callback_query.register(resign_connectfour, F.data.startswith("c4_resign_"))
    router.callback_query.register(new_connectfour, F.data.startswith("c4_new_"))
    router.callback_query.register(noop_connectfour, F.data.startswith("c4_noop_"))
    dp.include_router(router)