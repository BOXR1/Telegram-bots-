from __future__ import annotations
from typing import Union
import asyncio
import hashlib
import html
import logging
import random
import time

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, update_game_stats, check_private_chat_access, send_private_block_required,
    cleanup_user_sessions, send_game_result_with_gif, safe_edit_message, safe_edit_msg_obj,
    send_subscription_required
)
from SCR.games.matchmaking_manager import matchmaking_manager, Match
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E


class TictactoeStates(StatesGroup):
    tictactoe = State()

router = Router()



tictactoe_rooms = {}


def check_winner(board: list) -> bool:
    wins = [
        [0, 1, 2], [3, 4, 5], [6, 7, 8],
        [0, 3, 6], [1, 4, 7], [2, 5, 8],
        [0, 4, 8], [2, 4, 6]
    ]
    for w in wins:
        if board[w[0]] == board[w[1]] == board[w[2]] != "⬜":
            return True
    return False


def check_draw(board: list) -> bool:
    return "⬜" not in board


def _build_colored_board_3x3(short_id: str, board: list, winner_sym: str | None = None) -> list:
    """
    صفوف لوحة 3×3 بألوان:
    • الفائز  → success (أخضر)
    • الخاسر  → danger  (أحمر)
    • فارغة   → primary (أزرق)
    تعادل / بدون فائز → كل الأزرار أزرق
    """
    loser_sym = None
    if winner_sym:
        loser_sym = "⭕" if winner_sym == "❌" else "❌"
    rows = []
    for row_start in (0, 3, 6):
        row = []
        for i in range(row_start, row_start + 3):
            cell = board[i]
            if winner_sym and cell == winner_sym:
                style = "success"
            elif loser_sym and cell == loser_sym:
                style = "danger"
            else:
                style = "primary"
            row.append(InlineKeyboardButton(
                text=cell, callback_data=f"ttt_{short_id}_{i}", style=style
            ))
        rows.append(row)
    return rows


def ai_find_best_move(board: list, ai_symbol: str, player_symbol: str) -> int:
    wins = [
        [0, 1, 2], [3, 4, 5], [6, 7, 8],
        [0, 3, 6], [1, 4, 7], [2, 5, 8],
        [0, 4, 8], [2, 4, 6]
    ]
    
    for win in wins:
        symbols = [board[i] for i in win]
        if symbols.count(ai_symbol) == 2 and symbols.count("⬜") == 1:
            return win[symbols.index("⬜")]
    
    for win in wins:
        symbols = [board[i] for i in win]
        if symbols.count(player_symbol) == 2 and symbols.count("⬜") == 1:
            return win[symbols.index("⬜")]
    
    if board[4] == "⬜":
        return 4
    
    corners = [0, 2, 6, 8]
    available_corners = [i for i in corners if board[i] == "⬜"]
    if available_corners:
        return random.choice(available_corners)
    
    return -1


async def lobby_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = tictactoe_rooms.get(room_id)
    deadline = (room or {}).get("lobby_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))

    if room_id in tictactoe_rooms:
        tictactoe_rooms.pop(room_id, None)

        end_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_tictactoe", style="primary")],
            [InlineKeyboardButton(text="🏠 القائمة",    callback_data="main_menu",       style="danger")],
        ])
        timeout_text = (
            "⏱️ <b>انتهى وقت الانتظار</b>\n\n"
            "لم ينضم أحد للعبة إكس أو... حاول مرة أخرى ⭕\n\n"
            "<blockquote>'الصبر مفتاح الفرج، لكن الوقت لا ينتظر أحداً.'</blockquote>"
        )
        try:
            bot = get_bot()
            try:
                await bot.edit_message_text(
                    chat_id=chat_id, message_id=message_id,
                    text=timeout_text, reply_markup=end_kb, parse_mode="HTML"
                )
            except Exception:
                # fallback: احذف الرسالة القديمة وأرسل جديدة
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=message_id)
                except Exception:
                    pass
                await bot.send_message(chat_id=chat_id, text=timeout_text,
                                       reply_markup=end_kb, parse_mode="HTML")
        except Exception as e:
            logging.error(f"خطأ في lobby timeout: {e}")


async def turn_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = tictactoe_rooms.get(room_id)
    deadline = (room or {}).get("turn_deadline", time.time() + 30)
    await asyncio.sleep(max(0, deadline - time.time()))

    if room_id not in tictactoe_rooms:
        return

    room = tictactoe_rooms[room_id]

    winner = None
    loser = None
    winner_name = None

    current_turn = room.get("current_turn")
    if current_turn == room["player1"]:
        winner = room["player2"]
        winner_name = room["player2_name"]
        loser = room["player1"]
    else:
        winner = room["player1"]
        winner_name = room["player1_name"]
        loser = room["player2"]

    if winner and loser:
        await update_game_stats(winner, chat_id, "tictactoe", True)
        await update_game_stats(loser, chat_id, "tictactoe", False)

        winner_mention = create_user_mention(winner_name, winner)

        # لوحة ملوّنة: الفائز أخضر، الخاسر أحمر
        short_id = room.get("short_id", room_id[-8:])
        winner_sym = "❌" if winner == room["player1"] else "⭕"
        board_rows = _build_colored_board_3x3(short_id, room["board"], winner_sym)
        action_rows = [
            [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_tictactoe", style="primary")],
            [InlineKeyboardButton(text="🏠 القائمة",    callback_data="main_menu",       style="danger")],
        ]
        timeout_kb = InlineKeyboardMarkup(inline_keyboard=board_rows + action_rows)
        timeout_text = (
            f"⏰ <b>انتهى الوقت!</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"🏆 الفائز: {winner_mention}\n"
            f"❌ لم يلعب الخصم في الوقت\n\n"
            f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
        )

        is_photo = room.get("is_photo_message", False)
        try:
            bot = get_bot()
            try:
                if is_photo:
                    await bot.edit_message_caption(
                        chat_id=chat_id, message_id=message_id,
                        caption=timeout_text, reply_markup=timeout_kb, parse_mode="HTML"
                    )
                else:
                    await bot.edit_message_text(
                        chat_id=chat_id, message_id=message_id,
                        text=timeout_text, reply_markup=timeout_kb, parse_mode="HTML"
                    )
            except Exception:
                # fallback: رسالة جديدة
                await bot.send_message(chat_id=chat_id, text=timeout_text,
                                       reply_markup=timeout_kb, parse_mode="HTML")
        except Exception as e:
            logging.error(f"خطأ في turn timeout: {e}")

        tictactoe_rooms.pop(room_id, None)


def start_lobby_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    if room_id in tictactoe_rooms and not preserve_deadline:
        tictactoe_rooms[room_id]["lobby_deadline"] = time.time() + 30
    task = asyncio.create_task(lobby_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in tictactoe_rooms:
        tictactoe_rooms[room_id]["lobby_timer"] = task
    
    return task


def start_turn_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    if room_id in tictactoe_rooms and not preserve_deadline:
        tictactoe_rooms[room_id]["turn_deadline"] = time.time() + 30
    task = asyncio.create_task(turn_timeout_handler(room_id, chat_id, message_id))
    
    if room_id in tictactoe_rooms:
        tictactoe_rooms[room_id]["turn_timer"] = task
    
    return task


async def cancel_room_timer(room_id: str):
    if room_id not in tictactoe_rooms:
        return
    
    room = tictactoe_rooms[room_id]
    
    if "lobby_timer" in room and room["lobby_timer"] is not None:
        if not room["lobby_timer"].done():
            room["lobby_timer"].cancel()
        room["lobby_timer"] = None

    if "turn_timer" in room and room["turn_timer"] is not None:
        if not room["turn_timer"].done():
            room["turn_timer"].cancel()
        room["turn_timer"] = None


async def tictactoe_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر إكس أو بالنص أو الكولباك"""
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
            "❌⭕ <b>لعبة إكس أو (XO)</b>\n\n"
            "لعبة جماعية ذهنية بين لاعبَين على شبكة 3×3.\n\n"
            "<b>📍 طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>اكس او</code>\n"
            "ينضمّ لاعبان، يختار البوت من يبدأ، ويتناوب اللاعبان "
            "على وضع رمزَيهما (❌ و ⭕) في الشبكة.\n\n"
            "<b>🏆 شروط الفوز:</b>\n"
            "أول من يُكوِّن صفّاً من ثلاثة رموز متتالية "
            "(أفقياً أو عمودياً أو قطرياً) يفوز بالجولة"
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

    # تنظيف شامل لكل الجلسات والمؤقتات السابقة للاعب
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    room_id = f"ttt_{actual_user_id}_{int(time.time())}"
    tictactoe_rooms[room_id] = {
        "player1": actual_user_id,
        "player1_name": user.first_name,
        "player2": None,
        "board": ["⬜"] * 9,
        "current_turn": actual_user_id,
        "chat_id": message.chat.id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None
    }

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭕ انضم للعبة", callback_data=f"join_ttt_{room_id}", style="primary")]
    ])

    player_mention = create_user_mention(user.first_name, actual_user_id)
    text_content = (f"⭕ <b>لعبة إكس أو</b>\n\n"
                    f"{E.GAMEPAD} {player_mention} <b>يريد اللعب</b>\n"
                    f"👥 <i>في انتظار لاعب ثانٍ...</i>\n"
                    f"<blockquote>'الذكاء هو أن تعرف متى تضع علامة الـ X.'</blockquote>")

    if is_callback:
        await event.answer()

    # رسالة لوبي موحّدة: صورة + كيبورد في رسالة واحدة
    try:
        from SCR.services.vs_image import send_lobby_image
        _bot = get_bot()
        lobby_msg = await send_lobby_image(
            _bot, message.chat.id, actual_user_id, user.first_name,
            caption=text_content,
            reply_markup=keyboard,
        )
        if lobby_msg and room_id in tictactoe_rooms:
            tictactoe_rooms[room_id]["message_id"]      = lobby_msg.message_id
            tictactoe_rooms[room_id]["is_photo_message"] = True
    except Exception:
        # fallback: رسالة نصية عادية
        try:
            if is_callback:
                try:
                    await message.edit_text(text_content, reply_markup=keyboard, parse_mode="HTML")
                    if room_id in tictactoe_rooms:
                        tictactoe_rooms[room_id]["message_id"] = message.message_id
                except Exception:
                    sent_msg = await message.answer(text_content, reply_markup=keyboard, parse_mode="HTML")
                    if room_id in tictactoe_rooms:
                        tictactoe_rooms[room_id]["message_id"] = sent_msg.message_id
            else:
                sent_msg = await message.answer(text_content, reply_markup=keyboard, parse_mode="HTML")
                if room_id in tictactoe_rooms:
                    tictactoe_rooms[room_id]["message_id"] = sent_msg.message_id
        except Exception:
            pass

    if room_id in tictactoe_rooms:
        start_lobby_timer(room_id, message.chat.id, tictactoe_rooms[room_id]["message_id"])


async def start_tictactoe_game(event: Union[CallbackQuery, Message], state: FSMContext):
    is_callback = isinstance(event, CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    
    if not is_group_chat(message.chat.id, user.id):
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
        text = (f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}")
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard())
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard())
        return

    room_id = f"ttt_{user.id}_{int(time.time())}"
    room = {
        "player1": user.id,
        "player1_name": user.first_name,
        "player2": None,
        "board": ["⬜"] * 9,
        "current_turn": user.id,
        "chat_id": message.chat.id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None
    }
    tictactoe_rooms[room_id] = room

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭕ انضم للعبة", callback_data=f"join_ttt_{room_id}", style="primary")]
    ])

    player_mention = create_user_mention(user.first_name, user.id)
    text = (f"⭕ <b>لعبة إكس أو</b>\n\n"
            f"{E.GAMEPAD} {player_mention} <b>يريد اللعب</b>\n"
            f"👥 <i>في انتظار لاعب ثانٍ...</i>\n"
            f"<blockquote>'الذكاء هو أن تعرف متى تضع علامة الـ X.'</blockquote>")

    if is_callback:
        try:
            await event.answer()
        except Exception:
            pass

    # رسالة لوبي موحّدة: صورة + كيبورد
    try:
        from SCR.services.vs_image import send_lobby_image
        _bot = get_bot()
        lobby_msg = await send_lobby_image(
            _bot, message.chat.id, user.id, user.first_name,
            caption=text,
            reply_markup=keyboard,
        )
        if lobby_msg:
            room["message_id"]      = lobby_msg.message_id
            room["is_photo_message"] = True
    except Exception:
        # fallback: رسالة نصية
        try:
            if is_callback:
                try:
                    await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
                    room["message_id"] = message.message_id
                except Exception:
                    sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
                    room["message_id"] = sent_msg.message_id
            else:
                sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
                room["message_id"] = sent_msg.message_id
        except Exception:
            pass

    start_lobby_timer(room_id, message.chat.id, room["message_id"])


async def join_tictactoe(callback: CallbackQuery, state: FSMContext):
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    room_id = callback.data[9:]

    if room_id not in tictactoe_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = tictactoe_rooms[room_id]

    if callback.from_user.id == room["player1"]:
        await callback.answer("لا يمكنك اللعب مع نفسك", show_alert=True)
        return

    if room["player2"] is not None:
        await callback.answer("اللعبة مكتملة", show_alert=True)
        return

    room["player2"] = callback.from_user.id
    room["player2_name"] = callback.from_user.first_name

    await cancel_room_timer(room_id)
    await state.set_state(TictactoeStates.tictactoe)

    # إلغاء أي غرف انتظار قديمة لنفس اللاعب في هذه اللعبة
    rooms_to_del = []
    for rid, r in tictactoe_rooms.items():
        if r.get("player1") == callback.from_user.id and r.get("player2") is None and rid != room_id:
            rooms_to_del.append(rid)
    for rid in rooms_to_del:
        await cancel_room_timer(rid)
        if rid in tictactoe_rooms:
            tictactoe_rooms.pop(rid, None)

    board = room["board"]
    short_id = room.get("short_id", room_id[-8:])
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3, 6)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(6, 9)]
    ])

    player1_mention = create_user_mention(room['player1_name'], room['player1'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])

    await callback.answer()

    chat_id = callback.message.chat.id

    # حذف رسالة اللوبي النصية
    try:
        await callback.message.delete()
    except Exception:
        pass

    # حذف صورة اللوبي المنفصلة إن وجدت
    lobby_img_id = room.get("lobby_image_id")
    if lobby_img_id:
        try:
            _del_bot = get_bot()
            await _del_bot.delete_message(chat_id=chat_id, message_id=lobby_img_id)
        except Exception:
            pass

    try:
        from SCR.services.vs_image import send_vs_image
        _bot = get_bot()
        caption = (
            f"⭕ <b>بدأت لعبة إكس أو</b>\n"
            f"❌ اللاعب 1: {player1_mention}\n"
            f"⭕ اللاعب 2: {player2_mention}\n\n"
            f"{E.REFRESH} دور: {player1_mention}"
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
            room["is_photo_message"] = True
    except Exception:
        pass

    start_turn_timer(room_id, chat_id, room["message_id"])


async def tictactoe_move(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    
    if len(parts) >= 3 and parts[0] == "ttt":
        short_id = parts[1]
        try:
            position = int(parts[2])
        except (ValueError, IndexError):
            await callback.answer("خطأ في اللعبة", show_alert=True)
            return
        
        room_id = None
        for rid in tictactoe_rooms:
            if tictactoe_rooms[rid].get("short_id") == short_id:
                room_id = rid
                break
        
        if not room_id:
            for rid in tictactoe_rooms:
                if rid.endswith(short_id) or short_id in rid:
                    room_id = rid
                    break
        
        if not room_id:
            await callback.answer("اللعبة غير موجودة", show_alert=True)
            return
    else:
        position = int(parts[2])
        room_id = "_".join(parts[3:])

    if room_id not in tictactoe_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = tictactoe_rooms[room_id]

    if room["player2"] is None:
        await callback.answer("انتظار لاعب ثانٍ", show_alert=True)
        return

    if callback.from_user.id != room["current_turn"]:
        await callback.answer("ليس دورك", show_alert=True)
        return

    if room["board"][position] != "⬜":
        await callback.answer("هذه الخانة محجوزة", show_alert=True)
        return

    symbol = "❌" if callback.from_user.id == room["player1"] else "⭕"
    room["board"][position] = symbol

    await cancel_room_timer(room_id)

    winner = None
    if check_winner(room["board"]):
        winner = callback.from_user.id
    elif check_draw(room["board"]):
        winner = "draw"

    bot = get_bot()
    is_online_game = room.get("is_online", False)

    if winner:
        result_text = ""
        if winner == "draw":
            result_text = "🤝 <b>تعادل!</b>"
        else:
            winner_mention = create_user_mention(callback.from_user.first_name, callback.from_user.id)
            result_text = (
                f"🏆 الفائز: {winner_mention}\n\n"
                f"<blockquote>{win_line(winner_mention)}</blockquote>"
            )
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            await update_game_stats(winner, callback.message.chat.id, "tictactoe", True)
            loser = room["player1"] if winner == room["player2"] else room["player2"]
            await update_game_stats(loser, callback.message.chat.id, "tictactoe", False)

        board = room["board"]
        is_ai_game = room.get("is_ai", False)

        # لوحة ملوّنة: الفائز أخضر، الخاسر أحمر، فارغة أزرق
        winner_sym_f = None
        if winner != "draw":
            winner_sym_f = "❌" if winner == room["player1"] else "⭕"
        board_rows = _build_colored_board_3x3(short_id, board, winner_sym_f)

        if is_ai_game:
            action_rows = [
                [InlineKeyboardButton(text="جولة جديدة", callback_data="play_vs_bot_tictactoe", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
            ]
            keyboard = InlineKeyboardMarkup(inline_keyboard=board_rows + action_rows)
            other_online_keyboard = None
        elif is_online_game:
            # كيبورد منفصل لكل لاعب حتى يكون الـ rematch صحيحاً
            my_opponent_id = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]
            their_opponent_id = callback.from_user.id
            action_rows = [
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{my_opponent_id}_tictactoe", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{my_opponent_id}", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
            ]
            other_action_rows = [
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{their_opponent_id}_tictactoe", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{their_opponent_id}", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
            ]
            keyboard = InlineKeyboardMarkup(inline_keyboard=board_rows + action_rows)
            other_online_keyboard = InlineKeyboardMarkup(inline_keyboard=board_rows + other_action_rows)
        else:
            action_rows = [
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
            ]
            keyboard = InlineKeyboardMarkup(inline_keyboard=board_rows + action_rows)
            other_online_keyboard = None

        # النص النهائي بدون اللوحة كنص — الأزرار تُظهر اللوحة
        final_text = (
            f"⭕ <b>لعبة إكس أو</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"{result_text}"
        )

        _p1 = room["player1"]
        _p2 = room["player2"]
        other_player_id = _p2 if callback.from_user.id == _p1 else _p1
        other_player_msg_id = (
            room.get("player2_message_id") if callback.from_user.id == _p1 else room.get("message_id")
        )

        tictactoe_rooms.pop(room_id, None)
        await state.clear()

        # عدّل الرسالة في مكانها — تبقى اللوحة ظاهرة كأزرار
        try:
            await safe_edit_msg_obj(callback.message, final_text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass

        # تحديث رسالة اللاعب الآخر في الخاص (ألعاب الأونلاين)
        if is_online_game and other_player_msg_id and other_player_id != 0 and other_online_keyboard:
            try:
                await safe_edit_message(bot, chat_id=other_player_id, message_id=other_player_msg_id,
                                        text=final_text, reply_markup=other_online_keyboard, parse_mode="HTML")
            except Exception:
                pass
    else:
        room["current_turn"] = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]

        board = room["board"]
        short_id = room.get("short_id", room_id[-8:])
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3)],
            [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3, 6)],
            [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(6, 9)]
        ])

        if room.get("is_ai", False) and room["current_turn"] == 0:
            current_player_mention = "الكمبيوتر 🤖"
        else:
            current_player_name = room["player1_name"] if room["current_turn"] == room["player1"] else room["player2_name"]
            current_player_mention = create_user_mention(current_player_name, room['current_turn'])

        player1_mention = create_user_mention(room['player1_name'], room['player1'])
        
        if room.get("is_ai", False) and room['player2'] == 0:
            player2_mention = "الكمبيوتر 🤖"
        else:
            player2_mention = create_user_mention(room['player2_name'], room['player2'])

        game_text = (
            f"⭕ لعبة إكس أو\n\n"
            f"❌ اللاعب 1: {player1_mention}\n"
            f"⭕ اللاعب 2: {player2_mention}\n\n"
            f"{E.REFRESH} دور: {current_player_mention}"
        )

        # أجب فوراً لإزالة دوّامة الانتظار من الزر (best-effort — query قد تنتهي صلاحيتها)
        try:
            await callback.answer()
        except Exception:
            pass

        other_player_id = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]
        other_player_msg_id = (
            room.get("player2_message_id") if callback.from_user.id == room["player1"]
            else room.get("message_id")
        ) if (is_online_game and other_player_id != 0) else None

        # حدّث رسالتَي اللاعبين بالتوازي لتقليل وقت الاستجابة
        edit_tasks = [
            safe_edit_msg_obj(callback.message, game_text, reply_markup=keyboard, parse_mode="HTML")
        ]
        if other_player_msg_id:
            edit_tasks.append(
                safe_edit_message(bot, chat_id=other_player_id, message_id=other_player_msg_id,
                                  text=game_text, reply_markup=keyboard, parse_mode="HTML")
            )
        await asyncio.gather(*edit_tasks, return_exceptions=True)

        start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)
        return

    await callback.answer()


async def start_online_tictactoe_match(match: Match, is_ai_match: bool = False):
    short_id = hashlib.md5(f"{match.match_id}".encode()).hexdigest()[:8]
    room_id = f"online_ttt_{match.match_id}"
    
    tictactoe_rooms[room_id] = {
        "player1": match.player1.user_id,
        "player1_name": match.player1.first_name,
        "player2": match.player2.user_id,
        "player2_name": match.player2.first_name,
        "board": ["⬜"] * 9,
        "current_turn": match.player1.user_id,
        "chat_id": match.player1.user_id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None,
        "is_online": True,
        "is_ai": is_ai_match,
        "short_id": short_id
    }
    
    matchmaking_manager.start_match(match.match_id, room_id)
    
    board = tictactoe_rooms[room_id]["board"]
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3, 6)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(6, 9)]
    ])
    
    player1_mention = create_user_mention(match.player1.first_name, match.player1.user_id)
    
    if is_ai_match:
        player2_mention = "الكمبيوتر 🤖"
        game_text = (
            f"⭕ <b>لعبة إكس أو</b>\n\n"
            f"{E.ROBOT} <i>لم يتم إيجاد لاعب، ستلعب ضد الكمبيوتر</i>\n\n"
            f"❌ أنت: {player1_mention}\n"
            f"⭕ الكمبيوتر: {player2_mention}\n\n"
            f"{E.REFRESH} دورك - ابدأ اللعب"
        )
    else:
        player2_mention = create_user_mention(match.player2.first_name, match.player2.user_id)
        game_text = (
            f"⭕ <b>لعبة إكس أو</b>\n\n"
            f"❌ اللاعب 1: {player1_mention}\n"
            f"⭕ اللاعب 2: {player2_mention}\n\n"
            f"{E.REFRESH} دور: {player1_mention}"
        )
    
    bot = get_bot()
    
    try:
        msg1 = await bot.send_message(
            match.player1.user_id,
            game_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception as e:
        logging.error(f"خطأ في إرسال رسالة للاعب 1: {e}")
        return
    
    if not is_ai_match and match.player2.user_id != 0:
        try:
            msg2 = await bot.send_message(
                match.player2.user_id,
                game_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
            tictactoe_rooms[room_id]["player2_message_id"] = msg2.message_id
        except Exception as e:
            logging.error(f"خطأ في إرسال رسالة للاعب 2: {e}")
    
    tictactoe_rooms[room_id]["message_id"] = msg1.message_id
    
    if is_ai_match:
        from SCR.core.bg_tasks import bg_task
        bg_task(ai_tictactoe_player(room_id, match.player1.user_id), name=f"ai_ttt_{room_id}")


async def ai_tictactoe_player(room_id: str, human_player_id: int):
    bot = get_bot()
    _max_iterations = 150  # 150 × 2s = 5 دقائق كحد أقصى
    _iteration = 0

    while _iteration < _max_iterations:
        _iteration += 1
        await asyncio.sleep(2)
        
        room = tictactoe_rooms.get(room_id)
        if not room:
            break
        
        if room.get("is_ai", False) and room["current_turn"] != human_player_id and room["player2"] == 0:
            board = room["board"]
            
            available = [i for i in range(9) if board[i] == "⬜"]
            
            if not available:
                break
            
            move = ai_find_best_move(board, "⭕", "❌")
            if move == -1:
                move = random.choice(available)
            
            room["board"][move] = "⭕"
            
            winner = None
            result_text = ""
            if check_winner(room["board"]):
                winner = 0
            elif check_draw(room["board"]):
                winner = "draw"
            
            board = room["board"]
            
            if winner is not None:
                if winner == "draw":
                    result_text = "🤝 تعادل"
                elif winner == 0:
                    result_text = "🤖 فاز الكمبيوتر"
                    await update_game_stats(human_player_id, human_player_id, "tictactoe", False)
                elif winner == human_player_id:
                    result_text = f"{E.TROPHY} فزت أنت"
                    await update_game_stats(human_player_id, human_player_id, "tictactoe", True)
                
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data="play_vs_bot_tictactoe", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
                
                board_text = f"{board[0]}{board[1]}{board[2]}\n{board[3]}{board[4]}{board[5]}\n{board[6]}{board[7]}{board[8]}"
                
                final_text = (
            f"⭕ <b>لعبة إكس أو</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"{board_text}\n\n"
            f"{result_text}"
        )
                is_player_winner = winner == human_player_id
                
                try:
                    await bot.delete_message(chat_id=human_player_id, message_id=room["message_id"])
                except Exception:
                    pass
                
                await send_game_result_with_gif(
                    chat_id=human_player_id,
                    result_text=final_text,
                    is_winner=is_player_winner,
                    keyboard=keyboard
                )
                
                tictactoe_rooms.pop(room_id, None)
                break
            else:
                room["current_turn"] = human_player_id
                
                short_id = room.get("short_id", "")
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3)],
                    [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(3, 6)],
                    [InlineKeyboardButton(text=board[i], callback_data=f"ttt_{short_id}_{i}", style="primary") for i in range(6, 9)]
                ])
                
                try:
                    await safe_edit_message(bot, 
                        chat_id=human_player_id,
                        message_id=room["message_id"],
                        text=f"⭕ لعبة إكس أو\n\n"
                             f"❌ أنت\n"
                             f"⭕ الكمبيوتر {E.ROBOT}\n\n"
                             f"{E.REFRESH} دورك",
                        reply_markup=keyboard,
                        parse_mode="HTML"
                    )
                except Exception as _e:
                    from aiogram.exceptions import TelegramRetryAfter
                    if isinstance(_e, TelegramRetryAfter):
                        await asyncio.sleep(int(_e.retry_after) + 2)
                    pass


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Inline Mode — إكس أو عبر نتائج البحث
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

inline_ttt_rooms: dict = {}   # room_id → room data (room_id == chosen_inline_result.result_id)
_inline_ttt_locks: dict[str, asyncio.Lock] = {}  # قفل لكل غرفة لمنع race condition عند الانضمام


def _build_inline_board_keyboard(room_id: str, board: list) -> InlineKeyboardMarkup:
    """لوحة مفاتيح اللعبة الـ inline"""
    rows = [
        [InlineKeyboardButton(text=board[i], callback_data=f"ittt_{room_id}_{i}", style="primary") for i in range(3)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ittt_{room_id}_{i}", style="primary") for i in range(3, 6)],
        [InlineKeyboardButton(text=board[i], callback_data=f"ittt_{room_id}_{i}", style="primary") for i in range(6, 9)],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_inline_waiting_keyboard(room_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭕ انضم للعبة", callback_data=f"join_ittt_{room_id}", style="primary")]
    ])


def _build_inline_end_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ ابدأ لعبة جديدة", switch_inline_query="", style="primary")]
    ])


def _build_inline_end_board_keyboard(room_id: str, board: list,
                                     winner_sym: str | None = None) -> InlineKeyboardMarkup:
    """
    لوحة نهاية inline 3×3 — الأزرار بألوان الفائز/الخاسر + زر لعبة جديدة.
    تعادل / بدون فائز → كل الأزرار أزرق.
    """
    loser_sym = None
    if winner_sym:
        loser_sym = "⭕" if winner_sym == "❌" else "❌"
    rows = []
    for row_start in (0, 3, 6):
        row = []
        for i in range(row_start, row_start + 3):
            cell = board[i]
            if winner_sym and cell == winner_sym:
                style = "success"
            elif loser_sym and cell == loser_sym:
                style = "danger"
            else:
                style = "primary"
            row.append(InlineKeyboardButton(
                text=cell, callback_data=f"ittt_{room_id}_{i}", style=style
            ))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="▶️ ابدأ لعبة جديدة",
                                      switch_inline_query="", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _inline_lobby_timeout(room_id: str, inline_message_id: str):
    await asyncio.sleep(90)
    # ── تحقق بعد الاستيقاظ: هل ما زلنا المؤقت الفعّال؟ ──
    # asyncio: task.cancel() لا يُلغي المهمة إلا عند أول await لاحق.
    # كل الكود المتزامن هنا يعمل حتى لو استُدعي cancel() — لذا نتحقق يدويًا.
    room = inline_ttt_rooms.get(room_id)
    if not room:
        return  # الغرفة حُذفت بالفعل
    if asyncio.current_task() is not room.get("lobby_timer"):
        return  # مؤقت أحدث استبدلنا — لا نتدخل
    if room.get("player2") is not None:
        return  # اللعبة بدأت فعلاً — لا نلغيها
    inline_ttt_rooms.pop(room_id, None)
    try:
        bot = get_bot()
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text="⏱️ <b>انتهى وقت الانتظار</b>\n\nلم ينضم أحد... ابدأ لعبة جديدة 👇",
            reply_markup=_build_inline_end_keyboard(),
            parse_mode="HTML"
        )
    except Exception as e:
        logging.debug(f"خطأ في inline lobby timeout: {e}")


async def _inline_turn_timeout(room_id: str, inline_message_id: str,
                               expected_turn: int | None = None):
    await asyncio.sleep(45)
    # ── تحقق بعد الاستيقاظ: هل ما زلنا المؤقت الفعّال؟ ──
    room = inline_ttt_rooms.get(room_id)
    if not room:
        return
    if asyncio.current_task() is not room.get("turn_timer"):
        return  # مؤقت دور أحدث استبدلنا
    if room.get("player2") is None:
        return
    current = room.get("current_turn")
    # إذا تغيّر الدور (اللاعب حرّك) فلا نعاقب أحدًا
    if expected_turn is not None and current != expected_turn:
        return

    if current == room["player1"]:
        winner_id, winner_name = room["player2"], room["player2_name"]
    else:
        winner_id, winner_name = room["player1"], room["player1_name"]

    board_snap = room["board"]   # احتفظ باللوحة قبل الحذف
    winner_sym_t = "❌" if winner_id == room["player1"] else "⭕"
    inline_ttt_rooms.pop(room_id, None)

    winner_link = f'<a href="tg://user?id={winner_id}">{html.escape(winner_name)}</a>'
    end_keyboard = _build_inline_end_board_keyboard(room_id, board_snap, winner_sym_t)

    try:
        bot = get_bot()
        await bot.edit_message_text(
            inline_message_id=inline_message_id,
            text=(
                f"⏰ <b>انتهى الوقت!</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"🏆 الفائز: {winner_link}\n"
                f"❌ لم يلعب الخصم في الوقت\n\n"
                f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
            ),
            reply_markup=end_keyboard,
            parse_mode="HTML"
        )
    except Exception as e:
        logging.debug(f"خطأ في inline turn timeout: {e}")


def _start_inline_lobby_timer(room_id: str, inline_message_id: str):
    task = asyncio.create_task(_inline_lobby_timeout(room_id, inline_message_id))
    if room_id in inline_ttt_rooms:
        inline_ttt_rooms[room_id]["lobby_timer"] = task


def _start_inline_turn_timer(room_id: str, inline_message_id: str):
    room = inline_ttt_rooms.get(room_id)
    if not room:
        return
    expected_turn = room.get("current_turn")
    task = asyncio.create_task(_inline_turn_timeout(room_id, inline_message_id, expected_turn))
    room["turn_timer"] = task


def _cancel_inline_timer(room_id: str):
    room = inline_ttt_rooms.get(room_id, {})
    for key in ("lobby_timer", "turn_timer"):
        task = room.get(key)
        if task and not task.done():
            task.cancel()
        room[key] = None


async def join_inline_tictactoe(callback: CallbackQuery):
    """
    انضمام لاعبَين مختلفَين للعبة إكس أو inline.
    السلوك الجديد: المنشئ (من أرسل اللعبة) لا يُصبح لاعباً تلقائياً.
    - أول ضاغط (غير المنشئ) → يصبح player1
    - ثاني ضاغط (غير المنشئ ≠ player1) → يصبح player2 وتبدأ اللعبة
    - المنشئ إذا ضغط → رسالة "أنت المنشئ" ولا يُسمح له باللعب
    """
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    room_id = callback.data[len("join_ittt_"):]
    uid = callback.from_user.id

    # ── حالة القناة: الغرفة غير موجودة ──
    # يحدث عند نشر اللعبة من حساب قناة (تيليجرام لا يُرسل chosen_inline_result)
    # لأن creator_id غير معروف، نسمح لأول ضاغط بأخذ player1
    if room_id not in inline_ttt_rooms:
        inline_message_id = callback.inline_message_id
        if not inline_message_id:
            await callback.answer("❌ اللعبة انتهت أو لم تبدأ بعد", show_alert=True)
            return
        inline_ttt_rooms[room_id] = {
            "creator_id": None,   # غير معروف (قناة)
            "player1": uid,
            "player1_name": callback.from_user.first_name,
            "player2": None,
            "player2_name": None,
            "board": ["⬜"] * 9,
            "current_turn": uid,
            "inline_message_id": inline_message_id,
            "lobby_timer": None,
            "turn_timer": None,
            "created_at": time.time(),
        }
        _start_inline_lobby_timer(room_id, inline_message_id)
        p1 = f'<a href="tg://user?id={uid}">{html.escape(callback.from_user.first_name)}</a>'
        try:
            bot = get_bot()
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=(
                    f"⭕ <b>لعبة إكس أو</b>\n\n"
                    f"❌ اللاعب الأول: {p1}\n"
                    f"⭕ في انتظار لاعب ثانٍ للانضمام...\n\n"
                    f"اضغط <b>انضم للعبة</b> للمنافسة"
                ),
                reply_markup=_build_inline_waiting_keyboard(room_id),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.debug(f"خطأ في إنشاء غرفة inline من قناة: {e}")
        await callback.answer("✅ تم تسجيلك كلاعب أول، بانتظار لاعب ثانٍ")
        return

    # ── الغرفة موجودة: استخدم قفل لمنع race condition ──
    if room_id not in _inline_ttt_locks:
        _inline_ttt_locks[room_id] = asyncio.Lock()
    lock = _inline_ttt_locks[room_id]

    async with lock:
        # تحقق مجدداً بعد الحصول على القفل
        if room_id not in inline_ttt_rooms:
            await callback.answer("❌ اللعبة انتهت", show_alert=True)
            return

        room = inline_ttt_rooms[room_id]

        # ── المقعد الأول شاغر ──
        if room["player1"] is None:
            room["player1"]      = uid
            room["player1_name"] = callback.from_user.first_name
            room["current_turn"] = uid
            # أعد تشغيل مؤقت اللوبي ليمنح 90 ثانية إضافية لانضمام اللاعب الثاني
            _cancel_inline_timer(room_id)
            _start_inline_lobby_timer(room_id, room["inline_message_id"])
            p1 = f'<a href="tg://user?id={uid}">{html.escape(callback.from_user.first_name)}</a>'
            try:
                bot = get_bot()
                await bot.edit_message_text(
                    inline_message_id=room["inline_message_id"],
                    text=(
                        f"⭕ <b>لعبة إكس أو</b>\n\n"
                        f"❌ اللاعب الأول: {p1}\n"
                        f"⭕ في انتظار لاعب ثانٍ للانضمام...\n\n"
                        f"اضغط <b>انضم للعبة</b> للمنافسة"
                    ),
                    reply_markup=_build_inline_waiting_keyboard(room_id),
                    parse_mode="HTML"
                )
            except Exception as e:
                logging.debug(f"خطأ في تحديث الغرفة بعد انضمام اللاعب الأول: {e}")
            await callback.answer("✅ تم تسجيلك كلاعب أول — بانتظار لاعب ثانٍ")
            return

        # ── اللاعب الأول موجود: منع الانضمام المكرر ──
        if uid == room["player1"]:
            await callback.answer(
                "⏳ أنت اللاعب الأول بالفعل — في انتظار لاعب ثانٍ",
                show_alert=True
            )
            return

        # ── اللعبة ممتلئة بالفعل ──
        if room["player2"] is not None:
            p2_name = room.get("player2_name", "شخص آخر")
            await callback.answer(
                f"⚠️ اللعبة ممتلئة، {p2_name} انضم بالفعل\nشارك لعبة جديدة للعب مع صديقك",
                show_alert=True
            )
            return

        # ── اللاعب الثاني ينضم: ابدأ اللعبة ──
        room["player2"]      = uid
        room["player2_name"] = callback.from_user.first_name
        _cancel_inline_timer(room_id)
        # أزل القفل — لن يُحتاج إليه بعد بدء اللعبة
        _inline_ttt_locks.pop(room_id, None)

        p1 = f'<a href="tg://user?id={room["player1"]}">{html.escape(room["player1_name"])}</a>'
        p2 = f'<a href="tg://user?id={room["player2"]}">{html.escape(room["player2_name"])}</a>'

        keyboard = _build_inline_board_keyboard(room_id, room["board"])
        text = (
            f"⭕ <b>لعبة إكس أو</b>\n\n"
            f"❌ {p1}\n"
            f"⭕ {p2}\n\n"
            f"{E.REFRESH} دور: {p1}"
        )
        try:
            bot = get_bot()
            await bot.edit_message_text(
                inline_message_id=room["inline_message_id"],
                text=text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في تحديث رسالة inline بعد الانضمام: {e}")

        _start_inline_turn_timer(room_id, room["inline_message_id"])
        await callback.answer("✅ انضممت للعبة — دور اللاعب الأول")


async def inline_tictactoe_move(callback: CallbackQuery):
    """تنفيذ حركة في لعبة inline"""
    parts = callback.data.split("_")
    if len(parts) < 3:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    try:
        position = int(parts[-1])
        room_id = "_".join(parts[1:-1])
    except ValueError:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    if room_id not in inline_ttt_rooms:
        await callback.answer("❌ اللعبة انتهت", show_alert=True)
        return

    room = inline_ttt_rooms[room_id]

    if room.get("player2") is None:
        await callback.answer("⏳ لم ينضم اللاعب الثاني بعد", show_alert=True)
        return

    if callback.from_user.id not in (room["player1"], room["player2"]):
        await callback.answer("🚫 أنت لست طرفاً في هذه اللعبة", show_alert=True)
        return

    if callback.from_user.id != room["current_turn"]:
        await callback.answer("⏳ ليس دورك", show_alert=True)
        return

    if room["board"][position] != "⬜":
        await callback.answer("🚫 هذه الخانة محجوزة", show_alert=True)
        return

    symbol = "❌" if callback.from_user.id == room["player1"] else "⭕"
    room["board"][position] = symbol
    _cancel_inline_timer(room_id)

    p1 = f'<a href="tg://user?id={room["player1"]}">{html.escape(room["player1_name"])}</a>'
    p2 = f'<a href="tg://user?id={room["player2"]}">{html.escape(room["player2_name"])}</a>'

    winner_found = check_winner(room["board"])
    is_draw = check_draw(room["board"])
    bot = get_bot()

    if winner_found or is_draw:
        board = room["board"]

        # لون الفائز أخضر، الخاسر أحمر — تعادل: كل الأزرار أزرق
        winner_sym_i = None if is_draw else ("❌" if callback.from_user.id == room["player1"] else "⭕")
        end_keyboard = _build_inline_end_board_keyboard(room_id, board, winner_sym_i)

        if is_draw:
            result_text = (
                f"⭕ <b>لعبة إكس أو</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"🤝 <b>تعادل!</b>\n"
                f"لعبة رائعة من الطرفين — ما من خاسر هنا 🌟\n\n"
                f"❌ {p1}  |  ⭕ {p2}"
            )
        else:
            winner_link = p1 if callback.from_user.id == room["player1"] else p2
            result_text = (
                f"⭕ <b>لعبة إكس أو</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"🏆 <b>الفائز: {winner_link}</b>\n\n"
                f"❌ {p1}  |  ⭕ {p2}"
            )

        inline_ttt_rooms.pop(room_id, None)

        try:
            await callback.answer("🏆 اللعبة انتهت" if not is_draw else "🤝 تعادل")
        except Exception:
            pass
        try:
            await bot.edit_message_text(
                inline_message_id=room["inline_message_id"],
                text=result_text,
                reply_markup=end_keyboard,
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في تحديث inline بعد النهاية: {e}")
    else:
        room["current_turn"] = room["player2"] if callback.from_user.id == room["player1"] else room["player1"]
        next_name = room["player1_name"] if room["current_turn"] == room["player1"] else room["player2_name"]
        next_link = p1 if room["current_turn"] == room["player1"] else p2

        keyboard = _build_inline_board_keyboard(room_id, room["board"])
        game_text = (
            f"⭕ <b>لعبة إكس أو</b>\n\n"
            f"❌ {p1}\n"
            f"⭕ {p2}\n\n"
            f"{E.REFRESH} دور: {next_link}"
        )

        try:
            await callback.answer()
        except Exception:
            pass
        try:
            await bot.edit_message_text(
                inline_message_id=room["inline_message_id"],
                text=game_text,
                reply_markup=keyboard,
                parse_mode="HTML"
            )
        except Exception as e:
            logging.debug(f"خطأ في تحديث inline بعد الحركة: {e}")

        _start_inline_turn_timer(room_id, room["inline_message_id"])


def register(dp):
    router.message.register(tictactoe_command, F.text.in_(["اكس او", "إكس أو", "اكس اكس او", "اكس"]))
    router.callback_query.register(start_tictactoe_game, F.data == "game_tictactoe")
    router.callback_query.register(join_tictactoe, F.data.startswith("join_ttt_"))
    router.callback_query.register(tictactoe_move, F.data.startswith("ttt_"))
    router.callback_query.register(join_inline_tictactoe, F.data.startswith("join_ittt_"))
    router.callback_query.register(inline_tictactoe_move, F.data.startswith("ittt_"))
    dp.include_router(router)
