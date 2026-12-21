from __future__ import annotations
from typing import Union
import asyncio
import logging
import random
import time
import hashlib

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, update_game_stats, check_private_chat_access, send_private_block_required,
    cleanup_user_sessions, safe_edit_message, safe_edit_msg_obj,
    send_subscription_required
)
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E


class MahabisStates(StatesGroup):
    mahabis = State()

router = Router()


mahabis_rooms = {}


async def lobby_timeout_handler(room_id: str, chat_id: int, message_id: int):
    """معالج انتهاء وقت انتظار اللاعب الثاني"""
    room = mahabis_rooms.get(room_id)
    deadline = (room or {}).get("lobby_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id in mahabis_rooms:
        mahabis_rooms.pop(room_id, None)
        
        try:
            bot = get_bot()
            try:
                await bot.delete_message(chat_id=chat_id, message_id=message_id)
            except Exception:
                pass
            await bot.send_message(
                chat_id=chat_id,
                text="⏱️ <b>انتهى وقت الانتظار</b>\n\nلم ينضم أحد للمحيبس... حاول مرة أخرى 👊\n\n<blockquote><b>'من صمت نجا، ومن بحث وجد'</b></blockquote>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_mahabis", style="primary")],
                    [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في إرسال رسالة lobby timeout: {e}")


async def turn_timeout_handler(room_id: str, chat_id: int, message_id: int):
    """معالج انتهاء وقت الدور"""
    room = mahabis_rooms.get(room_id)
    deadline = (room or {}).get("turn_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id not in mahabis_rooms:
        return
    
    room = mahabis_rooms[room_id]
    
    winner = None
    loser = None
    winner_name = None
    
    if room.get("phase") == "hiding":
        winner = room["player2"]
        winner_name = room["player2_name"]
        loser = room["creator"]
    elif room.get("phase") == "guessing":
        winner = room["creator"]
        winner_name = room["creator_name"]
        loser = room["player2"]
    
    if winner and loser:
        await update_game_stats(winner, chat_id, "mahabis", True)
        await update_game_stats(loser, chat_id, "mahabis", False)
        
        winner_mention = create_user_mention(winner_name, winner)
        
        try:
            bot = get_bot()
            try:
                await bot.delete_message(chat_id=chat_id, message_id=message_id)
            except Exception:
                pass
            await bot.send_message(
                chat_id=chat_id,
                text=(
                    f"⏰ <b>انتهى الوقت!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"🏆 الفائز: {winner_mention}\n"
                    f"❌ لم يختر الخصم في الوقت\n\n"
                    f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
                ),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_mahabis", style="primary")],
                    [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في إرسال رسالة turn timeout: {e}")
        
        mahabis_rooms.pop(room_id, None)


def start_lobby_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    """بدء تايمر انتظار اللاعب الثاني"""
    task = asyncio.create_task(lobby_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in mahabis_rooms:
        if not preserve_deadline:
            mahabis_rooms[room_id]["lobby_deadline"] = time.time() + 30
        mahabis_rooms[room_id]["lobby_timer"] = task
    
    return task


def start_turn_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    """بدء تايمر الدور"""
    task = asyncio.create_task(turn_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in mahabis_rooms:
        if not preserve_deadline:
            mahabis_rooms[room_id]["turn_deadline"] = time.time() + 30
        mahabis_rooms[room_id]["turn_timer"] = task
    
    return task


async def cancel_room_timer(room_id: str):
    """إلغاء تايمرات الغرفة"""
    if room_id not in mahabis_rooms:
        return
    
    room = mahabis_rooms[room_id]
    
    if "lobby_timer" in room and room["lobby_timer"] is not None:
        if not room["lobby_timer"].done():
            room["lobby_timer"].cancel()
        room["lobby_timer"] = None

    if "turn_timer" in room and room["turn_timer"] is not None:
        if not room["turn_timer"].done():
            room["turn_timer"].cancel()
        room["turn_timer"] = None


async def mahabis_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر المحيبس بالنص أو الكولباك"""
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

    if not is_group_chat(message.chat.id, actual_user_id):
        from SCR.games.common import get_bot_username
        text = (
            "💍 <b>لعبة المحيبس</b>\n\n"
            "لعبة شعبية عراقية تراثية تعتمد على الذكاء والملاحظة، "
            "تُلعب بين فريقَين.\n\n"
            "<b>📍 طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>محيبس</code>\n"
            "يقسم البوت اللاعبين إلى فريقَين، ويُخفي أحد أعضاء "
            "الفريق المُخبِّئ المحبس (الخاتم) في يده،\n"
            "ثم على قائد الفريق الآخر تخمين مَن يحمل المحبس\n\n"
            "<b>🏆 شروط الفوز:</b>\n"
            "كل تخمين صحيح يُكسب الفريق نقطة، والفريق الذي يصل "
            "للنقاط المطلوبة أولاً يفوز بالمباراة."
        )
        bot_username = await get_bot_username()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ أضف البوت لمجموعة", url=f"https://t.me/{bot_username}?startgroup=true", style="primary")],
            
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
        ])
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
            await event.answer()
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return
    
    is_admin = await check_bot_admin(message.chat.id)
    if not is_admin:
        if is_callback:
            await event.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
        else:
            await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
        return
    
    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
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

    # تنظيف شامل لكل الجلسات والمؤقتات السابقة للاعب
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    room_id = f"mhb_{user.id}_{int(time.time())}"
    mahabis_rooms[room_id] = {
        "creator": user.id,
        "creator_name": user.first_name,
        "player2": None,
        "player2_name": None,
        "phase": "waiting",
        "hider_hand": None,
        "round": 1,
        "scores": {},
        "chat_id": message.chat.id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None
    }

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 انضم للعبة", callback_data=f"join_mhb_{room_id}", style="primary")]
    ])

    creator_mention = create_user_mention(user.first_name, user.id)
    text = (f"🤝 <b>المحيبس</b>\n"
            f"{E.GAMEPAD} {creator_mention} <b>يريد اللعب</b>\n"
            f"👥 <i>في انتظار لاعب ثانٍ...</i>\n"
            f"<blockquote>'المحيبس تراث الأجداد، وفراسة العقول قبل الأيادي.'</blockquote>")

    if is_callback:
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass
        await event.answer()
        if room_id in mahabis_rooms:
            mahabis_rooms[room_id]["message_id"] = message.message_id
    else:
        sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        if room_id in mahabis_rooms:
            mahabis_rooms[room_id]["message_id"] = sent_msg.message_id

    try:
        from SCR.services.vs_image import send_lobby_image
        _bot = get_bot()
        await send_lobby_image(
            _bot, message.chat.id, user.id, user.first_name,
            caption=f"💍 <b>{creator_mention} ينتظر منافساً...</b>",
        )
    except Exception:
        pass

    start_lobby_timer(room_id, message.chat.id, mahabis_rooms[room_id]["message_id"])


async def join_mahabis(callback: CallbackQuery, state: FSMContext):
    """انضمام لاعب ثانٍ للعبة"""
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    room_id = callback.data[9:]

    if room_id not in mahabis_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = mahabis_rooms[room_id]

    if callback.from_user.id == room["creator"]:
        await callback.answer("لا يمكنك اللعب مع نفسك", show_alert=True)
        return

    if room["player2"] is not None:
        await callback.answer("اللعبة مكتملة", show_alert=True)
        return

    room["player2"] = callback.from_user.id
    room["player2_name"] = callback.from_user.first_name
    room["phase"] = "hiding"
    room["scores"][room["creator"]] = 0
    room["scores"][callback.from_user.id] = 0

    await cancel_room_timer(room_id)
    
    # إلغاء أي غرف انتظار قديمة لنفس اللاعب في هذه اللعبة
    rooms_to_del = []
    for rid, r in mahabis_rooms.items():
        if r.get("creator") == callback.from_user.id and r.get("player2") is None and rid != room_id:
            rooms_to_del.append(rid)
    for rid in rooms_to_del:
        await cancel_room_timer(rid)
        if rid in mahabis_rooms:
            mahabis_rooms.pop(rid, None)

    await state.set_state(MahabisStates.mahabis)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"hide_1_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"hide_2_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"hide_3_{room_id}", style="primary")],
    ])

    creator_mention = create_user_mention(room['creator_name'], room['creator'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])

    await callback.answer()

    chat_id = callback.message.chat.id

    try:
        await callback.message.delete()
    except Exception:
        pass

    try:
        from SCR.games.common import get_bot
        from SCR.services.vs_image import send_vs_image
        _bot = get_bot()
        caption = (
            f"💍 <b>بدأت لعبة المحيبس</b>\n"
            f"🤝 الجولة {room['round']}/5\n\n"
            f"النقاط:\n"
            f"{E.N1} {creator_mention}: <b>{room['scores'][room['creator']]}</b> نقاط\n"
            f"{E.N2} {player2_mention}: <b>{room['scores'][room['player2']]}</b> نقاط\n\n"
            f"{E.PERSON} <b>{creator_mention}، قم بتخبئة الخاتم في إحدى يديك:</b>"
        )
        new_msg = await send_vs_image(
            _bot, chat_id,
            room["creator"], room["creator_name"],
            room["player2"], room["player2_name"],
            caption=caption,
            reply_markup=keyboard,
        )
        if new_msg:
            room["message_id"] = new_msg.message_id
        else:
            room["message_id"] = callback.message.message_id
    except Exception:
        room["message_id"] = callback.message.message_id

    start_turn_timer(room_id, chat_id, room["message_id"])


async def mahabis_hide(callback: CallbackQuery, state: FSMContext):
    """إخفاء الخاتم في يد معينة"""
    parts = callback.data.split("_")
    hand = int(parts[1])
    room_id = "_".join(parts[2:])

    if room_id not in mahabis_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = mahabis_rooms[room_id]

    if room["player2"] is None:
        await callback.answer("انتظار لاعب ثانٍ", show_alert=True)
        return

    if callback.from_user.id != room["creator"]:
        await callback.answer("ليس دورك للإخفاء", show_alert=True)
        return

    if room["phase"] != "hiding":
        await callback.answer("تم الإخفاء بالفعل", show_alert=True)
        return

    room["hider_hand"] = hand
    room["phase"] = "guessing"

    await cancel_room_timer(room_id)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"guess_1_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"guess_2_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"guess_3_{room_id}", style="primary")],
    ])

    creator_mention = create_user_mention(room['creator_name'], room['creator'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])

    await callback.answer("تم إخفاء الخاتم ✅", show_alert=True)
    try:
        await safe_edit_msg_obj(callback.message, 
            f"🤝 <b>المحيبس · الجولة {room['round']}/5</b>\n\n"
            f"النقاط:\n"
            f"{E.N1} {creator_mention}: <b>{room['scores'][room['creator']]}</b> نقاط\n"
            f"{E.N2} {player2_mention}: <b>{room['scores'][room['player2']]}</b> نقاط\n\n"
            f"{E.PERSON} <b>{player2_mention}، خمن في أي يد الخاتم:</b>",
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)


async def mahabis_guess(callback: CallbackQuery, state: FSMContext):
    """تخمين موقع الخاتم"""
    parts = callback.data.split("_")
    # Guard: الفلتر يتحقق من الرقم، لكن نُضيف حماية إضافية
    if len(parts) < 3 or not parts[1].isdigit():
        await callback.answer()
        return
    guess = int(parts[1])
    room_id = "_".join(parts[2:])

    if room_id not in mahabis_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = mahabis_rooms[room_id]

    if callback.from_user.id != room["player2"]:
        await callback.answer("ليس دورك للتخمين", show_alert=True)
        return

    if room["phase"] != "guessing":
        await callback.answer("انتظر", show_alert=True)
        return

    await cancel_room_timer(room_id)

    correct = guess == room["hider_hand"]
    
    if correct:
        room["scores"][room["player2"]] += 1
        result_text = "✅ تخمين صحيح\n"
    else:
        result_text = f"❌ تخمين خاطئ الخاتم في اليد {room['hider_hand']}\n"

    creator_mention = create_user_mention(room['creator_name'], room['creator'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])

    if room["round"] >= 5 or room["scores"][room["creator"]] >= 3 or room["scores"][room["player2"]] >= 3:
        winner = None
        winner_name = None
        if room["scores"][room["creator"]] > room["scores"][room["player2"]]:
            winner = room["creator"]
            winner_name = room["creator_name"]
        elif room["scores"][room["player2"]] > room["scores"][room["creator"]]:
            winner = room["player2"]
            winner_name = room["player2_name"]
        
        final_result = ""
        if winner:
            winner_mention = create_user_mention(winner_name, winner)
            final_result = (
                f"🏆 <b>الفائز النهائي:</b> {winner_mention}\n\n"
                f"<blockquote>{win_line(winner_mention)}</blockquote>"
            )
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            await update_game_stats(winner, callback.message.chat.id, "mahabis", True)
            loser = room["creator"] if winner == room["player2"] else room["player2"]
            await update_game_stats(loser, callback.message.chat.id, "mahabis", False)
        else:
            final_result = "🤝 <b>النتيجة:</b> تعادل"

        is_ai_game = room.get("is_ai", False)
        is_online_game = room.get("is_online", False)
        
        if is_ai_game:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="جولة جديدة", callback_data="play_vs_bot_mahabis", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        elif is_online_game:
            opponent_id = room["player2"] if callback.from_user.id == room["creator"] else room["creator"]
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{opponent_id}_mahabis", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{opponent_id}", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        else:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])

        try:
            await safe_edit_msg_obj(callback.message, 
                f"{E.HANDSHAKE} <b>لعبة المحيبس - انتهت</b>\n\n"
                f"<blockquote>{result_text}</blockquote>\n"
                f"{E.CHART} <b>النتيجة النهائية:</b>\n"
                f"{E.N1} {creator_mention}: <b>{room['scores'][room['creator']]}</b> نقاط\n"
                f"{E.N2} {player2_mention}: <b>{room['scores'][room['player2']]}</b> نقاط\n\n"
                f"{final_result}",
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass

        mahabis_rooms.pop(room_id, None)
        await state.clear()
        await callback.answer()
        return

    room["round"] += 1
    
    temp_creator = room["creator"]
    temp_creator_name = room["creator_name"]
    room["creator"] = room["player2"]
    room["creator_name"] = room["player2_name"]
    room["player2"] = temp_creator
    room["player2_name"] = temp_creator_name
    room["phase"] = "hiding"
    room["hider_hand"] = None

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"hide_1_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"hide_2_{room_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"hide_3_{room_id}", style="primary")],
    ])

    creator_mention = create_user_mention(room['creator_name'], room['creator'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])

    round_text = (
        f"🤝 <b>المحيبس · الجولة {room['round']}/5</b>\n\n"
        f"<blockquote>{result_text}</blockquote>\n"
        f"النقاط:\n"
        f"{E.N1} {player2_mention}: <b>{room['scores'][room['player2']]}</b> نقاط\n"
        f"{E.N2} {creator_mention}: <b>{room['scores'][room['creator']]}</b> نقاط\n\n"
        f"{E.REFRESH} <b>تبادل الأدوار</b>\n\n"
        f"{E.PERSON} <b>{creator_mention}، دورك الآن لتخبئة الخاتم:</b>"
    )

    try:
        await safe_edit_msg_obj(callback.message, round_text, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        pass
    await callback.answer()
    
    start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)


async def ai_mahabis_player(room_id: str, human_player_id: int):
    """لاعب AI للمحيبس - يلعب تلقائياً"""
    bot = get_bot()
    _max_iterations = 300  # 300 × 2s = 10 دقائق كحد أقصى
    _iteration = 0

    while _iteration < _max_iterations:
        _iteration += 1
        await asyncio.sleep(2)
        
        room = mahabis_rooms.get(room_id)
        if not room or not room.get("is_ai", False):
            break
        
        # استخدام البيانات الصحيحة من room
        player1_id = room.get("player1")
        player2_id = room.get("player2")  # هذا هو الـ AI (0)
        
        current_round = room.get("round", 1)
        human_score = room["scores"].get(player1_id, 0)
        ai_score = room["scores"].get(player2_id, 0)
        
        # التحقق من نهاية اللعبة
        if human_score >= 3 or ai_score >= 3 or current_round > 5:
            break
        
        current_hider = room.get("current_hider")
        
        # إذا كان دور AI للإخفاء
        if current_hider == player2_id:
            if room["phase"] == "hiding" and room["hider_hand"] is None:
                ai_hand = random.choice([1, 2, 3])
                room["hider_hand"] = ai_hand
                room["phase"] = "guessing"
                
                short_id = room.get("short_id", "")
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"mhb_guess_1_{short_id}", style="primary")],
                    [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"mhb_guess_2_{short_id}", style="primary")],
                    [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"mhb_guess_3_{short_id}", style="primary")]
                ])
                
                try:
                    await safe_edit_message(bot, 
                        chat_id=human_player_id,
                        message_id=room["message_id"],
                        text=f"👊 <b>لعبة المحيبس - الجولة {current_round}/5</b>\n\n"
                             f"{E.CHART} النقاط: أنت {human_score} - {ai_score} الكمبيوتر\n\n"
                             f"{E.ROBOT} الكمبيوتر أخفى الخاتم\n"
                             f"{E.TARGET} خمن في أي يد:",
                        reply_markup=keyboard,
                        parse_mode="HTML"
                    )
                except Exception as e:
                    from aiogram.exceptions import TelegramRetryAfter
                    if isinstance(e, TelegramRetryAfter):
                        await asyncio.sleep(int(e.retry_after) + 2)
                    else:
                        logging.debug(f"خطأ في إرسال رسالة AI mahabis: {e}")
        
        # إذا كان دور AI للتخمين
        elif current_hider == player1_id:
            if room["phase"] == "guessing" and room["hider_hand"] is not None:
                await asyncio.sleep(1.5)
                ai_guess = random.choice([1, 2, 3])
                
                correct = ai_guess == room["hider_hand"]
                
                # تحديث النقاط
                if correct:
                    room["scores"][player2_id] = room["scores"].get(player2_id, 0) + 1
                    result_text = f"{E.ROBOT} الكمبيوتر خمن اليد {ai_guess} - ✅ صحيح"
                else:
                    result_text = f"{E.ROBOT} الكمبيوتر خمن اليد {ai_guess} - ❌ خطأ الخاتم في اليد {room['hider_hand']}"
                
                # الحصول على النقاط المحدثة
                human_score = room["scores"].get(player1_id, 0)
                ai_score = room["scores"].get(player2_id, 0)
                
                # التحقق من نهاية اللعبة
                game_over = False
                human_wins = False
                
                if human_score >= 3:
                    game_over = True
                    human_wins = True
                elif ai_score >= 3:
                    game_over = True
                    human_wins = False
                elif current_round >= 5:
                    game_over = True
                    human_wins = human_score > ai_score
                
                if game_over:
                    keyboard = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="جولة جديدة", callback_data="select_mode_mahabis", style="primary")],
                        [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                    ])
                    
                    is_draw = (human_score == ai_score)
                    
                    if is_draw:
                        winner_text = "🤝 تعادل"
                    elif human_wins:
                        winner_text = "🏆 فزت أنت"
                        await update_game_stats(human_player_id, human_player_id, "mahabis", True)
                    else:
                        winner_text = "🤖 فاز الكمبيوتر"
                        await update_game_stats(human_player_id, human_player_id, "mahabis", False)
                    
                    try:
                        await safe_edit_message(bot, 
                            chat_id=human_player_id,
                            message_id=room["message_id"],
                            text=f"👊 <b>لعبة المحيبس - انتهت</b>\n\n"
                                 f"{result_text}\n\n"
                                 f"{E.CHART} النتيجة النهائية:\n"
                                 f"أنت: {human_score} نقاط\n"
                                 f"الكمبيوتر: {ai_score} نقاط\n\n"
                                 f"{winner_text}",
                            reply_markup=keyboard,
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        from aiogram.exceptions import TelegramRetryAfter
                        if isinstance(e, TelegramRetryAfter):
                            await asyncio.sleep(int(e.retry_after) + 2)
                        else:
                            logging.debug(f"خطأ في إرسال رسالة نهاية اللعبة: {e}")
                    
                    mahabis_rooms.pop(room_id, None)
                    break
                
                else:
                    # الانتقال للجولة التالية
                    room["round"] = current_round + 1
                    room["current_hider"] = player2_id  # دور AI للإخفاء
                    room["phase"] = "hiding"
                    room["hider_hand"] = None
                    
                    try:
                        await safe_edit_message(bot, 
                            chat_id=human_player_id,
                            message_id=room["message_id"],
                            text=f"👊 <b>لعبة المحيبس - الجولة {room['round']}/5</b>\n\n"
                                 f"{result_text}\n\n"
                                 f"{E.CHART} النقاط: أنت {human_score} - {ai_score} الكمبيوتر\n\n"
                                 f"{E.REFRESH} تبادل الأدوار...\n"
                                 f"{E.ROBOT} الكمبيوتر يخفي الخاتم...",
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        logging.error(f"خطأ في تحديث رسالة الجولة: {e}")


async def start_online_mahabis_match(match, is_ai_match: bool = False):
    """بدء مباراة المحيبس أونلاين"""
    from SCR.games.matchmaking_manager import matchmaking_manager
    
    bot = get_bot()
    
    short_id = hashlib.md5(f"{match.match_id}".encode()).hexdigest()[:8]
    room_id = f"online_mhb_{short_id}"
    
    mahabis_rooms[room_id] = {
        "player1": match.player1.user_id,
        "player1_name": match.player1.first_name,
        "player2": match.player2.user_id,
        "player2_name": match.player2.first_name,
        "current_hider": match.player1.user_id,
        "hider_hand": None,
        "phase": "hiding",
        "scores": {match.player1.user_id: 0, match.player2.user_id: 0},
        "round": 1,
        "message_id": None,
        "is_online": True,
        "is_ai": is_ai_match,
        "short_id": short_id
    }
    
    matchmaking_manager.start_match(match.match_id, room_id)
    
    player1_mention = create_user_mention(match.player1.first_name, match.player1.user_id)
    
    if is_ai_match:
        player2_mention = "الكمبيوتر 🤖"
        game_text = (
            f"🤝 <b>المحيبس</b>\n"
            f"{E.ROBOT} <i>لم يتم إيجاد لاعب، ستلعب ضد الكمبيوتر</i>\n\n"
            f"{E.PERSON} أنت: {player1_mention}\n"
            f"{E.ROBOT} الكمبيوتر: {player2_mention}\n\n"
            f"{E.CHART} النقاط: أنت 0 - 0 الكمبيوتر\n\n"
            f"{E.TARGET} اختر يداً لإخفاء الخاتم:"
        )
    else:
        player2_mention = create_user_mention(match.player2.first_name, match.player2.user_id)
        game_text = (
            f"🤝 <b>المحيبس</b>\n"
            f"{E.PERSON} اللاعب 1: {player1_mention}\n"
            f"{E.PERSON} اللاعب 2: {player2_mention}\n\n"
            f"{E.CHART} النقاط: 0 - 0\n\n"
            f"{E.TARGET} {player1_mention} اختر يداً لإخفاء الخاتم:"
        )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"mhb_hide_1_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"mhb_hide_2_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"mhb_hide_3_{short_id}", style="primary")]
    ])
    
    try:
        msg1 = await bot.send_message(
            match.player1.user_id,
            game_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        mahabis_rooms[room_id]["message_id"] = msg1.message_id
        mahabis_rooms[room_id]["player1_message_id"] = msg1.message_id
        
        if not is_ai_match and match.player2.user_id != 0:
            msg2 = await bot.send_message(
                match.player2.user_id,
                game_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
            mahabis_rooms[room_id]["player2_message_id"] = msg2.message_id
        
        if is_ai_match:
            from SCR.core.bg_tasks import bg_task
            bg_task(ai_mahabis_player(room_id, match.player1.user_id), name=f"ai_mah_{room_id}")
    except Exception as e:
        logging.error(f"خطأ في بدء مباراة محيبس أونلاين: {e}")


async def online_mahabis_hide(callback: CallbackQuery):
    """اللاعب البشري يخفي الخاتم في الوضع الأونلاين"""
    bot = get_bot()
    
    parts = callback.data.split("_")
    hand = int(parts[2])
    short_id = parts[3]
    
    room_id = None
    for rid, room in mahabis_rooms.items():
        if room.get("short_id") == short_id:
            room_id = rid
            break
    
    if not room_id:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return
    
    room = mahabis_rooms.get(room_id)
    if not room or not room.get("is_online", False):
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return
    
    if callback.from_user.id != room["current_hider"]:
        await callback.answer("ليس دورك للإخفاء", show_alert=True)
        return
    
    if room["phase"] != "hiding":
        await callback.answer("تم الإخفاء بالفعل", show_alert=True)
        return
    
    room["hider_hand"] = hand
    room["phase"] = "guessing"
    
    await callback.answer("تم إخفاء الخاتم ✅", show_alert=True)
    
    guesser_id = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]
    guesser_msg_id = room.get("player2_message_id") if callback.from_user.id == room["player1"] else room.get("player1_message_id")
    
    short_id = room.get("short_id", "")
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"mhb_guess_1_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"mhb_guess_2_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"mhb_guess_3_{short_id}", style="primary")]
    ])
    
    player1_mention = create_user_mention(room['player1_name'], room['player1'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])
    
    guess_text = (
        f"🤝 <b>المحيبس · الجولة {room.get('round', 1)}</b>\n\n"
        f"{E.CHART} النقاط: {player1_mention} {room['scores'].get(room['player1'], 0)} - {room['scores'].get(room['player2'], 0)} {player2_mention}\n\n"
        f"{E.TARGET} خمن في أي يد أخفى {create_user_mention(room['player1_name'] if guesser_id == room['player2'] else room['player2_name'], callback.from_user.id)} الخاتم:"
    )
    
    if guesser_msg_id:
        try:
            await safe_edit_message(bot, 
                chat_id=guesser_id,
                message_id=guesser_msg_id,
                text=guess_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass


async def online_mahabis_guess(callback: CallbackQuery):
    """اللاعب البشري يخمن موقع الخاتم في الوضع الأونلاين"""
    bot = get_bot()
    
    parts = callback.data.split("_")
    guess = int(parts[2])
    short_id = parts[3]
    
    room_id = None
    for rid, room in mahabis_rooms.items():
        if room.get("short_id") == short_id:
            room_id = rid
            break
    
    if not room_id:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return
    
    room = mahabis_rooms.get(room_id)
    if not room or not room.get("is_online", False):
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return
    
    if room["phase"] != "guessing":
        await callback.answer("انتظر", show_alert=True)
        return
    
    current_player_id = callback.from_user.id
    current_hider = room.get("current_hider")
    
    if current_player_id == current_hider:
        await callback.answer("ليس دورك للتخمين", show_alert=True)
        return
    
    correct = guess == room["hider_hand"]
    
    if correct:
        room["scores"][current_player_id] = room["scores"].get(current_player_id, 0) + 1
        result_text = f"✅ تخمين صحيح الخاتم في اليد {guess}"
    else:
        result_text = f"❌ تخمين خاطئ الخاتم في اليد {room['hider_hand']}"
    
    player1_id = room["player1"]
    player2_id = room["player2"]
    
    current_round = room.get("round", 1)
    
    # تحديث النقاط بعد التخمين
    player1_score = room["scores"].get(player1_id, 0)
    player2_score = room["scores"].get(player2_id, 0)
    
    winner_id = None
    winner_name = None
    loser_id = None
    is_draw = False
    
    # التحقق من شروط الفوز
    if player1_score >= 3:
        winner_id = player1_id
        winner_name = room["player1_name"]
        loser_id = player2_id
    elif player2_score >= 3:
        winner_id = player2_id
        winner_name = room["player2_name"]
        loser_id = player1_id
    elif current_round >= 5:
        if player1_score > player2_score:
            winner_id = player1_id
            winner_name = room["player1_name"]
            loser_id = player2_id
        elif player2_score > player1_score:
            winner_id = player2_id
            winner_name = room["player2_name"]
            loser_id = player1_id
        else:
            is_draw = True
    
    if winner_id or is_draw:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="select_mode_mahabis", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
        ])
        
        if is_draw:
            winner_text = "🤝 تعادل"
        else:
            winner_mention = create_user_mention(winner_name, winner_id)
            winner_text = f"🏆 الفائز: {winner_mention}"
            await update_game_stats(winner_id, callback.message.chat.id, "mahabis", True)
            await update_game_stats(loser_id, callback.message.chat.id, "mahabis", False)
        
        final_text = (
            f"{E.HANDSHAKE} <b>لعبة المحيبس - انتهت</b>\n\n"
            f"{result_text}\n\n"
            f"{E.CHART} النتيجة النهائية:\n"
            f"{create_user_mention(room['player1_name'], player1_id)}: {player1_score} نقاط\n"
            f"{create_user_mention(room['player2_name'], player2_id)}: {player2_score} نقاط\n\n"
            f"{winner_text}"
        )
        
        try:
            await safe_edit_msg_obj(callback.message, 
                final_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
        
        other_player_msg_id = room.get("player2_message_id") if current_player_id == player1_id else room.get("player1_message_id")
        other_player_id = player2_id if current_player_id == player1_id else player1_id
        
        if other_player_msg_id and other_player_id != 0:
            try:
                await safe_edit_message(bot, 
                    chat_id=other_player_id,
                    message_id=other_player_msg_id,
                    text=final_text,
                    reply_markup=keyboard,
                    parse_mode="HTML"
                )
            except Exception:
                pass
        
        mahabis_rooms.pop(room_id, None)
        await callback.answer()
        return
    
    room["round"] = room.get("round", 1) + 1
    
    room["current_hider"] = current_player_id
    room["phase"] = "hiding"
    room["hider_hand"] = None
    
    short_id = room.get("short_id", "")
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👊 اليد الأولى", callback_data=f"mhb_hide_1_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثانية", callback_data=f"mhb_hide_2_{short_id}", style="primary")],
        [InlineKeyboardButton(text="👊 اليد الثالثة", callback_data=f"mhb_hide_3_{short_id}", style="primary")]
    ])
    
    player1_mention = create_user_mention(room['player1_name'], player1_id)
    player2_mention = create_user_mention(room['player2_name'], player2_id)
    
    current_hider_mention = player1_mention if current_player_id == player1_id else player2_mention
    
    round_text = (
        f"🤝 <b>المحيبس · الجولة {room['round']}/5</b>\n\n"
        f"{result_text}\n\n"
        f"{E.CHART} النقاط:\n"
        f"{player1_mention}: {room['scores'].get(player1_id, 0)} نقاط\n"
        f"{player2_mention}: {room['scores'].get(player2_id, 0)} نقاط\n\n"
        f"{E.REFRESH} تبادل الأدوار\n"
        f"{E.TARGET} {current_hider_mention}، اختر يداً لإخفاء الخاتم:"
    )
    
    try:
        await safe_edit_msg_obj(callback.message, 
            round_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception:
        pass
    
    other_player_msg_id = room.get("player2_message_id") if current_player_id == player1_id else room.get("player1_message_id")
    other_player_id = player2_id if current_player_id == player1_id else player1_id
    
    if other_player_msg_id and other_player_id != 0:
        try:
            await safe_edit_message(bot, 
                chat_id=other_player_id,
                message_id=other_player_msg_id,
                text=round_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
    
    await callback.answer()


def register(dp):
    """تسجيل معالجات المحيبس"""
    router.message.register(mahabis_command, F.text.in_(["المحيبس", "محيبس"]))
    router.callback_query.register(mahabis_command, F.data == "game_mahabis")
    router.callback_query.register(join_mahabis, F.data.startswith("join_mhb_"))
    router.callback_query.register(mahabis_hide, F.data.startswith("hide_"))
    router.callback_query.register(mahabis_guess, F.data.regexp(r'^guess_\d+_'))
    router.callback_query.register(online_mahabis_hide, F.data.startswith("mhb_hide_"))
    router.callback_query.register(online_mahabis_guess, F.data.startswith("mhb_guess_"))
    dp.include_router(router)
