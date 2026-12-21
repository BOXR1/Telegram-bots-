import random
import time
from aiogram import Dispatcher, Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL, GAME_TIMEOUTS
from SCR.database import update_game_stats
from SCR.games.riddle.data import riddles_data
from SCR.games._phrases import win_line
from SCR.games.common import (
    game_sessions,
    used_questions,
    check_subscription,
    check_bot_admin,
    is_group_chat,
    create_user_mention,
    create_subscription_keyboard,
    verify_game_session,
    cancel_game_timer,
    start_game_timer,
    cleanup_user_sessions,
    check_private_chat_access,
    send_private_block_required,
    send_game_result_with_gif
)


class RiddleStates(StatesGroup):
    riddle = State()

router = Router()



from typing import Union
from SCR.utils.emojis import E

async def riddle_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر الألغاز بالنص أو الكولباك"""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user

    actual_user_id = user_id or user.id

    # تنظيف شامل لكل الجلسات والمؤقتات السابقة للاعب
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    # التحقق من إمكانية الوصول للخاص (للمجموعات فقط)
    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, user_mention)
            return

    # التحقق من صلاحيات البوت في المجموعات فقط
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

    # إلغاء أي لعبة سابقة
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    user_key = f"riddle_{actual_user_id}"
    if user_key not in used_questions:
        used_questions[user_key] = []
    
    if len(used_questions[user_key]) >= len(riddles_data):
        used_questions[user_key] = []
    
    available_riddles = [q for i, q in enumerate(riddles_data) if i not in used_questions[user_key]]
    if not available_riddles:
        available_riddles = riddles_data
        used_questions[user_key] = []
    
    riddle = random.choice(available_riddles)
    riddle_index = riddles_data.index(riddle)
    used_questions[user_key].append(riddle_index)
    
    session_id = f"{actual_user_id}_{message.chat.id}"
    game_sessions[session_id] = {
        "answer": riddle["answer"],
        "game": "riddle",
        "player_id": actual_user_id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    await state.set_state(RiddleStates.riddle)
    timeout = GAME_TIMEOUTS.get("riddle", 45)
    user_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"<blockquote><b>{riddle['question']}</b></blockquote>\n"
        f"<i>{user_mention} · أرسل الحل · {timeout} ثانية</i>"
    )

    reply_markup = None

    if is_callback:
        try:
            await message.edit_text(text_content, reply_markup=reply_markup, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        game_sessions[session_id]["message_id"] = message.message_id
        start_game_timer(session_id, message.chat.id, message.message_id, "riddle", state)
    else:
        sent_msg = await message.answer(text_content, reply_markup=reply_markup, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent_msg.message_id
        start_game_timer(session_id, message.chat.id, sent_msg.message_id, "riddle", state)


async def start_riddle_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """بدء لعبة الألغاز"""
    await riddle_command(event, state)


async def check_riddle(message: types.Message, state: FSMContext):
    # البحث عن جلسة في هذا الشات تخص أي مستخدم
    target_session = None
    target_session_id = None
    
    for sid, sess in game_sessions.items():
        if sess.get("game") == "riddle" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break
            
    if not target_session:
        return

    correct_answer = target_session["answer"]
    won = message.text.strip() in correct_answer or correct_answer in message.text.strip()
    
    if not won:
        return

    elapsed_time = time.time() - target_session["start_time"]
    
    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, message.chat.id, "riddle", won)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    user_id = message.from_user.id
    user_mention = create_user_mention(message.from_user.first_name, user_id)
    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {user_mention}!\n"
        f"⏱ الوقت: <b>{elapsed_time:.1f} ثانية</b>\n\n"
        f"<blockquote>{win_line(user_mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_riddle", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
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


def _has_active_riddle_session(message: types.Message) -> bool:
    """فلتر: تنشيط المعالج فقط إذا وُجدت جلسة riddle نشطة في هذا الشات."""
    if not message.text or not message.from_user:
        return False
    chat_id = message.chat.id
    for sid, sess in game_sessions.items():
        if sess.get("game") == "riddle" and sid.endswith(f"_{chat_id}"):
            return True
    return False


def register(dp):
    router.message.register(riddle_command, F.text.in_(["الغاز", "ألغاز", "الالغاز"]))
    router.callback_query.register(riddle_command, F.data == "game_riddle")
    router.message.register(check_riddle, _has_active_riddle_session)
    dp.include_router(router)
