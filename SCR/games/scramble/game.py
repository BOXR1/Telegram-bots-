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
from SCR.games.scramble.data import words_list
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line


class ScrambleStates(StatesGroup):
    scramble = State()

router = Router()



from typing import Union
from SCR.utils.emojis import E

async def scramble_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر ترتيب الكلمات بالنص أو الكولباك"""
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

    word = random.choice(words_list)
    
    # تحويل الكلمة إلى قائمة حروف لسهولة التعامل
    word_chars = list(word)
    word_len = len(word)
    
    # تحديد عدد حروف التلميح (حرف واحد للكلمات القصيرة، 2-3 للكلمات الطويلة)
    if word_len <= 4:
        hint_count = 1
    elif word_len <= 7:
        hint_count = 2
    else:
        hint_count = 3
    
    # اختيار مواقع الحروف التي ستبقى كتلميح
    hint_indices = random.sample(range(word_len), hint_count)
    
    # إنشاء الكلمة المشوشة مع الحفاظ على حروف التلميح في مكانها
    scrambled_list = [""] * word_len
    remaining_chars = []
    remaining_indices = []
    
    for i in range(word_len):
        if i in hint_indices:
            scrambled_list[i] = word[i]
        else:
            remaining_chars.append(word[i])
            remaining_indices.append(i)
    
    # تشويش الحروف المتبقية
    random.shuffle(remaining_chars)
    for i, char in enumerate(remaining_chars):
        scrambled_list[remaining_indices[i]] = char
        
    scrambled = "".join(scrambled_list)

    # إنشاء الكلمة المشوشة بالكامل للعرض بدلاً من الفراغات
    shuffled_word = list(word)
    while "".join(shuffled_word) == word:
        random.shuffle(shuffled_word)
    display_scrambled = " ".join(shuffled_word)

    session_id = f"{actual_user_id}_{message.chat.id}"
    # إلغاء أي جلسة قديمة لنفس الرسالة أو المستخدم
    await cleanup_user_sessions(actual_user_id, message.chat.id, message.message_id if is_callback else None)
    
    game_sessions[session_id] = {
        "answer": word,
        "game": "scramble",
        "player_id": actual_user_id,
        "chat_id": message.chat.id,
        "message_id": message.message_id if is_callback else None,
        "start_time": time.time(),
        "last_activity": time.time(),
        "timer_task": None
    }

    await state.set_state(ScrambleStates.scramble)
    timeout = GAME_TIMEOUTS.get("scramble", 45)
    starter_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (
        f"رتّب الحروف لتكوين الكلمة:\n\n"
        f"<blockquote><b>{display_scrambled}</b></blockquote>\n"
        f"<i>أول من يكتبها يفوز · {timeout} ثانية · بدأها {starter_mention}</i>"
    )
    
    reply_markup = None

    if is_callback:
        try:
            await message.edit_text(text_content, reply_markup=reply_markup, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        game_sessions[session_id]["message_id"] = message.message_id
        start_game_timer(session_id, message.chat.id, message.message_id, "scramble", state)
    else:
        sent_msg = await message.answer(text_content, reply_markup=reply_markup, parse_mode="HTML")
        # تحديث معرف الرسالة في الجلسة للتمكن من التعامل مع التفاعل لاحقاً
        if session_id in game_sessions:
            game_sessions[session_id]["message_id"] = sent_msg.message_id
        start_game_timer(session_id, message.chat.id, sent_msg.message_id, "scramble", state)


async def start_scramble_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """بدء لعبة ترتيب الكلمات"""
    await scramble_command(event, state)


async def check_scramble(message: types.Message, state: FSMContext):
    # البحث عن جلسة في هذا الشات تخص أي مستخدم
    target_session = None
    target_session_id = None
    
    for sid, sess in game_sessions.items():
        if sess.get("game") == "scramble" and sid.endswith(f"_{message.chat.id}"):
            target_session = sess
            target_session_id = sid
            break
            
    if not target_session:
        return

    correct_word = target_session["answer"]
    won = message.text.strip() == correct_word
    
    if not won:
        return

    elapsed_time = time.time() - target_session["start_time"]
    
    await cancel_game_timer(target_session_id)
    await update_game_stats(message.from_user.id, message.chat.id, "scramble", won)
    game_sessions.pop(target_session_id, None)
    await state.clear()

    user_id = message.from_user.id
    user_mention = create_user_mention(message.from_user.first_name, user_id)
    result_text = (
        f"🏆 <b>نتيجة الجولة</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✅ فاز {user_mention}!\n"
        f"⏱ الوقت: <b>{elapsed_time:.1f} ثانية</b>\n"
        f"🔤 الكلمة: <b>{correct_word}</b>\n\n"
        f"<blockquote>{win_line(user_mention)}</blockquote>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_scramble", style="primary")],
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


def _has_active_scramble_session(message: types.Message) -> bool:
    """فلتر: تنشيط المعالج فقط إذا وُجدت جلسة scramble نشطة في هذا الشات."""
    if not message.text or not message.from_user:
        return False
    chat_id = message.chat.id
    for sid, sess in game_sessions.items():
        if sess.get("game") == "scramble" and sid.endswith(f"_{chat_id}"):
            return True
    return False


def register(dp):
    router.message.register(scramble_command, F.text.in_(["ترتيب كلمات", "ترتيب الكلمات", "كلمات"]))
    router.callback_query.register(scramble_command, F.data == "game_scramble")
    router.message.register(check_scramble, _has_active_scramble_session)
    dp.include_router(router)
