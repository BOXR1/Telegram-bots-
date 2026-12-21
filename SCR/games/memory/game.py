from typing import Union
import asyncio
import random
import time

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    game_sessions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    verify_game_session, create_subscription_keyboard, GAME_TIMEOUTS, update_game_stats,
    cleanup_user_sessions, check_private_chat_access, send_private_block_required,
    send_game_result_with_gif
)
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E


class MemoryStates(StatesGroup):
    memory = State()

router = Router()



async def memory_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """معالج أمر الذاكرة بالنص أو الكولباك"""
    await start_memory_game(event, state)


async def start_memory_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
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

    sequence = [random.randint(1, 4) for _ in range(5)]
    session_id = f"{actual_user_id}_{chat_id}"
    game_sessions[session_id] = {
        "sequence": sequence,
        "input": [],
        "game": "memory",
        "player_id": actual_user_id,
        "start_time": None,
        "timer_task": None
    }

    await state.set_state(MemoryStates.memory)
    user_mention = create_user_mention(user.first_name, actual_user_id)
    text_init = f"احفظ هذا التسلسل خلال 5 ثوانٍ:\n\n<b>{' → '.join(map(str, sequence))}</b>\n\n<i>{user_mention}</i>"
    
    reply_markup_init = None

    if is_callback:
        try:
            await message.edit_text(text_init, reply_markup=reply_markup_init, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        msg_to_edit = message
    else:
        msg_to_edit = await message.answer(text_init, reply_markup=reply_markup_init, parse_mode="HTML")

    await asyncio.sleep(5)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="1", callback_data="mem_1", style="primary"),
         InlineKeyboardButton(text="2", callback_data="mem_2", style="primary")],
        [InlineKeyboardButton(text="3", callback_data="mem_3", style="primary"),
         InlineKeyboardButton(text="4", callback_data="mem_4", style="primary")]
    ])

    timeout = GAME_TIMEOUTS.get("memory", 30)
    try:
        await msg_to_edit.edit_text(
            f"الآن أدخل التسلسل بالترتيب · {timeout} ثانية",
            reply_markup=keyboard
        )
    except Exception:
        pass
    
    if session_id in game_sessions:
        game_sessions[session_id]["start_time"] = time.time()
        game_sessions[session_id]["message_id"] = msg_to_edit.message_id
        start_game_timer(session_id, chat_id, msg_to_edit.message_id, "memory", state)


async def check_memory(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"
    
    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("ليست جولتك. ابدأ جولة جديدة", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session or "input" not in session or session.get("game") != "memory":
        await callback.answer("انتهت الجلسة، ابدأ لعبة جديدة ▶️", show_alert=True)
        return
    num = int(callback.data.split("_")[1])
    session["input"].append(num)

    if len(session["input"]) == len(session["sequence"]):
        won = session["input"] == session["sequence"]
        
        elapsed_time = time.time() - session["start_time"] if session.get("start_time") else 0
        
        await cancel_game_timer(session_id)
        await update_game_stats(callback.from_user.id, callback.message.chat.id, "memory", won)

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
                f"❌ <b>تسلسل خاطئ!</b>\n\n"
                f"✅ التسلسل الصحيح: <b>{' → '.join(map(str, session['sequence']))}</b>"
            )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_memory", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])

        game_sessions.pop(session_id, None)
        await state.clear()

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
    else:
        user_id = callback.from_user.id
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="1", callback_data="mem_1", style="primary"),
             InlineKeyboardButton(text="2", callback_data="mem_2", style="primary")],
            [InlineKeyboardButton(text="3", callback_data="mem_3", style="primary"),
             InlineKeyboardButton(text="4", callback_data="mem_4", style="primary")]
        ])

        try:
            await callback.message.edit_text(
                f"{E.PUZZLE} الآن أدخل التسلسل بالترتيب:\n\n"
                f"{E.NOTE} ما أدخلته: {' → '.join(map(str, session['input']))}\n"
                f"{E.CLOCK} المتبقي: {len(session['sequence']) - len(session['input'])} رقم",
                reply_markup=keyboard
            )
        except Exception:
            pass

    await callback.answer()


def register(dp):
    router.message.register(memory_command, F.text.in_(["الذاكرة", "ذاكرة"]))
    router.callback_query.register(start_memory_game, F.data == "game_memory")
    router.callback_query.register(check_memory, F.data.startswith("mem_"))
    dp.include_router(router)
