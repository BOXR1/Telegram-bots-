from aiogram import Dispatcher, Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import random
import time

from SCR.games.common import (
    game_sessions, used_questions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    verify_game_session, create_subscription_keyboard, get_bot, GAME_TIMEOUTS, update_game_stats,
    cleanup_user_sessions, check_private_chat_access, send_game_result_with_gif, safe_edit_or_send
)
from SCR.games.truefalse.data import true_false_questions
from SCR.games._phrases import win_line, wrong_answer_line
from SCR.config import FORCE_CHANNEL


class TrueFalseStates(StatesGroup):
    truefalse = State()

router = Router()



from typing import Union
from SCR.utils.emojis import E

async def truefalse_text_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """بدء لعبة صح أم خطأ عبر الأمر النصي أو الكولباك"""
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
            from SCR.games.common import send_private_block_required
            await send_private_block_required(message, user_mention)
            return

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

    user_key = f"truefalse_{actual_user_id}"
    if user_key not in used_questions:
        used_questions[user_key] = []
    
    if len(used_questions[user_key]) >= len(true_false_questions):
        used_questions[user_key] = []
    
    available_questions = [q for i, q in enumerate(true_false_questions) if i not in used_questions[user_key]]
    if not available_questions:
        available_questions = true_false_questions
        used_questions[user_key] = []
    
    # Shuffle the available questions every time to ensure randomness
    random.shuffle(available_questions)
    question = available_questions[0]
    question_index = true_false_questions.index(question)
    used_questions[user_key].append(question_index)
    
    session_id = f"{actual_user_id}_{message.chat.id}"
    game_sessions[session_id] = {
        "answer": question["answer"],
        "question": question["question"],
        "game": "truefalse",
        "player_id": actual_user_id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ صح", callback_data="tf_true", style="primary"),
            InlineKeyboardButton(text="❌ خطأ", callback_data="tf_false", style="primary")
        ]
    ])

    await state.set_state(TrueFalseStates.truefalse)
    timeout = GAME_TIMEOUTS.get("truefalse", 30)
    user_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"<blockquote><b>{question['question']}</b></blockquote>\n"
        f"<i>{user_mention} · {timeout} ثانية</i>"
    )

    if is_callback:
        try:
            result_msg = await safe_edit_or_send(message, text_content, keyboard, parse_mode="HTML")
            game_sessions[session_id]["message_id"] = result_msg.message_id if result_msg else message.message_id
        except Exception:
            sent_message = await get_bot().send_message(chat_id=message.chat.id, text=text_content, reply_markup=keyboard, parse_mode="HTML")
            game_sessions[session_id]["message_id"] = sent_message.message_id
        await event.answer()
        start_game_timer(session_id, message.chat.id, game_sessions[session_id]["message_id"], "truefalse", state)
    else:
        sent_message = await message.answer(text_content, reply_markup=keyboard, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent_message.message_id
        start_game_timer(session_id, message.chat.id, sent_message.message_id, "truefalse", state)


async def start_truefalse_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """بدء لعبة صح أم خطأ"""
    await truefalse_text_command(event, state)


async def check_truefalse(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"
    
    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("ليست جولتك. ابدأ جولة جديدة", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return
    elapsed_time = time.time() - session["start_time"]
    question_text = session.get("question", "")
    
    user_answer = True if callback.data == "tf_true" else False
    correct_answer = session["answer"]
    
    # Precise comparison: user_answer is boolean, correct_answer must match exactly
    won = (user_answer == bool(correct_answer))
    
    await cancel_game_timer(session_id)
    await update_game_stats(callback.from_user.id, callback.message.chat.id, "truefalse", won)
    game_sessions.pop(session_id, None)
    await state.clear()

    time_taken = int(elapsed_time)
    correct_text = "✅ صح" if correct_answer else "❌ خطأ"
    user_text = "✅ صح" if user_answer else "❌ خطأ"
    user_mention = create_user_mention(callback.from_user.first_name, callback.from_user.id)
    
    if won:
        result_text = (
            f"🏆 <b>نتيجة الجولة</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"✅ فاز {user_mention}!\n"
            f"⏱ الوقت: <b>{time_taken} ثانية</b>\n"
            f"📋 الإجابة: {correct_text}\n\n"
            f"<blockquote>{win_line(user_mention)}</blockquote>"
        )
    else:
        result_text = (
            f"❌ <b>إجابة خاطئة</b>\n\n"
            f"👤 {user_mention}\n"
            f"✅ الصواب كان: <b>{correct_text}</b>\n\n"
            f"<blockquote>{wrong_answer_line(callback.from_user.first_name)}</blockquote>"
        )

    user_id = callback.from_user.id
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_truefalse", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
    ])

    try:
        await callback.message.react([types.ReactionTypeEmoji(emoji="🎉" if won else "😢")])
    except Exception:
        pass
    try:
        await callback.message.delete()
    except Exception:
        pass

    await send_game_result_with_gif(
        chat_id=callback.message.chat.id,
        result_text=result_text,
        is_winner=won,
        keyboard=keyboard
    )
    await callback.answer()


def register(dp):
    router.message.register(truefalse_text_command, F.text.in_([
        "صح خطأ", "صح ام خطأ", "صح او خطأ", "صح أم خطأ", "صح أو خطأ",
        "صح خطأ؟", "صح ام خطأ؟", "صح او خطأ؟", "صح أم خطأ؟", "صح أو خطأ؟"
    ]))
    router.callback_query.register(truefalse_text_command, F.data == "game_truefalse")
    router.callback_query.register(check_truefalse, F.data.startswith("tf_"))
    dp.include_router(router)
