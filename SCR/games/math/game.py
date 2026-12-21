from typing import Union
import random
import time
from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E
from SCR.games._phrases import win_line
from SCR.games.common import (
    game_sessions,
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


class MathStates(StatesGroup):
    math = State()

router = Router()



async def math_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """معالج أمر الرياضيات بالنص أو الكولباك"""
    await start_math_game(event, state)


async def start_math_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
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

    num1 = random.randint(1, 50)
    num2 = random.randint(1, 50)
    operation = random.choice(["+", "-"])

    answer = num1 + num2 if operation == "+" else num1 - num2
    session_id = f"{actual_user_id}_{message.chat.id}"
    # إلغاء أي جلسة قديمة لنفس الرسالة أو المستخدم
    await cleanup_user_sessions(actual_user_id, message.chat.id, message.message_id if is_callback else None)
    
    game_sessions[session_id] = {
        "answer": answer,
        "game": "math",
        "player_id": actual_user_id,
        "chat_id": chat_id,
        "message_id": None, # سيتم تحديثه لاحقاً
        "start_time": time.time(),
        "last_activity": time.time(),
        "timer_task": None
    }

    await state.set_state(MathStates.math)
    timeout = GAME_TIMEOUTS.get("math", 20)
    starter_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"كم يساوي:\n\n"
        f"<blockquote><b>{num1} {operation} {num2} = ؟</b></blockquote>\n"
        f"<i>أول من يجيب يفوز · {timeout} ثانية · بدأها {starter_mention}</i>"
    )
    
    reply_markup = None

    if is_callback:
        try:
            await message.edit_text(text_content, reply_markup=reply_markup, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        game_sessions[session_id]["message_id"] = message.message_id
        start_game_timer(session_id, chat_id, message.message_id, "math", state)
    else:
        sent_msg = await message.answer(text_content, reply_markup=reply_markup, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent_msg.message_id
        start_game_timer(session_id, chat_id, sent_msg.message_id, "math", state)


async def check_math(message: types.Message, state: FSMContext):
    # البحث عن جلسة في هذا الشات تخص أي مستخدم
    target_session = None
    target_session_id = None
    
    for sid, sess in game_sessions.items():
        if sess.get("game") == "math" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break
            
    if not target_session:
        return

    try:
        user_answer = int(message.text.strip())
        correct_answer = target_session["answer"]
        won = user_answer == correct_answer
        
        if not won:
            return

        elapsed_time = time.time() - target_session.get("start_time", time.time())
        
        await cancel_game_timer(target_session_id)
        await update_game_stats(message.from_user.id, message.chat.id, "math", won)
        game_sessions.pop(target_session_id, None)
        await state.clear()

        user_id = message.from_user.id
        user_mention = create_user_mention(message.from_user.first_name, user_id)
        result_text = (
            f"🏆 <b>نتيجة الجولة</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"✅ فاز {user_mention}!\n"
            f"⏱ الوقت: <b>{elapsed_time:.1f} ثانية</b>\n"
            f"🔢 الناتج: <b>{correct_answer}</b>\n\n"
            f"<blockquote>{win_line(user_mention)}</blockquote>"
        )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_math", style="primary")],
            [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")],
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
    except ValueError:
        pass


def _has_active_math_session(message: types.Message) -> bool:
    """فلتر: تنشيط المعالج فقط إذا وُجدت جلسة math نشطة في هذا الشات."""
    if not message.text or not message.from_user:
        return False
    chat_id = message.chat.id
    for sid, sess in game_sessions.items():
        if sess.get("game") == "math" and sid.endswith(f"_{chat_id}"):
            return True
    return False


def register(dp):
    router.message.register(math_command, F.text.in_(["الرياضيات", "رياضيات"]))
    router.callback_query.register(start_math_game, F.data == "game_math")
    router.message.register(check_math, _has_active_math_session)
    dp.include_router(router)
