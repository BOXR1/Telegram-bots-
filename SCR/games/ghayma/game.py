import random
import re
import time
from typing import Union

from aiogram import Router, F, types
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL, GAME_TIMEOUTS
from SCR.database import update_game_stats
from SCR.utils.emojis import E
from SCR.games.ghayma.data import ghayma_data
from SCR.games._phrases import win_line
from SCR.games.common import (
    game_sessions,
    used_questions,
    check_subscription,
    check_bot_admin,
    is_group_chat,
    create_user_mention,
    create_subscription_keyboard,
    cancel_game_timer,
    start_game_timer,
    cleanup_user_sessions,
    send_game_result_with_gif,
)


class GhaymaStates(StatesGroup):
    guessing = State()


router = Router()

_TOTAL = len(ghayma_data)


def _norm(text: str) -> str:
    if not text:
        return ""
    s = text.strip().lower()
    s = re.sub(r"[\u064B-\u0652\u0670]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = s.replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _build_answers(item: dict) -> set:
    answers = {_norm(item["answer"])}
    for v in item.get("variants", []):
        answers.add(_norm(v))
    return answers


def _pick_next(user_key: str) -> dict:
    if user_key not in used_questions:
        used_questions[user_key] = []
    seen = used_questions[user_key]
    if len(seen) >= _TOTAL:
        used_questions[user_key] = []
        seen = []
    available = [i for i in range(_TOTAL) if i not in seen]
    idx = random.choice(available)
    used_questions[user_key].append(idx)
    return ghayma_data[idx]


def _after_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 جولة جديدة", callback_data=f"ghayma_random_{user_id}", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data=f"main_menu_{user_id}", style="danger")],
    ])


async def _start_round(
    message: types.Message,
    state: FSMContext,
    user: types.User,
    item: dict,
    is_edit: bool = False,
):
    user_id = user.id
    session_id = f"{user_id}_{message.chat.id}"

    await cancel_game_timer(session_id)
    game_sessions.pop(session_id, None)

    answers = _build_answers(item)
    game_sessions[session_id] = {
        "answer": item["answer"],
        "answers_set": answers,
        "game": "ghayma",
        "player_id": user_id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None,
        "item": item,
    }

    await state.set_state(GhaymaStates.guessing)
    timeout = GAME_TIMEOUTS.get("ghayma", 60)
    user_mention = create_user_mention(user.first_name, user_id)
    text = (
        f"{E.GHOST} <b>غيمة الإيموجي</b>\n\n"
        f"<blockquote><b>{item['emojis']}</b></blockquote>\n\n"
        f"<i>{user_mention} · ما معنى هذه الإيموجيات؟ · {timeout} ثانية</i>"
    )

    if is_edit:
        try:
            await message.edit_text(text, parse_mode="HTML")
        except Exception:
            pass
        game_sessions[session_id]["message_id"] = message.message_id
        start_game_timer(session_id, message.chat.id, message.message_id, "ghayma", state)
    else:
        sent = await message.answer(text, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent.message_id
        start_game_timer(session_id, message.chat.id, sent.message_id, "ghayma", state)


async def ghayma_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    is_cb = isinstance(event, types.CallbackQuery)
    message = event.message if is_cb else event
    user = event.from_user

    await cleanup_user_sessions(user.id, message.chat.id)

    if is_group_chat(message.chat.id, user.id):
        is_admin = await check_bot_admin(message.chat.id)
        if not is_admin:
            txt = "يجب رفع البوت مشرفاً في المجموعة أولاً"
            if is_cb:
                await event.answer(txt, show_alert=True)
            else:
                await message.answer(txt)
            return

    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
        text = (
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"ثم اضغط «تحقق من الاشتراك»"
        )
        if is_cb:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    user_key = f"ghayma_{user.id}"
    item = _pick_next(user_key)

    if is_cb:
        await _start_round(message, state, user, item, is_edit=True)
        await event.answer()
    else:
        await _start_round(message, state, user, item, is_edit=False)


async def check_ghayma(message: types.Message, state: FSMContext):
    if not message.text:
        return
    chat_id = message.chat.id
    target_session = None
    target_session_id = None

    for sid, sess in game_sessions.items():
        if sess.get("game") == "ghayma" and sid.endswith(f"_{chat_id}"):
            target_session = sess
            target_session_id = sid
            break

    if not target_session:
        return

    user_answer = _norm(message.text)
    answers_set = target_session.get("answers_set", {_norm(target_session["answer"])})

    if user_answer not in answers_set:
        return

    elapsed = time.time() - target_session["start_time"]
    item = target_session.get("item", {})

    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, chat_id, "ghayma", True)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    user_id = message.from_user.id
    user_mention = create_user_mention(message.from_user.first_name, user_id)
    result_text = (
        f"{E.TROPHY} <b>نتيجة الجولة</b>\n"
        f"{E.LINE}\n\n"
        f"{E.CHECK} فاز {user_mention}!\n"
        f"{E.TIMER} الوقت: <b>{elapsed:.1f} ثانية</b>\n"
        f"{E.GHOST} المعنى: <b>{item.get('answer', target_session['answer'])}</b>\n\n"
        f"<blockquote>{win_line(user_mention)}</blockquote>"
    )
    keyboard = _after_keyboard(user_id)

    try:
        await message.react([types.ReactionTypeEmoji(emoji="🎉")])
    except Exception:
        pass

    await send_game_result_with_gif(
        chat_id=chat_id,
        result_text=result_text,
        is_winner=True,
        keyboard=keyboard,
    )


def _has_active_ghayma(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    for sid, sess in game_sessions.items():
        if sess.get("game") == "ghayma" and sid.endswith(f"_{message.chat.id}"):
            return True
    return False


def register(dp):
    router.callback_query.register(ghayma_command, F.data == "game_ghayma")

    @router.callback_query(F.data.startswith("ghayma_random_"))
    async def _random_round(cb: types.CallbackQuery, state: FSMContext):
        uid = cb.from_user.id
        if not cb.data.endswith(f"_{uid}"):
            await cb.answer("هذا ليس دورك", show_alert=True)
            return
        user_key = f"ghayma_{uid}"
        item = _pick_next(user_key)
        await _start_round(cb.message, state, cb.from_user, item, is_edit=True)
        await cb.answer()

    router.message.register(check_ghayma, _has_active_ghayma)
    dp.include_router(router)
