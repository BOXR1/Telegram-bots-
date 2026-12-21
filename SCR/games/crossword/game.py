from typing import Union
from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import random
import time

from SCR.games.common import (
    game_sessions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer,
    create_subscription_keyboard, GAME_TIMEOUTS, update_game_stats,
    cleanup_user_sessions, send_game_result_with_gif
)
from SCR.games.crossword.data import crossword_words
from SCR.games._phrases import win_line
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E


class CrosswordStates(StatesGroup):
    crossword = State()

router = Router()


def _normalize(text: str) -> str:
    return (text.strip()
            .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و")
            .replace("ئ", "ي").replace(" ", ""))


def _build_display(word: str, hint_indices) -> str:
    out = ""
    for i in range(len(word)):
        if i in hint_indices:
            out += f"{word[i]} "
        else:
            out += "▫️ "
    return out.strip()


async def _start_crossword_session(chat_id: int, starter_user, state: FSMContext, send_func):
    """يبدأ جولة جماعية للحروف المتقاطعة."""
    word_data = random.choice(crossword_words)
    word = word_data["word"]
    hint = word_data["hint"]
    word_len = len(word)

    hint_count = 1 if word_len <= 4 else 2
    hint_indices = random.sample(range(word_len), hint_count)

    # مفتاح الجلسة على مستوى المجموعة (الفائز أول من يجيب)
    session_id = f"crossword_{chat_id}"

    game_sessions[session_id] = {
        "answer": word,
        "hint": hint,
        "hint_indices": hint_indices,
        "game": "crossword",
        "chat_id": chat_id,
        "player_id": chat_id,  # group-wide session
        "starter_id": starter_user.id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    timeout = GAME_TIMEOUTS.get("crossword", 60)
    starter_mention = create_user_mention(starter_user.first_name, starter_user.id)
    display_boxes = _build_display(word, hint_indices)

    text = (
        f"💡 <b>{hint}</b>\n"
        f"<blockquote><pre>{display_boxes}</pre></blockquote>\n"
        f"<i>أول من يكتبها يفوز · {word_len} أحرف · {timeout} ثانية · بدأها {starter_mention}</i>"
    )

    await state.set_state(CrosswordStates.crossword)
    sent_msg = await send_func(text)
    game_sessions[session_id]["message_id"] = sent_msg.message_id
    start_game_timer(session_id, chat_id, sent_msg.message_id, "crossword", state)


async def crossword_text_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """بدء لعبة الحروف المتقاطعة الجماعية."""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    chat_id = message.chat.id

    actual_user_id = user_id or user.id

    from SCR.games.common import check_private_chat_access
    if is_group_chat(chat_id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, chat_id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            from SCR.games.common import send_private_block_required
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
        text = (f"{E.LOCK} {user_mention}\n\n"
                f"اشترك في القناة لاستخدام البوت:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
                f"ثم اضغط «تحقق من الاشتراك»")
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
    existing = game_sessions.get(f"crossword_{chat_id}")
    if existing and existing.get("timer_task"):
        try:
            existing["timer_task"].cancel()
        except Exception:
            pass
    game_sessions.pop(f"crossword_{chat_id}", None)

    async def _send(text):
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=None, parse_mode="HTML")
                await event.answer()
                return message
            except Exception:
                pass
        return await message.answer(text, parse_mode="HTML")

    await _start_crossword_session(chat_id, user, state, _send)


async def handle_crossword_answer(message: types.Message, state: FSMContext):
    """يتعامل مع أي إجابة نصية في المجموعة — أول صحيحة تفوز."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    session_id = f"crossword_{chat_id}"

    session = game_sessions.get(session_id)
    if not session or session.get("game") != "crossword":
        return

    if not message.text:
        return

    user_answer = _normalize(message.text)
    correct_answer = _normalize(session["answer"])

    if user_answer != correct_answer:
        return

    # فائز
    if session.get("timer_task"):
        try:
            session["timer_task"].cancel()
        except Exception:
            pass

    elapsed = time.time() - session["start_time"]
    winner = message.from_user
    winner_mention = create_user_mention(winner.first_name, winner.id)
    correct_word = session["answer"]

    await update_game_stats(winner.id, chat_id, "crossword", True)
    game_sessions.pop(session_id, None)
    await state.clear()

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_crossword", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
    ])

    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {winner_mention}!\n"
        f"⏱ الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"🔤 الكلمة: <b>{correct_word}</b>\n\n"
        f"<blockquote>{win_line(winner_mention)}</blockquote>"
    )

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


def register(dp):
    router.message.register(
        crossword_text_command,
        F.text.in_(["حروف", "الحروف", "متقاطعة", "حروف متقاطعة", "الحروف المتقاطعة"])
    )
    router.callback_query.register(crossword_text_command, F.data == "game_crossword")
    # أي رسالة نصية أثناء حالة اللعبة تُفحص كإجابة
    router.message.register(handle_crossword_answer, CrosswordStates.crossword, F.text)
    dp.include_router(router)
