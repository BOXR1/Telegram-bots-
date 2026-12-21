
from typing import Union
from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramRetryAfter
import random
import asyncio
import time
import logging

from SCR.games.common import (
    game_sessions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    cleanup_user_sessions, create_subscription_keyboard, GAME_TIMEOUTS,
    check_private_chat_access, send_game_result_with_gif
)
from SCR.database import update_game_stats
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E


class CupsStates(StatesGroup):
    cups = State()

router = Router()



CUPS_EMOJI = ["🥤", "🥤", "🥤"]
STONE_EMOJI = "🪨"
EMPTY_EMOJI = "❌"
SHUFFLE_ANIMATIONS = [
    "🔄 جاري الخلط...",
    "🔀 خلط... خلط...",
    "🌀 الأكواب تتحرك...",
    "✨ أين الحجر؟"
]


def create_cups_keyboard(player_id: int, revealed: list = None, stone_position: int = None, game_ended: bool = False):
    """إنشاء لوحة مفاتيح الأكواب"""
    if game_ended and revealed and stone_position is not None:
        cups_display = []
        for i in range(3):
            if i == stone_position:
                cups_display.append(f"{STONE_EMOJI}")
            else:
                cups_display.append(f"{EMPTY_EMOJI}")
        
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text=cups_display[0], callback_data="cups_disabled", style="primary"),
                InlineKeyboardButton(text=cups_display[1], callback_data="cups_disabled", style="primary"),
                InlineKeyboardButton(text=cups_display[2], callback_data="cups_disabled", style="primary")
            ],
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_cups", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{player_id}", style="danger")]
        ])
    
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🥤 1", callback_data="cups_guess_0", style="primary"),
            InlineKeyboardButton(text="🥤 2", callback_data="cups_guess_1", style="primary"),
            InlineKeyboardButton(text="🥤 3", callback_data="cups_guess_2", style="primary")
        ]
    ])


async def cups_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """بدء لعبة تخمين الأكواب"""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    if not user:
        return
    actual_user_id = user_id or user.id

    # التحقق من إمكانية الوصول للخاص (للمجموعات فقط)
    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            from SCR.games.common import send_private_block_required
            await send_private_block_required(event, user_mention)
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
    
    # التحقق من الاشتراك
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
    await start_cups_game(event, state, is_callback=is_callback)


async def start_cups_game_btn(callback: CallbackQuery, state: FSMContext):
    """بدء لعبة تخمين الأكواب من الزر"""
    await cups_command(callback, state)


async def start_cups_game(message_or_callback, state: FSMContext, is_callback: bool = False):
    """بدء اللعبة الفعلية"""
    if is_callback:
        callback = message_or_callback
        user_id = callback.from_user.id
        chat_id = callback.message.chat.id
        user_name = callback.from_user.first_name
        message_obj = callback.message
    else:
        message = message_or_callback
        user_id = message.from_user.id
        chat_id = message.chat.id
        user_name = message.from_user.first_name
        message_obj = message

    stone_position = random.randint(0, 2)
    
    session_id = f"{user_id}_{chat_id}"
    
    game_sessions[session_id] = {
        "game": "cups",
        "player_id": user_id,
        "message_id": None,
        "stone_position": stone_position,
        "start_time": time.time(),
        "timer_task": None
    }

    user_mention = create_user_mention(user_name, user_id)
    timeout = GAME_TIMEOUTS.get("cups", 30)
    
    shuffle_text = (
        f"{E.CUP} لعبة تخمين الأكواب\n"
        f"<i>{user_mention} · {timeout} ثانية</i>\n\n"
        f"{E.DIAMOND} الحجر تحت أحد الأكواب...\n\n"
        f"{E.CUP}  {E.CUP}  {E.CUP}\n\n"
    )
    
    if is_callback:
        try:
            sent_msg = await message_obj.edit_text(
                shuffle_text + "" + E.REFRESH + " جاري الخلط...",
                parse_mode="HTML"
            )
        except Exception:
            sent_msg = message_obj
        msg_id = message_obj.message_id
    else:
        sent_msg = await message_obj.answer(
            shuffle_text + "" + E.REFRESH + " جاري الخلط...",
            parse_mode="HTML"
        )
        msg_id = sent_msg.message_id

    for anim in SHUFFLE_ANIMATIONS:
        await asyncio.sleep(0.5)
        try:
            if is_callback:
                await message_obj.edit_text(
                    shuffle_text + anim,
                    parse_mode="HTML"
                )
            else:
                await sent_msg.edit_text(
                    shuffle_text + anim,
                    parse_mode="HTML"
                )
        except TelegramRetryAfter as flood_err:
            wait = float(getattr(flood_err, "retry_after", 5)) + 1
            await asyncio.sleep(wait)
        except Exception:
            pass

    await asyncio.sleep(0.5)
    
    final_text = (
        f"{E.CUP} لعبة تخمين الأكواب\n"
        f"<i>{user_mention} · {timeout} ثانية</i>\n\n"
        f"❓ أين الحجر؟ اختر الكوب الصحيح\n\n"
        f"{E.CUP}  {E.CUP}  {E.CUP}"
    )
    
    keyboard = create_cups_keyboard(user_id)
    
    if session_id in game_sessions:
        game_sessions[session_id]["message_id"] = msg_id
    
    for attempt in range(3):
        try:
            if is_callback:
                await message_obj.edit_text(
                    final_text,
                    reply_markup=keyboard,
                    parse_mode="HTML"
                )
            else:
                await sent_msg.edit_text(
                    final_text,
                    reply_markup=keyboard,
                    parse_mode="HTML"
                )
            break
        except TelegramRetryAfter as flood_err:
            wait = float(getattr(flood_err, "retry_after", 5)) + 1
            logging.warning(f"flood control في لعبة الأكواب — انتظار {wait:.0f}ث")
            await asyncio.sleep(wait)
        except Exception as e:
            err_str = str(e).lower()
            if "message is not modified" in err_str:
                break
            logging.error(f"خطأ في تعديل الرسالة: {e}")
            break

    await state.set_state(CupsStates.cups)
    start_game_timer(session_id, chat_id, msg_id, "cups", state)


async def check_cups_guess(callback: CallbackQuery, state: FSMContext):
    """التحقق من تخمين اللاعب"""
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"
    
    if session_id not in game_sessions:
        await callback.answer("❌ انتهت اللعبة ابدأ لعبة جديدة", show_alert=True)
        return
    
    session = game_sessions[session_id]
    
    if session.get("player_id") != callback.from_user.id:
        await callback.answer("❌ هذه ليست لعبتك ابدأ لعبتك الخاصة", show_alert=True)
        return

    try:
        guess = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ في الاختيار", show_alert=True)
        return

    stone_position = session.get("stone_position")
    if stone_position is None:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return
    won = guess == stone_position
    
    elapsed_time = time.time() - session.get("start_time", time.time())
    
    await cancel_game_timer(session_id)
    
    try:
        await update_game_stats(callback.from_user.id, callback.message.chat.id, "cups", won)
    except Exception as e:
        logging.error(f"خطأ في تحديث الإحصائيات: {e}")
    
    if session_id in game_sessions:
        game_sessions.pop(session_id, None)
    
    try:
        await state.clear()
    except Exception:
        pass

    user_mention = create_user_mention(callback.from_user.first_name, callback.from_user.id)
    
    cups_result = []
    for i in range(3):
        if i == stone_position:
            cups_result.append(f"{E.CUP}➡️{STONE_EMOJI}")
        else:
            cups_result.append(f"{E.CUP}➡️{EMPTY_EMOJI}")
    
    if won:
        result_text = (
            f"{E.PARTY} وجدت الحجر\n\n"
            f"{E.PERSON} اللاعب: {user_mention}\n"
            f"{E.TARGET} اخترت الكوب: {guess + 1}\n"
            f"{E.DIAMOND} الحجر كان في الكوب: {stone_position + 1}\n"
            f"⏱️ الوقت: {elapsed_time:.1f} ثانية\n\n"
            f"{cups_result[0]}  {cups_result[1]}  {cups_result[2]}"
        )
    else:
        result_text = (
            f"😅 للأسف الحجر ليس هنا\n\n"
            f"{E.PERSON} اللاعب: {user_mention}\n"
            f"❌ اخترت الكوب: {guess + 1}\n"
            f"{E.DIAMOND} الحجر كان في الكوب: {stone_position + 1}\n"
            f"⏱️ الوقت: {elapsed_time:.1f} ثانية\n\n"
            f"{cups_result[0]}  {cups_result[1]}  {cups_result[2]}"
        )
    
    keyboard = create_cups_keyboard(
        callback.from_user.id, 
        revealed=[0, 1, 2], 
        stone_position=stone_position, 
        game_ended=True
    )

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
    await callback.answer("🎉 صحيح" if won else "❌ خطأ")


async def cups_disabled_callback(callback: CallbackQuery):
    """معالج للأزرار المعطلة"""
    await callback.answer("اللعبة انتهت ابدأ لعبة جديدة", show_alert=False)


def register(dp):
    """تسجيل معالجات لعبة تخمين الأكواب"""
    router.message.register(cups_command, F.text.in_(["اكواب", "أكواب", "كوب", "تخمين", "الاكواب", "الأكواب"]))
    router.callback_query.register(start_cups_game_btn, F.data == "game_cups")
    router.callback_query.register(check_cups_guess, F.data.startswith("cups_guess_"))
    router.callback_query.register(cups_disabled_callback, F.data == "cups_disabled")
    dp.include_router(router)
