import random
import json
import os
import time
from typing import Union
from aiogram import types, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from SCR.config import GAME_TIMEOUTS
from SCR.utils.emojis import E
from SCR.games.common import (
    game_sessions,
    start_game_timer,
    cancel_game_timer,
    create_user_mention,
    update_game_stats,
    send_game_result_with_gif
)
from SCR.games._phrases import win_line


class ProverbsStates(StatesGroup):
    playing = State()


router = Router()


def load_proverbs():
    path = os.path.join(os.path.dirname(__file__), "proverbs.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        import logging
        logging.getLogger(__name__).error(f"فشل تحميل proverbs.json: {e}")
        return []


proverbs_data = load_proverbs()


def _normalize_ar(text: str) -> str:
    return (text.strip()
            .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و")
            .replace("ئ", "ي").replace("ّ", ""))


async def proverb_game_start(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    user = event.from_user
    chat_id = event.message.chat.id if isinstance(event, CallbackQuery) else event.chat.id

    # نظف أي جلسة سابقة لنفس المجموعة
    existing_id = f"proverbs_{chat_id}"
    existing = game_sessions.get(existing_id)
    if existing:
        await cancel_game_timer(existing_id)
        game_sessions.pop(existing_id, None)

    if not proverbs_data:
        msg_target = event.message if isinstance(event, CallbackQuery) else event
        await msg_target.answer("⚠️ لا توجد أمثال متاحة حالياً.")
        if isinstance(event, CallbackQuery):
            await event.answer()
        return

    proverb = random.choice(proverbs_data)
    session_id = f"proverbs_{chat_id}"

    game_sessions[session_id] = {
        "game": "proverbs",
        "chat_id": chat_id,
        "player_id": chat_id,
        "starter_id": user.id,
        "prefix": proverb["prefix"],
        "answer": proverb["suffix"],
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    await state.set_state(ProverbsStates.playing)

    timeout = GAME_TIMEOUTS.get("proverbs", 30)
    starter_mention = create_user_mention(user.first_name, user.id)

    game_text = (
        f"أكمل المثل:\n\n"
        f"<blockquote><b>{proverb['prefix']} ...</b></blockquote>\n"
        f"<i>أول من يكمله يفوز · {timeout} ثانية · بدأها {starter_mention}</i>"
    )

    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(game_text, reply_markup=None, parse_mode="HTML")
            sent_msg = event.message
        except Exception:
            sent_msg = await event.bot.send_message(chat_id=chat_id, text=game_text, parse_mode="HTML")
        await event.answer()
    else:
        sent_msg = await event.answer(game_text, parse_mode="HTML")

    game_sessions[session_id]["message_id"] = sent_msg.message_id
    start_game_timer(session_id, chat_id, sent_msg.message_id, "proverbs", state)


async def handle_proverb_answer(message: types.Message, state: FSMContext):
    if not message.text:
        return
    chat_id = message.chat.id
    session_id = f"proverbs_{chat_id}"
    session = game_sessions.get(session_id)
    if not session or session.get("game") != "proverbs":
        return

    user_answer = _normalize_ar(message.text)
    correct_answer = _normalize_ar(session["answer"])
    if user_answer != correct_answer:
        return

    await cancel_game_timer(session_id)
    await update_game_stats(message.from_user.id, chat_id, "proverbs", True)

    winner_mention = create_user_mention(message.from_user.first_name, message.from_user.id)
    full_proverb = f"{session['prefix']} {session['answer']}"
    elapsed = time.time() - session.get("start_time", time.time())

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_proverbs", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
    ])

    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {winner_mention}!\n"
        f"⏱ الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"📜 المثل كاملاً:\n"
        f"<blockquote>{full_proverb}</blockquote>\n\n"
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
    game_sessions.pop(session_id, None)
    try:
        await state.clear()
    except Exception:
        pass


def _has_active_proverbs_session(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    sess = game_sessions.get(f"proverbs_{message.chat.id}")
    return bool(sess and sess.get("game") == "proverbs")


def register(dp):
    router.callback_query.register(proverb_game_start, F.data == "game_proverbs")
    router.message.register(proverb_game_start, F.text.in_(["مثل", "امثال", "أمثال"]))
    router.message.register(handle_proverb_answer, _has_active_proverbs_session)
    dp.include_router(router)
