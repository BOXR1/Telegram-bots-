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
    cleanup_user_sessions, check_private_chat_access, send_private_block_required,
    send_game_result_with_gif, safe_edit_or_send
)
from SCR.games.quiz.data import quiz_questions
from SCR.games._phrases import win_line, wrong_answer_line
from SCR.config import FORCE_CHANNEL


class QuizStates(StatesGroup):
    quiz = State()

router = Router()



from typing import Union
from SCR.utils.emojis import E

async def quiz_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر الاختبار بالنص أو الكولباك"""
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

    user_key = f"quiz_{actual_user_id}"
    if user_key not in used_questions:
        used_questions[user_key] = []
    
    if len(used_questions[user_key]) >= len(quiz_questions):
        used_questions[user_key] = []
    
    available_questions = [q for i, q in enumerate(quiz_questions) if i not in used_questions[user_key]]
    if not available_questions:
        available_questions = quiz_questions
        used_questions[user_key] = []
    
    question = random.choice(available_questions)
    question_index = quiz_questions.index(question)
    used_questions[user_key].append(question_index)
    
    session_id = f"{user.id}_{message.chat.id}"
    # إلغاء أي جلسة قديمة لنفس الرسالة أو المستخدم
    await cleanup_user_sessions(user.id, message.chat.id, message.message_id if is_callback else None)
    
    game_sessions[session_id] = {
        "answer": question["answer"],
        "game": "quiz",
        "player_id": user.id,
        "chat_id": message.chat.id,
        "message_id": None,
        "start_time": time.time(),
        "timer_task": None
    }

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=opt, callback_data=f"quiz_ans_{i}", style="primary")]
        for i, opt in enumerate(question["options"])
    ])

    await state.set_state(QuizStates.quiz)
    timeout = GAME_TIMEOUTS.get("quiz", 30)
    user_mention = create_user_mention(user.first_name, user.id)
    text_content = (
        f"<blockquote><b>{question['question']}</b></blockquote>\n"
        f"<i>{user_mention} · {timeout} ثانية</i>"
    )

    if is_callback:
        sent_msg = await safe_edit_or_send(message, text_content, keyboard)
        target_msg_id = sent_msg.message_id if sent_msg != message else message.message_id
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = target_msg_id
        start_game_timer(session_id, message.chat.id, target_msg_id, "quiz", state)
        await event.answer()
    else:
        sent_msg = await message.answer(text_content, reply_markup=keyboard, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent_msg.message_id
        start_game_timer(session_id, message.chat.id, sent_msg.message_id, "quiz", state)


async def start_quiz_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """بدء لعبة الاختبار"""
    await quiz_command(event, state)


async def check_quiz_answer(callback: CallbackQuery, state: FSMContext):
    # البحث عن جلسة في هذا الشات تخص أي مستخدم
    target_session = None
    target_session_id = None
    
    for sid, sess in game_sessions.items():
        if sess.get("game") == "quiz" and sid.endswith(f"_{callback.message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break
            
    if not target_session:
        return

    user_answer = int(callback.data.split("_")[-1])
    correct_answer = target_session["answer"]
    won = user_answer == correct_answer
    
    elapsed_time = time.time() - target_session["start_time"]
    
    await cancel_game_timer(target_session_id)
    await update_game_stats(callback.from_user.id, callback.message.chat.id, "quiz", won)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    user_id = callback.from_user.id
    user_mention = create_user_mention(callback.from_user.first_name, user_id)
    if won:
        result_text = (
            f"🏆 <b>نتيجة الجولة</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"✅ فاز {user_mention}!\n"
            f"⏱ الوقت: <b>{elapsed_time:.1f} ثانية</b>\n\n"
            f"<blockquote>{win_line(user_mention)}</blockquote>"
        )
    else:
        result_text = (
            f"❌ <b>إجابة خاطئة</b>\n\n"
            f"👤 {user_mention}\n"
            f"✅ الصواب كان: رقم <b>{correct_answer + 1}</b>\n\n"
            f"<blockquote>{wrong_answer_line(callback.from_user.first_name)}</blockquote>"
        )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_quiz", style="primary")],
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
    router.message.register(quiz_command, F.text.in_(["كويز", "ذكاء", "اختبار"]))
    router.callback_query.register(quiz_command, F.data == "game_quiz")
    router.callback_query.register(check_quiz_answer, F.data.startswith("quiz_ans_"))
    dp.include_router(router)
