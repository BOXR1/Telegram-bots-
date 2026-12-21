from __future__ import annotations
from typing import Union
import random
import time
import logging

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    update_game_stats, start_game_timer, cancel_game_timer,
    cleanup_user_sessions, check_private_chat_access,
    send_private_block_required, game_sessions, GAME_TIMEOUTS, send_game_result_with_gif
)
from SCR.games.flag.data import flags_data
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E
from SCR.games._phrases import win_line

_MAX_FLAG_HISTORY = 200
used_questions: dict[str, list] = {}


class FlagStates(StatesGroup):
    flag = State()


router = Router()


def _normalize_ar(text: str) -> str:
    return (text.strip()
            .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و")
            .replace("ئ", "ي").replace("ّ", "")
            .lower())


def _get_or_init_chat_history(chat_key: str) -> list:
    if chat_key not in used_questions:
        if len(used_questions) >= _MAX_FLAG_HISTORY:
            oldest = next(iter(used_questions))
            del used_questions[oldest]
        used_questions[chat_key] = []
    if len(used_questions[chat_key]) >= len(flags_data):
        used_questions[chat_key] = []
    return used_questions[chat_key]


async def flag_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    chat_id = message.chat.id
    actual_user_id = user_id or user.id

    if is_group_chat(chat_id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, chat_id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, user_mention)
            return

        is_admin = await check_bot_admin(chat_id)
        if not is_admin:
            if is_callback:
                await event.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
            else:
                await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
            return

    is_subscribed = await check_subscription(actual_user_id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, actual_user_id)
        text = (f"{E.LOCK} <b>{user_mention}</b>\n\n"
                f"اشترك في القناة لاستخدام البوت:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
                f"<blockquote><b>ثم اضغط «تحقق من الاشتراك»</b></blockquote>")
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    # نظّف أي جلسة سابقة لنفس المجموعة
    existing_id = f"flag_{chat_id}"
    existing = game_sessions.get(existing_id)
    if existing and existing.get("timer_task"):
        try:
            existing["timer_task"].cancel()
        except Exception:
            pass
    game_sessions.pop(existing_id, None)

    chat_key = f"flag_{chat_id}"
    history = _get_or_init_chat_history(chat_key)
    available_indices = [i for i in range(len(flags_data)) if i not in history]
    if not available_indices:
        used_questions[chat_key] = []
        available_indices = list(range(len(flags_data)))

    flag_index = random.choice(available_indices)
    flag_item = flags_data[flag_index]
    used_questions[chat_key].append(flag_index)

    session_id = f"flag_{chat_id}"
    game_sessions[session_id] = {
        "answer": flag_item["country"],
        "game": "flag",
        "chat_id": chat_id,
        "player_id": chat_id,
        "starter_id": user.id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None,
        "flag_emoji": flag_item["flag"]
    }

    await state.set_state(FlagStates.flag)
    timeout = GAME_TIMEOUTS.get("flag", 30)
    starter_mention = create_user_mention(user.first_name, user.id)
    text_content = (
        f"<b>{flag_item['flag']}</b>  ما اسم هذه الدولة؟\n\n"
        f"<i>أول من يكتبها يفوز · {timeout} ثانية · بدأها {starter_mention}</i>"
    )

    if is_callback:
        try:
            await message.edit_text(text_content, reply_markup=None, parse_mode="HTML")
            sent = message
        except Exception:
            sent = await message.answer(text_content, parse_mode="HTML")
        await event.answer()
    else:
        sent = await message.answer(text_content, parse_mode="HTML")

    game_sessions[session_id]["message_id"] = sent.message_id
    start_game_timer(session_id, chat_id, sent.message_id, "flag", state)


async def check_flag_answer(message: types.Message, state: FSMContext):
    chat_id = message.chat.id
    session_id = f"flag_{chat_id}"
    session = game_sessions.get(session_id)
    if not session or session.get("game") != "flag":
        return
    if not message.text:
        return

    user_answer = _normalize_ar(message.text)
    correct = _normalize_ar(session["answer"])
    if user_answer != correct:
        return

    elapsed = time.time() - session.get("start_time", time.time())
    flag_emoji = session.get("flag_emoji", "🏳️")
    correct_country = session["answer"]
    winner = message.from_user
    winner_mention = create_user_mention(winner.first_name, winner.id)

    await cancel_game_timer(session_id)
    try:
        await update_game_stats(winner.id, chat_id, "flag", True)
    except Exception as e:
        logging.error(f"flag stats: {e}")
    game_sessions.pop(session_id, None)
    try:
        await state.clear()
    except Exception:
        pass

    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {winner_mention}!\n"
        f"⏱ الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"{flag_emoji} الدولة: <b>{correct_country}</b>\n\n"
        f"<blockquote>{win_line(winner_mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_flag", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
    ])
    try:
        await message.react([types.ReactionTypeEmoji(emoji="🎉")])
    except Exception:
        pass
    await send_game_result_with_gif(
        chat_id=chat_id,
        result_text=result_text,
        is_winner=True,
        keyboard=keyboard
    )


def _has_active_flag_session(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    sess = game_sessions.get(f"flag_{message.chat.id}")
    return bool(sess and sess.get("game") == "flag")


def register(dp):
    router.message.register(flag_command, F.text.in_(["علم", "خمن العلم", "اعلام", "الأعلام", "الاعلام"]))
    router.callback_query.register(flag_command, F.data == "game_flag")
    router.message.register(check_flag_answer, _has_active_flag_session)
    dp.include_router(router)
