from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery, Message
from typing import Union, Optional, List, Tuple, Dict, Set
import asyncio
import logging
import time

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, update_game_stats, check_private_chat_access, send_private_block_required,
    cleanup_user_sessions, send_game_result_with_gif, safe_edit_or_send, safe_edit_message, safe_edit_msg_obj,
    send_subscription_required
)
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E

EMPTY = "⬛"
WHITE_PIECE = "⚪"
WHITE_KING = "👑"
BLACK_PIECE = "🔴"
BLACK_KING = "♛"
SELECTED = "🟢"
POSSIBLE_MOVE = "🟡"

TURN_TIMEOUT = 60
LOBBY_TIMEOUT = 45

class CheckersStates(StatesGroup):
    playing = State()
    selecting_piece = State()
    selecting_destination = State()

router = Router()



checkers_rooms: Dict[str, Dict] = {}


class CheckersBoard:
    def __init__(self):
        self.board = self._create_initial_board()
        self.current_player = "white"
        self.selected_piece: Optional[Tuple[int, int]] = None
        self.must_capture_from: Optional[Tuple[int, int]] = None
        self.move_history: List[str] = []
        
    def _create_initial_board(self) -> List[List[str]]:
        board = [[EMPTY for _ in range(8)] for _ in range(8)]
        
        for row in range(3):
            for col in range(8):
                if (row + col) % 2 == 1:
                    board[row][col] = BLACK_PIECE
        
        for row in range(5, 8):
            for col in range(8):
                if (row + col) % 2 == 1:
                    board[row][col] = WHITE_PIECE
        
        return board
    
    def get_piece_at(self, row: int, col: int) -> str:
        if 0 <= row < 8 and 0 <= col < 8:
            return self.board[row][col]
        return EMPTY
    
    def is_player_piece(self, row: int, col: int, player: str) -> bool:
        piece = self.get_piece_at(row, col)
        if player == "white":
            return piece in [WHITE_PIECE, WHITE_KING]
        else:
            return piece in [BLACK_PIECE, BLACK_KING]
    
    def is_king(self, row: int, col: int) -> bool:
        piece = self.get_piece_at(row, col)
        return piece in [WHITE_KING, BLACK_KING]
    
    def is_opponent_piece(self, row: int, col: int, player: str) -> bool:
        piece = self.get_piece_at(row, col)
        if player == "white":
            return piece in [BLACK_PIECE, BLACK_KING]
        else:
            return piece in [WHITE_PIECE, WHITE_KING]
    
    def get_valid_moves(self, row: int, col: int) -> List[Tuple[int, int, bool, Optional[Tuple[int, int]]]]:
        piece = self.get_piece_at(row, col)
        if piece == EMPTY:
            return []
        
        player = "white" if piece in [WHITE_PIECE, WHITE_KING] else "black"
        is_king = piece in [WHITE_KING, BLACK_KING]
        
        moves = []
        captures = []
        
        if is_king:
            directions = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
        else:
            if player == "white":
                directions = [(-1, -1), (-1, 1)]
            else:
                directions = [(1, -1), (1, 1)]
        
        capture_directions = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
        
        for d_row, d_col in capture_directions:
            jump_row = row + 2 * d_row
            jump_col = col + 2 * d_col
            mid_row = row + d_row
            mid_col = col + d_col
            
            if 0 <= jump_row < 8 and 0 <= jump_col < 8:
                if self.get_piece_at(jump_row, jump_col) == EMPTY:
                    if self.is_opponent_piece(mid_row, mid_col, player):
                        captures.append((jump_row, jump_col, True, (mid_row, mid_col)))
        
        if captures:
            return captures
        
        for d_row, d_col in directions:
            new_row = row + d_row
            new_col = col + d_col
            
            if 0 <= new_row < 8 and 0 <= new_col < 8:
                if self.get_piece_at(new_row, new_col) == EMPTY:
                    moves.append((new_row, new_col, False, None))
        
        return moves
    
    def get_all_captures_for_player(self, player: str) -> List[Tuple[int, int, List[Tuple[int, int, bool, Optional[Tuple[int, int]]]]]]:
        all_captures = []
        
        for row in range(8):
            for col in range(8):
                if self.is_player_piece(row, col, player):
                    moves = self.get_valid_moves(row, col)
                    captures = [m for m in moves if m[2]]
                    if captures:
                        all_captures.append((row, col, captures))
        
        return all_captures
    
    def has_mandatory_capture(self, player: str) -> bool:
        return len(self.get_all_captures_for_player(player)) > 0
    
    def get_pieces_with_captures(self, player: str) -> Set[Tuple[int, int]]:
        pieces = set()
        for row, col, _ in self.get_all_captures_for_player(player):
            pieces.add((row, col))
        return pieces
    
    def make_move(self, from_row: int, from_col: int, to_row: int, to_col: int) -> Tuple[bool, Optional[Tuple[int, int]], bool]:
        piece = self.get_piece_at(from_row, from_col)
        if piece == EMPTY:
            return False, None, False
        
        player = "white" if piece in [WHITE_PIECE, WHITE_KING] else "black"
        
        valid_moves = self.get_valid_moves(from_row, from_col)
        
        move_info = None
        for move in valid_moves:
            if move[0] == to_row and move[1] == to_col:
                move_info = move
                break
        
        if move_info is None:
            return False, None, False
        
        _, _, is_capture, captured_pos = move_info
        
        self.board[to_row][to_col] = piece
        self.board[from_row][from_col] = EMPTY
        
        if captured_pos:
            cap_row, cap_col = captured_pos
            self.board[cap_row][cap_col] = EMPTY
        
        promoted = False
        if player == "white" and to_row == 0 and piece == WHITE_PIECE:
            self.board[to_row][to_col] = WHITE_KING
            promoted = True
        elif player == "black" and to_row == 7 and piece == BLACK_PIECE:
            self.board[to_row][to_col] = BLACK_KING
            promoted = True
        
        can_continue_capture = False
        if is_capture and not promoted:
            new_moves = self.get_valid_moves(to_row, to_col)
            can_continue_capture = any(m[2] for m in new_moves)
        
        from_notation = f"{chr(97 + from_col)}{8 - from_row}"
        to_notation = f"{chr(97 + to_col)}{8 - to_row}"
        move_str = f"{from_notation}-{to_notation}"
        if is_capture:
            move_str = f"{from_notation}x{to_notation}"
        self.move_history.append(move_str)
        
        return True, (to_row, to_col) if can_continue_capture else None, promoted
    
    def switch_player(self):
        self.current_player = "black" if self.current_player == "white" else "white"
    
    def get_all_valid_moves_for_player(self, player: str) -> List[Tuple[int, int, List[Tuple[int, int, bool, Optional[Tuple[int, int]]]]]]:
        all_moves = []
        
        must_capture = self.has_mandatory_capture(player)
        
        for row in range(8):
            for col in range(8):
                if self.is_player_piece(row, col, player):
                    moves = self.get_valid_moves(row, col)
                    if must_capture:
                        moves = [m for m in moves if m[2]]
                    if moves:
                        all_moves.append((row, col, moves))
        
        return all_moves
    
    def count_pieces(self, player: str) -> Tuple[int, int]:
        regular = 0
        kings = 0
        
        for row in range(8):
            for col in range(8):
                piece = self.get_piece_at(row, col)
                if player == "white":
                    if piece == WHITE_PIECE:
                        regular += 1
                    elif piece == WHITE_KING:
                        kings += 1
                else:
                    if piece == BLACK_PIECE:
                        regular += 1
                    elif piece == BLACK_KING:
                        kings += 1
        
        return regular, kings
    
    def check_winner(self) -> Optional[str]:
        white_regular, white_kings = self.count_pieces("white")
        black_regular, black_kings = self.count_pieces("black")
        
        if white_regular + white_kings == 0:
            return "black"
        if black_regular + black_kings == 0:
            return "white"
        
        white_moves = self.get_all_valid_moves_for_player("white")
        black_moves = self.get_all_valid_moves_for_player("black")
        
        if len(white_moves) == 0 and self.current_player == "white":
            return "black"
        if len(black_moves) == 0 and self.current_player == "black":
            return "white"
        
        return None
    
    def is_draw(self) -> bool:
        if len(self.move_history) >= 80:
            last_40_moves = self.move_history[-40:]
            if all('x' not in move for move in last_40_moves):
                return True
        
        white_regular, white_kings = self.count_pieces("white")
        black_regular, black_kings = self.count_pieces("black")
        
        if white_regular == 0 and black_regular == 0:
            if white_kings == 1 and black_kings == 1:
                return True
        
        return False
    
    def render_board_text(self, selected: Optional[Tuple[int, int]] = None, 
                          valid_destinations: Optional[List[Tuple[int, int]]] = None) -> str:
        lines = []
        lines.append("    a  b  c  d  e  f  g  h")
        lines.append("  ╔══════════════════════════╗")
        
        for row in range(8):
            row_str = f"{8 - row} ║ "
            for col in range(8):
                if selected and (row, col) == selected:
                    row_str += SELECTED + " "
                elif valid_destinations and (row, col) in valid_destinations:
                    row_str += POSSIBLE_MOVE + " "
                else:
                    piece = self.board[row][col]
                    if (row + col) % 2 == 0:
                        row_str += "⬜ "
                    else:
                        row_str += piece + " "
            row_str += f"║ {8 - row}"
            lines.append(row_str)
        
        lines.append("  ╚══════════════════════════╝")
        lines.append("    a  b  c  d  e  f  g  h")
        
        return "\n".join(lines)


def create_board_keyboard(room_id: str, board: CheckersBoard, 
                         selected: Optional[Tuple[int, int]] = None,
                         valid_destinations: Optional[List[Tuple[int, int, bool, Optional[Tuple[int, int]]]]] = None,
                         selectable_pieces: Optional[Set[Tuple[int, int]]] = None) -> InlineKeyboardMarkup:
    keyboard = []
    
    short_id = room_id[-8:]
    
    valid_dest_coords = set()
    if valid_destinations:
        valid_dest_coords = {(m[0], m[1]) for m in valid_destinations}
    
    for row in range(8):
        row_buttons = []
        for col in range(8):
            piece = board.get_piece_at(row, col)
            
            if selected and (row, col) == selected:
                display = SELECTED
                callback = f"chk_{short_id}_deselect"
            elif valid_dest_coords and (row, col) in valid_dest_coords:
                display = POSSIBLE_MOVE
                callback = f"chk_{short_id}_move_{row}_{col}"
            elif (row + col) % 2 == 0:
                display = "⬜"
                callback = f"chk_{short_id}_invalid"
            else:
                display = piece
                if selectable_pieces and (row, col) in selectable_pieces:
                    callback = f"chk_{short_id}_select_{row}_{col}"
                else:
                    callback = f"chk_{short_id}_invalid"
            
            row_buttons.append(InlineKeyboardButton(text=display, callback_data=callback, style="primary"))
        keyboard.append(row_buttons)
    
    control_row = [
        InlineKeyboardButton(text="📜 القوانين", callback_data=f"chk_{short_id}_rules", style="primary"),
        InlineKeyboardButton(text="🏳️ استسلام", callback_data=f"chk_{short_id}_surrender", style="primary")
    ]
    keyboard.append(control_row)
    
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def create_lobby_keyboard(room_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎮 انضم للعبة", callback_data=f"join_checkers_{room_id}", style="primary")]
    ])


def get_game_status_text(room: Dict, board: CheckersBoard) -> str:
    player1_mention = create_user_mention(room['player1_name'], room['player1'])
    player2_mention = create_user_mention(room['player2_name'], room['player2'])
    
    white_regular, white_kings = board.count_pieces("white")
    black_regular, black_kings = board.count_pieces("black")
    
    current_player_id = room['player1'] if board.current_player == "white" else room['player2']
    current_mention = player1_mention if board.current_player == "white" else player2_mention
    
    status = f"{E.TARGET} <b>لعبة الدامة</b>\n\n"
    status += f"⚪ اللاعب 1: {player1_mention}\n"
    status += f"   القطع: {white_regular} عادية + {white_kings} ملوك\n\n"
    status += f"{E.RED_DOT} اللاعب 2: {player2_mention}\n"
    status += f"   القطع: {black_regular} عادية + {black_kings} ملوك\n\n"
    status += f"{E.CLOCK} <b>دور:</b> {current_mention}\n"
    
    if board.has_mandatory_capture(board.current_player):
        status += f"\n{E.WARNING} <b>الأكل إجباري</b>"
    
    if board.must_capture_from:
        status += f"\n{E.REFRESH} <b>أكل متعدد اختر الوجهة التالية</b>"
    
    return status


async def lobby_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = checkers_rooms.get(room_id)
    deadline = (room or {}).get("lobby_deadline", time.time() + LOBBY_TIMEOUT)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id in checkers_rooms:
        del checkers_rooms[room_id]
        
        try:
            bot = get_bot()
            try:
                await bot.delete_message(chat_id=chat_id, message_id=message_id)
            except Exception:
                pass
            await bot.send_message(
                chat_id=chat_id,
                text="⏰ <b>انتهى وقت الانتظار</b>\n\nلم ينضم أحد للعبة الدامة.\n\n<blockquote>'الصبر مفتاح الفرج، لكن الوقت لا ينتظر أحداً.'</blockquote>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_checkers", style="primary")],
                    [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في lobby timeout: {e}")


async def turn_timeout_handler(room_id: str, chat_id: int, message_id: int):
    room = checkers_rooms.get(room_id)
    deadline = (room or {}).get("turn_deadline", time.time() + TURN_TIMEOUT)
    await asyncio.sleep(max(0, deadline - time.time()))
    
    if room_id not in checkers_rooms:
        return
    
    room = checkers_rooms[room_id]
    board = room.get("board_obj")
    
    if not board:
        return
    
    current_player_id = room['player1'] if board.current_player == "white" else room['player2']
    winner_id = room['player2'] if board.current_player == "white" else room['player1']
    winner_name = room['player2_name'] if board.current_player == "white" else room['player1_name']
    
    await update_game_stats(winner_id, chat_id, "checkers", True)
    await update_game_stats(current_player_id, chat_id, "checkers", False)
    
    winner_mention = create_user_mention(winner_name, winner_id)
    
    try:
        bot = get_bot()
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_checkers", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
        ])
        
        await send_game_result_with_gif(
            chat_id=chat_id,
            result_text=(
                f"⏰ <b>انتهى الوقت!</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"🏆 الفائز: {winner_mention}\n"
                f"❌ لم يلعب الخصم في الوقت\n\n"
                f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
            ),
            is_winner=True,
            keyboard=keyboard,
            user_id=winner_id,
            player1_id=room['player1'],
            player2_id=room['player2'],
        )
        
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception:
            pass
            
    except Exception as e:
        logging.error(f"خطأ في turn timeout: {e}")
    
    if room_id in checkers_rooms:
        del checkers_rooms[room_id]


def start_lobby_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    task = asyncio.create_task(lobby_timeout_handler(room_id, chat_id, message_id))
    if room_id in checkers_rooms:
        if not preserve_deadline:
            checkers_rooms[room_id]["lobby_deadline"] = time.time() + LOBBY_TIMEOUT
        checkers_rooms[room_id]["lobby_timer"] = task
    return task


def start_turn_timer(room_id: str, chat_id: int, message_id: int, preserve_deadline: bool = False):
    task = asyncio.create_task(turn_timeout_handler(room_id, chat_id, message_id))
    if room_id in checkers_rooms:
        if not preserve_deadline:
            checkers_rooms[room_id]["turn_deadline"] = time.time() + TURN_TIMEOUT
        checkers_rooms[room_id]["turn_timer"] = task
    return task


async def cancel_room_timer(room_id: str):
    if room_id not in checkers_rooms:
        return
    
    room = checkers_rooms[room_id]
    
    for timer_name in ["lobby_timer", "turn_timer"]:
        if timer_name in room and room[timer_name] is not None:
            if not room[timer_name].done():
                room[timer_name].cancel()
            room[timer_name] = None


async def checkers_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    actual_user_id = user_id or user.id

    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, user_mention)
            return

    if not is_group_chat(message.chat.id, actual_user_id):
        from SCR.games.common import get_bot_username
        text = (
            "♟️ <b>لعبة الدامة</b>\n\n"
            "لعبة لوحية استراتيجية كلاسيكية تعتمد على التخطيط "
            "والتفكير العميق، تُلعب بين لاعبَين.\n\n"
            "<b>📍 طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>دامة</code>\n"
            "ينضمّ لاعبان على لوحة مربعات، ويتحرك كل لاعب "
            "بقطعه قطرياً لأكل قطع الخصم بالقفز فوقها.\n\n"
            "<b>👑 الترقية:</b>\n"
            "إذا وصلت قطعتك إلى الصف الأخير من جهة الخصم "
            "تتحوّل إلى «ملك» يستطيع التحرّك في كل الاتجاهات.\n\n"
            "<b>🏆 شروط الفوز:</b>\n"
            "أكل جميع قطع الخصم أو حصاره بحيث لا يستطيع التحرّك."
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

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    room_id = f"chk_{actual_user_id}_{int(time.time())}"
    checkers_rooms[room_id] = {
        "player1": actual_user_id,
        "player1_name": user.first_name,
        "player2": None,
        "player2_name": None,
        "board_obj": None,
        "chat_id": message.chat.id,
        "message_id": None,
        "lobby_timer": None,
        "turn_timer": None,
        "start_time": time.time()
    }

    keyboard = create_lobby_keyboard(room_id)
    player_mention = create_user_mention(user.first_name, actual_user_id)
    
    text = (f"{E.TARGET} <b>لعبة الدامة</b>\n\n"
            f"{E.GAMEPAD} {player_mention} <b>يريد اللعب</b>\n"
            f"👥 <i>في انتظار لاعب ثانٍ...</i>\n"
            f"<blockquote>'الدامة لعبة الملوك والأذكياء'</blockquote>\n\n"
            f"⏰ الوقت المتبقي: {LOBBY_TIMEOUT} ثانية")

    if is_callback:
        result_msg = await safe_edit_or_send(message, text, keyboard, parse_mode="HTML")
        await event.answer()
        if room_id in checkers_rooms:
            checkers_rooms[room_id]["message_id"] = result_msg.message_id if result_msg else message.message_id
    else:
        sent_msg = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        if room_id in checkers_rooms:
            checkers_rooms[room_id]["message_id"] = sent_msg.message_id

    try:
        from SCR.services.vs_image import send_lobby_image
        _bot = get_bot()
        await send_lobby_image(
            _bot, message.chat.id, actual_user_id, user.first_name,
            caption=f"🎲 <b>{player_mention} ينتظر منافساً...</b>",
        )
    except Exception:
        pass

    if room_id in checkers_rooms:
        start_lobby_timer(room_id, message.chat.id, checkers_rooms[room_id]["message_id"])


async def join_checkers(callback: CallbackQuery, state: FSMContext):
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    room_id = callback.data.replace("join_checkers_", "")

    if room_id not in checkers_rooms:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room = checkers_rooms[room_id]

    if callback.from_user.id == room["player1"]:
        await callback.answer("لا يمكنك اللعب مع نفسك", show_alert=True)
        return

    if room["player2"] is not None:
        await callback.answer("اللعبة مكتملة", show_alert=True)
        return

    room["player2"] = callback.from_user.id
    room["player2_name"] = callback.from_user.first_name
    room["board_obj"] = CheckersBoard()

    await cancel_room_timer(room_id)
    await state.set_state(CheckersStates.playing)

    board = room["board_obj"]
    selectable = {(r, c) for r, c, _ in board.get_all_valid_moves_for_player("white")}
    
    keyboard = create_board_keyboard(room_id, board, selectable_pieces=selectable)
    status_text = get_game_status_text(room, board)

    await callback.answer("🎮 بدأت اللعبة أنت اللاعب الأحمر 🔴")

    chat_id = callback.message.chat.id

    try:
        await callback.message.delete()
    except Exception:
        pass

    try:
        from SCR.games.common import get_bot
        from SCR.services.vs_image import send_vs_image
        _bot = get_bot()
        p1_mention = create_user_mention(room["player1_name"], room["player1"])
        p2_mention = create_user_mention(room["player2_name"], room["player2"])
        caption = f"🎲 <b>بدأت لعبة الدامة</b>\n{p1_mention} ضد {p2_mention}\n\n{status_text}"
        new_msg = await send_vs_image(
            _bot, chat_id,
            room["player1"], room["player1_name"],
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


async def handle_checkers_callback(callback: CallbackQuery, state: FSMContext):
    data = callback.data
    
    if not data.startswith("chk_"):
        return
    
    parts = data.split("_")
    if len(parts) < 3:
        await callback.answer("خطأ في البيانات", show_alert=True)
        return
    
    short_id = parts[1]
    action = parts[2]
    
    room_id = None
    for rid in checkers_rooms:
        # short_id = room_id[-8:] — الطريقة ذاتها المستخدمة في create_board_keyboard
        if rid[-8:] == short_id:
            room_id = rid
            break
    
    if not room_id or room_id not in checkers_rooms:
        await callback.answer("اللعبة غير موجودة أو انتهت", show_alert=True)
        return
    
    room = checkers_rooms[room_id]
    board: CheckersBoard = room.get("board_obj")
    
    if not board:
        await callback.answer("اللعبة لم تبدأ بعد", show_alert=True)
        return
    
    user_id = callback.from_user.id
    
    current_player_id = room['player1'] if board.current_player == "white" else room['player2']
    
    if action == "rules":
        rules_text = (
            "📜 <b>قوانين لعبة الدامة</b>\n\n"
            "🎯 <b>الهدف:</b> أكل جميع قطع الخصم أو حصرها\n\n"
            "<b>القواعد:</b>\n"
            f"{E.N1} القطع تتحرك قطرياً للأمام فقط\n"
            f"{E.N2} الملك يتحرك للأمام والخلف\n"
            f"{E.N3} الأكل إجباري عند توفره\n"
            f"{E.N4} الأكل المتعدد متاح ومطلوب\n"
            f"{E.N5} القطعة تصبح ملكاً عند الوصول لآخر صف\n"
            f"{E.N6} التعادل: 40 حركة بدون أكل أو ملك واحد لكل لاعب\n\n"
            "⚪ أبيض = اللاعب الأول\n"
            "🔴 أحمر = اللاعب الثاني\n"
            "👑 ملك أبيض | ♛ ملك أحمر"
        )
        await callback.answer(rules_text[:200], show_alert=True)
        return
    
    if action == "surrender":
        if user_id not in [room['player1'], room['player2']]:
            await callback.answer("أنت لست لاعباً في هذه المباراة", show_alert=True)
            return
        
        await cancel_room_timer(room_id)
        
        winner_id = room['player2'] if user_id == room['player1'] else room['player1']
        winner_name = room['player2_name'] if user_id == room['player1'] else room['player1_name']
        loser_name = room['player1_name'] if user_id == room['player1'] else room['player2_name']
        
        await update_game_stats(winner_id, callback.message.chat.id, "checkers", True)
        await update_game_stats(user_id, callback.message.chat.id, "checkers", False)
        
        winner_mention = create_user_mention(winner_name, winner_id)
        loser_mention = create_user_mention(loser_name, user_id)
        
        result_text = (
            f"🚩 <b>استسلام</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"🏆 الفائز: {winner_mention}\n"
            f"👤 استسلم: {loser_mention}\n\n"
            f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
        )
        
        is_online = room.get("is_online", False)
        if is_online:
            opponent_id = winner_id
            opponent_msg_id = room.get("player2_message_id") if user_id == room['player1'] else room.get("message_id")
            
            loser_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", callback_data="select_mode_checkers", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            winner_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", callback_data="select_mode_checkers", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="😢")])
            except Exception:
                pass
            try:
                await callback.message.delete()
            except Exception:
                pass
            
            _ck_p1 = room['player1']
            _ck_p2 = room['player2']
            await send_game_result_with_gif(
                chat_id=user_id,
                result_text=result_text,
                is_winner=False,
                keyboard=loser_keyboard,
                user_id=user_id,
                player1_id=_ck_p1,
                player2_id=_ck_p2,
            )
            
            bot = get_bot()
            if opponent_msg_id:
                try:
                    await bot.delete_message(chat_id=opponent_id, message_id=opponent_msg_id)
                except Exception:
                    pass
            
            await send_game_result_with_gif(
                chat_id=opponent_id,
                result_text=result_text,
                is_winner=True,
                keyboard=winner_keyboard,
                user_id=opponent_id,
                player1_id=_ck_p1,
                player2_id=_ck_p2,
            )
        else:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="جولة جديدة", callback_data="game_checkers", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            
            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            try:
                await callback.message.delete()
            except Exception:
                pass
            
            await send_game_result_with_gif(
                chat_id=callback.message.chat.id,
                result_text=result_text,
                is_winner=True,
                keyboard=keyboard,
                user_id=callback.from_user.id,
                player1_id=room['player1'],
                player2_id=room['player2'],
            )
        
        del checkers_rooms[room_id]
        await state.clear()
        return
    
    if action == "invalid":
        await callback.answer("خانة غير صالحة للعب", show_alert=False)
        return
    
    if action == "deselect":
        if user_id != current_player_id:
            await callback.answer("ليس دورك", show_alert=True)
            return
        
        board.selected_piece = None
        selectable = {(r, c) for r, c, _ in board.get_all_valid_moves_for_player(board.current_player)}
        
        if board.must_capture_from:
            selectable = {board.must_capture_from}
        
        keyboard = create_board_keyboard(room_id, board, selectable_pieces=selectable)
        status_text = get_game_status_text(room, board)
        
        try:
            await safe_edit_msg_obj(callback.message, status_text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass
        await callback.answer()
        return
    
    if action == "select":
        if user_id != current_player_id:
            await callback.answer("ليس دورك", show_alert=True)
            return
        
        try:
            row = int(parts[3])
            col = int(parts[4])
        except (IndexError, ValueError):
            await callback.answer("خطأ في الإحداثيات", show_alert=True)
            return
        
        if not board.is_player_piece(row, col, board.current_player):
            await callback.answer("هذه ليست قطعتك", show_alert=True)
            return
        
        if board.must_capture_from and (row, col) != board.must_capture_from:
            await callback.answer("يجب إكمال الأكل المتعدد", show_alert=True)
            return
        
        if board.has_mandatory_capture(board.current_player):
            pieces_with_captures = board.get_pieces_with_captures(board.current_player)
            if (row, col) not in pieces_with_captures:
                await callback.answer("⚠️ الأكل إجباري اختر قطعة يمكنها الأكل", show_alert=True)
                return
        
        valid_moves = board.get_valid_moves(row, col)
        if not valid_moves:
            await callback.answer("لا توجد حركات متاحة لهذه القطعة", show_alert=True)
            return
        
        board.selected_piece = (row, col)
        
        keyboard = create_board_keyboard(room_id, board, selected=(row, col), valid_destinations=valid_moves)
        status_text = get_game_status_text(room, board)
        
        try:
            await safe_edit_msg_obj(callback.message, status_text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass
        await callback.answer()
        return
    
    if action == "move":
        if user_id != current_player_id:
            await callback.answer("ليس دورك", show_alert=True)
            return
        
        if not board.selected_piece:
            await callback.answer("اختر قطعة أولاً", show_alert=True)
            return
        
        try:
            to_row = int(parts[3])
            to_col = int(parts[4])
        except (IndexError, ValueError):
            await callback.answer("خطأ في الإحداثيات", show_alert=True)
            return
        
        from_row, from_col = board.selected_piece
        
        success, continue_capture_pos, promoted = board.make_move(from_row, from_col, to_row, to_col)
        
        if not success:
            await callback.answer("حركة غير صالحة", show_alert=True)
            return
        
        await cancel_room_timer(room_id)
        
        if promoted:
            await callback.answer("👑 تمت ترقية القطعة إلى ملك", show_alert=False)
        
        winner = board.check_winner()
        is_draw = board.is_draw()
        
        if winner or is_draw:
            if is_draw:
                result_text = (
                    f"🤝 <b>تعادل!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"لعبة رائعة من الطرفين — ما من خاسر هنا 🌟"
                )
                await update_game_stats(room['player1'], callback.message.chat.id, "checkers", False)
                await update_game_stats(room['player2'], callback.message.chat.id, "checkers", False)
            else:
                winner_id = room['player1'] if winner == "white" else room['player2']
                loser_id = room['player2'] if winner == "white" else room['player1']
                winner_name = room['player1_name'] if winner == "white" else room['player2_name']
                
                await update_game_stats(winner_id, callback.message.chat.id, "checkers", True)
                await update_game_stats(loser_id, callback.message.chat.id, "checkers", False)
                
                winner_mention = create_user_mention(winner_name, winner_id)
                result_text = (
                    f"🏆 <b>انتهت المباراة</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"🎉 الفائز: {winner_mention}\n\n"
                    f"<blockquote>{win_line(winner_mention)}</blockquote>"
                )
            
            is_online = room.get("is_online", False)
            
            if is_online:
                mover_id = callback.from_user.id
                opponent_id = room['player2'] if mover_id == room['player1'] else room['player1']
                opponent_msg_id = room.get("player2_message_id") if mover_id == room['player1'] else room.get("message_id")
                is_mover_winner = not is_draw and (
                    (winner == "white" and mover_id == room['player1']) or
                    (winner == "black" and mover_id == room['player2'])
                )
                
                mover_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🎮 العب مرة أخرى", callback_data="select_mode_checkers", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
                opp_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🎮 العب مرة أخرى", callback_data="select_mode_checkers", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
                
                try:
                    await callback.message.react([types.ReactionTypeEmoji(emoji="🎉" if is_mover_winner else "😢")])
                except Exception:
                    pass
                try:
                    await callback.message.delete()
                except Exception:
                    pass
                
                _ck_p1 = room['player1']
                _ck_p2 = room['player2']
                await send_game_result_with_gif(
                    chat_id=mover_id,
                    result_text=result_text,
                    is_winner=is_mover_winner,
                    keyboard=mover_keyboard,
                    user_id=mover_id,
                    player1_id=_ck_p1,
                    player2_id=_ck_p2,
                )
                
                bot = get_bot()
                if opponent_msg_id:
                    try:
                        await bot.delete_message(chat_id=opponent_id, message_id=opponent_msg_id)
                    except Exception:
                        pass
                
                await send_game_result_with_gif(
                    chat_id=opponent_id,
                    result_text=result_text,
                    is_winner=not is_mover_winner if not is_draw else False,
                    keyboard=opp_keyboard,
                    user_id=opponent_id,
                    player1_id=_ck_p1,
                    player2_id=_ck_p2,
                )
            else:
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="جولة جديدة", callback_data="game_checkers", style="primary")],
                    [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
                ])
                
                try:
                    await callback.message.react([types.ReactionTypeEmoji(emoji="🎉" if not is_draw else "🤝")])
                except Exception:
                    pass
                try:
                    await callback.message.delete()
                except Exception:
                    pass
                
                await send_game_result_with_gif(
                    chat_id=callback.message.chat.id,
                    result_text=result_text,
                    is_winner=not is_draw,
                    keyboard=keyboard,
                    user_id=callback.from_user.id,
                    player1_id=room['player1'],
                    player2_id=room['player2'],
                )
            
            del checkers_rooms[room_id]
            await state.clear()
            return
        
        is_online = room.get("is_online", False)
        
        if continue_capture_pos:
            board.must_capture_from = continue_capture_pos
            board.selected_piece = None
            
            selectable = {continue_capture_pos}
            keyboard = create_board_keyboard(room_id, board, selectable_pieces=selectable)
            status_text = get_game_status_text(room, board)
            
            try:
                await safe_edit_msg_obj(callback.message, status_text, reply_markup=keyboard, parse_mode="HTML")
            except Exception:
                pass
            await callback.answer("🔄 أكل متعدد اختر الوجهة التالية")
            
            if is_online:
                mover_id = callback.from_user.id
                opponent_id = room['player2'] if mover_id == room['player1'] else room['player1']
                opponent_msg_id = room.get("player2_message_id") if mover_id == room['player1'] else room.get("message_id")
                if opponent_msg_id:
                    bot = get_bot()
                    try:
                        await safe_edit_message(bot, 
                            chat_id=opponent_id,
                            message_id=opponent_msg_id,
                            text=status_text,
                            reply_markup=keyboard,
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        logging.error(f"خطأ في تحديث لوح الخصم (أكل متعدد): {e}")
            else:
                start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)
            return
        
        board.must_capture_from = None
        board.selected_piece = None
        board.switch_player()
        
        selectable = {(r, c) for r, c, _ in board.get_all_valid_moves_for_player(board.current_player)}
        keyboard = create_board_keyboard(room_id, board, selectable_pieces=selectable)
        status_text = get_game_status_text(room, board)
        
        try:
            await safe_edit_msg_obj(callback.message, status_text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass
        await callback.answer()
        
        if is_online:
            mover_id = callback.from_user.id
            opponent_id = room['player2'] if mover_id == room['player1'] else room['player1']
            opponent_msg_id = room.get("player2_message_id") if mover_id == room['player1'] else room.get("message_id")
            if opponent_msg_id:
                bot = get_bot()
                try:
                    await safe_edit_message(bot, 
                        chat_id=opponent_id,
                        message_id=opponent_msg_id,
                        text=status_text,
                        reply_markup=keyboard,
                        parse_mode="HTML"
                    )
                except Exception as e:
                    logging.error(f"خطأ في تحديث لوح الخصم: {e}")
        else:
            start_turn_timer(room_id, callback.message.chat.id, callback.message.message_id)
        return
    
    await callback.answer()


async def start_online_checkers_match(match):
    from SCR.games.matchmaking_manager import matchmaking_manager
    import hashlib

    short_id = hashlib.md5(f"{match.match_id}".encode()).hexdigest()[:8]
    room_id = f"online_chk_{match.match_id}"

    board = CheckersBoard()
    selectable = {(r, c) for r, c, _ in board.get_all_valid_moves_for_player("white")}

    checkers_rooms[room_id] = {
        "player1": match.player1.user_id,
        "player1_name": match.player1.first_name,
        "player2": match.player2.user_id,
        "player2_name": match.player2.first_name,
        "board_obj": board,
        "chat_id": match.player1.user_id,
        "message_id": None,
        "player2_message_id": None,
        "lobby_timer": None,
        "turn_timer": None,
        "is_online": True,
        "start_time": time.time(),
        "short_id": short_id
    }

    matchmaking_manager.start_match(match.match_id, room_id)

    keyboard = create_board_keyboard(room_id, board, selectable_pieces=selectable)
    status_text = get_game_status_text(checkers_rooms[room_id], board)

    player1_mention = create_user_mention(match.player1.first_name, match.player1.user_id)
    player2_mention = create_user_mention(match.player2.first_name, match.player2.user_id)
    intro_text = (
        f"{status_text}\n\n"
        f"⚪ أنت اللاعب الأبيض — يلعب أولاً\n"
        f"{E.RED_DOT} خصمك: {player2_mention}"
    )
    intro_text2 = (
        f"{status_text}\n\n"
        f"{E.RED_DOT} أنت اللاعب الأحمر\n"
        f"⚪ خصمك: {player1_mention} — يلعب أولاً"
    )

    bot = get_bot()

    try:
        msg1 = await bot.send_message(
            match.player1.user_id,
            intro_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        checkers_rooms[room_id]["message_id"] = msg1.message_id
    except Exception as e:
        logging.error(f"خطأ في إرسال لوح الدامة للاعب 1: {e}")
        return

    try:
        msg2 = await bot.send_message(
            match.player2.user_id,
            intro_text2,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        checkers_rooms[room_id]["player2_message_id"] = msg2.message_id
    except Exception as e:
        logging.error(f"خطأ في إرسال لوح الدامة للاعب 2: {e}")


def register(dp):
    router.message.register(
        checkers_command,
        F.text.in_(["الدامة", "دامة"])
    )
    
    router.callback_query.register(
        checkers_command,
        F.data == "game_checkers"
    )
    
    router.callback_query.register(
        join_checkers,
        F.data.startswith("join_checkers_")
    )
    
    router.callback_query.register(
        handle_checkers_callback,
        F.data.startswith("chk_")
    )
    dp.include_router(router)
