from __future__ import annotations

import asyncio
import html
import logging
import secrets
import time
from typing import Any, Union

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from SCR.games.wouldrather.data import WouldRatherQuestion, pick_question

logger = logging.getLogger(__name__)
router = Router(name="wouldrather")

wouldrather_rooms: dict[str, dict[str, Any]] = {}
_room_locks: dict[str, asyncio.Lock] = {}
ROOM_TTL = 24 * 60 * 60
OPTION_A_MARK = "🅰️"
OPTION_B_MARK = "🅱️"


def _room_id() -> str:
    return secrets.token_hex(5)


def _question_payload(question: WouldRatherQuestion) -> dict[str, str]:
    return {
        "id": question.id,
        "prompt": question.prompt,
        "option_a": question.option_a,
        "option_b": question.option_b,
        "quote": question.quote,
        "category": question.category,
    }


def _new_room(chat_id: int, creator_id: int | None = None) -> dict[str, Any]:
    question = pick_question()
    room_id = _room_id()
    room = {
        "id": room_id,
        "chat_id": chat_id,
        "message_id": None,
        "creator_id": creator_id,
        "question": _question_payload(question),
        "votes": {},
        "last_question_id": question.id,
        "used_question_ids": [question.id],
        "created_at": time.time(),
    }
    wouldrather_rooms[room_id] = room
    _room_locks[room_id] = asyncio.Lock()
    return room


def _get_room(room_id: str) -> dict[str, Any] | None:
    room = wouldrather_rooms.get(room_id)
    if not room:
        return None
    if time.time() - room.get("created_at", 0) > ROOM_TTL:
        wouldrather_rooms.pop(room_id, None)
        _room_locks.pop(room_id, None)
        return None
    return room


def _bar(value: int, total: int, width: int = 10) -> str:
    if total <= 0:
        return "░" * width
    filled = round((value / total) * width)
    return "█" * filled + "░" * (width - filled)


def _percent(value: int, total: int) -> int:
    return round((value / total) * 100) if total else 0


def _format_prompt(prompt: str) -> str:
    """يعرض كل طرف من السؤال داخل اقتباس Telegram مستقل بدون سطر فارغ."""
    separator = "، أو "
    if separator in prompt:
        first, second = prompt.split(separator, 1)
        return (
            f"<blockquote>{first.strip()}</blockquote>\n"
            f"<blockquote>{second.strip()}</blockquote>"
        )
    return f"<blockquote>{prompt.strip()}</blockquote>"


def render_poll(room: dict[str, Any]) -> str:
    question = room["question"]
    votes = room.get("votes", {})
    count_a = sum(choice == "a" for choice in votes.values())
    count_b = sum(choice == "b" for choice in votes.values())
    total = count_a + count_b
    category = html.escape(question.get("category", "اختيار اليوم"))
    prompt = html.escape(question["prompt"])
    option_a = html.escape(question["option_a"])
    option_b = html.escape(question["option_b"])
    return (
        f"🤔 <b>لو خيروك</b>  <i>{category}</i>\n"
        f"{_format_prompt(prompt)}\n"
        f"{option_a} {OPTION_A_MARK}\n"
        f"{_bar(count_a, total)} {_percent(count_a, total)}% · {count_a} صوت\n"
        f"{option_b} {OPTION_B_MARK}\n"
        f"{_bar(count_b, total)} {_percent(count_b, total)}% · {count_b} صوت\n"
        f"👥 {total} مشارك"
    )


def poll_keyboard(room: dict[str, Any]) -> InlineKeyboardMarkup:
    room_id = room["id"]
    question = room["question"]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{OPTION_A_MARK} {question['option_a']}",
                    callback_data=f"wr_vote_{room_id}_a",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"{OPTION_B_MARK} {question['option_b']}",
                    callback_data=f"wr_vote_{room_id}_b",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 سؤال آخر",
                    callback_data=f"wr_next_{room_id}",
                    style="success",
                ),
                InlineKeyboardButton(
                    text="📤 مشاركة",
                    switch_inline_query="wouldrather",
                    style="primary",
                ),
            ],
        ]
    )


async def _edit_room(room: dict[str, Any]) -> None:
    message_id = room.get("message_id")
    if not message_id:
        return
    try:
        from SCR.games.common import get_bot

        await get_bot().edit_message_text(
            chat_id=room["chat_id"],
            message_id=message_id,
            text=render_poll(room),
            reply_markup=poll_keyboard(room),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.debug("تعذر تحديث تصويت لو خيروك: %s", exc)


async def wouldrather_command(event: Union[Message, CallbackQuery]) -> None:
    message = event.message if isinstance(event, CallbackQuery) else event
    user = event.from_user
    if message is None or user is None:
        return
    room = _new_room(message.chat.id, user.id)
    if isinstance(event, CallbackQuery):
        try:
            sent = await message.edit_text(
                render_poll(room),
                reply_markup=poll_keyboard(room),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception:
            sent = await message.answer(
                render_poll(room),
                reply_markup=poll_keyboard(room),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        await event.answer()
    else:
        sent = await message.answer(
            render_poll(room),
            reply_markup=poll_keyboard(room),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    room["message_id"] = sent.message_id


async def vote_wouldrather(callback: CallbackQuery) -> None:
    data = callback.data or ""
    parts = data.split("_")
    if len(parts) != 4 or parts[0:2] != ["wr", "vote"] or parts[3] not in {"a", "b"}:
        await callback.answer("اختيار غير صالح.", show_alert=True)
        return
    room = _get_room(parts[2])
    if not room or callback.message is None:
        await callback.answer("انتهت صلاحية هذا السؤال.", show_alert=True)
        return
    user_id = callback.from_user.id
    choice = parts[3]
    lock = _room_locks.setdefault(room["id"], asyncio.Lock())
    async with lock:
        previous = room["votes"].get(user_id)
        if previous == choice:
            await callback.answer("اختيارك مسجل بالفعل.")
            return
        room["votes"][user_id] = choice
        await _edit_room(room)
    label = room["question"]["option_a"] if choice == "a" else room["question"]["option_b"]
    await callback.answer(f"تم تسجيل اختيارك: {label}")


async def next_wouldrather(callback: CallbackQuery) -> None:
    data = callback.data or ""
    parts = data.split("_")
    if len(parts) != 3 or parts[0:2] != ["wr", "next"]:
        await callback.answer("طلب غير صالح.", show_alert=True)
        return
    room = _get_room(parts[2])
    if not room or callback.message is None:
        await callback.answer("انتهت صلاحية هذا السؤال.", show_alert=True)
        return
    if callback.from_user.id != room.get("creator_id"):
        await callback.answer("🔒 هذا الزر متاح لمنشئ اللعبة فقط.", show_alert=True)
        return
    lock = _room_locks.setdefault(room["id"], asyncio.Lock())
    async with lock:
        used = set(room.get("used_question_ids", []))
        question = pick_question(used)
        room["question"] = _question_payload(question)
        room["last_question_id"] = question.id
        room.setdefault("used_question_ids", []).append(question.id)
        room["used_question_ids"] = room["used_question_ids"][-8:]
        room["votes"] = {}
        await _edit_room(room)
    await callback.answer("سؤال جديد — الجولة بدأت من الصفر.")


def register(dp) -> None:
    router.callback_query.register(wouldrather_command, F.data == "game_wouldrather")
    router.callback_query.register(vote_wouldrather, F.data.startswith("wr_vote_"))
    router.callback_query.register(next_wouldrather, F.data.startswith("wr_next_"))
    dp.include_router(router)