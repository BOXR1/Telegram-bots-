from __future__ import annotations
from typing import Union
import asyncio
import random
import time
import hashlib
import logging
from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL, GAME_TIMEOUTS
from SCR.utils.emojis import E
from SCR.database import update_game_stats
from SCR.data.quick_draw_data import quick_draw_challenges
from SCR.games.matchmaking_manager import matchmaking_manager, Match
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
    cleanup_user_sessions,
    check_private_chat_access,
    send_private_block_required,
    send_game_result_with_gif
)


class QuickdrawStates(StatesGroup):
    quickdraw = State()


quickdraw_rooms = {}



async def quickdraw_text_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """بدء لعبة الهدف السريع عبر الأمر النصي أو الكولباك"""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user

    actual_user_id = user_id or user.id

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
        
        challenge = random.choice(quick_draw_challenges)
        session_id = f"{actual_user_id}_{message.chat.id}_{int(time.time())}"
        game_sessions[session_id] = {
            "answers": [ans.strip() for ans in challenge["answers"]],
            "game": "quickdraw",
            "player_id": actual_user_id,
            "chat_id": message.chat.id,
            "message_id": None,
            "start_time": time.time(),
            "timer_task": None
        }
        
        await state.set_state(QuickdrawStates.quickdraw)
        timeout = GAME_TIMEOUTS.get("quickdraw", 15)
        user_mention = create_user_mention(user.first_name, actual_user_id)
        text = (f"{E.TARGET} <b>الهدف السريع</b>\n\n"
                f"{E.PERSON} {user_mention}\n"
                f"⏱️ {timeout} ثانية\n"
                f"{E.BULB} <b>التصنيف:</b> {challenge['category']}\n\n"
                f"<blockquote><b>❓ {challenge['question']}</b></blockquote>\n\n"
                f"<i>أسرع يد هي التي تحصد الفوز، فكن يقظاً</i>")
        
        reply_markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 العودة", callback_data=f"main_menu_{actual_user_id}", style="danger")]
        ])

        if is_callback:
            try:
                await message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
            game_sessions[session_id]["message_id"] = message.message_id
            start_game_timer(session_id, message.chat.id, message.message_id, "quickdraw", state)
        else:
            sent_msg = await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
            game_sessions[session_id]["message_id"] = sent_msg.message_id
            start_game_timer(session_id, message.chat.id, sent_msg.message_id, "quickdraw", state)
    else:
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
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎮 لعب فردي", callback_data="quickdraw_solo", style="primary")],
            [InlineKeyboardButton(text="👥 لعب أونلاين", callback_data="quickdraw_online", style="primary")],
            [InlineKeyboardButton(text="🔙 العودة", callback_data=f"main_menu_{actual_user_id}", style="danger")]
        ])
        
        text = ("🎯 الهدف السريع\n\n"
                "اختر وضع اللعب:")
        
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=keyboard)
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=keyboard)


async def start_quickdraw(callback: CallbackQuery, state: FSMContext):
    is_subscribed = await check_subscription(callback.from_user.id)
    if not is_subscribed:
        try:
            await callback.message.edit_text(
                f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                reply_markup=create_subscription_keyboard()
            )
        except Exception:
            pass
        await callback.answer()
        return
    
    # إذا كان من قسم الألعاب الفردية (game_quickdraw)، ابدأ لعبة فردية مباشرة
    if callback.data == "game_quickdraw":
        await start_quickdraw_solo(callback, state)
        return
    
    # إلغاء أي لعبة سابقة
    await cleanup_user_sessions(callback.from_user.id, callback.message.chat.id)
    
    if is_group_chat(callback.message.chat.id, callback.from_user.id):
        is_admin = await check_bot_admin(callback.message.chat.id)
        if not is_admin:
            await callback.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
            return
        
        challenge = random.choice(quick_draw_challenges)
        session_id = f"{callback.from_user.id}_{callback.message.chat.id}_{int(time.time())}"
        game_sessions[session_id] = {
            "answers": [ans.strip() for ans in challenge["answers"]],
            "game": "quickdraw",
            "chat_id": callback.message.chat.id,
            "message_id": callback.message.message_id,
            "start_time": time.time(),
            "timer_task": None
        }
        
        await state.set_state(QuickdrawStates.quickdraw)
        timeout = GAME_TIMEOUTS.get("quickdraw", 15)
        user_id = callback.from_user.id
        try:
            await callback.message.edit_text(
                f"{E.TARGET} الهدف السريع\n\n"
                f"❓ {challenge['question']}\n\n"
                f"⏱️ لديكم {timeout} ثانية\n"
                f"{E.BULB} التصنيف: {challenge['category']}\n\n"
                f"أول من يجاوب صحيح يفوز",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 العودة", callback_data=f"main_menu_{user_id}", style="danger")]
                ])
            )
        except Exception:
            pass
        await callback.answer()
        
        start_game_timer(session_id, callback.message.chat.id, callback.message.message_id, "quickdraw", state)
    else:
        user_id = callback.from_user.id
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎮 لعب فردي", callback_data="quickdraw_solo", style="primary")],
            [InlineKeyboardButton(text="👥 لعب أونلاين", callback_data="quickdraw_online", style="primary")],
            [InlineKeyboardButton(text="🔙 العودة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])
        
        try:
            await callback.message.edit_text(
                "🎯 الهدف السريع\n\n"
                "اختر وضع اللعب:",
                reply_markup=keyboard
            )
        except Exception:
            pass
        await callback.answer()


async def start_quickdraw_solo(callback: CallbackQuery, state: FSMContext):
    is_subscribed = await check_subscription(callback.from_user.id)
    if not is_subscribed:
        try:
            await callback.message.edit_text(
                f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                reply_markup=create_subscription_keyboard()
            )
        except Exception:
            pass
        await callback.answer()
        return
    
    # إلغاء أي لعبة سابقة
    await cleanup_user_sessions(callback.from_user.id, callback.message.chat.id)
    
    challenge = random.choice(quick_draw_challenges)
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"
    game_sessions[session_id] = {
        "answers": [ans.strip() for ans in challenge["answers"]],
        "game": "quickdraw",
        "player_id": callback.from_user.id,
        "start_time": time.time(),
        "timer_task": None
    }
    
    await state.set_state(QuickdrawStates.quickdraw)
    timeout = GAME_TIMEOUTS.get("quickdraw", 15)
    user_id = callback.from_user.id
    user_mention = create_user_mention(callback.from_user.first_name, user_id)
    try:
        await callback.message.edit_text(
            f"{E.TARGET} الهدف السريع\n"
            f"<i>{user_mention} · {timeout} ثانية</i>\n\n"
            f"❓ {challenge['question']}\n"
            f"{E.BULB} التصنيف: {challenge['category']}\n\n"
            f"أرسل إجابتك الآن",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔙 العودة", callback_data=f"main_menu_{user_id}", style="danger")]
            ]),
            parse_mode="HTML"
        )
    except Exception:
        pass
    await callback.answer()
    
    start_game_timer(session_id, callback.message.chat.id, callback.message.message_id, "quickdraw", state)


async def check_quickdraw(message: types.Message, state: FSMContext):
    if not message.from_user:
        return
    if not message.text:
        return
    bot = get_bot()
    user_id = message.from_user.id
    user_answer = message.text.strip()
    
    # دالة تطبيع الإجابة — تُزيل التشكيل والمدّات وتوحّد الأحرف المتشابهة
    def normalize_answer(text):
        """تطبيع النص العربي للمقارنة السهلة"""
        # توحيد الألفات
        text = text.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا')
        # توحيد الياء والتاء والهمزات
        text = text.replace('ى', 'ي').replace('ة', 'ه')
        text = text.replace('ئ', 'ي').replace('ؤ', 'و')
        # حذف الأحرف الزائدة الشائعة
        text = text.replace('ا', '').replace('و', '').replace('ع', '')
        # حذف المسافات الزائدة وتصغير الحروف اللاتينية
        return text.strip().lower()
    
    room_id = None
    room = None
    for rid, r in quickdraw_rooms.items():
        if (r["player1"] == user_id or r["player2"] == user_id) and not r["finished"]:
            room_id = rid
            room = r
            break
    
    if room:
        if room["finished"]:
            return
        
        correct_answers = room["answers"]
        # تطبيع الإجابات للمقارنة
        normalized_user_answer = normalize_answer(user_answer)
        normalized_correct_answers = [normalize_answer(ans) for ans in correct_answers]
        won = normalized_user_answer in normalized_correct_answers
        
        if not won:
            await message.reply(
                "❌ الإجابة غير صحيحة\n"
                "⚡ حاول مرة أخرى بسرعة",
                parse_mode="HTML"
            )
            return
        
        room["finished"] = True
        room["winner"] = user_id
        
        elapsed_time = time.time() - room["start_time"]
        time_taken = round(elapsed_time, 2)
        
        winner_id = user_id
        loser_id = room["player2"] if user_id == room["player1"] else room["player1"]
        
        winner_name = room["player1_name"] if user_id == room["player1"] else room["player2_name"]
        loser_name = room["player2_name"] if user_id == room["player1"] else room["player1_name"]
        
        await update_game_stats(winner_id, winner_id, "quickdraw", True)
        await update_game_stats(loser_id, loser_id, "quickdraw", False)
        
        winner_mention = create_user_mention(winner_name, winner_id)
        loser_mention = create_user_mention(loser_name, loser_id)
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="select_mode_quickdraw", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
        ])
        
        winner_text = (
            f"{E.TARGET} <b>الهدف السريع - انتهت</b>\n\n"
            f"🏆 <b>فزت</b>\n"
            f"✅ الإجابة: {user_answer}\n"
            f"⏱️ الوقت: {time_taken} ثانية\n\n"
            f"{E.PERSON} الفائز: {winner_mention}\n"
            f"{E.PERSON} الخاسر: {loser_mention}"
        )
        
        loser_text = (
            f"{E.TARGET} <b>الهدف السريع - انتهت</b>\n\n"
            f"❌ <b>خسرت</b>\n\n"
            f"اللاعب الآخر أجاب أولاً:\n"
            f"✅ الإجابة: {user_answer}\n"
            f"⏱️ الوقت: {time_taken} ثانية\n\n"
            f"{E.PERSON} الفائز: {winner_mention}\n"
            f"{E.PERSON} الخاسر: {loser_mention}"
        )
        
        try:
            await bot.send_message(
                chat_id=winner_id,
                text=winner_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
        
        try:
            await bot.send_message(
                chat_id=loser_id,
                text=loser_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
        
        matchmaking_manager.finish_match(room["match_id"])
        del quickdraw_rooms[room_id]
        return
    
    session_id = f"{message.from_user.id}_{message.chat.id}"
    
    if session_id not in game_sessions:
        for key in list(game_sessions.keys()):
            if key.startswith(f"{message.from_user.id}_{message.chat.id}_") and game_sessions[key]["game"] == "quickdraw":
                session_id = key
                break
        else:
            # لا توجد لعبة نشطة، لا نرد شيء (تجاهل الرسالة)
            return
    
    session = game_sessions[session_id]
    elapsed_time = time.time() - session["start_time"]

    correct_answers = session.get("answers")
    if not correct_answers:
        return
    # تطبيع الإجابات للمقارنة
    normalized_user_answer = normalize_answer(user_answer)
    normalized_correct_answers = [normalize_answer(ans) for ans in correct_answers]
    won = normalized_user_answer in normalized_correct_answers
    
    if is_group_chat(message.chat.id, message.from_user.id):
        await cancel_game_timer(session_id)
        await update_game_stats(message.from_user.id, message.chat.id, "quickdraw", won)
        game_sessions.pop(session_id, None)
        await state.clear()
        
        time_taken = round(elapsed_time, 2)
        user_id = message.from_user.id
        
        if won:
            user_mention = create_user_mention(message.from_user.first_name, user_id)
            result_text = (
                f"{E.TARGET} الهدف السريع\n\n"
                f"✅ صحيح إجابة ممتازة\n"
                f"{E.PERSON} الفائز: {user_mention}\n"
                f"⏱️ الوقت: {time_taken} ثانية"
            )
            try:
                await message.react([types.ReactionTypeEmoji(emoji="⚡")])
            except Exception:
                pass
        else:
            correct_answer = correct_answers[0] if correct_answers else "غير متوفر"
            result_text = (
                f"{E.TARGET} الهدف السريع\n\n"
                f"❌ خطأ. الإجابة الصحيحة: {correct_answer}\n"
                f"✅ الإجابات المقبولة: {', '.join(correct_answers)}\n"
                f"⏱️ الوقت: {time_taken} ثانية"
            )
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_quickdraw", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])
        
        await send_game_result_with_gif(
            chat_id=message.chat.id,
            result_text=result_text,
            is_winner=won,
            keyboard=keyboard
        )
    else:
        if not verify_game_session(session_id, message.from_user.id):
            await message.answer("ليست جولتك. ابدأ جولة جديدة")
            return
        
        await cancel_game_timer(session_id)
        await update_game_stats(message.from_user.id, message.chat.id, "quickdraw", won)
        game_sessions.pop(session_id, None)
        await state.clear()
        
        time_taken = round(elapsed_time, 2)
        user_id = message.from_user.id
        
        if won:
            result_text = f"{E.TARGET} الهدف السريع\n\n✅ صحيح إجابة ممتازة\n⏱️ الوقت: {time_taken} ثانية"
        else:
            correct_answer = correct_answers[0] if correct_answers else "غير متوفر"
            result_text = (
                f"{E.TARGET} الهدف السريع\n\n"
                f"❌ خطأ. الإجابة الصحيحة: {correct_answer}\n"
                f"✅ الإجابات المقبولة: {', '.join(correct_answers)}\n"
                f"⏱️ الوقت: {time_taken} ثانية"
            )
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_quickdraw", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])
        
        await send_game_result_with_gif(
            chat_id=message.chat.id,
            result_text=result_text,
            is_winner=won,
            keyboard=keyboard
        )


async def quickdraw_online_timeout(room_id: str):
    bot = get_bot()
    timeout = GAME_TIMEOUTS.get("quickdraw", 15)
    await asyncio.sleep(timeout)
    
    if room_id not in quickdraw_rooms:
        return
    
    room = quickdraw_rooms[room_id]
    
    if room["finished"]:
        return
    
    room["finished"] = True
    
    player1_id = room["player1"]
    player2_id = room["player2"]
    
    await update_game_stats(player1_id, player1_id, "quickdraw", False)
    await update_game_stats(player2_id, player2_id, "quickdraw", False)
    
    timeout_text = (
        f"⏰ انتهى الوقت\n\n"
        f"لم يجب أي من اللاعبين في الوقت المحدد.\n\n"
        f"❌ خسر كلا اللاعبين"
    )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="select_mode_quickdraw", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
    ])
    
    try:
        await bot.send_message(
            chat_id=player1_id,
            text=timeout_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    try:
        await bot.send_message(
            chat_id=player2_id,
            text=timeout_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    matchmaking_manager.finish_match(room["match_id"])
    del quickdraw_rooms[room_id]


async def start_online_quickdraw_match(match: Match, is_ai_match: bool = False):
    bot = get_bot()
    
    short_id = hashlib.md5(f"{match.match_id}".encode()).hexdigest()[:8]
    room_id = f"online_qd_{short_id}"
    
    challenge = random.choice(quick_draw_challenges)
    
    quickdraw_rooms[room_id] = {
        "player1": match.player1.user_id,
        "player1_name": match.player1.first_name,
        "player2": match.player2.user_id,
        "player2_name": match.player2.first_name,
        "question": challenge["question"],
        "answers": [ans.strip() for ans in challenge["answers"]],
        "category": challenge["category"],
        "start_time": time.time(),
        "player1_message_id": None,
        "player2_message_id": None,
        "finished": False,
        "winner": None,
        "is_online": True,
        "match_id": match.match_id,
        "short_id": short_id
    }
    
    matchmaking_manager.start_match(match.match_id, room_id)
    
    timeout = GAME_TIMEOUTS.get("quickdraw", 15)
    player1_mention = create_user_mention(match.player1.first_name, match.player1.user_id)
    player2_mention = create_user_mention(match.player2.first_name, match.player2.user_id)
    
    game_text = (
        f"{E.TARGET} <b>الهدف السريع - أونلاين</b>\n\n"
        f"{E.PERSON} {player1_mention}\n"
        f"{E.PERSON} {player2_mention}\n\n"
        f"⏱️ {timeout} ثانية\n\n"
        f"❓ {challenge['question']}\n"
        f"{E.BULB} التصنيف: {challenge['category']}\n\n"
        f"{E.ZAP} <b>أول من يجاوب صحيح يفوز</b>\n"
        f"أرسل إجابتك الآن"
    )
    
    try:
        msg1 = await bot.send_message(
            match.player1.user_id,
            game_text,
            parse_mode="HTML"
        )
        quickdraw_rooms[room_id]["player1_message_id"] = msg1.message_id
    except Exception as e:
        logging.error(f"خطأ في إرسال رسالة للاعب 1: {e}")
        return
    
    try:
        msg2 = await bot.send_message(
            match.player2.user_id,
            game_text,
            parse_mode="HTML"
        )
        quickdraw_rooms[room_id]["player2_message_id"] = msg2.message_id
    except Exception as e:
        logging.error(f"خطأ في إرسال رسالة للاعب 2: {e}")
        return
    
    from SCR.core.bg_tasks import bg_task
    bg_task(quickdraw_online_timeout(room_id), name=f"qd_timeout_{room_id}")


def register(dp: Dispatcher):
    dp.message.register(quickdraw_text_command, F.text.in_(["هدف", "الهدف", "هدف سريع"]))
    dp.callback_query.register(quickdraw_text_command, F.data == "game_quickdraw")
    dp.callback_query.register(start_quickdraw_solo, F.data == "quickdraw_solo")
    dp.message.register(check_quickdraw, QuickdrawStates.quickdraw)
