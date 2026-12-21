from typing import Union
import random
import time
from aiogram import Dispatcher, Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL
from SCR.games.translation.data import translation_data
from SCR.utils.emojis import E
from SCR.games._phrases import win_line
from SCR.games.common import (
    game_sessions,
    used_questions,
    get_bot,
    check_subscription,
    check_bot_admin,
    is_group_chat,
    create_user_mention,
    create_subscription_keyboard,
    verify_game_session,
    cancel_game_timer,
    start_game_timer,
    update_game_stats,
    GAME_TIMEOUTS,
    cleanup_user_sessions,
    check_private_chat_access,
    send_private_block_required,
    send_game_result_with_gif
)


class TranslationStates(StatesGroup):
    translation = State()

router = Router()



async def translation_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """معالج أمر الترجمة بالنص أو الكولباك"""
    await start_translation_game(event, state)


async def start_translation_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    chat_id = message.chat.id

    actual_user_id = user_id or user.id

    # تنظيف شامل لكل الجلسات والمؤقتات السابقة للاعب
    await cleanup_user_sessions(actual_user_id, chat_id)

    if is_group_chat(chat_id, actual_user_id):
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

    # إلغاء أي لعبة سابقة
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    # نظف أي جلسة سابقة لنفس المجموعة
    existing_id = f"translation_{chat_id}"
    existing = game_sessions.get(existing_id)
    if existing:
        await cancel_game_timer(existing_id)
        game_sessions.pop(existing_id, None)

    word = random.choice(translation_data)
    session_id = f"translation_{chat_id}"
    game_sessions[session_id] = {
        "answer": word["english"],
        "arabic": word["arabic"],
        "game": "translation",
        "chat_id": chat_id,
        "player_id": chat_id,
        "starter_id": actual_user_id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    await state.set_state(TranslationStates.translation)
    timeout = GAME_TIMEOUTS.get("translation", 30)
    starter_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"ما ترجمة هذه الكلمة إلى الإنجليزية؟\n\n"
        f"<blockquote><b>{word['arabic']}</b></blockquote>\n"
        f"<i>أول من يجيب يفوز · {timeout} ثانية · بدأها {starter_mention}</i>"
    )
    
    reply_markup = None

    if is_callback:
        try:
            await message.edit_text(text_content, reply_markup=reply_markup, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = message.message_id
            start_game_timer(session_id, chat_id, message.message_id, "translation", state)
    else:
        sent_msg = await message.answer(text_content, reply_markup=reply_markup, parse_mode="HTML")
        # await هنا قد يسمح لـ cleanup_user_sessions بحذف الجلسة — تحقق أولاً
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = sent_msg.message_id
            start_game_timer(session_id, chat_id, sent_msg.message_id, "translation", state)


async def check_translation(message: types.Message, state: FSMContext):
    if not message.text:
        return
    target_session_id = f"translation_{message.chat.id}"
    target_session = game_sessions.get(target_session_id)
    if not target_session or target_session.get("game") != "translation":
        return

    correct_answer = target_session["answer"]
    won = message.text.strip().lower() == correct_answer.lower()

    if not won:
        return

    elapsed_time = time.time() - target_session.get("start_time", time.time())
    
    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, message.chat.id, "translation", won)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    user_id = message.from_user.id
    user_mention = create_user_mention(message.from_user.first_name, user_id)
    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {user_mention}!\n"
        f"⏱ الوقت: <b>{elapsed_time:.1f} ثانية</b>\n"
        f"📝 الترجمة: <b>{correct_answer}</b>\n\n"
        f"<blockquote>{win_line(user_mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_translation", style="primary")],
    ])

    try:
        await message.react([types.ReactionTypeEmoji(emoji="🎉")])
    except Exception:
        pass
    await send_game_result_with_gif(
        chat_id=message.chat.id,
        result_text=result_text,
        is_winner=won,
        keyboard=keyboard
    )


def _has_active_translation_session(message: types.Message) -> bool:
    if not message.text or not message.from_user:
        return False
    sess = game_sessions.get(f"translation_{message.chat.id}")
    return bool(sess and sess.get("game") == "translation")


def register(dp):
    router.message.register(translation_command, F.text == "ترجمة")
    router.callback_query.register(start_translation_game, F.data == "game_translation")
    router.message.register(check_translation, _has_active_translation_session)
    dp.include_router(router)
