from typing import Union, Optional
from aiogram import Dispatcher, Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import random
import time

from SCR.games.common import (
    game_sessions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    verify_game_session, create_subscription_keyboard, GAME_TIMEOUTS, update_game_stats,
    cleanup_user_sessions, check_private_chat_access, send_private_block_required,
    send_game_result_with_gif
)
from SCR.games.speed_typing.data import speed_typing_words
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E
from SCR.games._phrases import win_line


class SpeedTypingStates(StatesGroup):
    speed_typing = State()

router = Router()



async def speed_typing_text_command(message: types.Message, state: FSMContext):
    """بدء لعبة الأسرع عبر الأمر النصي"""
    if not message.from_user:
        return
    await cleanup_user_sessions(message.from_user.id, message.chat.id)

    if is_group_chat(message.chat.id, message.from_user.id):
        if not await check_private_chat_access(message.from_user.id, message.chat.id):
            user_mention = create_user_mention(message.from_user.first_name, message.from_user.id)
            await send_private_block_required(message, user_mention)
            return

    if is_group_chat(message.chat.id, message.from_user.id):
        is_admin = await check_bot_admin(message.chat.id)
        if not is_admin:
            await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
            return
    
    is_subscribed = await check_subscription(message.from_user.id)
    if not is_subscribed:
        user_mention = create_user_mention(message.from_user.first_name, message.from_user.id)
        await message.answer(
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"ثم اضغط «تحقق من الاشتراك»",
            reply_markup=create_subscription_keyboard(),
            parse_mode="HTML"
        )
        return

    word = random.choice(speed_typing_words)
    session_id = f"{message.from_user.id}_{message.chat.id}"
    game_sessions[session_id] = {
        "answer": word,
        "game": "speed_typing",
        "player_id": message.from_user.id,
        "start_time": time.time(),
        "timer_task": None
    }

    user_id = message.from_user.id
    keyboard = None

    await state.set_state(SpeedTypingStates.speed_typing)
    timeout = GAME_TIMEOUTS.get("speed_typing", 14)
    user_mention = create_user_mention(message.from_user.first_name, user_id)
    
    sent_message = await message.answer(
        f"اكتب هذه الكلمة بأسرع ما يمكن:\n\n"
        f"<blockquote><b>{word}</b></blockquote>\n"
        f"<i>أول من يكتبها يفوز · {timeout} ثانية · بدأها {user_mention}</i>",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    
    game_sessions[session_id]["message_id"] = sent_message.message_id
    
    start_game_timer(session_id, message.chat.id, sent_message.message_id, "speed_typing", state)


async def start_speed_typing_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    
    actual_user_id = user_id or user.id

    if is_group_chat(message.chat.id, actual_user_id):
        is_admin = await check_bot_admin(message.chat.id)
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

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    word = random.choice(speed_typing_words)
    session_id = f"{actual_user_id}_{message.chat.id}"
    game_sessions[session_id] = {
        "answer": word,
        "game": "speed_typing",
        "player_id": actual_user_id,
        "start_time": time.time(),
        "timer_task": None
    }

    keyboard = None

    await state.set_state(SpeedTypingStates.speed_typing)
    timeout = GAME_TIMEOUTS.get("speed_typing", 20)
    user_mention = create_user_mention(user.first_name, actual_user_id)
    
    game_text = (
        f"اكتب هذه الكلمة بأسرع ما يمكن:\n\n"
        f"<blockquote><b>{word}</b></blockquote>\n"
        f"<i>أول من يكتبها يفوز · {timeout} ثانية · بدأها {user_mention}</i>"
    )

    if is_callback:
        try:
            await message.edit_text(game_text, reply_markup=keyboard, parse_mode="HTML")
            message_id = message.message_id
        except Exception:
            sent_message = await message.answer(game_text, reply_markup=keyboard, parse_mode="HTML")
            message_id = sent_message.message_id
        await event.answer()
    else:
        sent_message = await message.answer(game_text, reply_markup=keyboard, parse_mode="HTML")
        message_id = sent_message.message_id

    game_sessions[session_id]["message_id"] = message_id
    
    start_game_timer(session_id, message.chat.id, message_id, "speed_typing", state)


async def speed_typing_btn(callback: CallbackQuery, state: FSMContext):
    """بدء لعبة الأسرع من الزر"""
    await start_speed_typing_game(callback, state)


async def check_speed_typing(message: types.Message, state: FSMContext):
    target_session = None
    target_session_id = None
    
    # البحث عن جلسة في هذه الدردشة بغض النظر عن اللاعب الذي بدأها
    for sid, sess in game_sessions.items():
        if sess.get("game") == "speed_typing" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break
            
    if not target_session:
        return

    if not message.text:
        return

    user_answer = message.text.strip()
    correct_answer = target_session["answer"]
    
    if user_answer != correct_answer:
        return

    elapsed_time = time.time() - target_session["start_time"]
    
    await cancel_game_timer(target_session_id)
    # تحديث إحصائيات اللاعب الذي أجاب بشكل صحيح
    await update_game_stats(message.from_user.id, message.chat.id, "speed_typing", True)
    
    # مسح حالة اللاعب الذي بدأ اللعبة (صاحب الجلسة) لضمان عدم بقاء البوت في حالة انتظار
    original_player_id = target_session["player_id"]
    from SCR.bot import dp
    from main import bot
    original_state = dp.fsm.resolve_context(bot, message.chat.id, original_player_id)
    await original_state.clear()
    
    game_sessions.pop(target_session_id, None)
    await state.clear()

    time_taken = round(elapsed_time, 2)
    user_mention = create_user_mention(message.from_user.first_name, message.from_user.id)

    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"⚡ فاز {user_mention}!\n"
        f"⏱ الوقت: <b>{time_taken} ثانية</b>\n\n"
        f"<blockquote>{win_line(user_mention)}</blockquote>"
    )

    user_id = message.from_user.id
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_speed_typing", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
    ])

    try:
        await message.react([types.ReactionTypeEmoji(emoji="⚡")])
    except Exception:
        pass
    await send_game_result_with_gif(
        chat_id=message.chat.id,
        result_text=result_text,
        is_winner=True,
        keyboard=keyboard
    )


def _has_active_speed_session(message: types.Message) -> bool:
    """يوجد جلسة Speed Typing نشطة في هذا الشات (لأي لاعب)."""
    if not message.text or message.text.startswith("/") or not message.from_user:
        return False
    chat_suffix = f"_{message.chat.id}"
    for sid, sess in game_sessions.items():
        if sess.get("game") == "speed_typing" and sid.endswith(chat_suffix):
            return True
    return False


def register(dp):
    router.message.register(speed_typing_text_command, F.text.in_(["سرعة", "سرعه", "سريع"]))
    router.callback_query.register(start_speed_typing_game, F.data == "game_speed_typing")
    # نسجّل بدون قيد الحالة (state) ونعتمد فلتراً يتأكد من وجود جلسة نشطة في الشات،
    # حتى يستطيع أي شخص في المجموعة المشاركة في الإجابة وليس فقط من بدأ اللعبة.
    router.message.register(check_speed_typing, _has_active_speed_session)
    dp.include_router(router)
