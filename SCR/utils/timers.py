import asyncio
import logging
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from SCR.config import GAME_TIMEOUTS
from SCR.database import update_game_stats
from SCR.utils.helpers import create_user_mention

game_sessions = {}
mahabis_rooms = {}
tictactoe_rooms = {}
rps_rooms = {}
quickdraw_rooms = {}
used_questions = {}


async def cancel_game_timer(session_id: str):
    if session_id in game_sessions:
        session = game_sessions[session_id]
        if "timer_task" in session and session["timer_task"] is not None:
            if not session["timer_task"].done():
                session["timer_task"].cancel()
            session["timer_task"] = None


async def game_timeout_handler(session_id: str, chat_id: int, message_id: int, game_type: str, state: FSMContext, bot):
    timeout = GAME_TIMEOUTS.get(game_type, 30)
    await asyncio.sleep(timeout)
    
    if session_id in game_sessions:
        session = game_sessions[session_id]
        
        if session.get("message_id") != message_id:
            return
            
        user_id = session["player_id"]
        
        await update_game_stats(user_id, chat_id, game_type, False)
        game_sessions.pop(session_id, None)
        
        try:
            await state.clear()
        except Exception:
            pass
        
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=f"⏰ انتهى الوقت\n\nلم تجب في الوقت المحدد ({timeout} ثانية).\n\n❌ خسرت هذه الجولة.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data=f"game_{game_type}", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
            )
        except Exception:
            pass


def start_game_timer(session_id: str, chat_id: int, message_id: int, game_type: str, state: FSMContext, bot):
    task = asyncio.create_task(game_timeout_handler(session_id, chat_id, message_id, game_type, state, bot))
    if session_id in game_sessions:
        game_sessions[session_id]["timer_task"] = task
    return task


async def lobby_timeout_handler(room_id: str, chat_id: int, message_id: int, game_type: str, bot):
    await asyncio.sleep(30)
    
    room_dict = None
    if game_type == "tictactoe" and room_id in tictactoe_rooms:
        room_dict = tictactoe_rooms
    elif game_type == "rps" and room_id in rps_rooms:
        room_dict = rps_rooms
    elif game_type == "mahabis" and room_id in mahabis_rooms:
        room_dict = mahabis_rooms
    
    if room_dict and room_id in room_dict:
        del room_dict[room_id]
        
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text="⏰ ما انضم أحد، حاول مرة أخرى",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data=f"game_{game_type}", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
            )
        except Exception:
            pass


async def turn_timeout_handler(room_id: str, chat_id: int, message_id: int, game_type: str, bot):
    await asyncio.sleep(30)
    
    room_dict = None
    room = None
    
    if game_type == "tictactoe" and room_id in tictactoe_rooms:
        room_dict = tictactoe_rooms
        room = tictactoe_rooms[room_id]
    elif game_type == "rps" and room_id in rps_rooms:
        room_dict = rps_rooms
        room = rps_rooms[room_id]
    elif game_type == "mahabis" and room_id in mahabis_rooms:
        room_dict = mahabis_rooms
        room = mahabis_rooms[room_id]
    
    if not room or not room_dict:
        return
    
    winner = None
    loser = None
    winner_name = None
    
    if game_type == "tictactoe":
        current_turn = room.get("current_turn")
        if current_turn == room["player1"]:
            winner = room["player2"]
            winner_name = room["player2_name"]
            loser = room["player1"]
        else:
            winner = room["player1"]
            winner_name = room["player1_name"]
            loser = room["player2"]
    elif game_type == "rps":
        if room.get("player1_choice") and not room.get("player2_choice"):
            winner = room["player1"]
            winner_name = room["player1_name"]
            loser = room["player2"]
        elif room.get("player2_choice") and not room.get("player1_choice"):
            winner = room["player2"]
            winner_name = room["player2_name"]
            loser = room["player1"]
        if room.get("phase") == "hiding":
            winner = room["player2"]
            winner_name = room["player2_name"]
            loser = room["creator"]
        elif room.get("phase") == "guessing":
            winner = room["creator"]
            winner_name = room["creator_name"]
            loser = room["player2"]
    
    if winner and loser:
        await update_game_stats(winner, chat_id, game_type, True)
        await update_game_stats(loser, chat_id, game_type, False)
        
        winner_mention = create_user_mention(winner_name, winner)
        
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=f"⏰ انتهى الوقت\n\n🏆 الفائز: {winner_mention}\n\nالخصم لم يلعب في الوقت",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data=f"game_{game_type}", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في تعديل رسالة turn timeout: {e}")
        
        del room_dict[room_id]


def start_lobby_timer(room_id: str, chat_id: int, message_id: int, game_type: str, bot):
    task = asyncio.create_task(lobby_timeout_handler(room_id, chat_id, message_id, game_type, bot))
    
    room = None
    if game_type == "tictactoe" and room_id in tictactoe_rooms:
        room = tictactoe_rooms[room_id]
    elif game_type == "rps" and room_id in rps_rooms:
        room = rps_rooms[room_id]
    elif game_type == "mahabis" and room_id in mahabis_rooms:
        room = mahabis_rooms[room_id]
    
    if room:
        room["lobby_timer"] = task
    
    return task


def start_turn_timer(room_id: str, chat_id: int, message_id: int, game_type: str, bot):
    task = asyncio.create_task(turn_timeout_handler(room_id, chat_id, message_id, game_type, bot))
    
    room = None
    if game_type == "tictactoe" and room_id in tictactoe_rooms:
        room = tictactoe_rooms[room_id]
    elif game_type == "rps" and room_id in rps_rooms:
        room = rps_rooms[room_id]
    elif game_type == "mahabis" and room_id in mahabis_rooms:
        room = mahabis_rooms[room_id]
    
    if room:
        room["turn_timer"] = task
    
    return task


async def cancel_room_timer(room_id: str, game_type: str):
    room = None
    if game_type == "tictactoe" and room_id in tictactoe_rooms:
        room = tictactoe_rooms[room_id]
    elif game_type == "rps" and room_id in rps_rooms:
        room = rps_rooms[room_id]
    elif game_type == "mahabis" and room_id in mahabis_rooms:
        room = mahabis_rooms[room_id]
    
    if room:
        if "lobby_timer" in room and room["lobby_timer"] is not None:
            if not room["lobby_timer"].done():
                room["lobby_timer"].cancel()
            room["lobby_timer"] = None

        if "turn_timer" in room and room["turn_timer"] is not None:
            if not room["turn_timer"].done():
                room["turn_timer"].cancel()
            room["turn_timer"] = None


async def auto_delete_message(chat_id: int, message_id: int, delay: int = 120, bot=None):
    await asyncio.sleep(delay)
    try:
        if bot:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass
