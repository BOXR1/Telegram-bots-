"""لو خيروك في Inline: رسالة قابلة للمشاركة مع تصويت جماعي حي."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiogram import F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

from SCR.games.wouldrather.data import pick_question
from SCR.games.wouldrather.game import (
    OPTION_A_MARK,
    OPTION_B_MARK,
    _question_payload,
    render_poll,
)

logger = logging.getLogger(__name__)
inline_wouldrather_rooms: dict[str, dict[str, Any]] = {}
_inline_locks: dict[str, asyncio.Lock] = {}
ROOM_TTL = 24 * 60 * 60


def create_inline_room(room_id: str, creator_id: int | None = None) -> dict[str, Any]:
    question = pick_question()
    room = {
        "id": room_id,
        "inline_message_id": None,
        "creator_id": creator_id,
        "question": _question_payload(question),
        "votes": {},
        "used_question_ids": [question.id],
        "created_at": time.time(),
    }
    inline_wouldrather_rooms[room_id] = room
    _inline_locks[room_id] = asyncio.Lock()
    return room


def _get_room(room_id: str) -> dict[str, Any] | None:
    room = inline_wouldrather_rooms.get(room_id)
    if not room:
        return None
    if time.time() - room.get("created_at", 0) > ROOM_TTL:
        inline_wouldrather_rooms.pop(room_id, None)
        _inline_locks.pop(room_id, None)
        return None
    return room


def build_inline_wouldrather_result(
    room_id: str,
    creator_id: int | None = None,
) -> InlineQueryResultArticle:
    room = inline_wouldrather_rooms.get(room_id) or create_inline_room(room_id, creator_id)
    question = room["question"]
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{OPTION_A_MARK} {question['option_a']}",
                    callback_data=f"wri_vote_{room_id}_a",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"{OPTION_B_MARK} {question['option_b']}",
                    callback_data=f"wri_vote_{room_id}_b",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 سؤال آخر",
                    callback_data=f"wri_next_{room_id}",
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
    return InlineQueryResultArticle(
        id=f"wouldrather_{room_id}",
        title="🤔 لو خيروك — تصويت جماعي",
        description="سؤالان صعبان، وعدّاد أصوات يتحدث للجميع",
        input_message_content=InputTextMessageContent(
            message_text=render_poll(room),
            parse_mode="HTML",
            disable_web_page_preview=True,
        ),
        reply_markup=keyboard,
        thumbnail_url="https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f914.png",
        thumbnail_width=72,
        thumbnail_height=72,
    )


async def _edit(room: dict[str, Any], bot) -> None:
    inline_message_id = room.get("inline_message_id")
    if not inline_message_id:
        return
    try:
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=render_poll(room),
            reply_markup=_inline_keyboard(room),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.debug("تعذر تحديث تصويت لو خيروك inline: %s", exc)


def _inline_keyboard(room: dict[str, Any]) -> InlineKeyboardMarkup:
    room_id = room["id"]
    question = room["question"]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"{OPTION_A_MARK} {question['option_a']}", callback_data=f"wri_vote_{room_id}_a", style="danger")],
            [InlineKeyboardButton(text=f"{OPTION_B_MARK} {question['option_b']}", callback_data=f"wri_vote_{room_id}_b", style="danger")],
            [
                InlineKeyboardButton(text="🔄 سؤال آخر", callback_data=f"wri_next_{room_id}", style="success"),
                InlineKeyboardButton(text="📤 مشاركة", switch_inline_query="wouldrather", style="primary"),
            ],
        ]
    )


def _parse_vote_callback(data: str) -> tuple[str, str] | None:
    """يفصل الإجراء عن معرّف الغرفة حتى لو احتوى المعرّف على `_`."""
    prefix = "wri_vote_"
    if not data.startswith(prefix):
        return None
    room_id, separator, choice = data[len(prefix):].rpartition("_")
    if not separator or not room_id or choice not in {"a", "b"}:
        return None
    return room_id, choice


def _parse_next_callback(data: str) -> str | None:
    """يفصل إجراء السؤال الجديد عن معرّف الغرفة المركب."""
    prefix = "wri_next_"
    if not data.startswith(prefix):
        return None
    room_id = data[len(prefix):]
    return room_id or None


async def vote_inline_wouldrather(callback: CallbackQuery, bot) -> None:
    data = callback.data or ""
    parsed = _parse_vote_callback(data)
    if parsed is None:
        await callback.answer("اختيار غير صالح.", show_alert=True)
        return
    room_id, choice = parsed
    room = _get_room(room_id)
    if not room or not callback.inline_message_id:
        await callback.answer("انتهت صلاحية هذا السؤال.", show_alert=True)
        return
    room["inline_message_id"] = callback.inline_message_id
    lock = _inline_locks.setdefault(room["id"], asyncio.Lock())
    async with lock:
        previous = room["votes"].get(callback.from_user.id)
        if previous == choice:
            await callback.answer("اختيارك مسجل بالفعل.")
            return
        room["votes"][callback.from_user.id] = choice
        await _edit(room, bot)
    label = room["question"]["option_a"] if choice == "a" else room["question"]["option_b"]
    await callback.answer(f"تم تسجيل اختيارك: {label}")


async def next_inline_wouldrather(callback: CallbackQuery, bot) -> None:
    data = callback.data or ""
    room_id = _parse_next_callback(data)
    if room_id is None:
        await callback.answer("طلب غير صالح.", show_alert=True)
        return
    room = _get_room(room_id)
    if not room or not callback.inline_message_id:
        await callback.answer("انتهت صلاحية هذا السؤال.", show_alert=True)
        return
    if callback.from_user.id != room.get("creator_id"):
        await callback.answer("🔒 هذا الزر متاح لمنشئ اللعبة فقط.", show_alert=True)
        return
    room["inline_message_id"] = callback.inline_message_id
    lock = _inline_locks.setdefault(room["id"], asyncio.Lock())
    async with lock:
        question = pick_question(set(room.get("used_question_ids", [])))
        room["question"] = _question_payload(question)
        room.setdefault("used_question_ids", []).append(question.id)
        room["used_question_ids"] = room["used_question_ids"][-8:]
        room["votes"] = {}
        await _edit(room, bot)
    await callback.answer("سؤال جديد — الجولة بدأت من الصفر.")


def register_inline_wouldrather_callbacks(dp, bot) -> None:
    async def inline_vote(callback: CallbackQuery) -> None:
        await vote_inline_wouldrather(callback, bot)

    async def inline_next(callback: CallbackQuery) -> None:
        await next_inline_wouldrather(callback, bot)

    dp.callback_query.register(inline_vote, F.data.startswith("wri_vote_"))
    dp.callback_query.register(inline_next, F.data.startswith("wri_next_"))
