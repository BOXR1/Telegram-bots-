from __future__ import annotations
from typing import Union
import asyncio
import hashlib
import logging
import random
import time

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, update_game_stats, check_private_chat_access, send_private_block_required,
    cleanup_user_sessions, send_game_result_with_gif, safe_edit_message,
    send_subscription_required
)
from SCR.games.matchmaking_manager import matchmaking_manager, Match
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E


class RPSStates(StatesGroup):
    rps = State()

router = Router()



rps_rooms = {}


async def lobby_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = rps_rooms.get(room_id)
    deadline = (room or {}).get("lobby_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id in rps_rooms:
        rps_rooms.pop(room_id, None)
        
        if not message_id:
            return  # لا يوجد message_id لتعديله — الغرفة لم تُرسل بشكل صحيح
        try:
            bot = get_bot()
            await safe_edit_message(bot, 
                chat_id=chat_id,
                message_id=message_id,
                text="⏰ ما انضم أحد، حاول مرة أخرى",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data="game_rps", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
            )
        except Exception as e:
            logging.warning(f"خطأ في lobby timeout (متوقع إذا كان البوت ليس مشرفاً): {e}")


async def turn_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = rps_rooms.get(room_id)
    deadline = (room or {}).get("turn_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id not in rps_rooms:
        return
    
    room = rps_rooms[room_id]
    
    winner = None
    loser = None
    winner_name = None
    
    if room.get("player1_choice") and not room.get("player2_choice"):
        winner = room["player1"]
        winner_name = room["player1_name"]
        loser = room["player2"]
    elif room.get("player2_choice") and not room.get("player1_choice"):
        winner = room["player2"]
        winner_name = room["player2_name"]
        loser = room["player1"]
    
    if winner and loser:
        await update_game_stats(winner, chat_id, "rps", True)
        await update_game_stats(loser, chat_id, "rps", False)
        
        winner_mention = create_user_mention(winner_name, winner)
        
        try:
            bot = get_bot()
            await safe_edit_message(bot, 
                chat_id=chat_id,
                message_id=message_id,
                text=(
                    f"⏰ <b>انتهى الوقت!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"🏆 الفائز: {winner_mention}\n"
                    f"❌ لم يختر الخصم في الوقت\n\n"
                    f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
                ),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data="game_rps", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.warning(f"خطأ في turn timeout (متوقع إذا كان البوت ليس مشرفاً): {e}")
        
        rps_rooms.pop(room_id, None)


def start_lobby_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    if room_id in rps_rooms and not preserve_deadline:
        rps_rooms[room_id]["lobby_deadline"] = time.time() + 30
    task = asyncio.create_task(lobby_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in rps_rooms:
        rps_rooms[room_id]["lobby_timer"] = task
    
    return task


def start_turn_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    if room_id in rps_rooms and not preserve_deadline:
        rps_rooms[room_id]["turn_deadline"] = time.time() + 30
    task = asyncio.create_task(turn_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in rps_rooms:
        rps_rooms[room_id]["turn_timer"] = task
    
    return task


async def cancel_room_timer(room_id: str):
    if room_id not in rps_rooms:
        return
    
    room = rps_rooms[room_id]
    
    if "lobby_timer" in room and room["lobby_timer"] is not None:
        if not room["lobby_timer"].done():
            room["lobby_timer"].cancel()
        room["lobby_timer"] = None

    if "turn_timer" in room and room["turn_timer"] is not None:
        if not room["turn_timer"].done():
            room["turn_timer"].cancel()
        room["turn_timer"] = None



async def rps_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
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

    if not is_group_chat(message.chat.id, user.id):
        from SCR.games.common import get_bot_username
        text = (
            f"✊✋✌️ <b>لعبة حجر ورقة مقص</b>\n\n"
            "لعبة جماعية كلاسيكية بين لاعبَين، الأسرع والأذكى يفوز.\n\n"
            f"<b>{E.PIN} طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>حجر ورقة مقص</code>\n"
            "ينضمّ لاعبان ويختار كلٌ منهما سراً: حجر / ورقة / مقص،\n"
            "والبوت يكشف النتيجة ويعلن الفائز\n\n"
            f"<b>{E.TROPHY} قواعد الفوز:</b>\n"
            "• الحجر يكسر المقص\n"
            "• المقص يقصّ الورقة\n"
            "• الورقة تغلّف الحجر"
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

    room_id = f"rps_{user.id}_{int(time.time())}"
    rps_rooms[room_id] = {
        "player1": user.id,
        "player1_name": user.first_name,
        "player2": None,
        "player1_choice": None,
        "player2_choice": None,
        "chat_id": message.chat.id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None
    }

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✂️ انضم للعبة", callback_data=f"join_rps_{room_id}", style="primary")]
    ])

    player_mention = create_user_mention(user.first_name, user.id)
    text = (f"✂️ <b>حجر ورقة مقص</b>\n\n"
            f"{E.GAMEPAD} {player_mention} <b>يريد اللعب</b>\n"
            f"👥 <i>في انتظار لاعب ثانٍ...</i>\n"
            f"<blockquote>'الحجر يكسر المقص، والورقة تغلف الحجر، والمقص يقطع الورقة.'</blockquote>")

    if is_callback:
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
            if room_id in rps_rooms:
                rps_rooms[room_id]["message_id"] = message.message_id
        except Exception:
            sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
            if room_id in rps_rooms:
                rps_rooms[room_id]["message_id"] = sent_msg.message_id
        await event.answer()
    else:
        sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        if room_id in rps_rooms:
            rps_rooms[room_id]["message_id"] = sent_msg.message_id

    try:
        from SCR.services.vs_image import send_lobby_image
        _bot = get_bot()
        await send_lobby_image(
            _bot, message.chat.id, user.id, user.first_name,
            caption=f"✂️ <b>{player_mention} ينتظر منافساً...</b>",
        )
    except Exception:
        pass

    # الغرفة قد تُحذف بشكل متزامن عبر cleanup_user_sessions من طلب آخر
    if room_id in rps_rooms:
        start_lobby_timer(room_id, message.chat.id, rps_rooms[room_id].get("message_id"))
    else:
        logging.warning(f"[RPS] تم حذف الغرفة {room_id} قبل بدء مؤقت اللوبي — تجاهل")


async def join_rps(callback: CallbackQuery, state: FSMContext):
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    room_id = callback.data[9:]

    if room_id not in rps_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = rps_rooms[room_id]

    if callback.from_user.id == room["player1"]:
        await callback.answer("لا يمكنك اللعب مع نفسك", show_alert=True)
        return

    if room["player2"] is not None:
        await callback.answer("اللعبة مكتملة", show_alert=True)
        return

    room["player2"] = callback.from_user.id
    room["player2_name"] = callback.from_user.first_name

    await cancel_room_timer(room_id)
    
    # إلغاء أي غرف انتظار قديمة لنفس اللاعب في هذه اللعبة
    rooms_to_del = []
    for rid, r in rps_rooms.items():
        if r.get("player1") == callback.from_user.id and r.get("player2") is None and rid != room_id:
            rooms_to_del.append(rid)
    for rid in rooms_to_del:
        await cancel_room_timer(rid)
        if rid in rps_rooms:
            rps_rooms.pop(rid, None)

    await state.set_state(RPSStates.rps)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🪨 حجر", callback_data=f"rps_rock_{room_id}", style="primary")],
        [InlineKeyboardButton(text="📄 ورقة", callback_data=f"rps_paper_{room_id}", style="primary")],
        [InlineKeyboardButton(text="✂️ مقص", callback_data=f"rps_scissors_{room_id}", style="primary")],
    ])

    player1_mention = create_user_mention(room['player1_name'], room['player1'])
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
            f"✂️ <b>بدأت لعبة حجر ورقة مقص</b>\n"
            f"{E.PERSON} {player1_mention}\n"
            f"{E.PERSON} {player2_mention}\n\n"
            f"اختر حجر أو ورقة أو مقص"
        )
        new_msg = await send_vs_image(
            _bot, chat_id,
            room["player1"], room["player1_name"],
            room["player2"], room["player2_name"],
            caption=caption,
            reply_markup=keyboard,
        )
        if new_msg:
            room["message_id"] = new_msg.message_id
    except Exception:
        pass

    start_turn_timer(room_id, chat_id, room["message_id"])


async def rps_choice(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    choice = parts[1]
    short_id = parts[2] if len(parts) > 2 else ""
    
    room_id = None
    for rid, room in rps_rooms.items():
        if room.get("short_id") == short_id or rid.endswith(short_id):
            room_id = rid
            break
    
    if not room_id:
        room_id = "_".join(parts[2:])
    
    if room_id not in rps_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = rps_rooms[room_id]

    if room["player2"] is None:
        await callback.answer("انتظار لاعب ثانٍ", show_alert=True)
        return

    is_ai = room.get("is_ai", False)

    if callback.from_user.id == room["player1"]:
        if room["player1_choice"] is not None:
            await callback.answer("لقد اخترت بالفعل", show_alert=True)
            return
        room["player1_choice"] = choice
        await cancel_room_timer(room_id)
        await callback.answer("تم تسجيل اختيارك ✅", show_alert=True)
        
        if is_ai and not room["player2_choice"]:
            from SCR.core.bg_tasks import bg_task
            bg_task(ai_rps_player(room_id, room["player1"]), name=f"ai_rps_{room_id}")
        elif not room["player2_choice"]:
            start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)
    elif callback.from_user.id == room["player2"]:
        if room["player2_choice"] is not None:
            await callback.answer("لقد اخترت بالفعل", show_alert=True)
            return
        room["player2_choice"] = choice
        await cancel_room_timer(room_id)
        await callback.answer("تم تسجيل اختيارك ✅", show_alert=True)
        if not room["player1_choice"]:
            start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)
    else:
        await callback.answer("أنت لست في هذه اللعبة", show_alert=True)
        return

    if room["player1_choice"] and room["player2_choice"]:
        await cancel_room_timer(room_id)
        choices_emoji = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}
        
        p1_choice = room["player1_choice"]
        p2_choice = room["player2_choice"]

        result = ""
        if p1_choice == p2_choice:
            result = "🤝 <b>تعادل!</b>"
        elif (p1_choice == "rock" and p2_choice == "scissors") or \
             (p1_choice == "scissors" and p2_choice == "paper") or \
             (p1_choice == "paper" and p2_choice == "rock"):
            winner_mention = create_user_mention(room['player1_name'], room['player1'])
            result = (
                f"{E.TROPHY} الفائز: {winner_mention}\n\n"
                f"<blockquote>{win_line(winner_mention)}</blockquote>"
            )
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            await update_game_stats(room["player1"], callback.message.chat.id, "rps", True)
            await update_game_stats(room["player2"], callback.message.chat.id, "rps", False)
        else:
            winner_mention = create_user_mention(room['player2_name'], room['player2'])
            result = (
                f"{E.TROPHY} الفائز: {winner_mention}\n\n"
                f"<blockquote>{win_line(winner_mention)}</blockquote>"
            )
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            await update_game_stats(room["player2"], callback.message.chat.id, "rps", True)
            await update_game_stats(room["player1"], callback.message.chat.id, "rps", False)

        is_ai_game = room.get("is_ai", False)
        is_online_game = room.get("is_online", False)
        
        if is_ai_game:
            new_game_button = InlineKeyboardButton(text="جولة جديدة", callback_data="play_vs_bot_rps", style="primary")
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [new_game_button],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        elif is_online_game:
            # كيبورد منفصل لكل لاعب حتى يكون الـ rematch صحيحاً
            my_opponent_id = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]
            their_opponent_id = callback.from_user.id
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{my_opponent_id}_rps", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{my_opponent_id}", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            other_online_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{their_opponent_id}_rps", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{their_opponent_id}", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        else:
            new_game_button = InlineKeyboardButton(text="جولة جديدة", callback_data="game_rps", style="primary")
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [new_game_button],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])

        player1_mention = create_user_mention(room['player1_name'], room['player1'])
        player2_mention = create_user_mention(room['player2_name'], room['player2'])

        final_text = (
            f"✂️ <b>حجر ورقة مقص</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"{E.PERSON} {player1_mention}: {choices_emoji[p1_choice]}\n"
            f"{E.PERSON} {player2_mention}: {choices_emoji[p2_choice]}\n\n"
            f"{result}"
        )

        bot = get_bot()

        is_winner = "تعادل" not in result
        try:
            await callback.message.delete()
        except Exception:
            pass
        
        _p1 = room["player1"]
        _p2 = room["player2"]
        await send_game_result_with_gif(
            chat_id=callback.message.chat.id,
            result_text=final_text,
            is_winner=is_winner,
            keyboard=keyboard,
            user_id=callback.from_user.id,
            player1_id=_p1,
            player2_id=_p2,
        )

        other_player_id = _p2 if callback.from_user.id == _p1 else _p1
        # player2_message_id = الرسالة المُرسلة للاعب2 | message_id = الرسالة المُرسلة للاعب1
        other_player_msg_id = room.get("player2_message_id") if callback.from_user.id == _p1 else room.get("message_id")

        # إرسال النتيجة للخاص فقط في ألعاب الأونلاين (حيث يلعب كل شخص من خاصه)
        if is_online_game and other_player_msg_id and other_player_id != 0:
            try:
                await bot.delete_message(
                    chat_id=other_player_id,
                    message_id=other_player_msg_id
                )
            except Exception:
                pass
            
            await send_game_result_with_gif(
                chat_id=other_player_id,
                result_text=final_text,
                is_winner=not is_winner if is_winner else False,
                keyboard=other_online_keyboard,
                user_id=other_player_id,
                player1_id=_p1,
                player2_id=_p2,
            )

        rps_rooms.pop(room_id, None)
        await state.clear()


async def ai_rps_player(room_id: str, human_player_id: int):
    room = rps_rooms.get(room_id)
    if not room or not room.get("is_ai", False):
        return
    
    if not room["player1_choice"]:
        return
    
    await asyncio.sleep(1)
    
    ai_choice = random.choice(["rock", "paper", "scissors"])
    room["player2_choice"] = ai_choice
    # logging.info(f"AI chose: {ai_choice}")
    
    await asyncio.sleep(1)
    choices_emoji = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}
    
    p1_choice = room["player1_choice"]
    p2_choice = room["player2_choice"]
    
    result = ""
    if p1_choice == p2_choice:
        result = "🤝 <b>تعادل!</b>"
    elif (p1_choice == "rock" and p2_choice == "scissors") or \
         (p1_choice == "scissors" and p2_choice == "paper") or \
         (p1_choice == "paper" and p2_choice == "rock"):
        result = f"{E.TROPHY} <b>فزت أنت!</b>\n\n<blockquote>{win_line('')}</blockquote>"
        await update_game_stats(room["player1"], human_player_id, "rps", True)
    else:
        result = "🤖 <b>فاز الكمبيوتر هذه المرة</b>"
        await update_game_stats(room["player1"], human_player_id, "rps", False)
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="play_vs_bot_rps", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
    ])
    
    bot = get_bot()
    
    final_text = (
        f"✂️ <b>حجر ورقة مقص</b>\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"{E.PERSON} أنت: {choices_emoji[p1_choice]}\n"
        f"{E.ROBOT} الكمبيوتر: {choices_emoji[p2_choice]}\n\n"
        f"{result}"
    )
    
    is_player_winner = "فزت أنت" in result
    
    try:
        await bot.delete_message(chat_id=human_player_id, message_id=room["message_id"])
    except Exception:
        pass
    
    await send_game_result_with_gif(
        chat_id=human_player_id,
        result_text=final_text,
        is_winner=is_player_winner,
        keyboard=keyboard,
        user_id=human_player_id
    )
    
    if room_id in rps_rooms:
        rps_rooms.pop(room_id, None)


async def start_online_rps_match(match: Match, is_ai_match: bool = False):
    short_id = hashlib.md5(f"{match.match_id}".encode()).hexdigest()[:8]
    room_id = f"online_rps_{short_id}"
    
    player2_name = "الكمبيوتر 🤖" if is_ai_match else match.player2.first_name
    
    rps_rooms[room_id] = {
        "player1": match.player1.user_id,
        "player1_name": match.player1.first_name,
        "player2": match.player2.user_id,
        "player2_name": player2_name,
        "player1_choice": None,
        "player2_choice": None,
        "chat_id": match.player1.user_id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None,
        "is_online": True,
        "is_ai": is_ai_match,
        "short_id": short_id
    }
    
    matchmaking_manager.start_match(match.match_id, room_id, is_ai_match)
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🪨 حجر", callback_data=f"rps_rock_{short_id}", style="primary")],
        [InlineKeyboardButton(text="📄 ورقة", callback_data=f"rps_paper_{short_id}", style="primary")],
        [InlineKeyboardButton(text="✂️ مقص", callback_data=f"rps_scissors_{short_id}", style="primary")]
    ])
    
    player1_mention = create_user_mention(match.player1.first_name, match.player1.user_id)
    player2_mention = "الكمبيوتر 🤖" if is_ai_match else create_user_mention(match.player2.first_name, match.player2.user_id)
    
    if is_ai_match:
        game_text = (
            f"✂️ <b>حجر ورقة مقص</b>\n\n"
            f"{E.ROBOT} <i>لم يتم إيجاد لاعب، ستلعب ضد الكمبيوتر</i>\n\n"
            f"{E.PERSON} أنت: {player1_mention}\n"
            f"{E.ROBOT} الكمبيوتر\n\n"
            f"اختر حجر أو ورقة أو مقص"
        )
    else:
        game_text = (
            f"✂️ <b>حجر ورقة مقص</b>\n\n"
            f"{E.PERSON} {player1_mention}\n"
            f"{E.PERSON} {player2_mention}\n\n"
            f"اختر حجر أو ورقة أو مقص"
        )
    
    bot = get_bot()

    async def safe_send(chat_id):
        from aiogram.exceptions import TelegramRetryAfter
        for attempt in range(3):
            try:
                return await bot.send_message(
                    chat_id,
                    game_text,
                    reply_markup=keyboard,
                    parse_mode="HTML"
                )
            except TelegramRetryAfter as e:
                if attempt < 2:
                    await asyncio.sleep(e.retry_after + 1)
                else:
                    logging.warning(f"RPS: تجاوز الحد بعد 3 محاولات للمستخدم {chat_id}")
            except Exception as e:
                logging.error(f"خطأ في بدء RPS: {e}")
                break
        return None

    msg = await safe_send(match.player1.user_id)
    if msg:
        rps_rooms[room_id]["message_id"] = msg.message_id

    if not is_ai_match and match.player2.user_id != 0:
        msg2 = await safe_send(match.player2.user_id)
        if msg2:
            rps_rooms[room_id]["player2_message_id"] = msg2.message_id


def register(dp):
    router.message.register(rps_command, F.text.in_(["حجر ورقة مقص", "حجر ورقه مقص", "حجر"]))
    router.callback_query.register(rps_command, F.data == "game_rps")
    router.callback_query.register(join_rps, F.data.startswith("join_rps_"))
    router.callback_query.register(rps_choice, F.data.startswith("rps_"))
    dp.include_router(router)
