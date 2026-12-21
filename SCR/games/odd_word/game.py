"""
لعبة «الكلمة المختلفة» — أول من يكتب الكلمة المختلفة يفوز
"""
from typing import Union
import random
import time

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    game_sessions, used_questions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    create_subscription_keyboard, GAME_TIMEOUTS, update_game_stats,
    cleanup_user_sessions, check_private_chat_access, send_private_block_required,
    send_game_result_with_gif,
)
from SCR.games.odd_word.data import ODD_WORD_QUESTIONS
from SCR.games._phrases import win_line
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E


class OddWordStates(StatesGroup):
    odd_word = State()


router = Router()


async def odd_word_command(
    event: Union[types.Message, CallbackQuery],
    state: FSMContext,
    user_id: int = None,
):
    is_callback = isinstance(event, CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    actual_user_id = user_id or user.id

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, mention)
            return
        if not await check_bot_admin(message.chat.id):
            err = "يجب رفع البوت مشرفاً في المجموعة أولاً"
            if is_callback:
                await event.answer(err, show_alert=True)
            else:
                await message.answer(err)
            return

    if not await check_subscription(actual_user_id):
        mention = create_user_mention(user.first_name, actual_user_id)
        text = (
            f"{E.LOCK} {mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"ثم اضغط «تحقق من الاشتراك»"
        )
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    user_key = f"odd_word_{actual_user_id}"
    if user_key not in used_questions:
        used_questions[user_key] = []
    if len(used_questions[user_key]) >= len(ODD_WORD_QUESTIONS):
        used_questions[user_key] = []

    available = [q for i, q in enumerate(ODD_WORD_QUESTIONS) if i not in used_questions[user_key]]
    if not available:
        available = ODD_WORD_QUESTIONS
        used_questions[user_key] = []

    question = random.choice(available)
    q_index = ODD_WORD_QUESTIONS.index(question)
    used_questions[user_key].append(q_index)

    words = question["words"][:]
    random.shuffle(words)
    answer = question["answer"]
    hint = question.get("hint", "")

    words_display = "   |   ".join(f"<b>{w}</b>" for w in words)

    session_id = f"{actual_user_id}_{message.chat.id}"
    await cleanup_user_sessions(actual_user_id, message.chat.id, message.message_id if is_callback else None)

    game_sessions[session_id] = {
        "answer": answer,
        "game": "odd_word",
        "player_id": actual_user_id,
        "chat_id": message.chat.id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None,
    }

    await state.set_state(OddWordStates.odd_word)
    timeout = GAME_TIMEOUTS.get("odd_word", 30)
    mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"🔍 <b>الكلمة المختلفة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"<blockquote>{words_display}</blockquote>\n\n"
        f"<i>أيّ كلمة لا تنتمي للمجموعة؟ ({hint})\n"
        f"أول من يكتبها يفوز · {timeout} ثانية · بدأها {mention}</i>"
    )

    if is_callback:
        try:
            await message.edit_text(text_content, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        game_sessions[session_id]["message_id"] = message.message_id
        start_game_timer(session_id, message.chat.id, message.message_id, "odd_word", state)
    else:
        sent = await message.answer(text_content, parse_mode="HTML")
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = sent.message_id
        start_game_timer(session_id, message.chat.id, sent.message_id, "odd_word", state)


async def check_odd_word(message: types.Message, state: FSMContext):
    if not message.text or not message.from_user:
        return

    target_session = None
    target_session_id = None
    for sid, sess in game_sessions.items():
        if sess.get("game") == "odd_word" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break

    if not target_session:
        return

    correct = target_session["answer"]
    won = message.text.strip() == correct
    if not won:
        return

    elapsed = time.time() - target_session["start_time"]

    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, message.chat.id, "odd_word", True)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    mention = create_user_mention(message.from_user.first_name, message.from_user.id)
    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ أحسنت {mention}!\n"
        f"⏱ الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"🔍 الكلمة المختلفة: <b>{correct}</b>\n\n"
        f"<blockquote>{win_line(mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_odd_word", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
    ])

    try:
        await message.react([types.ReactionTypeEmoji(emoji="🎉")])
    except Exception:
        pass
    await send_game_result_with_gif(
        chat_id=message.chat.id,
        result_text=result_text,
        is_winner=True,
        keyboard=keyboard,
    )


def _has_active_odd_word_session(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    for sid, sess in game_sessions.items():
        if sess.get("game") == "odd_word" and sid.endswith(f"_{message.chat.id}"):
            return True
    return False


def register(dp):
    router.callback_query.register(odd_word_command, F.data == "game_odd_word")
    router.message.register(check_odd_word, _has_active_odd_word_session)
    dp.include_router(router)
