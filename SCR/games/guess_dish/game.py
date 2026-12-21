"""
لعبة «خمّن الطبخة من مكوناتها» — اقرأ المكونات واكتب اسم الطبخة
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
from SCR.games.guess_dish.data import DISHES
from SCR.games._phrases import win_line
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E


class GuessDishStates(StatesGroup):
    guess_dish = State()


router = Router()


def _normalize(text: str) -> str:
    t = text.strip().lower()
    for a, b in [("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي"),
                 ("ؤ", "و"), ("ئ", "ي"), ("ـ", "")]:
        t = t.replace(a, b)
    return t


async def guess_dish_command(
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

    user_key = f"guess_dish_{actual_user_id}"
    if user_key not in used_questions:
        used_questions[user_key] = []
    if len(used_questions[user_key]) >= len(DISHES):
        used_questions[user_key] = []

    available = [q for i, q in enumerate(DISHES) if i not in used_questions[user_key]]
    if not available:
        available = DISHES
        used_questions[user_key] = []

    dish = random.choice(available)
    d_index = DISHES.index(dish)
    used_questions[user_key].append(d_index)

    ingredients = dish["ingredients"][:]
    random.shuffle(ingredients)
    ingredients_text = " ، ".join(f"<b>{ing}</b>" for ing in ingredients)
    country = dish.get("country", "🌍 عربية")

    session_id = f"{actual_user_id}_{message.chat.id}"
    await cleanup_user_sessions(actual_user_id, message.chat.id, message.message_id if is_callback else None)

    all_accepted = [dish["answer"]] + dish.get("aliases", [])

    game_sessions[session_id] = {
        "answer": dish["answer"],
        "aliases": [_normalize(a) for a in all_accepted],
        "game": "guess_dish",
        "player_id": actual_user_id,
        "chat_id": message.chat.id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None,
    }

    await state.set_state(GuessDishStates.guess_dish)
    timeout = GAME_TIMEOUTS.get("guess_dish", 45)
    mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"🍽 <b>خمّن الطبخة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"🗺 <b>طبخة {country}</b>\n\n"
        f"<blockquote>المكونات:\n{ingredients_text}</blockquote>\n\n"
        f"<i>أول من يكتب اسم الطبخة يفوز · {timeout} ثانية · بدأها {mention}</i>"
    )

    if is_callback:
        try:
            await message.edit_text(text_content, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        # Guard against race condition: the cleanup timer may have fired
        # during the await above and removed this session from the dict.
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = message.message_id
            start_game_timer(session_id, message.chat.id, message.message_id, "guess_dish", state)
    else:
        sent = await message.answer(text_content, parse_mode="HTML")
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = sent.message_id
            start_game_timer(session_id, message.chat.id, sent.message_id, "guess_dish", state)


async def check_guess_dish(message: types.Message, state: FSMContext):
    if not message.text or not message.from_user:
        return

    target_session = None
    target_session_id = None
    for sid, sess in game_sessions.items():
        if sess.get("game") == "guess_dish" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break

    if not target_session:
        return

    user_answer = _normalize(message.text.strip())
    accepted = target_session.get("aliases", [_normalize(target_session["answer"])])

    won = user_answer in accepted
    if not won:
        return

    correct = target_session["answer"]
    elapsed = time.time() - target_session["start_time"]

    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, message.chat.id, "guess_dish", True)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    mention = create_user_mention(message.from_user.first_name, message.from_user.id)
    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ أحسنت {mention}!\n"
        f"⏱ الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"🍽 الطبخة: <b>{correct}</b>\n\n"
        f"<blockquote>{win_line(mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_guess_dish", style="primary")],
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


def _has_active_guess_dish_session(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    for sid, sess in game_sessions.items():
        if sess.get("game") == "guess_dish" and sid.endswith(f"_{message.chat.id}"):
            return True
    return False


def register(dp):
    router.callback_query.register(guess_dish_command, F.data == "game_guess_dish")
    router.message.register(check_guess_dish, _has_active_guess_dish_session)
    dp.include_router(router)
